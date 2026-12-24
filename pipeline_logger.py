"""Registro de corridas en dos tablas de Databricks: log_principal (una fila por
corrida) y log_detalle (una fila por paso).

    with Run("scraper_gasto_mef", parametros={"anio": 2026}) as run:
        with run.step("Descarga", target_name=url, target_type="ARCHIVO_CSV",
                      action_type="DOWNLOAD") as st:
            ...
            st.bytes = n_bytes

Variables de entorno (Databricks). Se pueden poner en el archivo .env junto a este script
(una línea CLAVE=valor, sin comillas) o definirlas en el sistema:
    DATABRICKS_HOST       p. ej. dbc-xxxx.cloud.databricks.com (sin https://)
    DATABRICKS_HTTP_PATH  p. ej. /sql/1.0/warehouses/xxxx
    DATABRICKS_TOKEN      token personal de acceso
    LOG_SCHEMA            opcional, por defecto workspace.logs
    LOG_BACKEND           opcional: 'sqlite' solo para pruebas locales (LOG_SQLITE=ruta.db)

Diseño:
- Pocas llamadas a Databricks por corrida (el warehouse Free Edition es 2X-Small y
  se apaga solo): 1 al empezar (fila INICIADO) y 1-2 al terminar (pasos + cierre).
  Los pasos se guardan en memoria mientras corre el proceso.
- El logging nunca tumba al scraper. Si Databricks no responde, la corrida se guarda
  en log_pendientes/*.json y se reenvía en la siguiente ejecución.
- Una corrida que murió sin cerrar se marca ABANDONADO en la siguiente.
"""
import getpass
import json
import os
import socket
import sqlite3
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _cargar_env():
    """Lee CLAVE=valor de .env (junto a este archivo). Lo definido en el sistema tiene prioridad."""
    ruta = Path(__file__).with_name(".env")
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))


_cargar_env()
PENDIENTES = Path(os.environ.get("LOG_PENDIENTES", "log_pendientes"))
EXITOSO, FALLIDO, INTERRUMPIDO = "EXITOSO", "FALLIDO", "INTERRUMPIDO"
INICIADO, ABANDONADO = "INICIADO", "ABANDONADO"

COLS_P = ["run_id", "project_name", "environment", "status", "start_time", "end_time",
          "duration_ms", "rows_total", "bytes_total", "steps_total", "steps_failed",
          "executed_by", "host_name", "parametros", "error_message", "log_path"]
COLS_D = ["run_id", "step_order", "step_name", "target_name", "target_type", "action_type",
          "rows_affected", "bytes", "retries", "status", "error_message", "start_time",
          "end_time", "duration_ms", "log_path"]
TS = {"start_time", "end_time"}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _msg(exc):
    return f"{type(exc).__name__}: {exc}"[:2000]


class _Backend:
    """Abre una conexión por operación: el proceso puede tardar minutos entre escrituras."""
    def __init__(self):
        if os.environ.get("LOG_BACKEND") == "sqlite":
            self.kind, self.prefix = "sqlite", ""
            self.sqlite_path = os.environ.get("LOG_SQLITE", "log_test.db")
        else:
            self.kind = "databricks"
            self.prefix = os.environ.get("LOG_SCHEMA", "workspace.logs") + "."

    def ph(self, col):
        # en Databricks las fechas llegan como texto ISO y se convierten a TIMESTAMP
        return "CAST(? AS TIMESTAMP)" if self.kind == "databricks" and col in TS else "?"

    def connect(self):
        if self.kind == "sqlite":
            con = sqlite3.connect(self.sqlite_path)
            from pathlib import Path as P
            ddl = P(__file__).with_name("crear_tablas_sqlite.sql")
            if ddl.exists():
                con.executescript(ddl.read_text(encoding="utf-8"))
            return con
        from databricks import sql  # pip install databricks-sql-connector
        return sql.connect(server_hostname=os.environ["DATABRICKS_HOST"],
                           http_path=os.environ["DATABRICKS_HTTP_PATH"],
                           access_token=os.environ["DATABRICKS_TOKEN"])

    def run(self, con, sentencia, params=()):
        cur = con.cursor()
        try:
            cur.execute(sentencia, list(params))
        finally:
            cur.close()
        if self.kind == "sqlite":
            con.commit()

    def insertar(self, con, tabla, cols, filas, tam=20):
        marcas = "(" + ",".join(self.ph(c) for c in cols) + ")"
        for i in range(0, len(filas), tam):
            trozo = filas[i:i + tam]
            plano = [v for f in trozo for v in f]
            self.run(con, f"INSERT INTO {self.prefix}{tabla} ({','.join(cols)}) VALUES "
                          + ",".join([marcas] * len(trozo)), plano)


