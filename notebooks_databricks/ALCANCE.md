# Alcance del proyecto: lo construido

Proyecto integrador de ingeniería de datos y GenAI sobre **Databricks Free Edition**. Lo que está terminado y funcionando es el
**pipeline de monitoreo de procesos**: un scraper en la PC que registra todo lo que hace, tres capas en Databricks que refinan ese
registro, un Job que las actualiza solo y un agente de Genie al que se le pregunta en español.

---

## 1. El flujo, de punta a punta

```
TU PC                                          DATABRICKS
scraper_desastres_2026.py
  │  descarga los CSV del MEF
  ├─► landing/<dataset>/<AAAA-MM-DD_HHMMSS>/*.csv    (con --subir, también al Volume)
  │
  └─► pipeline_logger.py ───────────────────►  workspace.logs            ← capa Bronze
         una fila por corrida y por paso        log_principal
         sin conexión: log_pendientes/*.json    log_detalle
                                                      │
      al terminar: actualizar_logs.py ──API──►  Job "actualizar_logs"
                                                      │
                                       11_silver_logs  │  workspace.logs_silver   ← capa Silver
                                                      │
                                       12_gold_logs    │  workspace.logs_gold     ← capa Gold
                                                      ▼
                                                Agente de Genie
                                                  preguntas en español
```

**En palabras:** el scraper descarga un archivo y, mientras lo hace, anota cada paso (verificar la fuente, descargar, validar el CSV,
escribir en landing) en dos tablas de Databricks. Al cerrar la corrida le pide a Databricks, por API, que ejecute un Job de dos tareas:
la primera limpia esos logs crudos, la segunda calcula las tablas y vistas de análisis. El agente lee solo la capa Gold, así que las
respuestas ya están calculadas antes de que alguien pregunte.

El scraper **no espera** a que el Job termine, y si el disparo falla lo informa y sigue: el registro nunca cambia el resultado del
scraper.

## 2. Las piezas

| Archivo | Dónde corre | Qué hace |
|---|---|---|
| `scraper_desastres_2026.py` | PC | descarga los CSV del MEF a `landing/`, registra la corrida y dispara el Job |
| `pipeline_logger.py` | PC | escribe `log_principal` y `log_detalle`; si no hay conexión guarda en `log_pendientes/` y reenvía en la siguiente corrida |
| `logs/scripts/actualizar_logs.py` | PC | dispara el Job por API (`POST /api/2.2/jobs/run-now`); con `--esperar` sigue la ejecución |
| `logs/scripts/sembrar_historial.py` | PC | siembra y borra el historial simulado |
| `logs/scripts/escenarios_demo.py` | PC | define los procesos y los problemas de ese historial |
| `logs/11_silver_logs.py` | Databricks | capa Silver de los logs |
| `logs/12_gold_logs.py` | Databricks | capa Gold: 3 tablas y 7 vistas |
| `logs/13_agente.md` | — | guía para crear y configurar el agente de Genie |
| Job `actualizar_logs` | Databricks | tarea `silver_logs` → tarea `gold_logs` (encadenadas, serverless, cola activada) |

Credenciales: `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN` y `DATABRICKS_JOB_ID` viven solo en el `.env` de la raíz,
nunca en el código.

## 3. Las tres capas

| Esquema | Contenido | Regla de la capa |
|---|---|---|
| `workspace.logs` | `log_principal` (una fila por corrida), `log_detalle` (una fila por paso) | tal cual se registró, sin tocar |
| `workspace.logs_silver` | `silver_log_corridas` (con `fecha_lima` y `duracion_seg`), `silver_log_pasos` (cada paso unido a su corrida) | limpio y usable, mismo grano |
| `workspace.logs_gold` | 3 tablas: `gold_ejecuciones_proceso`, `gold_ultima_corrida`, `gold_pasos_lentos`<br>7 vistas: `v_fechas_lima` y las 6 de análisis | agregado, con las reglas del negocio ya resueltas |

Las seis vistas de análisis:

