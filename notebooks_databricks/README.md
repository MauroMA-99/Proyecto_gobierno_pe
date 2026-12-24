# notebooks_databricks

> **Flujo de logs (el que está en uso):** carpeta `logs/`. El scraper escribe en `workspace.logs` (capa Bronze) y un Job de Databricks
> ejecuta `logs/11_silver_logs` y luego `logs/12_gold_logs`; el agente de Genie (`logs/13_agente.md`) consulta la capa Gold. Cómo se
> dispara solo al terminar el scraper: ver la sección **Job de logs** al final de este archivo. La tabla de abajo es el plan del
> flujo de datos de gasto, que está en pausa.

> **Qué abarca el proyecto y qué preguntas responde el agente:** `ALCANCE.md`.

Notebooks del proceso medallion (capa Bronze → capa Silver → capa Gold) en Databricks Free Edition. Esta carpeta se
sincroniza con una carpeta Git del workspace. Cada notebook corre completo, es independiente y es idempotente
(volver a ejecutarlo no duplica datos).

## Orden de ejecución

| # | Notebook | Qué hace | Necesita antes | Estado |
|---|---|---|---|---|
| 00 | `00_preparacion` | Crea el esquema `workspace.desastres` y el Volume `landing` | nada | **hecho** (fase 1) |
| 01 | `01_bronze_fen` | Auto Loader del CSV de FEN → `bronze_fen` | 00 y una extracción subida | pendiente (fase 2) |
| 02 | `02_bronze_fondes` | Igual, hacia `bronze_fondes` | 00 y una extracción subida | pendiente (fase 2) |
| 03 | `03_bronze_fondes_consolidada` | Igual, hacia `bronze_fondes_consolidada` | 00 y una extracción subida | pendiente (fase 2) |
| 04 | `04_silver_gasto_desastres` | Limpia y une FEN y FONDES detalle; cuarentena de filas inválidas | 01, 02 | pendiente (fase 3) |
| 05 | `05_silver_fondes_consolidada` | Limpia la consolidada | 03 | pendiente (fase 3) |
| 06 | `06_gold_ejecucion` | Gold de ejecución por departamento, entidad, decreto, tipo de gasto y concentración | 04, 05 | pendiente (fase 4) |
| 07 | `07_gold_avance_y_reconciliacion` | Avance entre extracciones (LAG) y reconciliación detalle vs consolidada | 04, 05 | pendiente (fase 4) |
| 08 | `08_gold_logs` | `gold_ejecuciones_proceso` y `dim_proceso` desde `workspace.logs` | solo `workspace.logs` | pendiente (fase 4) |
| 09 | `09_exploracion` | Consultas para revisar resultados (no es tarea de un Job) | lo que quieras revisar | pendiente (fase 4) |

Los tres bronze no dependen entre sí. El 08 no depende de silver. La orquestación como Job (fase 5) todavía
no está implementada.

## Cómo llegan los datos al Volume

> **Flujo de datos de gasto: en pausa.** Por ahora se trabaja solo el flujo de logs (carpeta `logs/`). La subida al
> Volume está desactivada por defecto en el scraper; se activa con `--subir`.

El scraper (`scraper_desastres_2026.py`, en tu PC) deja cada corrida en `landing/<dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv`
y, con `--subir`, la sube al Volume con la misma estructura:

```
/Volumes/workspace/desastres/landing/<dataset>/<AAAA-MM-DD_HHMMSS>/archivo.csv
```

`<dataset>` es `fen`, `fondes` o `fondes_consolidada`. La carpeta con fecha y hora es una **extracción**: una foto
completa del estado de ese momento. Cada corrida crea una nueva, y así se puede medir cuánto avanza la ejecución
entre una y otra.

Si la subida automática no funciona, ejecuta el scraper sin `--subir` y sube a mano los CSV desde la interfaz
(Catalog → `workspace` → `desastres` → `landing`): crea las carpetas `<dataset>/<AAAA-MM-DD_HHMMSS>` con los mismos
nombres que en `landing/` y sube allí los `.csv` (los `.sha256` no hacen falta).

## Job de logs: capa Bronze → capa Silver → capa Gold al terminar el scraper

