-- Equivalente de crear_tablas.sql para SQLite. Solo para pruebas locales (LOG_BACKEND=sqlite):
-- pipeline_logger.py lo ejecuta en cada conexión. Las columnas son las mismas que en Databricks.
CREATE TABLE IF NOT EXISTS log_principal (
  run_id        TEXT,
  project_name  TEXT,
  environment   TEXT,
  status        TEXT,
  start_time    TEXT,
  end_time      TEXT,
  duration_ms   INTEGER,
  rows_total    INTEGER,
  bytes_total   INTEGER,
  steps_total   INTEGER,
  steps_failed  INTEGER,
  executed_by   TEXT,
  host_name     TEXT,
  parametros    TEXT,
  error_message TEXT,
  log_path      TEXT
);

CREATE TABLE IF NOT EXISTS log_detalle (
  run_id        TEXT,
  step_order    INTEGER,
  step_name     TEXT,
  target_name   TEXT,
  target_type   TEXT,
  action_type   TEXT,
  rows_affected INTEGER,
  bytes         INTEGER,
  retries       INTEGER,
  status        TEXT,
  error_message TEXT,
  start_time    TEXT,
  end_time      TEXT,
  duration_ms   INTEGER,
  log_path      TEXT
);
