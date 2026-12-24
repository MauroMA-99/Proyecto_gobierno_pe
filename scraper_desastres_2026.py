"""Descarga del MEF los CSV de gasto en emergencias y desastres de 2026 (FEN y FONDES) y registra cada
paso en las tablas de log de Databricks (workspace.logs.log_principal y log_detalle).

    python scraper_desastres_2026.py                 # descarga lo declarado en fuentes.py a landing/
    python scraper_desastres_2026.py --out landing
    python scraper_desastres_2026.py --subir         # además sube los CSV a un Volume (opcional, aún no se usa)
    python scraper_desastres_2026.py --sin-actualizar  # no dispara las capas Silver y Gold de los logs al terminar

Cada corrida es una "extracción": una foto completa del estado actual. Sus archivos quedan en
landing/<dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv (hora local de este equipo; la misma carpeta de fecha
para todos los datasets de la corrida). Con --subir se copian también a <Volume>/<dataset>/<AAAA-MM-DD_HHMMSS>/.
Un archivo que falla (404, tope de tamaño, CSV inválido, subida rechazada...) queda registrado en su paso
y no impide procesar los demás; la corrida termina FALLIDO.
Variables de entorno opcionales:
    MAX_MB             tope por archivo en MB (1 MB = 1 048 576 bytes), por defecto 300
    ENTORNO            PROD (por defecto) o DEV; se guarda en log_principal.environment
    DATABRICKS_VOLUME  Volume de destino de --subir, por defecto workspace.desastres.landing
    DATABRICKS_JOB_ID  número del Job de Databricks que ejecuta 11_silver_logs y 12_gold_logs; al terminar la corrida
                       el scraper lo dispara (sin esperar). Si no está definido, solo avisa. Ver notebooks_databricks/README.md
"""
import argparse
import csv
import hashlib
import math
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

from fuentes import ANIO, FUENTES, HEADERS, MB, tam_legible, validar_archivo
from pipeline_logger import PENDIENTES, Run
from subida_databricks import SubidaVolume

PROYECTO = "scraper_desastres_2026"
REINTENTOS = 3
AVISO_CADA = 25 * MB  # en descargas largas, avisa el avance por consola
FORMATO_EXTRACCION = re.compile(r"\d{4}-\d{2}-\d{2}_\d{6}")


class ArchivoMuyGrande(ValueError):
    pass


def leer_max_mb():
    """Tope por archivo: variable de entorno MAX_MB, por defecto 300."""
    crudo = os.environ.get("MAX_MB", "300")
    try:
        valor = float(crudo)
    except ValueError:
        valor = 0
    if not 0 < valor < math.inf:
        raise ValueError(f"MAX_MB debe ser un número mayor que 0 (recibido: {crudo!r})")
    return valor


def verificar(url):
    """GET sin leer el cuerpo (algunos servidores rechazan HEAD). Devuelve el Content-Length,
    o None si el servidor no lo informa."""
    with requests.get(url, headers=HEADERS, stream=True, timeout=(15, 30)) as r:
        r.raise_for_status()
        largo = r.headers.get("Content-Length", "")
    return int(largo) if largo.isdigit() else None


