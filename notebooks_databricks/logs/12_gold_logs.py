# Databricks notebook source
# MAGIC %md
# MAGIC # Logs: Capa Gold
# MAGIC
# MAGIC Resume la capa Silver de logs en tres tablas y crea las vistas de análisis que consulta el agente. Todas se leen de `logs_silver` y
# MAGIC se escriben en `logs_gold`.
# MAGIC
# MAGIC | Tabla de la capa Gold | Una fila por | Para qué sirve |
# MAGIC |---|---|---|
# MAGIC | `gold_ejecuciones_proceso` | proceso, entorno y día (`fecha_lima`) | cuántas corridas hubo un día, cuántas fallaron y cuánto duraron (promedio y máximo) |
# MAGIC | `gold_ultima_corrida` | proceso y entorno | la corrida más reciente, con su estado y duración |
# MAGIC | `gold_pasos_lentos` | proceso, entorno y paso | qué pasos tardan más (promedio y máximo) |
# MAGIC | `v_fechas_lima` (vista) | una sola fila | las fechas de hoy, ayer, inicio de semana e inicio de mes **en hora de Lima**, calculadas al consultar |
# MAGIC | `v_an_corridas` (vista) | corrida | programado o a mano, fallas, atrasos, reintentos, corridas colgadas y cadena diaria |
# MAGIC | `v_an_pasos` (vista) | paso | dónde se va el tiempo, pasos lentos, volumen y pasos exitosos sin filas |
# MAGIC | `v_an_entrega` (vista) | proceso y día | si se entregó, si arrancó a su hora y si completó sus pasos |
# MAGIC | `v_an_programacion` (vista) | proceso y equipo | qué está programado, qué se corre a mano y el semáforo |
# MAGIC | `v_an_solapamientos` (vista) | par de procesos | qué procesos se solaparon |
# MAGIC | `v_an_banda_filas` (vista) | proceso y paso | la banda normal de filas (promedio ± 2 desviaciones) |
# MAGIC
# MAGIC La vista `v_fechas_lima` existe para que el agente no tenga que calcular "hoy" por su cuenta: `current_date()` da la fecha en UTC y
# MAGIC de noche (desde las 19:00 en Lima) ya es la del día siguiente. La vista no depende de la zona horaria de la sesión.
# MAGIC
# MAGIC **Fechas.** Los días son en hora de Lima: todo se agrupa por `fecha_lima`, nunca por la fecha UTC.
# MAGIC **Duraciones.** Siempre en segundos (`..._seg`). Si no hay fila de un proceso en un día, ese día no hubo corridas.
# MAGIC
# MAGIC **Entorno.** Las tablas incluyen las corridas de demostración (`environment = 'DEMO'`) y las reales (`DEV`, `PROD`).
# MAGIC `environment` forma parte de la clave de cada tabla para no mezclar demostración con corridas reales.
# MAGIC
# MAGIC **Qué valida** (si falla un chequeo, el notebook se detiene con un error que dice cuál):
# MAGIC - la suma de corridas de la capa Gold es igual a las filas de `silver_log_corridas`, y `exitosas + fallidas + otras = corridas`;
# MAGIC - una fila por proceso, entorno y día; una fila por proceso y entorno en la última corrida;
# MAGIC - la corrida elegida como última es realmente la más reciente;
# MAGIC - la suma de ejecuciones de pasos es igual a los pasos con corrida de `silver_log_pasos`, y el promedio nunca supera al máximo;
# MAGIC - las vistas de análisis no pierden ni duplican filas, y la sesión está en UTC.
# MAGIC
# MAGIC **Idempotente:** cada tabla y cada vista se recrea completa en cada ejecución.
# MAGIC
# MAGIC **Orden:** necesita `silver_log_corridas` y `silver_log_pasos`, que crea `11_silver_logs`. Se ejecuta después de él.

# COMMAND ----------

# Parámetros: catálogo y esquemas (los valores por defecto son los del proyecto)
dbutils.widgets.text("catalogo", "workspace", "Catálogo")
dbutils.widgets.text("esquema_silver", "logs_silver", "Esquema de entrada (capa Silver)")
dbutils.widgets.text("esquema_gold", "logs_gold", "Esquema de salida (capa Gold)")

# COMMAND ----------

# Lee y valida los nombres (solo minúsculas, números y "_"), porque CREATE SCHEMA se arma con texto
import re

catalogo = dbutils.widgets.get("catalogo").strip()
esquema_silver = dbutils.widgets.get("esquema_silver").strip()
esquema_gold = dbutils.widgets.get("esquema_gold").strip()

for etiqueta, valor in (("catalogo", catalogo), ("esquema_silver", esquema_silver), ("esquema_gold", esquema_gold)):
    if not re.fullmatch(r"[a-z0-9_]+", valor):
        raise ValueError(f"El widget '{etiqueta}' solo admite minúsculas, números y '_' (recibido: {valor!r})")

print(f"Entrada: {catalogo}.{esquema_silver}  ->  Salida: {catalogo}.{esquema_gold}")

# COMMAND ----------

