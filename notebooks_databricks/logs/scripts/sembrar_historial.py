"""Siembra corridas SIMULADAS en workspace.logs.log_principal y log_detalle.

Sirve para probar los notebooks de las capas Silver y Gold, el agente y las gráficas con un historial variado: varios procesos, equipos,
horarios, flujos encadenados y problemas. Se simulan como producción (environment = 'PROD'); solo el bloque de enero (14
corridas) queda como 'DEMO' para dar variedad. Todas llevan "sembrado": true en parametros, y solo por esa marca se borran.

    python notebooks_databricks/logs/scripts/sembrar_historial.py --simular   # valida y muestra qué esperar; NO se conecta
    python notebooks_databricks/logs/scripts/sembrar_historial.py             # borra lo sembrado antes e inserta el historial
    python notebooks_databricks/logs/scripts/sembrar_historial.py --borrar    # solo borra lo sembrado

Es idempotente: los run_id son deterministas y cada ejecución empieza borrando lo sembrado antes (también lo cargado con la
versión anterior, que marcaba "demo": true). Las corridas reales no se tocan. Usa las credenciales del .env de la raíz del proyecto (DATABRICKS_HOST, DATABRICKS_HTTP_PATH, DATABRICKS_TOKEN) y la
misma conexión y los mismos INSERT que pipeline_logger.py. Son cientos de corridas: la carga puede tardar varios minutos.

Para borrar a mano desde Databricks (primero el detalle, luego la cabecera):
    DELETE FROM workspace.logs.log_detalle
    WHERE run_id IN (SELECT run_id FROM workspace.logs.log_principal
                     WHERE get_json_object(parametros, '$.sembrado') = 'true' OR get_json_object(parametros, '$.demo') = 'true');
    DELETE FROM workspace.logs.log_principal
    WHERE get_json_object(parametros, '$.sembrado') = 'true' OR get_json_object(parametros, '$.demo') = 'true';

Qué contiene (las fechas se guardan en UTC; las horas de Lima son UTC-5, sin horario de verano):
- Bloque fijo de enero de 2026 (scraper_gasto_mef y scraper_transferencias_mef, equipo pc-demo), con varias corridas el 20 de
  enero, una a las 21:58 de Lima (ya es el 21 en UTC). Sirve para la pregunta original.
- Historial de procesos simulados (PROD) desde el mes anterior hasta ayer, definido en escenarios_demo.py.
"""
import argparse
import json
import random
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[2]  # carpeta del proyecto (donde están pipeline_logger.py y .env)
sys.path[:0] = [str(AQUI), str(RAIZ)]

import escenarios_demo as eco  # noqa: E402
from pipeline_logger import COLS_D, COLS_P, _Backend  # noqa: E402  (carga también el .env)

ENTORNO_ENERO = "DEMO"  # el resto del historial usa eco.ENTORNO (PROD)
# identifica solo lo sembrado ("demo" es la marca de la versión anterior); el borrado nunca filtra por environment
SEMBRADAS = "(get_json_object(parametros, '$.sembrado') = 'true' OR get_json_object(parametros, '$.demo') = 'true')"
LIMA = timedelta(hours=-5)  # America/Lima = UTC-5 todo el año
MB = 1024 * 1024
BASE = "https://fs.datosabiertos.mef.gob.pe/datastorefiles/"
G, T = "scraper_gasto_mef", "scraper_transferencias_mef"
ARCHIVOS = {
    G: [("fen", "2026-Gasto-Emergencias-FEN.csv"), ("fondes", "2026-Gasto-FONDES.csv")],
    T: [("transferencias", "2026-Transferencias-Presupuestales.csv")],
}
HORA = {G: (8, 0), T: (13, 10)}

