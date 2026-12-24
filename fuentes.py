"""Fuentes del proyecto: gasto en emergencias y desastres del MEF, SOLO el año 2026.

FUENTES: dataset -> lista de archivos; cada dataset se guarda en landing/<dataset>/<AAAA-MM-DD_HHMMSS>/
(una carpeta por extracción).
Un archivo es el CSV de 2026 (su nombre empieza por "2026-") o el diccionario del dataset
(diccionario=True), que es la única excepción explícita a esa regla.

Los diccionarios están comentados: el MEF responde 404 en esas rutas (nov-2026) y el scraper no
los necesita. Para reactivar uno, descomenta su línea.
"""
import os
import re
from typing import NamedTuple

ANIO = 2026
# MEF_BASE_URL solo se usa en pruebas locales (servidor http.server); normalmente queda el MEF
BASE = os.environ.get("MEF_BASE_URL", "https://fs.datosabiertos.mef.gob.pe/datastorefiles/").rstrip("/") + "/"
HEADERS = {"User-Agent": "proyecto-gobierno-pe/0.1 (uso personal; datos abiertos)"}
MB = 1024 * 1024


def tam_legible(n):
    """Bytes en la unidad más cómoda (el tope MAX_MB usa 1 MB = 1 048 576 bytes)."""
    if n >= MB:
        return f"{n / MB:,.1f} MB"
    if n >= 1024:
        return f"{n / 1024:,.0f} KB"
    return f"{n} bytes"


class Archivo(NamedTuple):
    nombre: str
    diccionario: bool = False

    @property
    def url(self):
        return BASE + self.nombre


FUENTES = {
    # "Ejecución del Gasto de Emergencias - FEN"
    "fen": [
        Archivo("2026-Gasto-Emergencias-FEN.csv"),
        # Archivo("Gasto_Emergencias_FEN_Diccionario.csv", diccionario=True),  # 404 en el MEF (nov-2026)
    ],
    # "Gasto del Fondo para Intervenciones ante la Ocurrencia de Desastres Naturales - FONDES - consolidada"
    "fondes_consolidada": [
        Archivo("2026-Gasto-FONDES-consolidada.csv"),
        # Archivo("Gasto_FONDES_consolidada_Diccionario.csv", diccionario=True),  # 404 en el MEF (nov-2026)
    ],
    # "Ejecución del Gasto del Fondo para Intervenciones ante la Ocurrencia de Desastres Naturales - FONDES"
    "fondes": [
        Archivo("2026-Gasto-FONDES.csv"),
        # Archivo("Gasto_FONDES_Diccionario.csv", diccionario=True),  # 404 en el MEF (nov-2026)
    ],
}

_DATASET_OK = re.compile(r"[a-z0-9_]+")
_NOMBRE_OK = re.compile(r"[A-Za-z0-9_.-]+\.csv")
_PREFIJO_ANIO = re.compile(r"(\d{4})-")


def validar_archivo(dataset, archivo):
    """Guarda del año: se llama ANTES de pedir nada al servidor o escribir en disco."""
    n = archivo.nombre
    if not _DATASET_OK.fullmatch(dataset):
        raise ValueError(f"Dataset no válido: {dataset!r} (es el nombre de su carpeta en landing/: "
                         f"solo minúsculas, números y '_')")
    if not _NOMBRE_OK.fullmatch(n):
        raise ValueError(f"Nombre de archivo no válido: {n!r} "
                         f"(solo letras, números, '_', '-', '.' y extensión .csv)")
    m = _PREFIJO_ANIO.match(n)
    if (m and m.group(1) != str(ANIO)) or (not m and not archivo.diccionario):
        raise ValueError(f"Archivo no permitido: {n!r}. Este proyecto solo descarga el año {ANIO}: el nombre "
                         f"debe empezar por '{ANIO}-' (los diccionarios, declarados con diccionario=True, "
                         f"son la única excepción).")
    if archivo.diccionario and not n.endswith("_Diccionario.csv"):
        raise ValueError(f"{n!r} está declarado como diccionario pero su nombre no termina en '_Diccionario.csv'.")
