"""Subida de archivos locales a un Volume de Unity Catalog con la API de archivos de Databricks (REST v2).

    PUT /api/2.0/fs/directories{carpeta}          crea la carpeta y sus padres (como mkdir -p); responde 204
    PUT /api/2.0/fs/files{ruta}?overwrite=true    sube los bytes del archivo; responde 204

Variables de entorno (o el archivo .env, que carga pipeline_logger):
    DATABRICKS_HOST     host del workspace, con o sin https:// (http:// solo se admite en 127.0.0.1)
    DATABRICKS_TOKEN    token personal de acceso
    DATABRICKS_VOLUME   Volume de destino, por defecto workspace.desastres.landing
                        (lo crea el notebook notebooks_databricks/00_preparacion)
"""
import os
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

REINTENTOS = 3
TRANSITORIOS = {429, 500, 502, 503, 504}  # se reintentan; el resto de errores HTTP no


class SubidaError(RuntimeError):
    pass


class SubidaVolume:
    def __init__(self):
        volume = os.environ.get("DATABRICKS_VOLUME", "workspace.desastres.landing").strip()
        if not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+){2}", volume):
            raise ValueError(f"DATABRICKS_VOLUME debe ser catalogo.esquema.volume (recibido: {volume!r})")
        self.volume = volume
        self.ruta = "/Volumes/" + volume.replace(".", "/")
        self._carpetas = set()  # carpetas ya creadas en esta corrida

    def destino(self, relativo):
        """Ruta del archivo dentro del Volume, p. ej. /Volumes/workspace/desastres/landing/fen/..."""
        return f"{self.ruta}/{relativo}"

    def _credenciales(self):
        host = os.environ.get("DATABRICKS_HOST", "").strip().rstrip("/")
        token = os.environ.get("DATABRICKS_TOKEN", "").strip()
        if not host or not token:
            raise SubidaError("Faltan DATABRICKS_HOST y/o DATABRICKS_TOKEN (variables de entorno o archivo .env)")
        if "://" not in host:
            host = "https://" + host
        u = urlparse(host)
        if u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
            raise SubidaError("DATABRICKS_HOST debe usar https:// (el token no se envía sin cifrar)")
        return host, {"Authorization": f"Bearer {token}"}

    def _put(self, url, cabeceras, ruta_local=None, intentos=REINTENTOS, espera=2.0):
        """PUT con reintentos ante cortes de red y errores transitorios. Devuelve (respuesta, reintentos)."""
        ultimo = None
        for i in range(intentos):
            try:
                if ruta_local:
                    with open(ruta_local, "rb") as f:
                        r = requests.put(url, data=f, headers=cabeceras, timeout=(15, 120))
                else:
                    r = requests.put(url, headers=cabeceras, timeout=(15, 30))
                if r.status_code not in TRANSITORIOS:
                    return r, i
                ultimo = f"Databricks respondió HTTP {r.status_code}"
            except requests.RequestException as e:
                ultimo = f"{type(e).__name__}: {e}"
            if i < intentos - 1:
                time.sleep(espera * (2 ** i))
        raise SubidaError(f"Sin respuesta válida de Databricks tras {intentos} intentos ({ultimo})")

    def _comprobar(self, r, que):
        if 200 <= r.status_code < 300:
            return
        mensajes = {
            401: "Databricks rechazó el token (401): revisa DATABRICKS_TOKEN.",
            403: "Databricks no permite esta operación con tu token (403). Si Free Edition no habilita la API de "
                 "archivos, ejecuta el scraper sin --subir y sube los CSV a mano.",
            404: f"No existe el Volume {self.volume} o la ruta (404): ejecuta primero el notebook "
                 f"notebooks_databricks/00_preparacion en Databricks.",
        }
        detalle = " ".join(r.text.split())[:200]
        raise SubidaError(f"{que}: {mensajes.get(r.status_code, f'HTTP {r.status_code}')} [{detalle}]")

    def subir(self, local, relativo):
        """Sube un archivo al Volume (sobrescribe si ya existe). Devuelve (bytes, reintentos)."""
        host, cab = self._credenciales()
        destino = self.destino(relativo)
        carpeta = destino.rsplit("/", 1)[0]
        if carpeta not in self._carpetas:
            r, _ = self._put(f"{host}/api/2.0/fs/directories{quote(carpeta)}", cab)
            self._comprobar(r, f"No se pudo crear la carpeta {carpeta}")
            self._carpetas.add(carpeta)
        r, reintentos = self._put(f"{host}/api/2.0/fs/files{quote(destino)}?overwrite=true",
                                  {**cab, "Content-Type": "application/octet-stream"}, local)
        self._comprobar(r, f"No se pudo subir {destino}")
        return Path(local).stat().st_size, reintentos
