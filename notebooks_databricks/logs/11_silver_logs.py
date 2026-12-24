# Databricks notebook source
# MAGIC %md
# MAGIC # Logs: Capa Silver
# MAGIC
# MAGIC Refina las tablas de log que llena el scraper y deja dos tablas tipadas, con la fecha en **hora de Lima**.
# MAGIC
# MAGIC | Entrada (esquema `logs`) | Salida (esquema `logs_silver`) |
# MAGIC |---|---|
# MAGIC | `log_principal` (una fila por corrida) | `silver_log_corridas`: tipos explícitos, `inicio_lima`, `fin_lima`, `fecha_lima`, `duracion_seg` |
# MAGIC | `log_detalle` (una fila por paso) | `silver_log_pasos`: el paso unido a su corrida, con `duracion_seg` |
# MAGIC
# MAGIC **Regla de fechas.** El origen guarda todo en UTC. "El día 20 de enero" se interpreta en Lima (UTC-5): una corrida a las
# MAGIC 21:58 de Lima ya es del día siguiente en UTC. Por eso toda pregunta por día debe usar `fecha_lima`.
# MAGIC
# MAGIC **Qué valida** (si falla un chequeo, el notebook se detiene con un error que dice cuál):
# MAGIC - la zona horaria de la sesión es UTC (de lo contrario la conversión a Lima saldría mal);
# MAGIC - mismas filas en origen y silver, en corridas y en pasos;
# MAGIC - `run_id` sin repetidos; corridas con inicio y con `fecha_lima`; corridas cerradas con duración;
# MAGIC - pasos sin corrida (solo aviso, no detiene el notebook).
# MAGIC
# MAGIC **Idempotente:** cada tabla se recrea completa en cada ejecución. Incluye las corridas de demostración
# MAGIC (`environment = 'DEMO'`); la columna `environment` permite separarlas.
# MAGIC
# MAGIC **Orden:** necesita las tablas de `workspace.logs` (las crea `crear_tablas.sql`). Corre antes que `12_gold_logs`.

# COMMAND ----------

# Parámetros: catálogo y esquemas (los valores por defecto son los del proyecto)
dbutils.widgets.text("catalogo", "workspace", "Catálogo")
dbutils.widgets.text("esquema_origen", "logs", "Esquema de origen (log_principal y log_detalle)")
dbutils.widgets.text("esquema_silver", "logs_silver", "Esquema de salida (capa Silver)")

# COMMAND ----------

# Lee y valida los nombres (solo minúsculas, números y "_"), porque CREATE SCHEMA se arma con texto
import re

catalogo = dbutils.widgets.get("catalogo").strip()
esquema_origen = dbutils.widgets.get("esquema_origen").strip()
esquema_silver = dbutils.widgets.get("esquema_silver").strip()

for etiqueta, valor in (("catalogo", catalogo), ("esquema_origen", esquema_origen), ("esquema_silver", esquema_silver)):
    if not re.fullmatch(r"[a-z0-9_]+", valor):
        raise ValueError(f"El widget '{etiqueta}' solo admite minúsculas, números y '_' (recibido: {valor!r})")

print(f"Origen: {catalogo}.{esquema_origen}  ->  Salida: {catalogo}.{esquema_silver}")

# COMMAND ----------

