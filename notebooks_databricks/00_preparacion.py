# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Preparación
# MAGIC
# MAGIC Crea lo mínimo para que el proceso funcione: el **esquema** donde vivirán todas las tablas del proyecto
# MAGIC (`workspace.desastres`) y el **Volume** `landing`, donde el scraper deja los CSV del MEF.
# MAGIC
# MAGIC - **Entradas:** ninguna.
# MAGIC - **Salidas:** esquema `workspace.desastres` y Volume `workspace.desastres.landing` (ruta `/Volumes/workspace/desastres/landing`).
# MAGIC - **Idempotente:** se puede ejecutar las veces que haga falta; si ya existen, no cambia nada.
# MAGIC - **Orden:** se ejecuta una vez, **antes** de que el scraper suba su primera extracción.
# MAGIC
# MAGIC Estructura dentro del Volume: `<dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv`, con una carpeta por dataset
# MAGIC (`fen`, `fondes`, `fondes_consolidada`) y, dentro, una carpeta por extracción (la fecha y hora de la corrida del scraper).

# COMMAND ----------

# Parámetros del notebook: catálogo, esquema y Volume (los valores por defecto son los del proyecto)
dbutils.widgets.text("catalogo", "workspace", "Catálogo")
dbutils.widgets.text("esquema", "desastres", "Esquema")
dbutils.widgets.text("volume", "landing", "Volume de aterrizaje")

# COMMAND ----------

# Lee los widgets y valida los nombres (solo minúsculas, números y "_"), porque se usan dentro de sentencias SQL
import re

catalogo = dbutils.widgets.get("catalogo").strip()
esquema = dbutils.widgets.get("esquema").strip()
volume = dbutils.widgets.get("volume").strip()

for etiqueta, valor in (("catalogo", catalogo), ("esquema", esquema), ("volume", volume)):
    if not re.fullmatch(r"[a-z0-9_]+", valor):
        raise ValueError(f"El widget '{etiqueta}' solo admite minúsculas, números y '_' (recibido: {valor!r})")

ruta_volume = f"/Volumes/{catalogo}/{esquema}/{volume}"
print(f"Esquema: {catalogo}.{esquema}")
print(f"Volume:  {catalogo}.{esquema}.{volume}  ->  {ruta_volume}")

# COMMAND ----------

# Crea el esquema donde vivirán las tablas bronze, silver y gold (si ya existe, no hace nada)
spark.sql(f"""
    CREATE SCHEMA IF NOT EXISTS `{catalogo}`.`{esquema}`
    COMMENT 'Gasto del MEF (Perú) en emergencias y desastres, solo año 2026: Fenómeno El Niño (FEN) y fondo FONDES. Contiene las capas bronze, silver y gold del proceso.'
""")

# COMMAND ----------

# Crea el Volume gestionado donde el scraper sube los CSV (si ya existe, no hace nada)
spark.sql(f"""
    CREATE VOLUME IF NOT EXISTS `{catalogo}`.`{esquema}`.`{volume}`
    COMMENT 'Aterrizaje de los CSV del MEF que sube el scraper: carpeta <dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv, una carpeta por extracción (foto completa del estado de ese momento).'
""")

# COMMAND ----------

# Comprueba que el Volume existe: debe aparecer una fila con el nombre y su comentario
display(spark.sql(f"SHOW VOLUMES IN `{catalogo}`.`{esquema}`"))

# COMMAND ----------

# Muestra lo que ya hay en el Volume: una carpeta por dataset y, dentro, una por extracción
def listar(ruta, nivel=0, max_nivel=2):
    for f in dbutils.fs.ls(ruta):
        es_carpeta = f.name.endswith("/")
        print("  " * nivel + f.name + ("" if es_carpeta else f"  ({f.size:,} bytes)"))
        if es_carpeta and nivel < max_nivel:
            listar(f.path, nivel + 1, max_nivel)


# (celda solo informativa: si el listado falla no afecta a lo ya creado; revisa el Volume en Catalog)
try:
    if dbutils.fs.ls(ruta_volume):
        listar(ruta_volume)
    else:
        print("El Volume está vacío: aún no se ha subido ninguna extracción. Ejecuta el scraper en tu PC.")
except Exception as e:
    print(f"No se pudo listar {ruta_volume}: {type(e).__name__}. Revísalo en Catalog > {catalogo} > {esquema} > {volume}.")

# COMMAND ----------

# Resumen y siguiente paso
print(f"Listo. Esquema {catalogo}.{esquema} y Volume {ruta_volume} preparados.")
print("Siguiente paso: ejecutar python scraper_desastres_2026.py en tu PC (o subir los CSV a mano) y luego el notebook 01_bronze_fen.")