class Step:
    def __init__(self, run, order, name, target_name, target_type, action_type):
        self.run, self.order, self.name = run, order, name
        self.target_name, self.target_type, self.action_type = target_name, target_type, action_type
        self.rows_affected = self.bytes = self.log_path = None
        self.retries = 0

    def __enter__(self):
        self._t0, self._start = time.perf_counter(), _now()
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            status, err = EXITOSO, None
        elif isinstance(exc, KeyboardInterrupt):
            status, err = INTERRUMPIDO, _msg(exc)
        else:
            status, err = FALLIDO, _msg(exc)
        self.run._add_step(self, status, err)
        return False  # nunca se traga la excepción


class Run:
    def __init__(self, project_name, environment="DEV", parametros=None, log_path=None):
        self.be = _Backend()
        self.project_name, self.environment, self.log_path = project_name, environment, log_path
        self.parametros = json.dumps(parametros, ensure_ascii=False, sort_keys=True) if parametros else None
        self.run_id = str(uuid.uuid4())
        self.steps, self._failed = [], 0
        self.rows_total = self.bytes_total = 0
        self._started = False
        self._base = (getpass.getuser(), socket.gethostname())

    # ---------- inicio ----------
    def __enter__(self):
        self._t0, self._start = time.perf_counter(), _now()
        try:
            con = self.be.connect()
            try:
                self._enviar_pendientes(con)
                self.be.run(con, f"UPDATE {self.be.prefix}log_principal SET status=?, error_message="
                                 f"COALESCE(error_message,'Proceso terminó sin cerrar el registro') "
                                 f"WHERE project_name=? AND status=?", (ABANDONADO, self.project_name, INICIADO))
                fila = self._fila_principal(INICIADO, None, None, None)
                self.be.insertar(con, "log_principal", COLS_P, [fila])
                self._started = True
            finally:
                con.close()
        except Exception as e:  # el logging no debe impedir el scraping
            print(f"[log] no se pudo registrar el inicio: {_msg(e)}")
        return self

    def step(self, step_name, target_name=None, target_type=None, action_type=None):
        return Step(self, len(self.steps) + 1, step_name, target_name, target_type, action_type)

    def _add_step(self, st, status, err):
        if status != EXITOSO:
            self._failed += 1
        # filas = lo que se ESCRIBIÓ, bytes = lo que se DESCARGÓ (no se cuenta dos veces)
        if status == EXITOSO and st.action_type == "WRITE" and st.rows_affected:
            self.rows_total += st.rows_affected
        if status == EXITOSO and st.action_type == "DOWNLOAD" and st.bytes:
            self.bytes_total += st.bytes
        self.steps.append((self.run_id, st.order, st.name, st.target_name, st.target_type,
                           st.action_type, st.rows_affected, st.bytes, st.retries, status, err,
                           st._start, _now(), int((time.perf_counter() - st._t0) * 1000), st.log_path))

    def _fila_principal(self, status, end, ms, err):
        return (self.run_id, self.project_name, self.environment, status, self._start, end, ms,
                self.rows_total if end else None, self.bytes_total if end else None,
                len(self.steps) if end else None, self._failed if end else None,
                self._base[0], self._base[1], self.parametros, err, self.log_path)

    # ---------- cierre ----------
    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            status, err = (EXITOSO if self._failed == 0 else FALLIDO), None
        elif isinstance(exc, KeyboardInterrupt):
            status, err = INTERRUMPIDO, _msg(exc)
        else:
            status, err = FALLIDO, _msg(exc)
        ms = int((time.perf_counter() - self._t0) * 1000)
        fila = self._fila_principal(status, _now(), ms, err)
        try:
            con = self.be.connect()
            try:
                self._escribir(con, fila, self.steps)
            finally:
                con.close()
        except Exception as e:
            PENDIENTES.mkdir(parents=True, exist_ok=True)
            (PENDIENTES / f"{self.run_id}.json").write_text(
                json.dumps({"principal": fila, "pasos": self.steps}, default=str), encoding="utf-8")
            print(f"[log] sin conexión a Databricks ({_msg(e)}). Guardado en {PENDIENTES}/")
        return False

    def _escribir(self, con, fila, pasos):
        """Idempotente: borra lo que haya de esta corrida y la inserta completa."""
        p = self.be.prefix
        rid = fila[0]
        self.be.run(con, f"DELETE FROM {p}log_detalle WHERE run_id=?", (rid,))
        self.be.run(con, f"DELETE FROM {p}log_principal WHERE run_id=?", (rid,))
        self.be.insertar(con, "log_principal", COLS_P, [tuple(fila)])
        if pasos:
            self.be.insertar(con, "log_detalle", COLS_D, [tuple(x) for x in pasos])

    def _enviar_pendientes(self, con):
        if not PENDIENTES.exists():
            return
        for f in sorted(PENDIENTES.glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            self._escribir(con, d["principal"], d["pasos"])
            f.unlink()
            print(f"[log] reenviada la corrida pendiente {f.stem[:8]}")