# (proyecto, fecha local, hora local o None para la habitual, escenario)
ENERO = [
    (G, (1, 6), None, "ok"), (G, (1, 8), None, "ok"), (T, (1, 9), None, "ok"), (G, (1, 12), None, "lento"),
    (G, (1, 14), None, "falla_descarga"), (G, (1, 15), None, "ok"), (T, (1, 16), None, "ok"), (G, (1, 19), None, "ok"),
    (G, (1, 20), None, "ok"), (T, (1, 20), None, "falla_validacion"), (G, (1, 20), (21, 58), "lento"),
    (G, (1, 22), None, "ok"), (T, (1, 26), None, "ok"), (G, (1, 28), None, "falla_aislada"),
]
FALLA = {"ok": None, "lento": None, "falla_descarga": "descarga", "falla_validacion": "validacion",
         "falla_aislada": "verificar_aislada"}


def paso(nombre, destino, tipo, accion, ms, filas=None, bytes_=None, reint=0, estado="EXITOSO", error=None):
    return dict(nombre=nombre, destino=destino, tipo=tipo, accion=accion, ms=ms, filas=filas, bytes=bytes_,
                reint=reint, estado=estado, error=error)


def pasos_archivo(rng, proyecto, dataset, nombre, lento, falla):
    """Pasos de un archivo. Devuelve (pasos, aborta): aborta=True si una excepción corta toda la corrida."""
    url = BASE + nombre
    destino = f"landing/{dataset}/{nombre}"
    tam = int(rng.uniform(6, 48) * MB)
    vel = rng.uniform(0.05, 0.12) if lento else rng.uniform(0.6, 2.5)  # MB/s
    reint = rng.choice([1, 2]) if lento else (1 if rng.random() < 0.15 else 0)
    ms_desc = int(tam / MB / vel * 1000) + reint * 5000
    filas = tam // rng.randint(140, 260)
    ms_check = rng.randint(400, 1500)

    if falla == "verificar_aislada":
        return [paso("Verificar fuente", url, "URL", "CHECK", ms_check, estado="FALLIDO",
                     error=f"HTTPError: 404 Client Error: Not Found for url: {url}")], False
    pasos = [paso("Verificar fuente", url, "URL", "CHECK", ms_check, bytes_=tam)]
    if falla == "descarga":
        pasos.append(paso("Descarga", url, "ARCHIVO_CSV", "DOWNLOAD", 3 * 60000 + rng.randint(3000, 9000), reint=3,
                          estado="FALLIDO", error=f"ReadTimeout: HTTPSConnectionPool(host='fs.datosabiertos.mef.gob.pe', "
                                                  f"port=443): Read timed out. (read timeout=60)"))
        return pasos, True
    pasos.append(paso("Descarga", url, "ARCHIVO_CSV", "DOWNLOAD", ms_desc, bytes_=tam, reint=reint))
    if falla == "validacion":
        pasos.append(paso("Validacion del CSV", destino, "ARCHIVO_CSV", "VALIDATE", rng.randint(150, 600), estado="FALLIDO",
                          error="ValueError: El archivo no parece un CSV (empieza con '<!DOCTYPE html>')"))
        return pasos, True
    pasos.append(paso("Validacion del CSV", destino, "ARCHIVO_CSV", "VALIDATE", 150 + int(tam / MB * 30)))
    if proyecto == T:  # lleva filas pero NO es WRITE: no debe sumar a rows_total
        pasos.append(paso("Transformacion", destino, "ARCHIVO_CSV", "TRANSFORM", int((2000 + filas * 0.2) * (8 if lento else 1)),
                          filas=filas))
    pasos.append(paso("Escritura en landing", destino, "ARCHIVO_CSV", "WRITE", 600 + int(tam / MB * 80), filas=filas))
    return pasos, False


