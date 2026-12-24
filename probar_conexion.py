"""Paso 1: crea las tablas de log en Databricks y escribe una corrida de prueba."""
import os
import re
from pathlib import Path

from pipeline_logger import Run, _Backend

be = _Backend()
con = be.connect()
if be.kind == "databricks":
    for sent in re.split(r";\s*\n", Path("crear_tablas.sql").read_text(encoding="utf-8")):
        sent = "\n".join(l for l in sent.splitlines() if not l.strip().startswith("--")).strip()
        if sent:
            be.run(con, sent)
    print("Tablas creadas (o ya existían).")
con.close()

with Run("prueba_conexion") as run:
    with run.step("Paso de prueba", "nada", "URL", "CHECK"):
        pass

con = be.connect()
cur = con.cursor()
cur.execute(f"SELECT run_id, project_name, status, duration_ms FROM {be.prefix}log_principal "
            f"WHERE project_name='prueba_conexion' ORDER BY start_time DESC LIMIT 3")
for fila in cur.fetchall():
    print(fila)
con.close()
print("OK: ya puedes ejecutar scraper_desastres_2026.py")