```
python scraper_desastres_2026.py
   └─ escribe la corrida en workspace.logs.log_principal y log_detalle    (capa Bronze)
   └─ al terminar, dispara el Job "actualizar_logs" de Databricks
         tarea 1: logs/11_silver_logs  → workspace.logs_silver            (capa Silver)
         tarea 2: logs/12_gold_logs    → workspace.logs_gold   (depende de 1)  (capa Gold)
```
El gatillador es `logs/scripts/actualizar_logs.py`. El scraper lo llama después de cerrar la corrida (con sus logs ya escritos) y
no espera a que el Job termine. Si falla, imprime el motivo y el scraper termina igual: nunca cambia su resultado. Tampoco se dispara
si la corrida quedó en `log_pendientes/` por falta de conexión: se reenvía y se actualiza en la siguiente ejecución.

### Crear el Job (una sola vez, desde la interfaz)
1. En la barra lateral, **Jobs & Pipelines** → **Create** → **Job**.
2. Haz clic en el mosaico **Notebook**. **Task name**: `silver_logs`. En **Path** elige `11_silver_logs` (de la carpeta Git o del
   workspace). Compute: serverless, que es lo predeterminado y lo único que permite Free Edition. **Save task**.
3. Agrega una segunda tarea de tipo Notebook: **Task name** `gold_logs`, **Path** `12_gold_logs` y, en **Depends on**, `silver_logs`.
   Los dos notebooks traen valores por defecto en sus widgets (`workspace`, `logs`, `logs_silver`, `logs_gold`): el Job no necesita
   parámetros.
4. Ponle nombre al Job (`actualizar_logs`). En **Advanced settings** deja el máximo de ejecuciones concurrentes en 1 (valor
   predeterminado) y la cola (**Queue**) activada: si el scraper corre dos veces seguidas, la segunda ejecución espera en cola.
5. Pruébalo con **Run now**: debe terminar bien las dos tareas.
6. Copia el número del Job (el tramo de dígitos de la URL, `.../jobs/<número>`, que también sale como **Job ID** en **Job details**)
   y agrégalo al `.env` de la raíz del proyecto, sin comillas:
   ```
   DATABRICKS_JOB_ID=123456789
   ```
7. Desde ese momento, cada `python scraper_desastres_2026.py` termina con el mensaje
   `Actualización de las capas Silver y Gold iniciada en Databricks (job ..., ejecución ...)` y un enlace al seguimiento.

También se puede disparar a mano: `python notebooks_databricks/logs/scripts/actualizar_logs.py` (con `--esperar` espera el resultado), y
desactivar en una corrida concreta con `python scraper_desastres_2026.py --sin-actualizar`.

### Qué esperar y qué verificar (Free Edition)
- **Tareas concurrentes:** la documentación de limitaciones dice "Max of 5 concurrent job tasks per account". Este Job tiene dos tareas
  encadenadas, así que cabe. La misma página no indica un máximo de Jobs ni qué tipos de trigger se permiten (**VERIFICAR**).
- **Solo serverless:** "Free Edition users only have access to serverless compute resources". Los dos notebooks corren en serverless.
- **Cuota diaria:** cada disparo consume cómputo serverless (dos notebooks). Si se excede la cuota, el cómputo queda apagado el resto
  del día y el Job no corre; en ese caso las capas Silver y Gold se actualizan al día siguiente (ejecutando `actualizar_logs.py` o el Job).
- **API de Jobs con token personal desde tu PC: comprobado el 2026-12-05.** La documentación no lo dice, pero Free Edition sí la
  permite: `actualizar_logs.py --esperar` disparó el Job y terminó en `TERMINATED / SUCCESS`. Si algún día responde 403, el mensaje lo
  indica; la alternativa es programar el Job en Databricks (en el Job, **Schedules & Triggers**, una vez al día) y dejar
  `DATABRICKS_JOB_ID` sin definir.
- **Un solo Job a la vez:** no encontré esa restricción en la documentación. Si tu workspace no te deja crear otro Job, reutiliza este
  mismo para todo lo de logs; las ejecuciones simultáneas se encolan.

Documentación: [Limitaciones de Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations),
[Configurar un Job](https://docs.databricks.com/aws/en/jobs/configure-job),
[Serverless para Jobs](https://docs.databricks.com/aws/en/jobs/run-serverless-jobs),
[API: ejecutar un Job (run-now)](https://docs.databricks.com/api/workspace/jobs/runnow) y
[API: consultar una ejecución (runs/get)](https://docs.databricks.com/api/workspace/jobs/getrun).