def construir(rng, idx, proyecto, inicio_lima, escenario):
    """Arma la fila de log_principal y las de log_detalle de una corrida de enero (misma lógica que pipeline_logger)."""
    run_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"demo-logs/{idx}"))
    inicio = inicio_lima - LIMA  # a UTC
    iso = lambda d: d.astimezone(timezone.utc).isoformat(timespec="milliseconds")  # igual que _now()
    ejecutor, equipo = "demo", "pc-demo"
    parametros = json.dumps({"anio": 2026, "sembrado": True, "datasets": sorted(d for d, _ in ARCHIVOS[proyecto])},
                            ensure_ascii=False, sort_keys=True)

    pasos, abortada = [], False
    for i, (dataset, nombre) in enumerate(ARCHIVOS[proyecto]):
        # el fallo se aplica solo al primer archivo; si es aislado, los siguientes salen bien
        extra, abortada = pasos_archivo(rng, proyecto, dataset, nombre, escenario == "lento", FALLA[escenario] if i == 0 else None)
        pasos += extra
        if abortada:  # una excepción corta toda la corrida
            break

    t = inicio + timedelta(milliseconds=rng.randint(800, 2500))  # conexión + fila INICIADO
    detalle, rows_total, bytes_total, fallidos = [], 0, 0, 0
    for n, p in enumerate(pasos, 1):
        ini, fin = t, t + timedelta(milliseconds=p["ms"])
        if p["estado"] != "EXITOSO":
            fallidos += 1
        if p["estado"] == "EXITOSO" and p["accion"] == "WRITE" and p["filas"]:
            rows_total += p["filas"]
        if p["estado"] == "EXITOSO" and p["accion"] == "DOWNLOAD" and p["bytes"]:
            bytes_total += p["bytes"]
        detalle.append((run_id, n, p["nombre"], p["destino"], p["tipo"], p["accion"], p["filas"], p["bytes"], p["reint"],
                        p["estado"], p["error"], iso(ini), iso(fin), p["ms"], None))
        t = fin + timedelta(milliseconds=rng.randint(5, 60))
    fin_run = t + timedelta(milliseconds=rng.randint(5, 40))
    duracion = int((fin_run - inicio).total_seconds() * 1000)
    if abortada:  # una excepción cortó la corrida: el mensaje del paso es también el de la corrida
        estado, error = "FALLIDO", next(p["error"] for p in pasos if p["estado"] == "FALLIDO")
    elif fallidos:  # fallo aislado: la corrida terminó, pero con un paso fallido y sin mensaje propio
        estado, error = "FALLIDO", None
    else:
        estado, error = "EXITOSO", None
    principal = (run_id, proyecto, ENTORNO_ENERO, estado, iso(inicio), iso(fin_run), duracion, rows_total, bytes_total,
                 len(pasos), fallidos, ejecutor, equipo, parametros, error, None)
    return principal, detalle


def hoy_en_lima():
    return (datetime.now(timezone.utc) + LIMA).date()


def corridas_enero():
    rng = random.Random(2026)
    corridas = []
    for idx, (proyecto, (mes, dia), hora, esc) in enumerate(ENERO, 1):
        h, m = hora or HORA[proyecto]
        inicio_lima = datetime(2026, mes, dia, h, m, rng.randint(0, 59), tzinfo=timezone.utc)  # reloj de Lima
        corridas.append(construir(rng, idx, proyecto, inicio_lima, esc))
    return corridas


# --------------------------------------------------------------------------------- lo que el análisis debería encontrar
def como_dicts(corridas):
    salida = []
    for p, det in corridas:
        d = dict(zip(COLS_P, p))
        d["pasos"] = [dict(zip(COLS_D, x)) for x in det]
        a_lima = lambda t: (datetime.fromisoformat(t) + LIMA).replace(tzinfo=None) if t else None
        d["ini"], d["fin"] = a_lima(d["start_time"]), a_lima(d["end_time"])
        salida.append(d)
    return salida