# Crea el esquema de la capa Gold si no existe (VERIFICAR: crear esquemas en Free Edition; workspace.logs ya se creó así)
spark.sql(f"""
    CREATE SCHEMA IF NOT EXISTS `{catalogo}`.`{esquema_gold}`
    COMMENT 'Capa Gold del flujo de logs: resúmenes de corridas y pasos de los procesos on-premise, por día en hora de Lima (fecha_lima). Lo consulta el agente.'
""")

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Usa el catálogo del proyecto
# MAGIC USE CATALOG IDENTIFIER(:catalogo)

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Usa el esquema de la capa Gold: las tablas de abajo se crean aquí sin escribir el nombre completo
# MAGIC USE SCHEMA IDENTIFIER(:esquema_gold)

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Define gold_ejecuciones_proceso con sus comentarios (se declara aparte porque CREATE TABLE ... AS no admite comentarios de columna)
# MAGIC CREATE OR REPLACE TABLE gold_ejecuciones_proceso (
# MAGIC   project_name       STRING COMMENT 'Nombre del proceso o scraper, por ejemplo scraper_desastres_2026',
# MAGIC   environment        STRING COMMENT 'Entorno de las corridas: DEV, PROD o DEMO (datos de demostración)',
# MAGIC   fecha_lima         DATE   COMMENT 'Día de las corridas en hora de Lima (UTC-5). Usar esta columna para "el día X"',
# MAGIC   corridas           BIGINT COMMENT 'Cantidad de corridas que empezaron ese día, con cualquier estado',
# MAGIC   exitosas           BIGINT COMMENT 'Corridas con estado EXITOSO',
# MAGIC   fallidas           BIGINT COMMENT 'Corridas con estado FALLIDO',
# MAGIC   otras              BIGINT COMMENT 'Corridas INTERRUMPIDO, ABANDONADO o INICIADO (no terminaron normalmente)',
# MAGIC   duracion_prom_seg  DOUBLE COMMENT 'Duración promedio en segundos de las corridas que cerraron ese día (incluye las fallidas), para minutos dividir entre 60. Ya es un promedio por grupo: no aplicar AVG sobre esta columna',
# MAGIC   duracion_max_seg   DOUBLE COMMENT 'Duración de la corrida más larga de ese día, en segundos'
# MAGIC )
# MAGIC COMMENT 'Capa Gold: ejecuciones por proceso, entorno y día en hora de Lima. Si no hay fila para un proceso y un día, ese día no hubo corridas. Incluye DEMO (environment).'

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Carga gold_ejecuciones_proceso desde silver_log_corridas (INSERT OVERWRITE: repetir la celda no duplica filas)
# MAGIC INSERT OVERWRITE TABLE gold_ejecuciones_proceso
# MAGIC SELECT
# MAGIC   project_name,
# MAGIC   environment,
# MAGIC   fecha_lima,
# MAGIC   COUNT(*)                                                         AS corridas,
# MAGIC   COUNT_IF(status = 'EXITOSO')                                     AS exitosas,
# MAGIC   COUNT_IF(status = 'FALLIDO')                                     AS fallidas,
# MAGIC   COUNT(*) - COUNT_IF(status = 'EXITOSO') - COUNT_IF(status = 'FALLIDO') AS otras,
# MAGIC   ROUND(AVG(duracion_seg), 3)                                      AS duracion_prom_seg,
# MAGIC   MAX(duracion_seg)                                                AS duracion_max_seg
# MAGIC FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas')
# MAGIC GROUP BY project_name, environment, fecha_lima

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Define gold_ultima_corrida con sus comentarios
# MAGIC CREATE OR REPLACE TABLE gold_ultima_corrida (
# MAGIC   project_name  STRING    COMMENT 'Nombre del proceso o scraper, por ejemplo scraper_desastres_2026',
# MAGIC   environment   STRING    COMMENT 'Entorno de la corrida: DEV, PROD o DEMO (datos de demostración)',
# MAGIC   run_id        STRING    COMMENT 'Identificador de la corrida más reciente',
# MAGIC   status        STRING    COMMENT 'Cómo terminó: EXITOSO, FALLIDO, INTERRUMPIDO, ABANDONADO (no cerró) o INICIADO (en curso)',
# MAGIC   inicio_lima   TIMESTAMP COMMENT 'Inicio de la corrida en hora de Lima (UTC-5)',
# MAGIC   fin_lima      TIMESTAMP COMMENT 'Fin de la corrida en hora de Lima, vacío si no cerró',
# MAGIC   fecha_lima    DATE      COMMENT 'Día de la corrida en hora de Lima',
# MAGIC   duracion_seg  DOUBLE    COMMENT 'Duración de esa única corrida en segundos, vacío si no cerró. Para minutos dividir entre 60. No usar para promedios ni máximos: esta tabla tiene una sola corrida por proceso',
# MAGIC   steps_total   INT       COMMENT 'Cantidad de pasos que ejecutó',
# MAGIC   steps_failed  INT       COMMENT 'Cantidad de pasos que fallaron',
# MAGIC   error_message STRING    COMMENT 'Mensaje de error de la corrida si falló por una excepción, vacío si no hubo'
# MAGIC )
# MAGIC COMMENT 'Capa Gold: SOLO la corrida más reciente de cada proceso y entorno, una sola fila por proceso. Sirve para saber cómo está ahora un proceso: su último estado, su última duración. NO usarla para promedio, mínimo, máximo ni conteo de varias corridas, porque sobre una sola fila el promedio es esa fila; para eso usar v_an_corridas. Incluye DEMO (environment).'

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Carga gold_ultima_corrida: de cada proceso y entorno, la corrida con el inicio más reciente (ROW_NUMBER = 1)
# MAGIC INSERT OVERWRITE TABLE gold_ultima_corrida
# MAGIC SELECT
# MAGIC   project_name, environment, run_id, status, inicio_lima, fin_lima, fecha_lima,
# MAGIC   duracion_seg, steps_total, steps_failed, error_message
# MAGIC FROM (
# MAGIC   SELECT *,
# MAGIC          ROW_NUMBER() OVER (PARTITION BY project_name, environment ORDER BY start_time DESC, run_id DESC) AS rn
# MAGIC   FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas')
# MAGIC )
# MAGIC WHERE rn = 1

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Define gold_pasos_lentos con sus comentarios
# MAGIC CREATE OR REPLACE TABLE gold_pasos_lentos (
# MAGIC   project_name       STRING COMMENT 'Nombre del proceso o scraper, por ejemplo scraper_desastres_2026',
# MAGIC   environment        STRING COMMENT 'Entorno de las corridas: DEV, PROD o DEMO (datos de demostración)',
# MAGIC   step_name          STRING COMMENT 'Nombre del paso, por ejemplo Descarga, Validacion del CSV o Escritura en landing',
# MAGIC   ejecuciones        BIGINT COMMENT 'Veces que se ejecutó el paso en todas las corridas',
# MAGIC   fallos             BIGINT COMMENT 'Veces que el paso no terminó bien (FALLIDO o INTERRUMPIDO)',
# MAGIC   duracion_prom_seg  DOUBLE COMMENT 'Duración promedio del paso en segundos (incluye ejecuciones fallidas), para minutos dividir entre 60. Ya es un promedio por proceso, entorno y paso: no aplicar AVG sobre esta columna, y para combinar filas ponderar por ejecuciones',
# MAGIC   duracion_max_seg   DOUBLE COMMENT 'Duración de la ejecución más larga del paso, en segundos',
# MAGIC   posicion           INT    COMMENT 'Lugar del paso entre los de su proceso y entorno, de más lento a más rápido en promedio: 1 = el que más tarda'
# MAGIC )
# MAGIC COMMENT 'Capa Gold: duración de cada paso por proceso y entorno, para encontrar los pasos que más tardan (posicion 1 = el más lento en promedio). Incluye DEMO (environment).'

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Carga gold_pasos_lentos desde silver_log_pasos (solo pasos con corrida) y numera los pasos de más lento a más rápido
# MAGIC INSERT OVERWRITE TABLE gold_pasos_lentos
# MAGIC SELECT
# MAGIC   project_name, environment, step_name, ejecuciones, fallos, duracion_prom_seg, duracion_max_seg,
# MAGIC   ROW_NUMBER() OVER (PARTITION BY project_name, environment ORDER BY duracion_prom_seg DESC, step_name) AS posicion
# MAGIC FROM (
# MAGIC   SELECT
# MAGIC     project_name,
# MAGIC     environment,
# MAGIC     step_name,
# MAGIC     COUNT(*)                                  AS ejecuciones,
# MAGIC     COUNT_IF(status_paso <> 'EXITOSO')        AS fallos,
# MAGIC     ROUND(AVG(duracion_seg), 3)               AS duracion_prom_seg,
# MAGIC     MAX(duracion_seg)                         AS duracion_max_seg
# MAGIC   FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_pasos')
# MAGIC   WHERE project_name IS NOT NULL
# MAGIC   GROUP BY project_name, environment, step_name
# MAGIC )

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Crea la vista con las fechas de Lima ya calculadas (Lima es UTC-5 todo el año). Usa segundos desde 1970 UTC, así no depende de la zona horaria de la sesión
# MAGIC CREATE OR REPLACE VIEW v_fechas_lima (
# MAGIC   hoy_lima            COMMENT 'Fecha de hoy en hora de Lima (UTC-5). Usar esta columna para hoy, nunca current_date() que da la fecha UTC',
# MAGIC   ayer_lima           COMMENT 'Fecha de ayer en hora de Lima, es decir hoy_lima menos 1 día',
# MAGIC   inicio_semana_lima  COMMENT 'Primer día de esta semana en hora de Lima: los últimos 7 días contando hoy, es decir hoy_lima menos 6 días',
# MAGIC   inicio_mes_lima     COMMENT 'Primer día del mes actual en hora de Lima'
# MAGIC )
# MAGIC COMMENT 'Una sola fila con las fechas de referencia en hora de Lima (hoy, ayer, inicio de semana e inicio de mes). Úsala para resolver hoy, ayer, esta semana y este mes, y compara contra la columna fecha_lima de las demás tablas.'
# MAGIC AS
# MAGIC SELECT hoy_lima,
# MAGIC        date_sub(hoy_lima, 1)  AS ayer_lima,
# MAGIC        date_sub(hoy_lima, 6)  AS inicio_semana_lima,
# MAGIC        trunc(hoy_lima, 'MM')  AS inicio_mes_lima
# MAGIC FROM (SELECT date_from_unix_date(CAST(FLOOR((unix_seconds(current_timestamp()) - 18000) / 86400) AS INT)) AS hoy_lima)

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Antes de las vistas: la sesión debe estar en UTC (las vistas muestran horas de Lima) y los esquemas deben ser los del proyecto,
# MAGIC -- porque las vistas llevan esos nombres escritos en su SQL y no siguen a los parámetros del notebook
# MAGIC SELECT current_timezone() AS zona_horaria_sesion
# MAGIC WHERE assert_true(current_timezone() IN ('UTC', 'Etc/UTC'),
# MAGIC                   'La sesión no está en UTC: ejecuta SET TIME ZONE UTC antes de seguir') IS NULL
# MAGIC   AND assert_true(:esquema_silver = 'logs_silver' AND :esquema_gold = 'logs_gold',
# MAGIC                   'Las vistas de análisis solo funcionan con los esquemas logs_silver y logs_gold') IS NULL

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista de análisis por corrida: programado o a mano (mismo minuto en 5 días o más y en la mitad o más de los días
# MAGIC -- del proceso en ese equipo), período, paso culpable y familia de error. Las demás vistas la usan: va primero
# MAGIC CREATE OR REPLACE VIEW v_an_corridas (
# MAGIC   environment            COMMENT 'DEV o PROD son corridas reales; DEMO son datos de demostración',
# MAGIC   project_name           COMMENT 'Proceso',
# MAGIC   host_name              COMMENT 'Equipo que lanzó la corrida; la unidad de análisis es proceso + equipo',
# MAGIC   tipo_equipo            COMMENT 'servidor (el nombre empieza con SRV) o estacion',
# MAGIC   run_id                 COMMENT 'Identificador de la corrida',
# MAGIC   status                 COMMENT 'EXITOSO, FALLIDO, INTERRUMPIDO, ABANDONADO o INICIADO',
# MAGIC   fecha_lima             COMMENT 'Día en hora de Lima: usar para filtrar por día',
# MAGIC   semana_lima            COMMENT 'Lunes de la semana de fecha_lima',
# MAGIC   dia_semana             COMMENT 'Día de la semana en español',
# MAGIC   inicio_lima            COMMENT 'Inicio en hora de Lima',
# MAGIC   fin_lima               COMMENT 'Fin en hora de Lima, vacío si no cerró',
# MAGIC   hora_inicio            COMMENT 'Hora de inicio en Lima, HH:mm:ss',
# MAGIC   minuto_arranque        COMMENT 'Hora y minuto de inicio en Lima, HH:mm',
# MAGIC   hora                   COMMENT 'Hora del día del inicio (0 a 23) en Lima',
# MAGIC   duracion_seg           COMMENT 'Duración de la corrida en segundos, vacío si no cerró. Es la columna para AVG, MIN, MAX y percentiles de cuánto demora un proceso',
# MAGIC   es_horario_programado  COMMENT 'Verdadero si su minuto de arranque se repite: 5 días o más y la mitad o más de los días de ese proceso en ese equipo',
# MAGIC   modo                   COMMENT 'PROGRAMADO (horario que se repite) o A MANO. Es la regla de la gráfica programado contra a mano',
# MAGIC   disparo_registrado     COMMENT 'AUTOMATICO o MANUAL según parametros; vacío si la corrida no lo registró',
# MAGIC   es_automatica          COMMENT 'Verdadero si es la corrida automática: usa disparo_registrado y, si falta, el horario programado',
# MAGIC   periodo_anio           COMMENT 'Año del período procesado (parametros anio)',
# MAGIC   periodo_mes            COMMENT 'Mes del período procesado (parametros mes), vacío si el proceso no lo registra',
# MAGIC   omitido                COMMENT 'Motivo si la corrida se omitió a propósito, por ejemplo DIA_NO_LABORABLE',
# MAGIC   rows_total             COMMENT 'Filas de los pasos WRITE exitosos',
# MAGIC   pasos_total            COMMENT 'Pasos registrados al cerrar la corrida, vacío si no cerró',
# MAGIC   pasos_ok               COMMENT 'Pasos exitosos: indica hasta dónde avanzó',
# MAGIC   paso_culpable          COMMENT 'Primer paso que no terminó bien',
# MAGIC   familia_error          COMMENT 'Tipo de error (texto antes de los dos puntos), solo en FALLIDO e INTERRUMPIDO',
# MAGIC   error_message          COMMENT 'Mensaje de la corrida o, si no tiene, del primer paso que falló',
# MAGIC   horas_abierta          COMMENT 'Horas desde el inicio para corridas sin cerrar (colgadas o abandonadas)',
# MAGIC   start_time             COMMENT 'Inicio en UTC, solo para ordenar y calcular',
# MAGIC   end_time               COMMENT 'Fin en UTC, solo para calcular'
# MAGIC )
# MAGIC COMMENT 'Analisis: una fila por corrida con modo programado o a mano, periodo, paso culpable y familia de error. Fechas en hora de Lima. Es el historial completo: usar esta vista para cuánto demora un proceso y para todo promedio, mínimo, máximo, desviación o conteo de corridas en un período, nunca gold_ultima_corrida.'
# MAGIC AS
# MAGIC WITH c AS (
# MAGIC   SELECT *, date_format(inicio_lima, 'HH:mm') AS minuto_arranque
# MAGIC   FROM logs_silver.silver_log_corridas
# MAGIC ),
# MAGIC dias_par AS (
# MAGIC   SELECT environment, project_name, host_name, count(DISTINCT fecha_lima) AS dias
# MAGIC   FROM c
# MAGIC   GROUP BY environment, project_name, host_name
# MAGIC ),
# MAGIC horarios AS (
# MAGIC   SELECT c.environment, c.project_name, c.host_name, c.minuto_arranque
# MAGIC   FROM c
# MAGIC   JOIN dias_par d
# MAGIC     ON d.environment <=> c.environment AND d.project_name <=> c.project_name AND d.host_name <=> c.host_name
# MAGIC   GROUP BY c.environment, c.project_name, c.host_name, c.minuto_arranque, d.dias
# MAGIC   HAVING count(DISTINCT c.fecha_lima) >= 5 AND count(DISTINCT c.fecha_lima) >= 0.5 * d.dias
# MAGIC ),
# MAGIC ok AS (
# MAGIC   SELECT run_id, count_if(status_paso = 'EXITOSO') AS pasos_ok
# MAGIC   FROM logs_silver.silver_log_pasos
# MAGIC   GROUP BY run_id
# MAGIC ),
# MAGIC fallo AS (
# MAGIC   SELECT run_id, step_name, error_message
# MAGIC   FROM (
# MAGIC     SELECT run_id, step_name, error_message,
# MAGIC            row_number() OVER (PARTITION BY run_id ORDER BY step_order) AS puesto
# MAGIC     FROM logs_silver.silver_log_pasos
# MAGIC     WHERE status_paso <> 'EXITOSO'
# MAGIC   )
# MAGIC   WHERE puesto = 1
# MAGIC )
# MAGIC SELECT
# MAGIC   c.environment,
# MAGIC   c.project_name,
# MAGIC   c.host_name,
# MAGIC   CASE WHEN upper(c.host_name) LIKE 'SRV%' THEN 'servidor' ELSE 'estacion' END,
# MAGIC   c.run_id,
# MAGIC   c.status,
# MAGIC   c.fecha_lima,
# MAGIC   CAST(date_trunc('WEEK', c.fecha_lima) AS DATE),
# MAGIC   CASE weekday(c.fecha_lima) WHEN 0 THEN 'lunes' WHEN 1 THEN 'martes' WHEN 2 THEN 'miercoles' WHEN 3 THEN 'jueves'
# MAGIC                              WHEN 4 THEN 'viernes' WHEN 5 THEN 'sabado' ELSE 'domingo' END,
# MAGIC   c.inicio_lima,
# MAGIC   c.fin_lima,
# MAGIC   date_format(c.inicio_lima, 'HH:mm:ss'),
# MAGIC   c.minuto_arranque,
# MAGIC   hour(c.inicio_lima),
# MAGIC   c.duracion_seg,
# MAGIC   h.minuto_arranque IS NOT NULL,
# MAGIC   CASE WHEN h.minuto_arranque IS NOT NULL THEN 'PROGRAMADO' ELSE 'A MANO' END,
# MAGIC   get_json_object(c.parametros, '$.disparo'),
# MAGIC   COALESCE(get_json_object(c.parametros, '$.disparo') = 'AUTOMATICO', h.minuto_arranque IS NOT NULL),
# MAGIC   CAST(get_json_object(c.parametros, '$.anio') AS INT),
# MAGIC   CAST(get_json_object(c.parametros, '$.mes') AS INT),
# MAGIC   get_json_object(c.parametros, '$.omitido'),
# MAGIC   c.rows_total,
# MAGIC   c.steps_total,
# MAGIC   COALESCE(ok.pasos_ok, 0),
# MAGIC   f.step_name,
# MAGIC   CASE WHEN c.status IN ('FALLIDO', 'INTERRUMPIDO')
# MAGIC        THEN left(split_part(COALESCE(c.error_message, f.error_message), ':', 1), 60) END,
# MAGIC   COALESCE(c.error_message, f.error_message),
# MAGIC   CASE WHEN c.status IN ('INICIADO', 'ABANDONADO') AND c.fin_lima IS NULL
# MAGIC        THEN ROUND((unix_timestamp(current_timestamp()) - unix_timestamp(c.start_time)) / 3600, 1) END,
# MAGIC   c.start_time,
# MAGIC   c.end_time
# MAGIC FROM c
# MAGIC LEFT JOIN horarios h
# MAGIC   ON h.environment <=> c.environment AND h.project_name <=> c.project_name
# MAGIC  AND h.host_name <=> c.host_name AND h.minuto_arranque = c.minuto_arranque
# MAGIC LEFT JOIN ok ON ok.run_id = c.run_id
# MAGIC LEFT JOIN fallo f ON f.run_id = c.run_id

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista de análisis por paso: tiempo contra su mediana, volumen del mismo período (RETROCESO o SALTO BRUSCO),
# MAGIC -- segundos por millar de filas y pasos exitosos con 0 filas
# MAGIC CREATE OR REPLACE VIEW v_an_pasos (
# MAGIC   environment          COMMENT 'DEV o PROD son reales; DEMO es demostración',
# MAGIC   project_name         COMMENT 'Proceso',
# MAGIC   host_name            COMMENT 'Equipo que lanzó la corrida',
# MAGIC   run_id               COMMENT 'Corrida del paso',
# MAGIC   fecha_lima           COMMENT 'Día de la corrida en hora de Lima',
# MAGIC   dia_del_mes          COMMENT 'Día del mes de fecha_lima, eje de la curva de volumen',
# MAGIC   inicio_corrida_lima  COMMENT 'Inicio de la corrida en hora de Lima',
# MAGIC   status_corrida       COMMENT 'Estado final de la corrida',
# MAGIC   es_automatica        COMMENT 'Verdadero si el paso es de una corrida automática',
# MAGIC   step_order           COMMENT 'Orden del paso en la corrida',
# MAGIC   step_name            COMMENT 'Nombre del paso',
# MAGIC   objeto               COMMENT 'Nombre del archivo o la tabla sobre la que actúa el paso (último tramo de target_name). Al pedir datos por archivo, devolver una fila por cada objeto con su nombre, nunca una columna por archivo según su posición',
# MAGIC   target_type          COMMENT 'Tipo del objetivo',
# MAGIC   action_type          COMMENT 'Tipo de acción',
# MAGIC   status_paso          COMMENT 'Estado del paso',
# MAGIC   duracion_seg         COMMENT 'Duración del paso en segundos',
# MAGIC   filas                COMMENT 'Filas del paso (rows_affected). Varios pasos pueden repetir el conteo de un mismo archivo, como validar y escribir. Las filas que trajo cada archivo son las de action_type = WRITE con status_paso = EXITOSO. NULL significa que el paso no cuenta filas, no que trajo 0',
# MAGIC   reintentos           COMMENT 'Reintentos del paso',
# MAGIC   periodo_anio         COMMENT 'Año del período procesado',
# MAGIC   periodo_mes          COMMENT 'Mes del período procesado',
# MAGIC   es_curva_del_mes     COMMENT 'Verdadero si la corrida procesa el mes en que corre: usar para la curva de volumen',
# MAGIC   mediana_hist_seg     COMMENT 'Mediana histórica de ese paso (solo ejecuciones exitosas)',
# MAGIC   veces_la_mediana     COMMENT 'Duración dividida entre la mediana histórica',
# MAGIC   paso_lento           COMMENT 'Verdadero si fue exitoso, tardó más de 1,5 veces su mediana y 5 s o más',
# MAGIC   seg_por_millar       COMMENT 'Segundos por cada 1000 filas',
# MAGIC   exito_silencioso     COMMENT 'Verdadero si terminó EXITOSO con 0 filas donde se esperaban datos. Usar esta columna cuando pregunten por pasos que terminaron bien pero sin filas, sin datos o vacíos; no calcularlo con filas = 0 OR filas IS NULL',
# MAGIC   filas_previas        COMMENT 'Filas del día anterior con datos del mismo paso y período (solo en la ejecución de más filas del día)',
# MAGIC   alerta_volumen       COMMENT 'RETROCESO (menos filas que antes) o SALTO BRUSCO (más de 1,5 veces), dentro del mismo período',
# MAGIC   error_message        COMMENT 'Error del paso'
# MAGIC )
# MAGIC COMMENT 'Análisis: una fila por paso con tiempo, filas, comparación con su mediana y alertas de volumen. Fechas en hora de Lima.'
# MAGIC AS
# MAGIC WITH base AS (
# MAGIC   SELECT
# MAGIC     c.environment, c.project_name, c.host_name, p.run_id, p.fecha_lima, c.inicio_lima AS inicio_corrida_lima,
# MAGIC     p.status_corrida, c.es_automatica, p.step_order, p.step_name,
# MAGIC     element_at(split(replace(p.target_name, '\\', '/'), '/'), -1) AS objeto,
# MAGIC     p.target_type, p.action_type, p.status_paso, p.duracion_seg, p.rows_affected AS filas, p.retries AS reintentos,
# MAGIC     c.periodo_anio, c.periodo_mes, p.inicio_paso_lima, p.error_message,
# MAGIC     COALESCE(p.status_paso = 'EXITOSO' AND p.rows_affected > 0 AND c.periodo_mes IS NOT NULL, false) AS cuenta_volumen
# MAGIC   FROM logs_silver.silver_log_pasos p
# MAGIC   JOIN v_an_corridas c ON c.run_id = p.run_id
# MAGIC ),
# MAGIC mediana AS (
# MAGIC   SELECT environment, project_name, step_name, median(duracion_seg) AS mediana_seg
# MAGIC   FROM base
# MAGIC   WHERE status_paso = 'EXITOSO'
# MAGIC   GROUP BY environment, project_name, step_name
# MAGIC ),
# MAGIC orden AS (
# MAGIC   SELECT *,
# MAGIC          CASE WHEN cuenta_volumen THEN
# MAGIC            row_number() OVER (PARTITION BY environment, project_name, step_name, periodo_anio, periodo_mes, fecha_lima, cuenta_volumen
# MAGIC                               ORDER BY filas DESC, inicio_paso_lima)
# MAGIC          END AS puesto_dia
# MAGIC   FROM base
# MAGIC ),
# MAGIC volumen AS (
# MAGIC   SELECT environment, project_name, step_name, periodo_anio, periodo_mes, fecha_lima,
# MAGIC          lag(filas) OVER (PARTITION BY environment, project_name, step_name, periodo_anio, periodo_mes
# MAGIC                           ORDER BY fecha_lima) AS filas_previas
# MAGIC   FROM orden
# MAGIC   WHERE puesto_dia = 1
# MAGIC )
# MAGIC SELECT
# MAGIC   o.environment, o.project_name, o.host_name, o.run_id, o.fecha_lima, day(o.fecha_lima), o.inicio_corrida_lima,
# MAGIC   o.status_corrida, o.es_automatica, o.step_order, o.step_name, o.objeto, o.target_type, o.action_type, o.status_paso,
# MAGIC   o.duracion_seg, o.filas, o.reintentos, o.periodo_anio, o.periodo_mes,
# MAGIC   COALESCE(o.cuenta_volumen AND year(o.fecha_lima) = o.periodo_anio AND month(o.fecha_lima) = o.periodo_mes, false),
# MAGIC   ROUND(m.mediana_seg, 3),
# MAGIC   CASE WHEN m.mediana_seg > 0 THEN ROUND(o.duracion_seg / m.mediana_seg, 2) END,
# MAGIC   COALESCE(o.status_paso = 'EXITOSO' AND o.duracion_seg > 1.5 * m.mediana_seg AND o.duracion_seg >= 5, false),
# MAGIC   CASE WHEN o.filas > 0 THEN ROUND(1000 * o.duracion_seg / o.filas, 3) END,
# MAGIC   COALESCE(o.status_paso = 'EXITOSO' AND o.filas = 0
# MAGIC            AND (o.target_type IN ('RESULTSET', 'TABLA_SQL', 'ARCHIVO_EXCEL') OR o.action_type = 'WRITE'), false),
# MAGIC   v.filas_previas,
# MAGIC   CASE WHEN o.filas < v.filas_previas THEN 'RETROCESO'
# MAGIC        WHEN o.filas > 1.5 * v.filas_previas THEN 'SALTO BRUSCO' END,
# MAGIC   o.error_message
# MAGIC FROM orden o
# MAGIC LEFT JOIN mediana m
# MAGIC   ON m.environment = o.environment AND m.project_name = o.project_name AND m.step_name = o.step_name
# MAGIC LEFT JOIN volumen v
# MAGIC   ON o.puesto_dia = 1
# MAGIC  AND v.environment = o.environment AND v.project_name = o.project_name AND v.step_name = o.step_name
# MAGIC  AND v.periodo_anio <=> o.periodo_anio AND v.periodo_mes = o.periodo_mes AND v.fecha_lima = o.fecha_lima

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista de entrega por proceso y día, sin domingos. La CTE regla declara qué significa entregar: paso_entrega (nombre exacto),
# MAGIC -- veces_requeridas en la misma corrida, pasos_plantilla de una corrida completa y hora_programada en hora de Lima.
# MAGIC -- Para vigilar otro proceso se agrega una línea en regla
# MAGIC CREATE OR REPLACE VIEW v_an_entrega (
# MAGIC   environment              COMMENT 'DEV o PROD son reales; DEMO es demostración',
# MAGIC   project_name             COMMENT 'Proceso con regla de entrega declarada',
# MAGIC   fecha_lima               COMMENT 'Día en hora de Lima (sin domingos), entre la primera y la última corrida',
# MAGIC   semana_lima              COMMENT 'Lunes de la semana',
# MAGIC   dia_semana               COMMENT 'Día de la semana en español',
# MAGIC   corridas                 COMMENT 'Corridas del día',
# MAGIC   exitosas                 COMMENT 'Corridas exitosas del día',
# MAGIC   fallidas                 COMMENT 'Corridas con estado FALLIDO',
# MAGIC   automaticas              COMMENT 'Corridas automáticas',
# MAGIC   manuales                 COMMENT 'Corridas manuales',
# MAGIC   resultado                COMMENT 'ENTREGADO, CORRIO SIN ENTREGAR, NO ENTREGADO, SIN CORRIDA u OMITIDO',
# MAGIC   hora_programada          COMMENT 'Hora de Lima a la que debe arrancar',
# MAGIC   primer_arranque_lima     COMMENT 'Inicio de la primera corrida del día (sin contar las omitidas)',
# MAGIC   minutos_desvio           COMMENT 'Minutos entre la hora programada y el primer arranque',
# MAGIC   nota_horario             COMMENT 'EN HORA (10 min o menos), TARDE (hasta 120) o SIN AUTOMATICA (más de 120)',
# MAGIC   pasos_corrida_automatica COMMENT 'Pasos de la corrida automática exitosa del día',
# MAGIC   pasos_plantilla          COMMENT 'Pasos que debe tener',
# MAGIC   plantilla_completa       COMMENT 'Falso si a la corrida automática exitosa le faltan pasos; vacío si no hubo'
# MAGIC )
# MAGIC COMMENT 'Análisis: por proceso y día, si se entregó el servicio, si arrancó a su hora y si completó sus pasos.'
# MAGIC AS
# MAGIC WITH regla AS (
# MAGIC   SELECT * FROM VALUES
# MAGIC     ('carga_presupuesto',      'Envio del correo',     1, 8,  '08:00'),
# MAGIC     ('scraper_desastres_2026', 'Escritura en landing', 3, 12, '08:00')
# MAGIC   AS r (project_name, paso_entrega, veces_requeridas, pasos_plantilla, hora_programada)
# MAGIC ),
# MAGIC por_corrida AS (
# MAGIC   SELECT c.environment, c.project_name, c.fecha_lima, c.run_id, c.status, c.omitido, c.es_automatica,
# MAGIC          c.inicio_lima, c.pasos_total, r.veces_requeridas,
# MAGIC          count_if(p.step_name = r.paso_entrega AND p.status_paso = 'EXITOSO') AS pasos_entrega
# MAGIC   FROM v_an_corridas c
# MAGIC   JOIN regla r ON r.project_name = c.project_name
# MAGIC   LEFT JOIN logs_silver.silver_log_pasos p ON p.run_id = c.run_id
# MAGIC   GROUP BY c.environment, c.project_name, c.fecha_lima, c.run_id, c.status, c.omitido, c.es_automatica,
# MAGIC            c.inicio_lima, c.pasos_total, r.veces_requeridas
# MAGIC ),
# MAGIC por_dia AS (
# MAGIC   SELECT environment, project_name, fecha_lima,
# MAGIC          count(*) AS corridas,
# MAGIC          count_if(status = 'EXITOSO') AS exitosas,
# MAGIC          count_if(status = 'FALLIDO') AS fallidas,
# MAGIC          count_if(es_automatica) AS automaticas,
# MAGIC          count_if(NOT es_automatica) AS manuales,
# MAGIC          count_if(status = 'EXITOSO' AND pasos_entrega >= veces_requeridas) AS entregas,
# MAGIC          count_if(status = 'EXITOSO' AND omitido = 'DIA_NO_LABORABLE') AS omitidas,
# MAGIC          min(CASE WHEN omitido IS NULL THEN inicio_lima END) AS primer_arranque,
# MAGIC          max(CASE WHEN es_automatica AND status = 'EXITOSO' AND omitido IS NULL THEN pasos_total END) AS pasos_automatica
# MAGIC   FROM por_corrida
# MAGIC   GROUP BY environment, project_name, fecha_lima
# MAGIC ),
# MAGIC rango AS (
# MAGIC   SELECT environment, project_name, min(fecha_lima) AS desde, max(fecha_lima) AS hasta
# MAGIC   FROM por_dia
# MAGIC   GROUP BY environment, project_name
# MAGIC ),
# MAGIC calendario AS (
# MAGIC   SELECT environment, project_name, explode(sequence(desde, hasta, INTERVAL 1 DAY)) AS fecha_lima
# MAGIC   FROM rango
# MAGIC ),
# MAGIC unido AS (
# MAGIC   SELECT k.environment, k.project_name, k.fecha_lima, d.corridas, d.exitosas, d.fallidas, d.automaticas, d.manuales,
# MAGIC          d.entregas, d.omitidas, d.primer_arranque, d.pasos_automatica, r.pasos_plantilla, r.hora_programada,
# MAGIC          timestampdiff(MINUTE, to_timestamp(concat(CAST(k.fecha_lima AS STRING), ' ', r.hora_programada)),
# MAGIC                        d.primer_arranque) AS desvio
# MAGIC   FROM calendario k
# MAGIC   JOIN regla r ON r.project_name = k.project_name
# MAGIC   LEFT JOIN por_dia d
# MAGIC     ON d.environment = k.environment AND d.project_name = k.project_name AND d.fecha_lima = k.fecha_lima
# MAGIC   WHERE dayofweek(k.fecha_lima) <> 1
# MAGIC )
# MAGIC SELECT
# MAGIC   environment, project_name, fecha_lima,
# MAGIC   CAST(date_trunc('WEEK', fecha_lima) AS DATE),
# MAGIC   CASE weekday(fecha_lima) WHEN 0 THEN 'lunes' WHEN 1 THEN 'martes' WHEN 2 THEN 'miercoles' WHEN 3 THEN 'jueves'
# MAGIC                            WHEN 4 THEN 'viernes' WHEN 5 THEN 'sabado' ELSE 'domingo' END,
# MAGIC   COALESCE(corridas, 0), COALESCE(exitosas, 0), COALESCE(fallidas, 0), COALESCE(automaticas, 0), COALESCE(manuales, 0),
# MAGIC   CASE WHEN omitidas > 0 THEN 'OMITIDO'
# MAGIC        WHEN corridas IS NULL THEN 'SIN CORRIDA'
# MAGIC        WHEN entregas > 0 THEN 'ENTREGADO'
# MAGIC        WHEN exitosas > 0 THEN 'CORRIO SIN ENTREGAR'
# MAGIC        ELSE 'NO ENTREGADO' END,
# MAGIC   hora_programada,
# MAGIC   primer_arranque,
# MAGIC   desvio,
# MAGIC   CASE WHEN desvio IS NULL THEN NULL WHEN desvio <= 10 THEN 'EN HORA' WHEN desvio <= 120 THEN 'TARDE'
# MAGIC        ELSE 'SIN AUTOMATICA' END,
# MAGIC   pasos_automatica,
# MAGIC   pasos_plantilla,
# MAGIC   pasos_automatica >= pasos_plantilla
# MAGIC FROM unido

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista por proceso y equipo: qué está programado, qué se corre a mano y el semáforo de la última corrida
# MAGIC CREATE OR REPLACE VIEW v_an_programacion (
# MAGIC   environment            COMMENT 'DEV o PROD son reales; DEMO es demostración',
# MAGIC   project_name           COMMENT 'Proceso',
# MAGIC   host_name              COMMENT 'Equipo que lanza el proceso',
# MAGIC   tipo_equipo            COMMENT 'servidor o estacion',
# MAGIC   corridas               COMMENT 'Total de corridas de ese proceso en ese equipo',
# MAGIC   dias_con_corridas      COMMENT 'Días distintos en que corrió',
# MAGIC   horarios_programados   COMMENT 'Horas HH:mm que se repiten; vacío si todo es a mano',
# MAGIC   corridas_programadas   COMMENT 'Corridas en un horario que se repite',
# MAGIC   corridas_a_mano        COMMENT 'Corridas sin horario',
# MAGIC   fallidas               COMMENT 'Corridas con estado FALLIDO',
# MAGIC   ultima_corrida_lima    COMMENT 'Inicio de la última corrida',
# MAGIC   ultimo_estado          COMMENT 'Estado de la última corrida',
# MAGIC   ultima_duracion_seg    COMMENT 'Duración de la última corrida en segundos',
# MAGIC   ultimo_error           COMMENT 'Error de la última corrida, hasta 150 caracteres',
# MAGIC   dias_sin_correr        COMMENT 'Días entre la última corrida y hoy en Lima',
# MAGIC   semaforo               COMMENT 'COLGADA (sigue INICIADO), ATENCION (última no terminó bien), INACTIVO (más de 7 días) u OK'
# MAGIC )
# MAGIC COMMENT 'Análisis: por proceso y equipo, qué está programado y qué se corre a mano, y el semáforo de la última corrida.'
# MAGIC AS
# MAGIC WITH g AS (
# MAGIC   SELECT environment, project_name, host_name, tipo_equipo,
# MAGIC          count(*) AS corridas,
# MAGIC          count(DISTINCT fecha_lima) AS dias_con_corridas,
# MAGIC          array_join(sort_array(collect_set(CASE WHEN es_horario_programado THEN minuto_arranque END)), ', ') AS horarios,
# MAGIC          count_if(es_horario_programado) AS programadas,
# MAGIC          count_if(NOT es_horario_programado) AS a_mano,
# MAGIC          count_if(status = 'FALLIDO') AS fallidas,
# MAGIC          max(inicio_lima) AS ultima,
# MAGIC          max_by(status, start_time) AS ultimo_estado,
# MAGIC          max_by(duracion_seg, start_time) AS ultima_duracion,
# MAGIC          max_by(error_message, start_time) AS ultimo_error,
# MAGIC          max(fecha_lima) AS ultimo_dia
# MAGIC   FROM v_an_corridas
# MAGIC   GROUP BY environment, project_name, host_name, tipo_equipo
# MAGIC )
# MAGIC SELECT
# MAGIC   g.environment, g.project_name, g.host_name, g.tipo_equipo, g.corridas, g.dias_con_corridas, g.horarios, g.programadas,
# MAGIC   g.a_mano, g.fallidas, g.ultima, g.ultimo_estado, g.ultima_duracion, left(COALESCE(g.ultimo_error, ''), 150),
# MAGIC   datediff(f.hoy_lima, g.ultimo_dia),
# MAGIC   CASE WHEN g.ultimo_estado = 'INICIADO' THEN 'COLGADA'
# MAGIC        WHEN g.ultimo_estado IN ('FALLIDO', 'ABANDONADO', 'INTERRUMPIDO') THEN 'ATENCION'
# MAGIC        WHEN datediff(f.hoy_lima, g.ultimo_dia) > 7 THEN 'INACTIVO'
# MAGIC        ELSE 'OK' END
# MAGIC FROM g
# MAGIC CROSS JOIN v_fechas_lima f

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista de pares de procesos cuyas corridas se solaparon (cada una empezó antes de que la otra terminara)
# MAGIC CREATE OR REPLACE VIEW v_an_solapamientos (
# MAGIC   environment      COMMENT 'DEV o PROD son reales; DEMO es demostración',
# MAGIC   ambito           COMMENT 'misma maquina (se estorban) o maquinas distintas',
# MAGIC   maquina_a        COMMENT 'Equipo del proceso A',
# MAGIC   maquina_b        COMMENT 'Equipo del proceso B',
# MAGIC   proceso_a        COMMENT 'Proceso A (el primero en orden alfabético)',
# MAGIC   proceso_b        COMMENT 'Proceso B',
# MAGIC   veces_solapados  COMMENT 'Pares de corridas que se pisaron',
# MAGIC   solape_max_s     COMMENT 'Mayor tiempo en común, en segundos',
# MAGIC   desde            COMMENT 'Primer día con solapamiento',
# MAGIC   hasta            COMMENT 'Último día con solapamiento'
# MAGIC )
# MAGIC COMMENT 'Análisis: pares de procesos cuyas corridas se solaparon (cada una empezó antes de que la otra terminara).'
# MAGIC AS
# MAGIC WITH c AS (
# MAGIC   SELECT environment, project_name, host_name, fecha_lima, start_time, end_time
# MAGIC   FROM logs_silver.silver_log_corridas
# MAGIC   WHERE end_time IS NOT NULL
# MAGIC )
# MAGIC SELECT
# MAGIC   a.environment,
# MAGIC   CASE WHEN a.host_name = b.host_name THEN 'misma maquina' ELSE 'maquinas distintas' END,
# MAGIC   a.host_name AS maquina_a, b.host_name AS maquina_b, a.project_name AS proceso_a, b.project_name AS proceso_b,
# MAGIC   count(*),
# MAGIC   ROUND(max(unix_millis(least(a.end_time, b.end_time)) - unix_millis(greatest(a.start_time, b.start_time))) / 1000, 1),
# MAGIC   min(greatest(a.fecha_lima, b.fecha_lima)),
# MAGIC   max(greatest(a.fecha_lima, b.fecha_lima))
# MAGIC FROM c a
# MAGIC JOIN c b
# MAGIC   ON a.environment = b.environment
# MAGIC  AND a.project_name < b.project_name
# MAGIC  AND a.start_time < b.end_time
# MAGIC  AND b.start_time < a.end_time
# MAGIC GROUP BY a.environment, a.host_name, b.host_name, a.project_name, b.project_name

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Vista de banda normal de filas por proceso y paso: promedio ± 2 desviaciones de los pasos exitosos con filas.
# MAGIC -- Se calcula aquí para que el agente no elija su propia fórmula (percentiles u otra)
# MAGIC CREATE OR REPLACE VIEW v_an_banda_filas (
# MAGIC   environment         COMMENT 'DEV o PROD son reales; DEMO es demostración',
# MAGIC   project_name        COMMENT 'Proceso',
# MAGIC   step_name           COMMENT 'Nombre del paso',
# MAGIC   mediciones          COMMENT 'Pasos exitosos con filas usados en el cálculo',
# MAGIC   filas_min           COMMENT 'Menor cantidad de filas',
# MAGIC   filas_max           COMMENT 'Mayor cantidad de filas',
# MAGIC   filas_promedio      COMMENT 'Promedio de filas',
# MAGIC   desvio              COMMENT 'Desviación estándar de las filas (muestral)',
# MAGIC   piso_banda_normal   COMMENT 'Límite inferior de la banda normal de filas: promedio menos 2 desviaciones',
# MAGIC   techo_banda_normal  COMMENT 'Límite superior de la banda normal de filas: promedio más 2 desviaciones',
# MAGIC   banda_util          COMMENT 'Falso si el piso sale negativo o hay una sola medición: el paso acumula filas durante el mes y para él se usa alerta_volumen de v_an_pasos'
# MAGIC )
# MAGIC COMMENT 'Análisis: banda normal (rango normal) de filas de cada paso de cada proceso, promedio ± 2 desviaciones de los pasos exitosos. Usar esta vista cuando pregunten por la banda normal o el rango normal de filas.'
# MAGIC AS
# MAGIC SELECT
# MAGIC   environment, project_name, step_name,
# MAGIC   count(*),
# MAGIC   min(filas),
# MAGIC   max(filas),
# MAGIC   ROUND(avg(filas), 1),
# MAGIC   ROUND(stddev(filas), 1),
# MAGIC   ROUND(avg(filas) - 2 * stddev(filas), 1),
# MAGIC   ROUND(avg(filas) + 2 * stddev(filas), 1),
# MAGIC   COALESCE(avg(filas) - 2 * stddev(filas) >= 0, false)
# MAGIC FROM v_an_pasos
# MAGIC WHERE status_paso = 'EXITOSO' AND filas IS NOT NULL
# MAGIC GROUP BY environment, project_name, step_name

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Chequeos: la consulta falla con el nombre del chequeo si alguno es ERROR
# MAGIC WITH c AS (
# MAGIC   SELECT 1 AS n, 'gold_ejecuciones_proceso: la suma de corridas es igual a las filas de silver_log_corridas' AS chequeo,
# MAGIC          (SELECT count(*) FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas')) AS esperado,
# MAGIC          (SELECT COALESCE(SUM(corridas), 0) FROM gold_ejecuciones_proceso) AS obtenido
# MAGIC   UNION ALL
# MAGIC   SELECT 2, 'gold_ejecuciones_proceso: filas donde exitosas + fallidas + otras no es igual a corridas (debe ser 0)',
# MAGIC          0, (SELECT count(*) FROM gold_ejecuciones_proceso WHERE exitosas + fallidas + otras <> corridas)
# MAGIC   UNION ALL
# MAGIC   SELECT 3, 'gold_ejecuciones_proceso: una fila por proceso, entorno y día',
# MAGIC          (SELECT count(*) FROM (SELECT DISTINCT project_name, environment, fecha_lima
# MAGIC                                 FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas'))),
# MAGIC          (SELECT count(*) FROM gold_ejecuciones_proceso)
# MAGIC   UNION ALL
# MAGIC   SELECT 4, 'gold_ultima_corrida: una fila por proceso y entorno',
# MAGIC          (SELECT count(*) FROM (SELECT DISTINCT project_name, environment
# MAGIC                                 FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas'))),
# MAGIC          (SELECT count(*) FROM gold_ultima_corrida)
# MAGIC   UNION ALL
# MAGIC   SELECT 5, 'gold_ultima_corrida: corridas elegidas que tienen otra más reciente del mismo proceso y entorno (debe ser 0)',
# MAGIC          0, (SELECT count(*)
# MAGIC              FROM gold_ultima_corrida g
# MAGIC              JOIN IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas') AS s0 ON s0.run_id = g.run_id
# MAGIC              JOIN IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_corridas') AS s
# MAGIC                ON s.project_name = g.project_name AND s.environment = g.environment AND s.start_time > s0.start_time)
# MAGIC   UNION ALL
# MAGIC   SELECT 6, 'gold_pasos_lentos: la suma de ejecuciones es igual a los pasos con corrida de silver_log_pasos',
# MAGIC          (SELECT count(*) FROM IDENTIFIER(:catalogo || '.' || :esquema_silver || '.silver_log_pasos') WHERE project_name IS NOT NULL),
# MAGIC          (SELECT COALESCE(SUM(ejecuciones), 0) FROM gold_pasos_lentos)
# MAGIC   UNION ALL
# MAGIC   SELECT 7, 'gold_pasos_lentos: filas con promedio mayor que el máximo (debe ser 0)',
# MAGIC          0, (SELECT count(*) FROM gold_pasos_lentos WHERE duracion_prom_seg > duracion_max_seg)
# MAGIC ),
# MAGIC r AS (
# MAGIC   SELECT n, chequeo, esperado, obtenido, IF(esperado = obtenido, 'OK', 'ERROR') AS estado FROM c
# MAGIC )
# MAGIC SELECT chequeo, esperado, obtenido, estado
# MAGIC FROM r
# MAGIC WHERE assert_true(estado = 'OK', concat('Chequeo fallido: ', chequeo)) IS NULL
# MAGIC ORDER BY n

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Chequeos de las vistas de análisis: no pierden ni duplican filas. La consulta falla con el nombre del chequeo si alguno es ERROR
# MAGIC WITH c AS (
# MAGIC   SELECT 1 AS n, 'v_an_corridas tiene las mismas filas que silver_log_corridas' AS chequeo,
# MAGIC          (SELECT count(*) FROM logs_silver.silver_log_corridas) AS esperado,
# MAGIC          (SELECT count(*) FROM v_an_corridas) AS obtenido
# MAGIC   UNION ALL
# MAGIC   SELECT 2, 'v_an_pasos tiene los mismos pasos con corrida que silver_log_pasos',
# MAGIC          (SELECT count(*) FROM logs_silver.silver_log_pasos WHERE project_name IS NOT NULL),
# MAGIC          (SELECT count(*) FROM v_an_pasos)
# MAGIC   UNION ALL
# MAGIC   SELECT 3, 'v_an_programacion suma las mismas corridas',
# MAGIC          (SELECT count(*) FROM logs_silver.silver_log_corridas),
# MAGIC          (SELECT COALESCE(SUM(corridas), 0) FROM v_an_programacion)
# MAGIC   UNION ALL
# MAGIC   SELECT 4, 'v_an_banda_filas tiene una fila por proceso, entorno y paso con filas',
# MAGIC          (SELECT count(*) FROM (SELECT DISTINCT environment, project_name, step_name FROM v_an_pasos
# MAGIC                                 WHERE status_paso = 'EXITOSO' AND filas IS NOT NULL)),
# MAGIC          (SELECT count(*) FROM v_an_banda_filas)
# MAGIC ),
# MAGIC r AS (
# MAGIC   SELECT n, chequeo, esperado, obtenido, IF(esperado = obtenido, 'OK', 'ERROR') AS estado FROM c
# MAGIC )
# MAGIC SELECT chequeo, esperado, obtenido, estado
# MAGIC FROM r
# MAGIC WHERE assert_true(estado = 'OK', concat('Chequeo fallido: ', chequeo)) IS NULL
# MAGIC ORDER BY n

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Muestra la última corrida de cada proceso y entorno (la más reciente primero)
# MAGIC SELECT * FROM gold_ultima_corrida ORDER BY inicio_lima DESC

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Muestra las fechas de referencia: hoy_lima debe ser la fecha de hoy según tu reloj en Lima, aunque ya sea otro día en UTC
# MAGIC SELECT * FROM v_fechas_lima

# COMMAND ----------

# MAGIC %sql
# MAGIC -- Ejemplo de la pregunta original: corridas del 20 de enero de 2026 en hora de Lima (hay filas si cargaste los datos DEMO)
# MAGIC SELECT * FROM gold_ejecuciones_proceso WHERE fecha_lima = DATE'2026-01-20' ORDER BY project_name
