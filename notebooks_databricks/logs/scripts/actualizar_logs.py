"""Dispara en Databricks el Job que refina los logs: capa Silver (11_silver_logs) y, cuando termina, capa Gold (12_gold_logs).

El scraper lo llama solo al terminar cada corrida (ver scraper_desastres_2026.py). También se puede usar a mano:

    python notebooks_databricks/logs/scripts/actualizar_logs.py            # dispara el Job y termina
    python notebooks_databricks/logs/scripts/actualizar_logs.py --esperar  # dispara y espera a que termine

Flujo: el scraper escribe en workspace.logs (capa Bronze) -> este Job ejecuta 11_silver_logs -> 12_gold_logs.

Variables de entorno (se leen del .env de la raíz del proyecto; nunca van en el código):
    DATABRICKS_HOST    el mismo del logger
    DATABRICKS_TOKEN   el mismo del logger
    DATABRICKS_JOB_ID  número del Job de Databricks con las dos tareas (ver notebooks_databricks/README.md).
                       Si no está definido, no se hace nada y se avisa.

Es "disparar y olvidar": la llamada solo pide a Databricks que inicie el Job (POST /api/2.2/jobs/run-now) y muestra el
enlace a la ejecución. Con --esperar consulta GET /api/2.2/jobs/runs/get hasta que termine. Cualquier fallo se informa
con un mensaje y nunca cambia el resultado del scraper.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[3]  # carpeta del proyecto (donde están pipeline_logger.py y .env)
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import pipeline_logger  # noqa: E402,F401  (solo para que cargue el .env de la raíz)

API = "/api/2.2/jobs"
FINALES = {"TERMINATED", "SKIPPED", "INTERNAL_ERROR"}  # life_cycle_state en los que la ejecución ya no cambia


class ActualizacionError(Exception):
    """Fallo al disparar o seguir el Job; el mensaje ya está pensado para leerse tal cual."""


def _credenciales():
    host = os.environ.get("DATABRICKS_HOST", "").strip()
    token = os.environ.get("DATABRICKS_TOKEN", "").strip()
    if not host or not token:
        raise ActualizacionError("faltan DATABRICKS_HOST o DATABRICKS_TOKEN (variables de entorno o archivo .env)")
    if "://" not in host:
        host = "https://" + host
    if host.startswith("http://") and not host.startswith(("http://127.0.0.1", "http://localhost")):
        raise ActualizacionError("DATABRICKS_HOST usa http:// sin cifrar: se rechaza para no enviar el token en claro")
    return host.rstrip("/"), token


def _job_id():
    valor = os.environ.get("DATABRICKS_JOB_ID", "").strip()
    if not valor:
        return None
    if not valor.isdigit():
        raise ActualizacionError(f"DATABRICKS_JOB_ID debe ser un número (recibido: {valor!r})")
    return int(valor)


def _detalle(r):
    try:
        return str(r.json().get("message") or r.text)[:300]
    except ValueError:
        return r.text[:300]


def _llamar(metodo, ruta, **kwargs):
    host, token = _credenciales()
    try:
        r = requests.request(metodo, host + ruta, headers={"Authorization": f"Bearer {token}"}, timeout=30, **kwargs)
    except requests.RequestException as e:
        raise ActualizacionError(f"no se pudo conectar con Databricks ({type(e).__name__})") from e
    if r.status_code == 200:
        return r.json()
    explicaciones = {
        401: "Databricks rechazó el token (401): revisa DATABRICKS_TOKEN.",
        403: "Databricks no permite esta operación con tu token (403). Si Free Edition no habilita la API de Jobs, "
             "programa el Job en Databricks (Schedules & Triggers) o ejecútalo a mano.",
        404: "No existe el Job o la ejecución (404): revisa DATABRICKS_JOB_ID.",
    }
    raise ActualizacionError(f"{explicaciones.get(r.status_code, f'error {r.status_code} de Databricks.')} Detalle: {_detalle(r)}")


def disparar(job_id=None):
    """Pide a Databricks que inicie el Job. Devuelve {job_id, run_id, url}, o None si no hay DATABRICKS_JOB_ID."""
    job_id = job_id or _job_id()
    if job_id is None:
        return None
    datos = _llamar("POST", f"{API}/run-now", json={"job_id": job_id})
    run_id = datos["run_id"]
    host, _ = _credenciales()
    return {"job_id": job_id, "run_id": run_id, "url": f"{host}/#job/{job_id}/run/{run_id}"}


def esperar(run_id, max_seg=900, cada=10):
    """Consulta la ejecución hasta que termina. Devuelve (life_cycle_state, result_state, mensaje)."""
    inicio = time.time()
    while True:
        estado = _llamar("GET", f"{API}/runs/get", params={"run_id": run_id}).get("state", {})
        ciclo, resultado = estado.get("life_cycle_state"), estado.get("result_state")
        if ciclo in FINALES:
            return ciclo, resultado, estado.get("state_message", "")
        if time.time() - inicio > max_seg:
            raise ActualizacionError(f"la ejecución sigue en curso tras {max_seg} s (estado {ciclo}); revísala en Databricks")
        time.sleep(cada)


def lanzar(esperar_fin=False, job_id=None):
    """Dispara (y opcionalmente espera) con mensajes en pantalla. Nunca lanza excepciones. Devuelve True si salió bien."""
    try:
        resultado = disparar(job_id)
        if resultado is None:
            print("Actualización de las capas Silver y Gold: no configurada. Define DATABRICKS_JOB_ID en el .env "
                  "(ver notebooks_databricks/README.md) para que el scraper la dispare solo.")
            return False
        print(f"Actualización de las capas Silver y Gold iniciada en Databricks (job {resultado['job_id']}, ejecución {resultado['run_id']}).")
        print(f"  Seguimiento: {resultado['url']}")
        if not esperar_fin:
            return True
        ciclo, res, mensaje = esperar(resultado["run_id"])
        print(f"  Terminó: {ciclo} / {res}" + (f" ({mensaje})" if mensaje else ""))
        return res == "SUCCESS"
    except Exception as e:  # nada de esto debe tumbar al scraper
        print(f"No se pudo actualizar las capas Silver y Gold: {e}" if isinstance(e, ActualizacionError)
              else f"No se pudo actualizar las capas Silver y Gold: {type(e).__name__}: {e}")
        return False


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--esperar", action="store_true", help="espera a que el Job termine y muestra el resultado")
    ap.add_argument("--job-id", type=int, help="número del Job (por defecto, DATABRICKS_JOB_ID)")
    args = ap.parse_args()
    sys.exit(0 if lanzar(esperar_fin=args.esperar, job_id=args.job_id) else 1)