def programacion(cs):
    """Un minuto es horario programado si aparece en 5 días distintos o más y en la mitad o más de los días del par."""
    pares = defaultdict(list)
    for c in cs:
        pares[(c["project_name"], c["host_name"])].append(c["ini"])
    res = {}
    for par, inicios in pares.items():
        dias, por_minuto = {t.date() for t in inicios}, defaultdict(set)
        for t in inicios:
            por_minuto[f"{t:%H:%M}"].add(t.date())
        horarios = sorted(m for m, s in por_minuto.items() if len(s) >= 5 and len(s) >= 0.5 * len(dias))
        programadas = sum(f"{t:%H:%M}" in horarios for t in inicios)
        res[par] = (horarios, programadas, len(inicios) - programadas)
    return res


def solapamientos(cs):
    """Pares de corridas de procesos distintos donde cada una empieza antes de que la otra termine."""
    cerradas = sorted((c for c in cs if c["fin"]), key=lambda c: c["ini"])
    res = defaultdict(list)
    for i, a in enumerate(cerradas):
        for b in cerradas[i + 1:]:
            if b["ini"] >= a["fin"]:
                break
            if a["project_name"] != b["project_name"]:
                segundos = (min(a["fin"], b["fin"]) - b["ini"]).total_seconds()
                res[(a["host_name"], a["project_name"], b["host_name"], b["project_name"])].append((b["ini"].date(), segundos))
    return res


def calendario(cs, proceso):
    """Resultado de cada día (sin domingos) entre la primera y la última corrida del proceso."""
    por_dia = defaultdict(list)
    for c in cs:
        if c["project_name"] == proceso:
            por_dia[c["ini"].date()].append(c)
    res, d = {}, min(por_dia)
    while d <= max(por_dia):
        if d.weekday() != 6:
            corridas = por_dia.get(d, [])
            exito = any(c["status"] == "EXITOSO" for c in corridas)
            envio = any(s["step_name"] == eco.PASO_ENVIO and s["status"] == "EXITOSO" for c in corridas for s in c["pasos"])
            omitido = any("DIA_NO_LABORABLE" in c["parametros"] for c in corridas)
            res[d] = ("OMITIDO" if omitido and exito else "SIN CORRIDA" if not corridas else "ENTREGADO" if envio
                      else "CORRIO SIN ENTREGAR" if exito else "NO ENTREGADO")
        d += timedelta(days=1)
    return res


def tiempo_por_paso(cs, proceso):
    total = Counter()
    for c in cs:
        if c["project_name"] == proceso:
            for s in c["pasos"]:
                if s["status"] == "EXITOSO":
                    total[s["step_name"]] += s["duration_ms"] / 1000
    suma = sum(total.values())
    return [(n, seg, 100 * seg / suma) for n, seg in total.most_common()]