# Crea el esquema de la capa Silver si no existe (VERIFICAR: crear esquemas en Free Edition; workspace.logs ya se creó así)
spark.sql(f"""
    CREATE SCHEMA IF NOT EXISTS `{catalogo}`.`{esquema_silver}`
    COMMENT 'Capa Silver del flujo de logs: corridas y pasos de los procesos on-premise, tipados y con fecha en hora de Lima (fecha_lima).'
""")

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Comprueba que la sesión está en UTC; si no, se detiene (VERIFICAR: en serverless el valor por defecto es Etc/UTC)
# MAGIC SELECT current_timezone() AS zona_horaria_sesion
# MAGIC WHERE assert_true(current_timezone() IN ('UTC', 'Etc/UTC'),
# MAGIC                   'La sesión no está en UTC: ejecuta SET TIME ZONE UTC antes de seguir') IS NULL

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Usa el catálogo del proyecto
# MAGIC USE CATALOG IDENTIFIER(:catalogo)

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Usa el esquema de la capa Silver: las tablas de abajo se crean aquí sin escribir el nombre completo
# MAGIC USE SCHEMA IDENTIFIER(:esquema_silver)

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Define silver_log_corridas con sus comentarios (se declara el esquema aparte porque CREATE TABLE ... AS no admite comentarios de columna)
# MAGIC CREATE OR REPLACE TABLE silver_log_corridas (
# MAGIC   run_id        STRING    COMMENT 'Identificador único (UUID) de la corrida, llave de la tabla',
# MAGIC   project_name  STRING    COMMENT 'Nombre del proceso o scraper que se ejecutó, por ejemplo scraper_desastres_2026',
# MAGIC   environment   STRING    COMMENT 'Entorno de la corrida: DEV, PROD o DEMO (datos de demostración)',
# MAGIC   status        STRING    COMMENT 'Estado final: EXITOSO, FALLIDO, INTERRUMPIDO, ABANDONADO (no cerró) o INICIADO (en curso)',
# MAGIC   start_time    TIMESTAMP COMMENT 'Inicio de la corrida en UTC. Para preguntar por un día usar fecha_lima, no esta columna',
# MAGIC   end_time      TIMESTAMP COMMENT 'Fin de la corrida en UTC, vacío si la corrida no cerró (INICIADO o ABANDONADO)',
# MAGIC   inicio_lima   TIMESTAMP COMMENT 'Inicio de la corrida en hora de Lima (UTC-5), como hora de pared, correcto con la sesión en UTC',
# MAGIC   fin_lima      TIMESTAMP COMMENT 'Fin de la corrida en hora de Lima (UTC-5), vacío si la corrida no cerró',
# MAGIC   fecha_lima    DATE      COMMENT 'Fecha de inicio en hora de Lima. Usar SIEMPRE esta columna para "el día X": una corrida a las 21:58 de Lima ya es del día siguiente en UTC',
# MAGIC   duracion_seg  DOUBLE    COMMENT 'Duración total de la corrida en segundos, vacío si no cerró. Responder en segundos o minutos',
# MAGIC   rows_total    BIGINT    COMMENT 'Filas escritas por los pasos de escritura (WRITE) exitosos',
# MAGIC   bytes_total   BIGINT    COMMENT 'Bytes descargados por los pasos de descarga (DOWNLOAD) exitosos',
# MAGIC   steps_total   INT       COMMENT 'Cantidad de pasos ejecutados en la corrida',
# MAGIC   steps_failed  INT       COMMENT 'Cantidad de pasos que no terminaron bien',
# MAGIC   executed_by   STRING    COMMENT 'Usuario del sistema operativo que ejecutó la corrida',
# MAGIC   host_name     STRING    COMMENT 'Equipo desde donde se ejecutó la corrida',
# MAGIC   parametros    STRING    COMMENT 'Parámetros de la corrida, en texto JSON',
# MAGIC   error_message STRING    COMMENT 'Mensaje de error si la corrida falló, vacío si no hubo error propio de la corrida'
# MAGIC )
# MAGIC COMMENT 'Capa Silver: una fila por corrida de cada proceso (log_principal tipado). Para preguntas por día usar fecha_lima (hora de Lima), nunca la fecha UTC. Incluye corridas DEMO (environment = DEMO).'

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Carga silver_log_corridas desde log_principal (INSERT OVERWRITE: repetir la celda no duplica filas)
# MAGIC INSERT OVERWRITE TABLE silver_log_corridas
# MAGIC SELECT
# MAGIC   run_id,
# MAGIC   project_name,
# MAGIC   environment,
# MAGIC   status,
# MAGIC   CAST(start_time AS TIMESTAMP)                          AS start_time,
# MAGIC   CAST(end_time AS TIMESTAMP)                            AS end_time,
# MAGIC   from_utc_timestamp(start_time, 'America/Lima')         AS inicio_lima,
# MAGIC   from_utc_timestamp(end_time, 'America/Lima')           AS fin_lima,
# MAGIC   to_date(from_utc_timestamp(start_time, 'America/Lima')) AS fecha_lima,
# MAGIC   ROUND(CAST(duration_ms AS DOUBLE) / 1000, 3)          AS duracion_seg,
# MAGIC   CAST(rows_total AS BIGINT)                             AS rows_total,
# MAGIC   CAST(bytes_total AS BIGINT)                            AS bytes_total,
# MAGIC   CAST(steps_total AS INT)                               AS steps_total,
# MAGIC   CAST(steps_failed AS INT)                              AS steps_failed,
# MAGIC   executed_by,
# MAGIC   host_name,
# MAGIC   parametros,
# MAGIC   error_message
# MAGIC FROM IDENTIFIER(:catalogo || '.' || :esquema_origen || '.log_principal')

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Define silver_log_pasos con sus comentarios
# MAGIC CREATE OR REPLACE TABLE silver_log_pasos (
# MAGIC   run_id               STRING    COMMENT 'Corrida a la que pertenece el paso (silver_log_corridas.run_id)',
# MAGIC   step_order           INT       COMMENT 'Orden del paso dentro de la corrida, desde 1',
# MAGIC   step_name            STRING    COMMENT 'Nombre del paso, por ejemplo Descarga o Escritura en landing',
# MAGIC   target_name          STRING    COMMENT 'URL, archivo o tabla sobre la que actúa el paso',
# MAGIC   target_type          STRING    COMMENT 'Tipo del objetivo: URL, ARCHIVO_CSV, TABLA, VOLUME...',
# MAGIC   action_type          STRING    COMMENT 'Tipo de acción: CHECK, DOWNLOAD, VALIDATE, WRITE, UPLOAD...',
# MAGIC   status_paso          STRING    COMMENT 'Estado del paso: EXITOSO, FALLIDO o INTERRUMPIDO',
# MAGIC   rows_affected        BIGINT    COMMENT 'Filas procesadas por el paso, solo las de pasos WRITE se suman en rows_total de la corrida',
# MAGIC   bytes                BIGINT    COMMENT 'Bytes procesados por el paso, solo los de pasos DOWNLOAD se suman en bytes_total de la corrida',
# MAGIC   retries              INT       COMMENT 'Reintentos que usó el paso',
# MAGIC   error_message        STRING    COMMENT 'Mensaje de error del paso si falló, vacío si terminó bien',
# MAGIC   start_time           TIMESTAMP COMMENT 'Inicio del paso en UTC',
# MAGIC   end_time             TIMESTAMP COMMENT 'Fin del paso en UTC',
# MAGIC   inicio_paso_lima     TIMESTAMP COMMENT 'Inicio del paso en hora de Lima (UTC-5), como hora de pared, correcto con la sesión en UTC',
# MAGIC   duracion_seg         DOUBLE    COMMENT 'Duración del paso en segundos. Responder en segundos o minutos',
# MAGIC   project_name         STRING    COMMENT 'Proceso al que pertenece la corrida (viene de silver_log_corridas), vacío si el paso no tiene corrida',
# MAGIC   environment          STRING    COMMENT 'Entorno de la corrida: DEV, PROD o DEMO (datos de demostración)',
# MAGIC   status_corrida       STRING    COMMENT 'Estado final de la corrida a la que pertenece el paso',
# MAGIC   fecha_lima           DATE      COMMENT 'Fecha de inicio de la CORRIDA en hora de Lima, usar esta columna para "el día X"',
# MAGIC   inicio_corrida_lima  TIMESTAMP COMMENT 'Inicio de la corrida en hora de Lima (UTC-5)'
# MAGIC )
# MAGIC COMMENT 'Capa Silver: una fila por paso de cada corrida (log_detalle unido a su corrida). Para preguntas por día usar fecha_lima (hora de Lima), nunca la fecha UTC. Incluye pasos DEMO.'

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Carga silver_log_pasos: cada paso de log_detalle con los datos de su corrida (LEFT JOIN: no se pierde ningún paso)
# MAGIC INSERT OVERWRITE TABLE silver_log_pasos
# MAGIC SELECT
# MAGIC   d.run_id,
# MAGIC   CAST(d.step_order AS INT),
# MAGIC   d.step_name,
# MAGIC   d.target_name,
# MAGIC   d.target_type,
# MAGIC   d.action_type,
# MAGIC   d.status                                              AS status_paso,
# MAGIC   CAST(d.rows_affected AS BIGINT),
# MAGIC   CAST(d.bytes AS BIGINT),
# MAGIC   CAST(d.retries AS INT),
# MAGIC   d.error_message,
# MAGIC   CAST(d.start_time AS TIMESTAMP),
# MAGIC   CAST(d.end_time AS TIMESTAMP),
# MAGIC   from_utc_timestamp(d.start_time, 'America/Lima')      AS inicio_paso_lima,
# MAGIC   ROUND(CAST(d.duration_ms AS DOUBLE) / 1000, 3)       AS duracion_seg,
# MAGIC   c.project_name,
# MAGIC   c.environment,
# MAGIC   c.status                                              AS status_corrida,
# MAGIC   c.fecha_lima,
# MAGIC   c.inicio_lima                                         AS inicio_corrida_lima
# MAGIC FROM IDENTIFIER(:catalogo || '.' || :esquema_origen || '.log_detalle') AS d
# MAGIC LEFT JOIN silver_log_corridas AS c ON c.run_id = d.run_id

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Chequeos: la consulta falla con el nombre del chequeo si alguno es ERROR; los AVISO solo se muestran
# MAGIC WITH o AS (
# MAGIC   SELECT
# MAGIC     (SELECT count(*) FROM IDENTIFIER(:catalogo || '.' || :esquema_origen || '.log_principal')) AS corridas,
# MAGIC     (SELECT count(*) FROM IDENTIFIER(:catalogo || '.' || :esquema_origen || '.log_detalle'))   AS pasos
# MAGIC ),
# MAGIC c AS (
# MAGIC   SELECT 1 AS n, 'silver_log_corridas tiene las mismas filas que log_principal' AS chequeo,
# MAGIC          o.corridas AS esperado, (SELECT count(*) FROM silver_log_corridas) AS obtenido, 'ERROR' AS gravedad FROM o
# MAGIC   UNION ALL
# MAGIC   SELECT 2, 'silver_log_pasos tiene las mismas filas que log_detalle',
# MAGIC          o.pasos, (SELECT count(*) FROM silver_log_pasos), 'ERROR' FROM o
# MAGIC   UNION ALL
# MAGIC   SELECT 3, 'run_id sin repetidos en silver_log_corridas',
# MAGIC          (SELECT count(*) FROM silver_log_corridas), (SELECT count(DISTINCT run_id) FROM silver_log_corridas), 'ERROR'
# MAGIC   UNION ALL
# MAGIC   SELECT 4, 'corridas con inicio y sin fecha_lima (debe ser 0)',
# MAGIC          0, (SELECT count(*) FROM silver_log_corridas WHERE start_time IS NOT NULL AND fecha_lima IS NULL), 'ERROR'
# MAGIC   UNION ALL
# MAGIC   SELECT 5, 'corridas cerradas sin duracion_seg (debe ser 0)',
# MAGIC          0, (SELECT count(*) FROM silver_log_corridas
# MAGIC              WHERE status IN ('EXITOSO', 'FALLIDO', 'INTERRUMPIDO') AND duracion_seg IS NULL), 'ERROR'
# MAGIC   UNION ALL
# MAGIC   SELECT 6, 'pasos sin corrida (huérfanos, debe ser 0)',
# MAGIC          0, (SELECT count(*) FROM silver_log_pasos WHERE project_name IS NULL), 'AVISO'
# MAGIC ),
# MAGIC r AS (
# MAGIC   SELECT n, chequeo, esperado, obtenido, IF(esperado = obtenido, 'OK', gravedad) AS estado FROM c
# MAGIC )
# MAGIC SELECT chequeo, esperado, obtenido, estado
# MAGIC FROM r
# MAGIC WHERE assert_true(estado <> 'ERROR', concat('Chequeo fallido: ', chequeo)) IS NULL
# MAGIC ORDER BY n
