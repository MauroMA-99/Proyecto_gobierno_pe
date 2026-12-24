-- Se ejecuta una vez (probar_conexion.py lo hace por ti). Las tablas viven en Databricks.
CREATE SCHEMA IF NOT EXISTS workspace.logs;

CREATE TABLE IF NOT EXISTS workspace.logs.log_principal (
  run_id        STRING    COMMENT 'UUID de la corrida (llave)',
  project_name  STRING    COMMENT 'Nombre del proyecto que se ejecutó',
  environment   STRING    COMMENT 'DEV o PROD en corridas reales; DEMO = datos de demostración (se pueden borrar)',
  status        STRING    COMMENT 'INICIADO, EXITOSO, FALLIDO, INTERRUMPIDO o ABANDONADO',
  start_time    TIMESTAMP COMMENT 'Inicio de la corrida (UTC)',
  end_time      TIMESTAMP COMMENT 'Fin de la corrida (UTC); NULL mientras está INICIADO',
  duration_ms   BIGINT    COMMENT 'Duración total en milisegundos',
  rows_total    BIGINT    COMMENT 'Filas escritas por los pasos WRITE exitosos',
  bytes_total   BIGINT    COMMENT 'Bytes descargados por los pasos DOWNLOAD exitosos',
  steps_total   INT       COMMENT 'Cantidad de pasos ejecutados',
  steps_failed  INT       COMMENT 'Cantidad de pasos que fallaron',
  executed_by   STRING    COMMENT 'Usuario del sistema operativo que lo ejecutó',
  host_name     STRING    COMMENT 'Equipo desde donde se ejecutó',
  parametros    STRING    COMMENT 'Parámetros de la corrida en JSON',
  error_message STRING    COMMENT 'Mensaje de error si falló',
  log_path      STRING    COMMENT 'Ruta del archivo de log local, si existe'
) COMMENT 'Una fila por corrida de cada proyecto on-premise';

CREATE TABLE IF NOT EXISTS workspace.logs.log_detalle (
  run_id        STRING    COMMENT 'Corrida a la que pertenece (log_principal.run_id)',
  step_order    INT       COMMENT 'Orden del paso dentro de la corrida',
  step_name     STRING    COMMENT 'Nombre del paso',
  target_name   STRING    COMMENT 'URL, archivo o tabla sobre la que actúa',
  target_type   STRING    COMMENT 'URL, ARCHIVO_CSV, TABLA...',
  action_type   STRING    COMMENT 'CHECK, DOWNLOAD, VALIDATE, WRITE...',
  rows_affected BIGINT    COMMENT 'Filas procesadas por el paso',
  bytes         BIGINT    COMMENT 'Bytes procesados por el paso',
  retries       INT       COMMENT 'Reintentos usados',
  status        STRING    COMMENT 'EXITOSO, FALLIDO o INTERRUMPIDO',
  error_message STRING    COMMENT 'Mensaje de error si falló',
  start_time    TIMESTAMP COMMENT 'Inicio del paso (UTC)',
  end_time      TIMESTAMP COMMENT 'Fin del paso (UTC)',
  duration_ms   BIGINT    COMMENT 'Duración del paso en milisegundos',
  log_path      STRING    COMMENT 'Ruta de log del paso, si existe'
) COMMENT 'Una fila por paso de cada corrida';