def descargar(url, destino_part, max_bytes, intentos=REINTENTOS, espera=2.0):
    """Descarga en streaming a un .part. Devuelve (bytes, filas_aprox, sha256, encabezado, reintentos)."""
    ultimo = None
    for i in range(intentos):
        try:
            h, n_bytes, n_nl, ultimo_byte, enc = hashlib.sha256(), 0, 0, b"\n", None
            aviso = AVISO_CADA
            with requests.get(url, headers=HEADERS, stream=True, timeout=(15, 120)) as r:
                r.raise_for_status()
                with open(destino_part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        if not chunk:
                            continue
                        if enc is None:
                            enc = chunk.split(b"\n", 1)[0]
                        f.write(chunk)
                        h.update(chunk)
                        n_bytes += len(chunk)
                        if n_bytes > max_bytes:  # sin Content-Length (o con uno falso) el tope se vigila aquí
                            raise ArchivoMuyGrande(f"{url.rsplit('/', 1)[-1]} superó el tope "
                                                   f"MAX_MB={max_bytes / MB:g} MB mientras se descargaba "
                                                   f"(el servidor no informó el tamaño); descarga abortada")
                        n_nl += chunk.count(b"\n")
                        ultimo_byte = chunk[-1:]
                        if n_bytes >= aviso:
                            print(f"    {tam_legible(n_bytes)} descargados...", flush=True)
                            aviso += AVISO_CADA
            lineas = n_nl + (0 if ultimo_byte == b"\n" else 1)
            return n_bytes, max(lineas - 1, 0), h.hexdigest(), enc or b"", i
        except requests.RequestException as e:
            ultimo = e
            time.sleep(espera * (2 ** i))
    raise ultimo


def _texto(encabezado):
    try:
        return encabezado.decode("utf-8-sig")
    except UnicodeDecodeError:
        return encabezado.decode("latin-1")


def validar(encabezado, filas):
    texto = _texto(encabezado)
    if "<html" in texto.lower():
        raise ValueError("La respuesta es una página HTML, no un CSV")
    if max(texto.count(d) for d in ",;|\t") < 1:
        raise ValueError(f"Encabezado sin separador reconocible: {texto[:80]!r}")
    if filas < 1:
        raise ValueError("CSV sin filas de datos")


def columnas(encabezado):
    texto = _texto(encabezado).strip()
    return next(csv.reader([texto], delimiter=max(",;|\t", key=texto.count)))


def procesar_archivo(run, dataset, archivo, out, max_bytes, extraccion, subidor=None):
    """Los 4 pasos de un archivo (5 con la subida al Volume). Si uno falla queda registrado y la
    excepción sube a main()."""
    nombre, url = archivo.nombre, archivo.url
    carpeta = out / dataset / extraccion
    destino, part = carpeta / nombre, carpeta / (nombre + ".part")
    try:
        with run.step("Verificar fuente", url, "URL", "CHECK") as st:
            validar_archivo(dataset, archivo)
            st.bytes = verificar(url)  # Content-Length declarado; no entra en bytes_total
            if st.bytes is not None and st.bytes > max_bytes:
                raise ArchivoMuyGrande(f"{nombre} pesa {tam_legible(st.bytes)} y supera el tope "
                                       f"MAX_MB={max_bytes / MB:g} MB; no se descarga "
                                       f"(sube MAX_MB si de verdad lo necesitas)")
        print(f"    Content-Length: {tam_legible(st.bytes) if st.bytes is not None else 'no informado'} "
              f"(tope {max_bytes / MB:g} MB)")
        carpeta.mkdir(parents=True, exist_ok=True)
        with run.step("Descarga", url, "ARCHIVO_CSV", "DOWNLOAD") as st:
            n_bytes, filas, sha, enc, st.retries = descargar(url, part, max_bytes)
            st.bytes = n_bytes
        with run.step("Validacion del CSV", f"{dataset}/{nombre}", "ARCHIVO_CSV", "VALIDATE") as st:
            st.rows_affected = filas
            validar(enc, filas)
        cols = columnas(enc)
        print(f"    columnas ({len(cols)}): {', '.join(cols)}")
        with run.step("Escritura en landing", str(destino), "ARCHIVO_CSV", "WRITE") as st:
            part.replace(destino)
            (carpeta / (nombre + ".sha256")).write_text(sha)
            st.bytes, st.rows_affected = n_bytes, filas
        print(f"    OK: {filas:,} filas, {tam_legible(n_bytes)} -> {destino}")
        if subidor is not None:
            relativo = f"{dataset}/{extraccion}/{nombre}"
            with run.step("Subida a Databricks", subidor.destino(relativo), "VOLUME", "UPLOAD") as st:
                st.bytes, st.retries = subidor.subir(destino, relativo)
            print(f"    Subido: {subidor.destino(relativo)} ({tam_legible(st.bytes)})")
    finally:
        part.unlink(missing_ok=True)  # nunca queda un .part a medias


def actualizar_plata_y_oro(run):
    """Al terminar la corrida (ya con sus logs escritos) dispara el Job de Databricks que refina los logs:
    capa Silver (11_silver_logs) y capa Gold (12_gold_logs). Nunca cambia el resultado del scraper."""
    try:
        if (PENDIENTES / f"{run.run_id}.json").exists():
            print("\nActualización de las capas Silver y Gold omitida: la corrida quedó en log_pendientes/ (sin conexión). "
                  "Se reenviará y se actualizará en la próxima ejecución.")
            return
        print("\nActualizando las capas Silver y Gold de los logs en Databricks...")
        sys.path.insert(0, str(Path(__file__).resolve().parent / "notebooks_databricks" / "logs" / "scripts"))
        from actualizar_logs import lanzar
        lanzar()
    except Exception as e:
        print(f"No se pudo disparar la actualización de las capas Silver y Gold: {type(e).__name__}: {e}")


def main(out, fuentes=FUENTES, subir=False, extraccion=None, actualizar=True):
    max_bytes = int(leer_max_mb() * MB)
    extraccion = extraccion or datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if not FORMATO_EXTRACCION.fullmatch(extraccion):
        raise ValueError(f"extraccion debe tener el formato AAAA-MM-DD_HHMMSS (recibido: {extraccion!r})")
    subidor = SubidaVolume() if subir else None  # falla aquí si DATABRICKS_VOLUME está mal escrito
    out = Path(out)
    print(f"Extracción {extraccion} -> {out}/<dataset>/{extraccion}/")
    print("Subida a Databricks: " + (f"{subidor.ruta}/<dataset>/{extraccion}/" if subidor else "desactivada (se activa con --subir)"))
    fallidos = []
    with Run(PROYECTO, environment=os.environ.get("ENTORNO", "PROD"),
             parametros={"datasets": sorted(fuentes), "anio": ANIO, "extraccion": extraccion, "subida": subir}) as run:
        for dataset, archivos in fuentes.items():
            for archivo in archivos:
                print(f"[{dataset}] {archivo.nombre}")
                try:
                    procesar_archivo(run, dataset, archivo, out, max_bytes, extraccion, subidor)
                except Exception as e:  # el paso ya quedó FALLIDO en el log; se sigue con el siguiente archivo
                    fallidos.append((dataset, archivo.nombre, f"{type(e).__name__}: {e}"))
                    print(f"    ERROR: {fallidos[-1][2]}")
                time.sleep(1)  # cortesía con el servidor
    total = sum(len(a) for a in fuentes.values())
    print(f"\nResumen: {total - len(fallidos)} de {total} archivos OK, {len(fallidos)} con error.")
    for dataset, nombre, motivo in fallidos:
        print(f"  - [{dataset}] {nombre}: {motivo}")
    if actualizar:  # después del resumen: la corrida ya cerró y sus logs están en Databricks
        actualizar_plata_y_oro(run)
    return 1 if fallidos else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # un carácter raro en un encabezado no debe romper el print
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="landing")
    ap.add_argument("--subir", action="store_true", help="además de descargar, sube los CSV al Volume de Databricks (opcional)")
    ap.add_argument("--sin-actualizar", action="store_true",
                    help="no dispara en Databricks la actualización de las capas Silver y Gold de los logs al terminar")
    args = ap.parse_args()
    sys.exit(main(args.out, subir=args.subir, actualizar=not args.sin_actualizar))