| Vista | Una fila por | Qué calcula |
|---|---|---|
| `v_an_corridas` | corrida | programada o a mano, período, paso culpable, familia del error, horas abierta |
| `v_an_pasos` | paso | duración contra su mediana, segundos por millar de filas, alerta de volumen, éxito silencioso |
| `v_an_entrega` | proceso y día | si se entregó, atraso del arranque, si completó sus pasos |
| `v_an_programacion` | proceso y equipo | horarios que se repiten, corridas programadas y a mano, semáforo |
| `v_an_solapamientos` | par de procesos | veces que se pisaron, tiempo máximo, si fue en la misma máquina |
| `v_an_banda_filas` | proceso y paso | banda normal de filas (promedio ± 2 desviaciones) |

`v_fechas_lima` es auxiliar: devuelve hoy, ayer, el inicio de semana y el inicio de mes **en hora de Lima**, para que el agente no los
calcule por su cuenta.

## 4. Decisiones que sostienen el diseño

- **Hora de Lima en todo.** Databricks trabaja en UTC: desde las 19:00 de Lima, `current_date()` ya devuelve el día siguiente. Todo se
  agrupa por `fecha_lima`, calculada en la capa Silver.
- **Las reglas van en SQL, no en el prompt.** "Entregado" significa corrida exitosa **con** el paso `Envio del correo`; "banda normal"
  es promedio ± 2 desviaciones; "éxito silencioso" es terminar bien con 0 filas donde se esperaban datos. Cada una es una columna de
  una vista. Cuando una regla se deja escrita solo como instrucción, el modelo inventa su propia fórmula.
- **El significado va en el `COMMENT` de la columna.** Genie los lee; ahí se le dice cuándo usar cada columna y qué no hacer con ella.
- **El registro nunca tumba al scraper.** Cualquier fallo de logging o de disparo se imprime y la descarga sigue su curso.
- **Semántica fija de los logs:** `rows_total` cuenta filas de los pasos `WRITE` y `bytes_total` bytes de los pasos `DOWNLOAD`.
- **Idempotencia.** Cada notebook recrea sus tablas y vistas completas, y valida al final que no se pierdan ni se dupliquen filas; si un
  chequeo falla, el notebook se detiene con el nombre del chequeo.
- **Todo serverless**, que es lo único que ofrece Free Edition.

## 5. El historial simulado

Las corridas reales son pocas y casi todas salen bien, así que no hay nada que analizar. `sembrar_historial.py` crea **593 corridas y
1.537 pasos** con problemas de verdad: un proceso que nadie programó, dos que se pisan en la misma máquina, uno que quedó colgado, un
paso que termina bien pero vacío, un reporte que no se entregó, un respaldo que se degrada, reintentos del mismo período.

Van marcadas con `parametros.sembrado` para poder borrarlas sin tocar las corridas reales, y con `environment = 'PROD'` para que el
análisis se lea como monitoreo real. Solo un bloque de enero queda como `DEMO`. Las fechas son relativas al día de la carga.

## 6. El agente de Genie

Un solo agente, **Monitoreo de procesos**: siete fuentes de la capa Gold, ocho preguntas de ejemplo con su SQL y ocho benchmarks que
se vuelven a correr cada vez que se cambia una vista, un ejemplo o una instrucción. Responde tanto preguntas directas sobre corridas
y pasos como el análisis de programación, entrega, fallas, solapamientos y volumen. Por defecto excluye las corridas `DEMO`.

### Qué preguntas aguanta

**Programación: qué está programado y qué se lanza a mano**
- ¿Qué está programado y qué se corre a mano?
- ¿Qué procesos no están programados en ninguna máquina?
- ¿Cuántas veces se lanzó a mano `reporte_actividad` desde PC-SOPORTE?
- ¿A qué hora suele arrancar `carga_presupuesto`?

**Estado general**
- ¿Cómo está cada proceso? (semáforo)
- ¿Hay algún proceso que haya dejado de correr?
- ¿Cuál es el proceso que más problemas me está dando este mes?
- ¿En qué estado quedó la última corrida de `sync_catalogo`?

**Fallas**
- Muéstrame la línea de tiempo de fallas de los últimos 60 días.
- ¿Cuántas corridas fallaron esta semana?
- ¿En qué paso fallaron?
- ¿Cuántas corridas de `carga_presupuesto` fallaron el 27 de noviembre?
- ¿Hay corridas que quedaron colgadas o abandonadas?
- ¿Hubo reintentos del mismo período?