def verificar(corridas):
    """Comprueba en local las reglas del origen, y que cada análisis tenga algo que mostrar, antes de insertar nada."""
    ids = [p[0] for p, _ in corridas]
    assert len(ids) == len(set(ids)), "run_id repetidos"
    ahora = datetime.now(timezone.utc)
    for p, det in corridas:
        d = dict(zip(COLS_P, p))
        assert d["environment"] in (ENTORNO_ENERO, eco.ENTORNO)
        assert json.loads(d["parametros"]).get("sembrado") is True, "corrida sin la marca que permite borrarla"
        assert datetime.fromisoformat(d["start_time"]) < ahora, "corrida en el futuro"
        if d["status"] in ("ABANDONADO", "INICIADO"):
            assert not det and d["end_time"] is None and d["duration_ms"] is None
            continue
        assert [x[1] for x in det] == list(range(1, len(det) + 1)), "step_order no consecutivo"
        pasos = [dict(zip(COLS_D, x)) for x in det]
        ok = lambda x: x["status"] == "EXITOSO"
        assert d["rows_total"] == sum(x["rows_affected"] or 0 for x in pasos if ok(x) and x["action_type"] == "WRITE")
        assert d["bytes_total"] == sum(x["bytes"] or 0 for x in pasos if ok(x) and x["action_type"] == "DOWNLOAD")
        assert d["steps_total"] == len(pasos) and d["steps_failed"] == sum(not ok(x) for x in pasos)
        assert d["duration_ms"] >= sum(x["duration_ms"] for x in pasos), "la corrida dura menos que sus pasos"
        ini, fin = (datetime.fromisoformat(d[k]) for k in ("start_time", "end_time"))
        assert abs((fin - ini).total_seconds() * 1000 - d["duration_ms"]) < 2, "end - start != duration_ms"
        assert all(d[k].endswith("+00:00") for k in ("start_time", "end_time")), "fechas no UTC"
        assert all(x[col].endswith("+00:00") for x in pasos for col in ("start_time", "end_time")), "fechas de paso no UTC"
        if d["status"] == "EXITOSO":
            assert d["steps_failed"] == 0 and d["error_message"] is None
        else:
            assert d["steps_failed"] > 0

    cs = como_dicts(corridas)
    assert {c["status"] for c in cs} == {"EXITOSO", "FALLIDO", "INTERRUMPIDO", "ABANDONADO", "INICIADO"}
    esperados = {"ENTREGADO", "CORRIO SIN ENTREGAR", "NO ENTREGADO", "SIN CORRIDA", "OMITIDO"}
    assert set(calendario(cs, eco.PRESUPUESTO).values()) == esperados, "falta algún resultado en el calendario de entrega"
    solapes = solapamientos(cs)
    assert any(a == b for a, _, b, _ in solapes), "no hay solapamiento en la misma máquina"
    assert any(a != b for a, _, b, _ in solapes), "no hay solapamiento entre máquinas"
    prog = programacion(cs)
    assert "08:00" in prog[(eco.PRESUPUESTO, eco.PC_ANALISTA)][0]
    assert "06:55" in prog[(eco.ACTIVIDAD, eco.PC_ANALISTA)][0]
    assert {"06:00", "06:30"} <= set(prog[(eco.SP_BASE, eco.SRV_BI)][0])
    assert "22:00" in prog[(eco.RESPALDO, eco.SRV_DB)][0]
    assert not prog[(eco.ACTIVIDAD, eco.PC_SOPORTE)][0] and not prog[(eco.CONSUMO, eco.PC_ANALISTA)][0]


def resumen(corridas, notas):
    cs = como_dicts(corridas)
    por_entorno = ", ".join(f"{k}={v}" for k, v in sorted(Counter(c["environment"] for c in cs).items(), reverse=True))
    print(f"{len(cs)} corridas y {sum(len(c['pasos']) for c in cs)} pasos ({por_entorno})")
    print(f"Fechas (Lima): del {min(c['ini'] for c in cs):%Y-%m-%d} al {max(c['ini'] for c in cs):%Y-%m-%d}")
    print(f"Corridas cuya fecha en Lima difiere de la UTC: {sum(c['ini'].date() != (c['ini'] - LIMA).date() for c in cs)}")

    print("\nPOR PROCESO Y EQUIPO (horario programado según la regla de los 5 días y la mitad)")
    prog = programacion(cs)
    for (proceso, equipo), (horarios, si, no) in sorted(prog.items()):
        estados = Counter(c["status"] for c in cs if c["project_name"] == proceso and c["host_name"] == equipo)
        print(f"  {proceso:<27} {equipo:<17} programadas={si:<4} a mano={no:<4} {','.join(horarios) or '-':<12} "
              + " ".join(f"{k}={v}" for k, v in sorted(estados.items())))

    print("\nSOLAPAMIENTOS")
    for (ha, pa, hb, pb), veces in sorted(solapamientos(cs).items()):
        print(f"  {'misma máquina  ' if ha == hb else 'otras máquinas '} {pa} ({ha}) <-> {pb} ({hb}): "
              f"{len(veces)} vez(es), máx {max(s for _, s in veces):.0f} s, {min(d for d, _ in veces)} a {max(d for d, _ in veces)}")

    print(f"\nCALENDARIO DE ENTREGA de {eco.PRESUPUESTO} (sin domingos)")
    cal = calendario(cs, eco.PRESUPUESTO)
    for resultado, n in Counter(cal.values()).most_common():
        fechas = [str(d) for d, v in sorted(cal.items()) if v == resultado]
        print(f"  {resultado:<20} {n:>3}  {', '.join(fechas) if resultado != 'ENTREGADO' else ''}")

    print(f"\nDÓNDE SE VA EL TIEMPO en {eco.PRESUPUESTO} (solo pasos exitosos)")
    for nombre, seg, pct in tiempo_por_paso(cs, eco.PRESUPUESTO):
        print(f"  {nombre:<26} {seg:>7.0f} s  {pct:>5.1f} %")

    print("\nFAMILIAS DE ERROR (corridas)")
    familias = Counter(c["error_message"].split(":")[0] for c in cs if c["error_message"] and c["status"] != "ABANDONADO")
    for familia, n in familias.most_common():
        print(f"  {familia:<20} {n}")

    print("\nCASOS SEMBRADOS A PROPÓSITO (fecha de Lima · proceso · qué se debe poder encontrar)")
    for d, proceso, texto in notas:
        print(f"  {d}  {proceso:<27} {texto}")


