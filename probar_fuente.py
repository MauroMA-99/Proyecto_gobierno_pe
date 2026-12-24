"""Paso 2: ¿se puede descargar desde tu PC? No guarda nada ni toca Databricks.
Por cada archivo de fuentes.py imprime el estado, el Content-Length y las primeras 3 líneas
(el encabezado con los nombres de columna)."""
import sys

import requests

from fuentes import FUENTES, HEADERS, tam_legible, validar_archivo

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

for dataset, archivos in FUENTES.items():
    for archivo in archivos:
        print(f"\n== [{dataset}] {archivo.nombre}")
        try:
            validar_archivo(dataset, archivo)
            with requests.get(archivo.url, headers=HEADERS, stream=True, timeout=(15, 30)) as r:
                largo = r.headers.get("Content-Length", "")
                tam = "no informado"
                if largo.isdigit():
                    tam = f"{int(largo):,} bytes" + (f" ({tam_legible(int(largo))})" if int(largo) >= 1024 else "")
                print("estado:", r.status_code, "| Content-Length:", tam, "| tipo:", r.headers.get("Content-Type"))
                if r.ok:
                    primeros = next(r.iter_content(4096), b"")
                    for linea in primeros.decode("utf-8-sig", "replace").splitlines()[:3]:
                        print("  ", linea[:300])
        except Exception as e:
            print("ERROR:", type(e).__name__, e)
