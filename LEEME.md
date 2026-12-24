# proyecto_gobierno_pe

Descarga del MEF (Perú) el gasto en **emergencias y desastres del año 2026** y registra cada corrida en dos tablas
de Databricks: `workspace.logs.log_principal` (una fila por corrida, proyecto `scraper_desastres_2026`) y
`workspace.logs.log_detalle` (una fila por paso). Todo lo que corre en Databricks está en `notebooks_databricks/`
(los notebooks del flujo de logs, en `notebooks_databricks/logs/`).

## Qué descarga (solo 2026)
Lo declarado en `fuentes.py`:

| Carpeta | Dataset del MEF | CSV de 2026 |
|---|---|---|
| `fen` | Ejecución del Gasto de Emergencias - FEN | `2026-Gasto-Emergencias-FEN.csv` |
| `fondes_consolidada` | Gasto del Fondo para Intervenciones ante la Ocurrencia de Desastres Naturales - FONDES - consolidada | `2026-Gasto-FONDES-consolidada.csv` |
| `fondes` | Ejecución del Gasto del Fondo para Intervenciones ante la Ocurrencia de Desastres Naturales - FONDES | `2026-Gasto-FONDES.csv` |

Los diccionarios (`Gasto_Emergencias_FEN_Diccionario.csv`, `Gasto_FONDES_consolidada_Diccionario.csv` y
`Gasto_FONDES_Diccionario.csv`) están desactivados, comentados en `fuentes.py`: el MEF responde 404 en esas
rutas y el scraper no los necesita. Para reactivar uno, descomenta su línea.

No se puede bajar otro año: antes de pedir nada al servidor, el nombre de cada archivo debe empezar
por `2026-` (los diccionarios, declarados con `diccionario=True`, son la única excepción). Si no, ese
archivo falla con un mensaje claro y no se hace ninguna petición por él.

## Dónde queda cada corrida (extracciones)
Cada corrida es una **extracción**: una foto completa del estado actual. Sus archivos quedan en

```
landing/<dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv      (+ archivo.csv.sha256)
```

con la hora local de tu PC, la misma carpeta de fecha para los tres datasets de la corrida. Nada se sobrescribe: cada
corrida crea carpetas nuevas, así se puede medir cuánto avanza la ejecución entre corridas.
La fecha de la corrida también queda en `log_principal.parametros` (clave `extraccion`).

## Orden de ejecución
```
pip install requests databricks-sql-connector

# Credenciales: crea un archivo .env junto a pipeline_logger.py con estas 3 líneas (sin comillas)
DATABRICKS_HOST=dbc-xxxx.cloud.databricks.com        # sin https://
DATABRICKS_HTTP_PATH=/sql/1.0/warehouses/xxxx
DATABRICKS_TOKEN=dapi...
# (alternativa: definirlas en PowerShell con $env:DATABRICKS_HOST = "..." , etc.)

python probar_conexion.py          # 1) crea las tablas de log y escribe una corrida de prueba
python probar_fuente.py            # 2) estado, Content-Length y primeras líneas de cada archivo (no guarda nada)
python scraper_desastres_2026.py   # 3) descarga a landing/ y registra los pasos en las tablas de log
```
Host y HTTP path: en Databricks, SQL Warehouses → tu warehouse → Connection details.
Token: Settings → Developer → Access tokens. No lo pegues en el código ni lo subas a GitHub
(`.env` está en `.gitignore`).

## Qué hace con cada archivo
Cuatro pasos (cinco con `--subir`), cada uno es una fila de `log_detalle`:
1. **Verificar fuente**: valida el nombre (regla del año), hace un GET sin leer el cuerpo y lee el
   `Content-Length`, que queda en la columna `bytes` de ese paso (no suma a `bytes_total`). Si supera
   `MAX_MB` el archivo se aborta con un error claro.
2. **Descarga**: a un `.part`. Si el servidor no informa el tamaño, el tope se vigila mientras baja.
3. **Validacion del CSV**: no es HTML, tiene separador y filas. Imprime los nombres de columna.
4. **Escritura en landing**: renombra el `.part` y guarda su `.sha256`.
5. *(solo con `--subir`)* **Subida a Databricks** (`action_type=UPLOAD`, `target_type=VOLUME`): copia el CSV a un
   Volume con la API de archivos de Databricks. Está desactivada por defecto: el flujo de datos de gasto está en pausa.

Un archivo que falla no detiene a los demás: su fallo queda registrado en su paso y se sigue con el
siguiente. La corrida queda `FALLIDO` si algún paso falló y el programa termina con código 1.
`rows_total` cuenta solo filas de pasos WRITE y `bytes_total` solo bytes de pasos DOWNLOAD (la subida no suma).

## Variables opcionales
| Variable | Por defecto | Para qué |
|---|---|---|
| `MAX_MB` | `300` | Tope por archivo en MB (1 MB = 1 048 576 bytes). |
| `ENTORNO` | `PROD` | Se guarda en `log_principal.environment`. Los datos de demostración usan `DEMO`; no lo uses aquí. |
| `DATABRICKS_VOLUME` | `workspace.desastres.landing` | Volume de destino de `--subir`. |
| `DATABRICKS_JOB_ID` | *(sin definir)* | Número del Job de Databricks que refina los logs. Si está definido, el scraper lo dispara al terminar. |

## Actualización automática de las capas Silver y Gold de los logs
Al terminar cada corrida, el scraper dispara en Databricks un Job que ejecuta `11_silver_logs` y luego `12_gold_logs`
(capa Bronze → capa Silver → capa Gold), para que el agente vea la corrida nueva sin que tengas que correr los notebooks a mano. No espera a que
el Job termine y nunca cambia el resultado del scraper. Para activarlo, crea el Job una vez y pon su número en `DATABRICKS_JOB_ID`
(pasos en `notebooks_databricks/README.md`, sección **Job de logs**). Para saltarlo en una corrida:
```
python scraper_desastres_2026.py --sin-actualizar
```
También se puede disparar a mano: `python notebooks_databricks/logs/scripts/actualizar_logs.py` (con `--esperar` espera el resultado).

## Datos de demostración para el flujo de logs
`notebooks_databricks/logs/scripts/sembrar_historial.py` inserta varios cientos de corridas (procesos `demo_*` definidos en
`escenarios_demo.py`, más un bloque fijo de enero) con `environment = 'DEMO'`
(ver el encabezado del script). Se borran con `python notebooks_databricks/logs/scripts/sembrar_historial.py --borrar`
o con el `DELETE` indicado allí.

## Si Databricks no responde
La corrida se guarda en `log_pendientes/*.json` y se reenvía sola en la siguiente ejecución.