def contar(con, sql):
    cur = con.cursor()
    try:
        cur.execute(sql)
        return cur.fetchone()[0]
    finally:
        cur.close()


def borrar_sembradas(be, con):
    p = be.prefix
    be.run(con, f"DELETE FROM {p}log_detalle WHERE run_id IN (SELECT run_id FROM {p}log_principal WHERE {SEMBRADAS})")
    be.run(con, f"DELETE FROM {p}log_principal WHERE {SEMBRADAS}")


def insertar_con_avance(be, con, tabla, cols, filas, bloque=200):
    for i in range(0, len(filas), bloque):
        be.insertar(con, tabla, cols, filas[i:i + bloque])
        print(f"  {tabla}: {min(i + bloque, len(filas))}/{len(filas)}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--simular", action="store_true", help="valida y muestra qué esperar, sin conectarse a Databricks")
    g.add_argument("--borrar", action="store_true", help="solo borra las corridas sembradas")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    ficticias, notas = eco.generar(hoy_en_lima())
    corridas = corridas_enero() + ficticias
    verificar(corridas)
    if args.simular:
        resumen(corridas, notas)
        print("\nSimulación correcta: no se escribió nada.")
        return 0

    be = _Backend()
    if be.kind != "databricks":
        sys.exit("Este script solo escribe en Databricks: quita LOG_BACKEND del entorno.")
    p = be.prefix
    con = be.connect()
    try:
        print("Borrando las corridas sembradas anteriores...", flush=True)
        borrar_sembradas(be, con)
        if not args.borrar:
            insertar_con_avance(be, con, "log_principal", COLS_P, [c[0] for c in corridas])
            insertar_con_avance(be, con, "log_detalle", COLS_D, [x for _, det in corridas for x in det])
        n_p = contar(con, f"SELECT count(*) FROM {p}log_principal WHERE {SEMBRADAS}")
        n_d = contar(con, f"SELECT count(*) FROM {p}log_detalle WHERE run_id IN "
                          f"(SELECT run_id FROM {p}log_principal WHERE {SEMBRADAS})")
        n_otras = contar(con, f"SELECT count(*) FROM {p}log_principal") - n_p
    finally:
        con.close()
    if args.borrar:
        print(f"Borrado. Quedan {n_p} corridas sembradas y {n_d} pasos sembrados. Las demás corridas ({n_otras}) no se tocaron.")
    else:
        print(f"Listo. En {p}log_principal hay {n_p} corridas sembradas (esperadas {len(corridas)}) y en {p}log_detalle "
              f"{n_d} pasos sembrados (esperados {sum(len(d) for _, d in corridas)}). Otras corridas: {n_otras}.")
        print("Siguiente paso: ejecutar 11_silver_logs y 12_gold_logs (o el Job de logs).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