**Entrega**
- ¿Qué días no se entregó el reporte de `carga_presupuesto`?
- ¿Se entregó el reporte el 24 de noviembre?
- ¿El reporte llegó tarde alguna vez la semana pasada?

**Tiempo**
- ¿Dónde se va el tiempo en `carga_presupuesto`?
- ¿Cuál es el paso más lento de `respaldo_nocturno`?
- ¿Qué paso de `sp_transforma` se está volviendo más lento?
- ¿Cuánto demoró `scraper_desastres_2026` ayer?

**Volumen de datos**
- ¿El volumen de `carga_presupuesto` tiene sentido? Muéstrame la curva por mes.
- ¿Cuál es la banda normal de filas de cada paso?
- ¿Cuántas filas suele traer el paso `Resumen por entidad`?
- ¿Qué paso terminó bien pero sin filas?

**Secuencia del día**
- Muéstrame la cadena de procesos de ayer.
- ¿Qué proceso corrió primero el 28 de noviembre en SRV-BI?
- ¿Hubo procesos que se solaparon?
- ¿Qué pasó anoche en SRV-BI?

### Quince más, para probarlo

Preguntas sueltas que cruzan varias vistas. Al lado, de dónde sale la respuesta.

1. ¿Qué día de la semana se concentran las fallas? — `dia_semana` de `v_an_corridas`
2. ¿A qué hora del día falla más? — `hora`
3. ¿Cuál es el tipo de error más común este mes? — `familia_error`
4. ¿Qué corridas llevan más de 12 horas abiertas? — `horas_abierta`
5. ¿Qué proceso lleva más días sin correr? — `dias_sin_correr` de `v_an_programacion`
6. ¿Hay procesos que corran en más de una máquina? — `project_name` + `host_name`
7. ¿Qué procesos corren en servidores y cuáles en estaciones de trabajo? — `tipo_equipo`
8. ¿Cuántas corridas se omitieron por ser día no laborable? — `omitido`
9. ¿Hasta qué paso avanzó la última corrida fallida de `carga_presupuesto`? — `pasos_ok` y `paso_culpable`
10. ¿Qué período procesó cada corrida de `carga_presupuesto` en noviembre? — `periodo_anio` y `periodo_mes`
11. ¿Cuántas filas escribió en total `carga_presupuesto` ayer? — `rows_total`
12. ¿La corrida automática arrancó tarde ayer? — el atraso del primer arranque, en `v_an_entrega`
13. ¿Qué pasos tardaron más de una vez y media su propia mediana? — `paso_lento` de `v_an_pasos`
14. ¿Cuántos segundos tarda por cada mil filas el paso `Resumen por entidad`? — `seg_por_millar`
15. ¿Qué par de procesos se pisó más veces y por cuánto tiempo? — `v_an_solapamientos`

### Qué no responde

- **Por qué** falló algo. Dice qué paso falló y de qué familia es el error; la causa no está en los logs.
- **Entregas de procesos no declarados.** La regla de entrega está escrita para `carga_presupuesto` y `scraper_desastres_2026`; para
  vigilar otro hay que agregar una línea en `v_an_entrega` y volver a ejecutar `12_gold_logs`.
- **Predicciones.** Describe lo que ya pasó, no estima lo que va a pasar.
- Fechas donde no hubo corridas: responde que no hay datos, no un cero inventado.

## 7. Estado

| Parte | Estado |
|---|---|
| Scraper, registro de logs y reenvío sin conexión | funcionando |
| Capa Silver y capa Gold de los logs | ejecutadas y validadas |
| Job `actualizar_logs` disparado por API desde la PC | comprobado el 2026-12-05 (`TERMINATED / SUCCESS`) |
| Agente de monitoreo con 7 fuentes, 8 ejemplos y 8 benchmarks | los 8 benchmarks en verde |
| Historial simulado de 593 corridas | cargado |

Fuera del alcance por decisión: Lakeflow y DLT (todo en notebooks), Auto Loader (se leen las tablas Delta), cómputo clásico (Free
Edition solo da serverless) y el tablero de Streamlit (el agente responde esas preguntas en texto).
