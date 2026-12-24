# 13 · Agente Genie sobre los logs

Guía para crear un agente de Genie que responda preguntas sobre las corridas de los procesos, por ejemplo:
*"¿Cuánto demoró `scraper_gasto_mef` el 20 de enero de 2026?"*. Se apoya en las tablas de oro que crea `12_gold_logs`.

> **Para el análisis completo** (programado o a mano, entrega, fallas, solapamientos, volumen, tiempo por paso y cadena diaria), sigue la
> **[sección 8](#8-paso-a-paso-del-log-a-tus-gráficas)**: son los pasos en orden, con el SQL, el segundo agente y el tablero.

> **Nombre.** La documentación actual llama **Genie Agents** a lo que antes se llamaba *Genie Spaces* (espacios de Genie).
> En tu menú puede aparecer con cualquiera de los dos nombres. **VERIFICAR** el nombre y la ubicación de los botones en tu workspace.

> **Nombres de las pestañas.** En esta guía, y en la documentación de Databricks, los menús se llaman *Configure > Settings*, *Data*, *Text* y
> *Examples*. En el panel **Configure** de Free Edition las pestañas se ven así: **About** (= Settings: descripción y *Common questions*),
> **Sources** (= Data: tablas y vistas), **Instructions** (= Text: el bloque de instrucciones) y **Examples**. Usa la equivalencia que
> corresponda donde la guía diga una u otra.

## 0. Antes de empezar

| Requisito | Cómo comprobarlo |
|---|---|
| Ejecutaste `11_silver_logs` y `12_gold_logs` sin errores | Existen las tres tablas de `workspace.logs_gold` en **Catalog** |
| Los datos están en Unity Catalog | Ya lo están: `workspace.logs_gold.*` |
| Un SQL warehouse **pro o serverless** y permiso `CAN USE` sobre él | Free Edition trae un solo warehouse 2X-Small. **VERIFICAR** que sea serverless y que Genie lo acepte como warehouse por defecto |
| `SELECT` sobre las tablas | Eres el dueño de `workspace`, así que lo tienes |
| Las funciones de IA de socios (*Partner-powered AI features*) activadas en el workspace | Tu nombre de usuario (arriba a la derecha) > **Settings** > **Workspace admin** > pestaña **Advanced** > **Partner-powered AI features**. Si está activa, el interruptor aparece bloqueado. Viene activa por defecto salvo en workspaces con perfil de cumplimiento (CSP). **VERIFICAR** en tu Free Edition. Si estuviera apagada, se puede encender desde esa pantalla (la UI ya no permite apagarla) |

**VERIFICAR (disponibilidad en Free Edition).** La página de qué incluye Free Edition menciona Genie, pero la página de
limitaciones no lo trata. Si en tu workspace no aparece **Genie** (o **Genie Agents**) en la barra lateral, no se puede
crear el agente por esta vía: avísame y planteamos la alternativa con funciones de Unity Catalog (que también habría que verificar).

## 1. Crear el agente

1. En la barra lateral, haz clic en **Genie Agents** (o **Genie**).
2. Haz clic en **New** (arriba a la derecha).
3. Elige las fuentes de datos y haz clic en **Create**. Agrega estas tablas de `workspace.logs_gold`:
   - `gold_ejecuciones_proceso`
   - `gold_ultima_corrida`
   - `gold_pasos_lentos`
   - `v_fechas_lima` (vista de una fila con las fechas de hoy, ayer, inicio de semana e inicio de mes en hora de Lima; la crea
     `12_gold_logs`). **Es necesaria**: el agente la usa para resolver "hoy", "ayer" y "esta semana" sin depender de la fecha UTC.
4. *(Recomendado, opcional)* Agrega también `workspace.logs_silver.silver_log_corridas` y `silver_log_pasos`. Con solo las tres tablas
   de oro el agente **no** puede decir cuál fue la duración de cada corrida de un día con varias corridas, ni en qué paso
   falló una corrida, ni listar las abandonadas (ver la tabla de la sección 5). La documentación recomienda cinco tablas o menos.
5. Al crearlo, Genie Code propone descripciones de tablas y consultas de ejemplo. **Revísalas**: acepta solo las que tú
   escribirías y rechaza cualquiera que filtre por `start_time` o `end_time` (el día debe filtrarse con `fecha_lima`).
   Las tablas ya traen comentarios en español en cada columna, y Genie los usa.

## 2. Configuración general

En **Configure > Settings**:

| Campo | Valor sugerido |
|---|---|
| Title | Corridas de procesos on-premise |
| Description | Responde sobre cuándo se ejecutaron los procesos del proyecto (scrapers), cuánto demoraron, si fallaron y qué pasos tardan más. Las fechas están en hora de Lima. |
| Default warehouse | el SQL warehouse de tu workspace |
| Common questions | las preguntas de la sección 4 |

## 3. Instrucciones del agente

Ve a **Configure > Text** y pega este bloque completo. Todo el bloque cuenta como una sola instrucción (el límite es 100).

```text
Responde siempre en español. Eres un asistente sobre las corridas de procesos on-premise registradas en Databricks.

1. FECHAS EN HORA DE LIMA. Las fechas que da el usuario están en hora de Lima (UTC-5). Para filtrar por día usa SIEMPRE la columna fecha_lima. Nunca filtres por start_time ni end_time: están en UTC y una corrida a las 21:58 de Lima ya es del día siguiente en UTC.
2. HOY, AYER, SEMANA, MES. NUNCA calcules fechas con current_date(), current_timestamp(), now() ni from_utc_timestamp: dan la fecha UTC y de noche (desde las 19:00 en Lima) ya es la del día siguiente. Para resolver hoy, ayer, esta semana o este mes usa SIEMPRE la vista v_fechas_lima, que tiene una sola fila con hoy_lima, ayer_lima, inicio_semana_lima (los últimos 7 días contando hoy) e inicio_mes_lima. Ejemplo: FROM gold_ejecuciones_proceso e CROSS JOIN v_fechas_lima f WHERE e.fecha_lima = f.ayer_lima. Di en la respuesta la fecha concreta que usaste. Esa fecha debe salir de v_fechas_lima: si la consulta no devolvió filas, consulta SELECT * FROM v_fechas_lima y usa ese valor. Nunca deduzcas la fecha por tu cuenta ni con tu propio calendario.
3. DURACIONES. Las columnas terminadas en _seg están en segundos. Responde en segundos y, si pasan de 120 segundos, agrega los minutos con un decimal, por ejemplo "830,5 s (13,8 min)". Nunca respondas en milisegundos.
4. SI NO HAY DATOS, DILO. Si la consulta no devuelve filas, responde claramente que no hubo corridas de ese proceso ese día (o que no hay datos). No inventes cifras, fechas ni procesos.
5. PROCESO QUE NO EXISTE. Si el nombre no coincide con ningún project_name, di que no existe y muestra los procesos disponibles con SELECT DISTINCT project_name FROM gold_ultima_corrida. Si solo cambia mayúsculas, comillas, guiones o espacios, usa el proceso existente y dilo.
6. VARIAS CORRIDAS EN UN DÍA. Una fila de gold_ejecuciones_proceso resume todas las corridas de ese día. Si corridas es mayor que 1, aclara que la duración es un promedio y un máximo, no la de una sola corrida. El promedio incluye las corridas fallidas.
7. ENTORNO. environment puede ser DEV, PROD o DEMO (datos de demostración). Si el usuario no pide un entorno, no filtres, pero indica el entorno de cada resultado y presenta por separado las filas DEMO y las reales.
8. ESTADOS. EXITOSO y FALLIDO son corridas cerradas. INTERRUMPIDO fue detenida a mano. ABANDONADO no llegó a cerrar su registro. INICIADO sigue en curso o quedó sin cerrar. Las corridas ABANDONADO e INICIADO no tienen duración.
9. PREGUNTAS INCOMPLETAS. Si piden una duración sin decir de qué proceso hablan y hay más de uno, pregunta de cuál.
10. PREGUNTAS EN SINGULAR. Si la pregunta pide un solo elemento ("el paso más lento", "la corrida más larga", "la última corrida del proceso X"), responde solo con esa fila (ORDER BY ... LIMIT 1). Si dice "cada" o pide varios, devuelve todas las filas que correspondan.
11. NO PROMEDIES PROMEDIOS. Las columnas duracion_prom_seg ya son promedios por grupo. Nunca uses AVG() sobre ellas ni agrupes por step_name para "el paso más lento": en gold_pasos_lentos cada fila ya es un proceso, entorno y paso, así que responde con la fila de mayor duracion_prom_seg. Si el usuario pide combinar procesos, usa el promedio ponderado SUM(duracion_prom_seg * ejecuciones) / SUM(ejecuciones) y aclara que es un cálculo combinado.
```

Consejos de la documentación: usa pocas instrucciones de texto y que no contradigan a las consultas de ejemplo; lo que aplica
solo a ciertas preguntas va mejor en una consulta de ejemplo o en el comentario de la tabla.

## 4. Preguntas de ejemplo y consultas esperadas

Agrega las preguntas en **Configure > Settings > Common questions**. Para las consultas de ejemplo ve a **Configure > Examples**,
agrega una consulta y usa como título la pregunta tal como la haría un usuario. Cada consulta cuenta como una instrucción.

Los resultados indicados son los que debes obtener con los datos DEMO que sembró `sembrar_historial.py`.

> **Datos DEMO ampliados.** El sembrador ahora carga además procesos simulados con `environment = 'PROD'`. El bloque de enero no cambió, así que **P1 y P6 siguen
> igual**. Los resultados numéricos de **P2, P4 y P8** que aparecen abajo eran de la siembra anterior y **ya no valen**: las filas y valores son
> otros. Los benchmarks siguen sirviendo porque comparan contra el SQL, pero quita de sus *Evaluation note* cualquier cifra o nombre de paso
> fijo. Las respuestas esperadas de los datos nuevos se ven con `sembrar_historial.py --simular`.

**P1. ¿Cuánto demoró `scraper_gasto_mef` el 20 de enero de 2026?** *(la pregunta original)*
```sql
SELECT project_name, environment, fecha_lima, corridas, exitosas, fallidas, duracion_prom_seg, duracion_max_seg
FROM workspace.logs_gold.gold_ejecuciones_proceso
WHERE project_name = 'scraper_gasto_mef' AND fecha_lima = DATE'2026-01-20'
```
Resultado esperado: una fila DEMO con 2 corridas exitosas, promedio ≈ 439 s y máximo ≈ 830,5 s (13,8 min). Una de las dos corridas
empezó a las 21:58 de Lima, que en UTC ya es el 21: por eso la pregunta debe resolverse con `fecha_lima`.

**P2. ¿Cuál fue la última corrida de cada proceso y cómo terminó?**
```sql
SELECT project_name, environment, status, inicio_lima, duracion_seg
FROM workspace.logs_gold.gold_ultima_corrida
ORDER BY project_name, environment
```
Para el benchmark agrega en **Evaluation note**: *"Debe listar, para cada proceso y entorno, cómo terminó la última corrida (estado), cuándo corrió y cuánto duró. Columnas adicionales o con otro nombre no importan."*
Resultado esperado: 5 filas (`scraper_gasto_mef` en DEMO y en DEV, `scraper_transferencias_mef` en DEMO, `scraper_desastres_2026` y `prueba_conexion` en DEV).

**P3. ¿Cuántas corridas fallaron esta semana?**
```sql
SELECT SUM(e.fallidas) AS corridas_fallidas
FROM workspace.logs_gold.gold_ejecuciones_proceso e
CROSS JOIN workspace.logs_gold.v_fechas_lima f
WHERE e.fecha_lima BETWEEN f.inicio_semana_lima AND f.hoy_lima
```
La pregunta pide un número, así que el SQL devuelve solo el total. La respuesta debe decir qué rango de fechas usó. Si quieres probar el
desglose, agrega otro benchmark con la pregunta "¿Cuántas corridas fallaron esta semana por proceso?" y esta consulta con
`SELECT project_name, environment, SUM(fallidas) AS corridas_fallidas ... GROUP BY project_name, environment HAVING SUM(fallidas) > 0`.

**P4. ¿Cuál es el paso que más tiempo consume en promedio?**
```sql
SELECT project_name, environment, step_name, duracion_prom_seg, duracion_max_seg, ejecuciones
FROM workspace.logs_gold.gold_pasos_lentos
ORDER BY duracion_prom_seg DESC
LIMIT 1
```
La pregunta es singular ("**el** paso"), así que la referencia es una sola fila: el paso más lento de toda la tabla. Con los datos actuales es la
Descarga de `scraper_gasto_mef` (DEMO), unos 77,9 s. Agrega en **Evaluation note**: *"La respuesta correcta es el paso con la mayor duración
promedio de toda la tabla. Mencionar otros pasos o columnas adicionales no importa."*

**Errores típicos de Genie en P4.** (1) Devolver 10 filas con `LIMIT 10` (lo corrige la instrucción 10). (2) Agrupar por `step_name` y aplicar
`AVG(duracion_prom_seg)`: mezcla procesos y **promedia promedios sin ponderar**. Con los datos de ejemplo contestó "Transformacion, 54,47 s", cuando
el promedio ponderado de "Descarga" es ≈ 57 s (77,87 × 33 + 34,55 × 10 + 5,68 × 9, dividido entre 52) y la fila más lenta es la Descarga de
`scraper_gasto_mef` (DEMO), 77,87 s. Se corrige con la instrucción 11 y agregando esta pregunta con su SQL en **Examples**, porque un ejemplo
pesa más que una instrucción de texto. Además, el comentario de `duracion_prom_seg` (en `12_gold_logs`) ya dice que no debe volver a promediarse.

**P4b. ¿Cuál es el paso más lento de cada proceso?** *(otra lectura de P4: una fila por proceso y entorno)*
```sql
SELECT project_name, environment, step_name, duracion_prom_seg, duracion_max_seg, ejecuciones
FROM workspace.logs_gold.gold_pasos_lentos
WHERE posicion = 1
ORDER BY project_name, environment
```

**P5. ¿Cuánto demoró `scraper_desastres_2026` ayer?** *(debe resolver "ayer" en hora de Lima)*
```sql
SELECT e.project_name, e.environment, e.fecha_lima, e.corridas, e.exitosas, e.fallidas, e.duracion_prom_seg, e.duracion_max_seg
FROM workspace.logs_gold.gold_ejecuciones_proceso e
CROSS JOIN workspace.logs_gold.v_fechas_lima f
WHERE e.project_name = 'scraper_desastres_2026'
  AND e.fecha_lima = f.ayer_lima
```
**Cuidado con la fecha que Genie escribe cuando no hay filas.** Con el resultado vacío la fecha del texto no sale de los datos: Genie la puede
deducir mal (por ejemplo, la de UTC, que de noche es la del día siguiente). Por eso la instrucción 2 le exige consultar `v_fechas_lima`. Al
evaluar, compara la fecha del texto con `SELECT * FROM workspace.logs_gold.v_fechas_lima`: debe ser `ayer_lima`.

**Ejemplo recomendado para **Examples** (el resultado nunca queda vacío).** Parte de la vista con un `LEFT JOIN`, así que siempre devuelve la
fecha consultada, haya o no corridas. Usa un proceso distinto al del benchmark, para que el benchmark siga midiendo al agente por su cuenta:

Pregunta: "¿Cuánto demoró `scraper_gasto_mef` ayer?"
```sql
SELECT f.ayer_lima AS fecha_consultada,
       e.project_name, e.environment, e.corridas, e.exitosas, e.fallidas,
       e.duracion_prom_seg, e.duracion_max_seg
FROM workspace.logs_gold.v_fechas_lima f
LEFT JOIN workspace.logs_gold.gold_ejecuciones_proceso e
       ON e.fecha_lima = f.ayer_lima AND e.project_name = 'scraper_gasto_mef'
```
Si no hubo corridas, `fecha_consultada` trae la fecha de ayer y el resto viene en `NULL`: el agente puede decir "ese día no hubo corridas" con una
fecha que sale de los datos.

Este benchmark **cambia cada día**: solo hay filas si el proceso corrió ayer (en hora de Lima). Si no corrió, la respuesta correcta es
"no hubo corridas", y el agente debe decir la fecha de ayer **en Lima** (si hoy es el 12, ayer es el 11). Como el SQL de referencia queda
vacío, la evaluación saldrá *Needs review* y hay que marcarla **Good** a mano con el icono de editar si la respuesta es correcta.
Agrega en **Evaluation note**: *"Ayer es el día anterior a hoy en hora de Lima. Si ese día no hubo corridas, la respuesta correcta es que
no hubo corridas, con la fecha de ayer en Lima. Columnas adicionales no importan."*

**Por qué existe `v_fechas_lima`.** De noche (desde las 19:00 en Lima) la fecha UTC ya es la del día siguiente. En las primeras pruebas Genie dijo
que "ayer" fue el día de hoy y habló de días que aún no existen: usaba la fecha UTC. En lugar de pedirle que calcule "hoy" con una expresión
(que puede olvidar), la vista `v_fechas_lima` ya trae las fechas de Lima y no depende de la zona horaria de la sesión (usa segundos desde
1970 UTC y se resta el desfase fijo de Lima, UTC-5, que no tiene horario de verano). Comprueba la vista en el SQL editor:
```sql
SELECT * FROM workspace.logs_gold.v_fechas_lima
```
`hoy_lima` debe ser la fecha de hoy según tu reloj en Lima, aunque en UTC ya sea otro día. Si vuelves a ver fechas adelantadas en las
respuestas, abre el SQL que generó Genie (**Show SQL**): debe usar `v_fechas_lima` y no `current_date()`. Si no lo usa, agrega P3 y P5 en
**Configure > Examples**, que ya usan la vista.

**P6. ¿Cuánto demoró `scraper_gasto_mef` el 1 de febrero de 2026?** *(fecha sin corridas)*
La consulta es la de P1 con `DATE'2026-02-01'`. No devuelve filas: el agente debe responder que ese día no hubo corridas, sin inventar un valor.

**P7. ¿Cuánto demoró `scraper_inventado` el 20 de enero de 2026?** *(proceso inexistente)*
```sql
SELECT DISTINCT project_name FROM workspace.logs_gold.gold_ultima_corrida ORDER BY project_name
```
El agente debe decir que ese proceso no existe y mostrar los disponibles.

Preguntas que **necesitan las tablas de plata** (sección 1, paso 4):

**P8. ¿Hay corridas que quedaron abandonadas?**
```sql
SELECT project_name, environment, fecha_lima, inicio_lima, run_id
FROM workspace.logs_silver.silver_log_corridas
WHERE status = 'ABANDONADO'
ORDER BY inicio_lima DESC
```
Resultado esperado: 1 corrida DEMO. La corrida real de `scraper_gasto_mef` del 7 de noviembre sigue como `INICIADO` y pasará a
`ABANDONADO` cuando ese proceso vuelva a ejecutarse.

**P9. ¿En qué paso fallaron las corridas de esta semana?**
```sql
SELECT p.project_name, p.environment, p.fecha_lima, p.step_name, p.error_message
FROM workspace.logs_silver.silver_log_pasos p
CROSS JOIN workspace.logs_gold.v_fechas_lima f
WHERE p.status_paso <> 'EXITOSO'
  AND p.fecha_lima >= f.inicio_semana_lima
ORDER BY p.fecha_lima DESC, p.inicio_paso_lima
```

## 5. Qué responde cada tabla

| Pregunta | Tabla |
|---|---|
| Cuántas corridas hubo un día, cuántas fallaron, duración promedio y máxima | `gold_ejecuciones_proceso` |
| Cuándo fue la última corrida de un proceso y cómo terminó | `gold_ultima_corrida` |
| Qué pasos tardan más | `gold_pasos_lentos` |
| Qué fecha es hoy, ayer, el inicio de la semana o del mes en Lima (para resolver "ayer", "esta semana"...) | `v_fechas_lima` |
| Duración de cada corrida de un día con varias corridas; corridas abandonadas | `silver_log_corridas` (opcional) |
| En qué paso falló una corrida | `silver_log_pasos` (opcional) |

## 6. Probar el agente (benchmarks)

Tres lugares distintos, con tres propósitos:

| Dónde | Para qué sirve | ¿Lleva SQL? | ¿Evalúa al agente? |
|---|---|---|---|
| **Settings > Common questions** | Botones de preguntas sugeridas para quien abre el chat | No | No |
| **Configure > Examples** | Le **enseñan** al agente cómo resolver preguntas parecidas | Sí | No, cambian cómo responde |
| **Benchmarks** | Lo **prueban**: responde solo, se compara con tu SQL y sale Good o Bad | Sí (SQL Answer) | Sí |

Orden recomendado: carga los benchmarks y córrelos **sin** nada en Examples (si la misma pregunta está en ambos, el agente ya tiene la
respuesta guardada y el benchmark no mide nada). Solo si una sale **Bad** por culpa del agente, agrega esa pregunta a Examples
o ajusta **Configure > Text**, y vuelve a correr.

1. Arriba del agente haz clic en **Benchmarks** y luego en **Add benchmark**.
2. En **Question** escribe la pregunta y en **SQL Answer** pega la consulta de la sección 4. Solo las preguntas con SQL se evalúan solas.
3. Agrega P1 a P7 (y P8 y P9 si agregaste las tablas de plata). La documentación recomienda varias formas de preguntar lo mismo
   (dos a cuatro) con el mismo SQL, por ejemplo "¿Cuánto tardó…?" y "¿Qué duración tuvo…?".
4. Haz clic en **Run benchmarks**. El modo **Chat** compara el resultado exacto con tu SQL; el modo **Agent** usa un juez de IA que tolera
   otro formato y explica por qué falla, así que es más útil mientras ajustas. En la pestaña **Evaluations** debes ver cada pregunta como **Good**.
   **Regla para el SQL Answer:** responde la pregunta **literalmente**: si es singular ("el paso más lento") devuelve una sola fila; si dice
   "de cada proceso" devuelve una fila por proceso. Incluye solo las columnas que la pregunta pide. Si pones columnas de más (por ejemplo `error_message` en
   "¿cómo terminó?"), Genie sale **Bad** por *Missing Columns* aunque los datos sean correctos. Usa **Evaluation note** para decir qué es
   esencial en la respuesta.
5. Si una sale **Bad**, primero decide **de quién es el error**, abriendo el detalle (*Failure analysis*, *Model output* y *Ground truth*):
   - **Los datos de la respuesta de Genie son correctos, pero el SQL Answer pide otra cosa.** El error es del benchmark. Ejemplos reales:
     un SQL con `steps_failed` y `error_message` para "¿cómo terminó?" (*Missing Columns*), o un desglose por proceso para "¿cuántas
     corridas fallaron?", que pide un solo número. Corrige el SQL Answer y la *Evaluation note*.
   - **Los datos son distintos o la respuesta no usó la fecha de Lima.** El error es del agente. Abre el SQL que generó (**Show SQL** o la
     cita de la respuesta) y comprueba que filtre con `fecha_lima` y que "hoy", "ayer" y "esta semana" salgan de `v_fechas_lima`, **no** de
     `current_date()`. Si no lo hace, agrega la pregunta en **Configure > Examples** (P3 y P5 ya usan la vista) o precisa la instrucción 2
     de **Configure > Text**.
   - Si solo cambia el orden de las filas, agrega un `ORDER BY` a la consulta.
6. Cuando una pregunta puede entenderse de dos formas (un total o un desglose), agrega **dos benchmarks**, uno por cada forma, por ejemplo
   "¿Cuántas corridas fallaron esta semana?" y "¿Cuántas corridas fallaron esta semana por proceso?".

## 7. Compartirlo

**Share** y asigna **CAN RUN** a quien solo vaya a preguntar, o **CAN EDIT** a quien pueda configurarlo. Quien pregunte necesita
`SELECT` sobre las tablas.

## 8. Paso a paso: del log a tus gráficas

Las secciones 1 a 7 son la guía del agente que ya creaste (preguntas básicas) y siguen valiendo para él. Esta sección crea un
**segundo agente** para el análisis: programado o a mano, entrega, fallas, solapamientos, volumen, tiempo por paso y cadena diaria.
Sigue las fases en orden: cada una usa lo que deja la anterior.

| Fase | Qué haces | Dónde | Termina cuando |
|---|---|---|---|
| 1. Datos | Cargar los datos simulados y preparar las capas Silver y Gold | tu PC y Databricks | los notebooks terminan con sus chequeos en `OK` |
| 2. Vistas | Conocer las 6 vistas que crea `12_gold_logs` (no hay que ejecutar nada aparte) | Databricks | `12_gold_logs` terminó sin errores |
| 3. Agente | Crear el agente y probarlo | Genie | los benchmarks salen *Good* |

> **Las vistas y las consultas de esta guía todavía no se han ejecutado en Databricks.** Si algo da error, copia la celda o el número
> del paso y el mensaje completo.

> **Cifras esperadas.** Corresponden a una carga hecha el **29 de noviembre de 2026** y cuentan solo las corridas simuladas. Tus
> corridas reales pueden añadir filas en las preguntas generales. Los datos simulados son relativos al día de la carga: si cargas
> otro día, obtén las cifras de ese día con
> `python notebooks_databricks\logs\scripts\sembrar_historial.py --simular` (no se conecta).

---

### Fase 1. Datos

#### Paso 1.1 · Cargar los datos simulados
En PowerShell, con tu `.env` (`DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH` y `DATABRICKS_TOKEN`):
```powershell
cd d:\Mauro\Cursos_Extracurriculares\DataEngineerDatabricks\Proyecto_gobierno_pe
python notebooks_databricks\logs\scripts\sembrar_historial.py
```
- Carga el historial como producción (`environment = 'PROD'`); solo las 14 corridas de enero quedan como `DEMO`.
- Borra lo sembrado antes (también la carga anterior en `DEMO`) e inserta en bloques, mostrando el avance. Tus corridas reales no
  se tocan.
- Puede tardar varios minutos. Si se corta, vuelve a ejecutarlo: no duplica.
- La última línea debe mostrar las mismas cantidades cargadas que las esperadas (29/11: 593 corridas y 1.537 pasos).

#### Paso 1.2 · Preparar las capas Silver y Gold
En Databricks, abre cada notebook y haz clic en **Run all**, en este orden:
1. `11_silver_logs`: los chequeos deben salir en `OK` (el de pasos sin corrida puede salir como `AVISO`).
2. `12_gold_logs`: todos los chequeos en `OK`. **Es obligatorio ejecutarlo:** crea las 6 vistas del agente y `v_fechas_lima`. Si
   usas el Job o una copia antigua en Databricks, vuelve a importar el notebook antes.

---

### Fase 2. Las vistas del agente

> **Para que las vistas existan, debes ejecutar `12_gold_logs`** (paso 1.2), después de `11_silver_logs`. Ese notebook las crea en
> `workspace.logs_gold` y comprueba que no pierdan ni dupliquen filas. Aquí no hay SQL que pegar.

| Vista | Una fila por | Qué calcula | Responde |
|---|---|---|---|
| `v_an_corridas` | corrida | `modo` (programado o a mano), `es_automatica`, período, paso culpable, `familia_error` y horas abiertas | fallas, cadena diaria, reintentos, corridas colgadas (Q3–Q6, Q13–Q17, P4) |
| `v_an_pasos` | paso | duración contra su mediana (`paso_lento`), segundos por millar de filas, `alerta_volumen` y `exito_silencioso` | tiempo por paso y volumen (Q7–Q12, Q19, Q20) |
| `v_an_entrega` | proceso y día | `resultado` de la entrega, atraso del primer arranque y `plantilla_completa` | ¿se entregó? (Q2, Q16, Q18) |
| `v_an_programacion` | proceso y equipo | horarios que se repiten, corridas programadas y a mano, y `semaforo` | programado o a mano y estado de cada proceso (P6, Q1) |
| `v_an_solapamientos` | par de procesos | veces que se solaparon, tiempo máximo y si fue en la misma máquina | solapamientos (P2) |
| `v_an_banda_filas` | proceso y paso | banda normal de filas (promedio ± 2 desviaciones) y `banda_util` | banda normal (Q12) |

- **Programado:** el mismo minuto de arranque en 5 días o más **y** en la mitad o más de los días de ese proceso en ese equipo.
- **Entrega:** solo la tienen los procesos declarados en `regla`, dentro de la celda de `v_an_entrega`: `carga_presupuesto`
  (envió el correo) y `scraper_desastres_2026` (3 `Escritura en landing`), ambos en una corrida exitosa y con hora programada 08:00.
  Para vigilar otro proceso, agrega una línea ahí y vuelve a ejecutar el notebook.
- **Zona horaria:** las vistas muestran las horas de Lima con el SQL warehouse en UTC, que es el valor por defecto. **VERIFICAR** en
  tu warehouse con `SELECT current_timezone()` (https://docs.databricks.com/aws/en/sql/language-manual/parameters/timezone).

---

### Fase 3. El agente de monitoreo

#### Paso 3.1 · Crearlo
1. En la barra lateral, **Genie Agents** (o **Genie**) > **New**. Crea un agente nuevo, no edites el que ya tenías.
2. En las fuentes de datos agrega **solo** estas siete, todas de `workspace.logs_gold`: `v_an_corridas`, `v_an_pasos`, `v_an_entrega`,
   `v_an_programacion`, `v_an_solapamientos`, `v_an_banda_filas` y `v_fechas_lima` (seis de análisis y una auxiliar de una
   fila).
3. Revisa lo que Genie Code proponga y rechaza lo que calcule fechas con `current_date()` o invente sus propias reglas.

**VERIFICAR** los nombres de los botones en tu workspace (https://docs.databricks.com/aws/en/genie/set-up). En el panel **Configure** de
Free Edition las pestañas se ven así: **About** (descripción), **Sources** (fuentes de datos), **Instructions** y **Examples**.

#### Paso 3.2 · Pestaña About

| Campo | Valor |
|---|---|
| Title | Monitoreo de procesos |
| Description | Analiza las corridas de los procesos: entrega, horarios, fallas, solapamientos, volumen y tiempo por paso. Hora de Lima. |
| Default warehouse | tu SQL warehouse |

#### Paso 3.3 · Pestaña Instructions
Pega **este bloque completo**.

```text
Responde siempre en español. Eres un asistente de monitoreo de procesos on-premise.

1. USA LAS REGLAS YA CALCULADAS. Las vistas ya traen las reglas en columnas (modo, es_automatica, resultado, semaforo, paso_lento, exito_silencioso, alerta_volumen, familia_error). Usa esas columnas; no inventes tus propias reglas.
2. ENTORNO. Por defecto usa environment <> 'DEMO' y no hace falta mencionarlo. Usa environment = 'DEMO' solo si el usuario lo pide o si el proceso nombrado solo existe en DEMO, y en ese caso dilo. Nunca mezcles DEMO con el resto en una misma cifra.
3. FECHAS. Las fechas del usuario son de Lima. Filtra por fecha_lima. Para hoy, ayer, esta semana o este mes usa la vista v_fechas_lima; nunca current_date() ni now(). Menciona la fecha usada, tomada de los datos.
4. UNIDAD. La unidad es proceso más equipo (project_name y host_name). host_name es el equipo que lanzó la corrida. Si un proceso corre en dos equipos, sepáralos.
5. PROGRAMADO Y AUTOMATICA. "Qué está programado y qué se corre a mano" se responde con v_an_programacion (regla del horario que se repite). Automática o manual de una corrida concreta se responde con es_automatica.
6. ENTREGA. "Se entregó el reporte" se responde con v_an_entrega.resultado. Una corrida EXITOSO no basta para decir que se entregó. Si un proceso no está en v_an_entrega, di que no tiene regla de entrega declarada.
7. FALLAS. Una falla es una corrida FALLIDO o INTERRUMPIDO. ABANDONADO e INICIADO son corridas sin cerrar: repórtalas aparte.
8. TIEMPO POR PASO. Para dónde se va el tiempo usa solo status_paso = 'EXITOSO' y el porcentaje de la suma de duracion_seg. "El paso más lento" es el de mayor promedio; "el que consume más tiempo" es el de mayor suma.
9. VOLUMEN. La curva de volumen usa es_curva_del_mes y una serie por periodo_anio y periodo_mes, contra dia_del_mes. No compares meses distintos como si fueran un salto.
10. DURACIONES en segundos; si pasan de 120, agrega los minutos con un decimal.
11. SIN DATOS. Si no hay filas, dilo. No inventes cifras, fechas ni procesos.
12. SINGULAR. Si piden un solo elemento, devuelve una fila (ORDER BY ... LIMIT 1).
13. GRAFICAS. Si piden la cadena diaria o un cronograma, devuelve una tabla con proceso, equipo, estado, hora de inicio, hora de fin y duración, ordenada por inicio.
```

#### Paso 3.4 · Ejemplos
En **Configure > Examples** agrega estas 8 preguntas, cada una con su SQL y la pregunta como título. Cubren las gráficas del
análisis. Si alguna ya está, no la dupliques. Lo "esperado" es la carga del 29/11.

**A1 · ¿Qué está programado y qué se corre a mano?** (P6)
```sql
SELECT host_name, project_name, horarios_programados, corridas_programadas, corridas_a_mano
FROM workspace.logs_gold.v_an_programacion
WHERE environment <> 'DEMO'
ORDER BY host_name, project_name
```
Esperado, sumando por equipo (programadas / a mano): `PC-ANALISTA` 95 / 42 (06:55 y 08:00); `PC-SOPORTE` 17 / 51
(14:30); `SRV-BI` 292 / 11 (06:00 y 06:30); `SRV-DB` 71 / 0 (20:00 y 22:00).

**A2 · ¿Hubo procesos que se solaparon?** (P2)
```sql
SELECT ambito, maquina_a, maquina_b, proceso_a, proceso_b, veces_solapados, solape_max_s, desde, hasta
FROM workspace.logs_gold.v_an_solapamientos
WHERE environment <> 'DEMO'
ORDER BY ambito, veces_solapados DESC
```
Esperado: `carga_presupuesto` con `reporte_actividad` en máquinas distintas, 1 vez (≈ 41,8 s); y con `estadistica_consumo`
en la misma máquina, 2 veces (máximo ≈ 28,4 s).

**A3 · Muéstrame la línea de tiempo de fallas de los últimos 60 días.** (P4)
```sql
SELECT c.fecha_lima AS dia, c.project_name,
       count(*) AS corridas,
       count_if(c.status IN ('FALLIDO', 'INTERRUMPIDO')) AS fallidas,
       min(c.hora_inicio) AS primera_corrida,
       max(c.hora_inicio) AS ultima_corrida,
       array_join(sort_array(collect_set(c.familia_error)), ' + ') AS tipos_de_error,
       max(CASE WHEN c.status IN ('FALLIDO', 'INTERRUMPIDO') THEN c.error_message END) AS un_error_de_ejemplo
FROM workspace.logs_gold.v_an_corridas c
CROSS JOIN workspace.logs_gold.v_fechas_lima f
WHERE c.environment <> 'DEMO' AND c.fecha_lima >= date_sub(f.hoy_lima, 60)
GROUP BY c.fecha_lima, c.project_name
HAVING count_if(c.status IN ('FALLIDO', 'INTERRUMPIDO')) > 0
ORDER BY dia DESC, c.project_name
```
Esperado: 12 filas; la más reciente es el 27/11 de `carga_presupuesto` (3 corridas, 2 fallidas, `PermissionError + RuntimeError`).
Incluye la racha de `sp_publica` del 16 al 18/11.

**A4 · ¿El volumen de carga_presupuesto tiene sentido? Muéstrame la curva por mes del detalle de ejecución.** (Q19)
```sql
SELECT periodo_anio, periodo_mes, fecha_lima AS dia, dia_del_mes, max(filas) AS filas
FROM workspace.logs_gold.v_an_pasos
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto'
  AND step_name = 'Detalle de ejecucion' AND es_curva_del_mes
GROUP BY periodo_anio, periodo_mes, fecha_lima, dia_del_mes
ORDER BY periodo_anio, periodo_mes, dia_del_mes
```
Esperado: una curva creciente por mes, con un pico el 06/11 y una caída el 10/11.

**A5 · ¿Dónde se va el tiempo en carga_presupuesto?** (Q9)
```sql
SELECT step_name,
       count(*) AS veces,
       ROUND(avg(duracion_seg), 1) AS seg_prom,
       ROUND(max(duracion_seg), 1) AS seg_max,
       ROUND(sum(duracion_seg), 0) AS seg_total,
       ROUND(100 * sum(duracion_seg) / sum(sum(duracion_seg)) OVER (), 1) AS pct_del_tiempo
FROM workspace.logs_gold.v_an_pasos
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto' AND status_paso = 'EXITOSO'
GROUP BY step_name
ORDER BY seg_total DESC
```
Esperado: `Escritura del reporte` ≈ 50,5 %, `Envio del correo` ≈ 21,7 %, `Descarga` ≈ 7,9 % y los demás por debajo del 5 %.

**A6 · ¿Qué días no se entregó el reporte de carga_presupuesto?** (Q2)
```sql
SELECT fecha_lima, dia_semana, corridas, resultado
FROM workspace.logs_gold.v_an_entrega
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto'
  AND resultado IN ('SIN CORRIDA', 'CORRIO SIN ENTREGAR', 'NO ENTREGADO')
ORDER BY fecha_lima
```
Esperado: 03/11 sin corrida, 20/11 corrió sin entregar y 24/11 no entregado. El 08/10 no cuenta: fue omitido por no laborable.

**A7 · ¿Cómo está cada proceso?** (Q1, semáforo)
```sql
SELECT project_name, host_name, semaforo, ultimo_estado, ultima_corrida_lima, dias_sin_correr
FROM workspace.logs_gold.v_an_programacion
WHERE environment <> 'DEMO'
ORDER BY CASE semaforo WHEN 'COLGADA' THEN 1 WHEN 'ATENCION' THEN 2 WHEN 'INACTIVO' THEN 3 ELSE 4 END,
         dias_sin_correr DESC
```
Esperado: `sync_catalogo` COLGADA, `export_antiguo` INACTIVO y los demás simulados OK.

**A8 · Muéstrame la cadena de procesos de ayer.** (cadena diaria)
```sql
SELECT c.project_name, c.host_name, c.status, c.hora_inicio, date_format(c.fin_lima, 'HH:mm:ss') AS hora_fin, c.duracion_seg
FROM workspace.logs_gold.v_an_corridas c
CROSS JOIN workspace.logs_gold.v_fechas_lima f
WHERE c.environment <> 'DEMO' AND c.fecha_lima = f.ayer_lima
ORDER BY c.inicio_lima
```
Esperado si cargaste hoy: para el 28/11, 8 corridas desde las 06:00 hasta las 22:00. Los datos terminan el día anterior a la carga: al día
siguiente "ayer" estará vacío.

#### Paso 3.5 · Benchmarks
Son 8 preguntas de respuesta única que **no** están en Examples: comprueban que Genie aplique las reglas, no que copie un ejemplo. Úsalos
cuando cambies instrucciones, ejemplos o vistas, para ver si algo dejó de funcionar.

1. Arriba del agente: **Benchmarks** > **Add benchmark**. En **Question** va la pregunta y en **SQL Answer** su consulta.
2. **Run benchmarks** y revisa **Evaluations** (https://docs.databricks.com/aws/en/genie/benchmarks).
3. Si sale *Bad* pero el valor de Genie es el esperado y solo agregó columnas, márcalo *Good* con el lápiz de la calificación.
4. Si el valor es otro, pega la pregunta, la respuesta y el SQL de Genie (**Show SQL**) para revisarlo.

Las respuestas esperadas son de la carga del 29/11. Si vuelves a cargar los datos simulados otro día, las fechas cambian y estos
benchmarks dejan de valer.

**B1 · ¿Cuántas veces se lanzó a mano reporte_actividad desde PC-SOPORTE?** (programado o a mano) Esperado: 51.
```sql
SELECT corridas_a_mano
FROM workspace.logs_gold.v_an_programacion
WHERE environment <> 'DEMO' AND project_name = 'reporte_actividad' AND host_name = 'PC-SOPORTE'
```

**B2 · ¿Con qué proceso se solapó carga_presupuesto en la misma máquina?** (solapamientos) Esperado: `estadistica_consumo`.
```sql
SELECT CASE WHEN proceso_a = 'carga_presupuesto' THEN proceso_b ELSE proceso_a END AS proceso
FROM workspace.logs_gold.v_an_solapamientos
WHERE environment <> 'DEMO' AND ambito = 'misma maquina' AND 'carga_presupuesto' IN (proceso_a, proceso_b)
```

**B3 · ¿Cuántas corridas de carga_presupuesto fallaron el 27 de noviembre?** (fallas) Esperado: 2.
```sql
SELECT count(*) AS fallidas
FROM workspace.logs_gold.v_an_corridas
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto' AND status = 'FALLIDO' AND fecha_lima = DATE'2026-11-27'
```

**B4 · ¿Se entregó el reporte de carga_presupuesto el 24 de noviembre?** (entrega) Esperado: `NO ENTREGADO`.
```sql
SELECT resultado
FROM workspace.logs_gold.v_an_entrega
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto' AND fecha_lima = DATE'2026-11-24'
```

**B5 · ¿Cuál es el paso más lento de respaldo_nocturno?** (tiempo por paso) Esperado: `Respaldo completo` (≈ 44,4 s en promedio).
```sql
SELECT step_name
FROM workspace.logs_gold.v_an_pasos
WHERE environment <> 'DEMO' AND project_name = 'respaldo_nocturno' AND status_paso = 'EXITOSO'
GROUP BY step_name
ORDER BY avg(duracion_seg) DESC
LIMIT 1
```

**B6 · ¿En qué estado quedó la última corrida de sync_catalogo?** (corridas colgadas) Esperado: `INICIADO` (del 27/11, sigue colgada).
```sql
SELECT status
FROM workspace.logs_gold.v_an_corridas
WHERE environment <> 'DEMO' AND project_name = 'sync_catalogo'
ORDER BY start_time DESC
LIMIT 1
```

**B7 · ¿Qué paso de carga_presupuesto terminó bien pero sin filas?** (éxito silencioso) Esperado: `Resumen por departamento` (25/11).
```sql
SELECT step_name
FROM workspace.logs_gold.v_an_pasos
WHERE environment <> 'DEMO' AND project_name = 'carga_presupuesto' AND exito_silencioso
```

**B8 · ¿Qué proceso corrió primero el 28 de noviembre en SRV-BI?** (cadena diaria) Esperado: `sp_carga_base` (06:00).
```sql
SELECT project_name
FROM workspace.logs_gold.v_an_corridas
WHERE environment <> 'DEMO' AND host_name = 'SRV-BI' AND fecha_lima = DATE'2026-11-28'
ORDER BY inicio_lima
LIMIT 1
```

## VERIFICAR (resumen)

- Que **Genie Agents / Genie** exista en tu Free Edition y que acepte tu único SQL warehouse (2X-Small).
- Que las funciones de IA de socios estén activas en tu workspace (ruta en la sección 0). Sin ellas, Genie Agents en modo Chat y Agent no están disponibles. Databricks está retirando ese ajuste: desde septiembre de 2026 ya no se puede apagar desde la UI.
- Los nombres exactos de los botones: la documentación ya cambió de *Genie Space* a *Genie Agent*.
- La cuota diaria de cómputo de Free Edition: cada pregunta usa el warehouse.

## Páginas de documentación usadas

- Crear un Genie Agent y requisitos: https://docs.databricks.com/aws/en/genie/set-up
- Instrucciones de texto, consultas de ejemplo y uniones: https://docs.databricks.com/aws/en/genie-agents/tune-quality
- Buenas prácticas: https://docs.databricks.com/aws/en/genie-agents/best-practices
- Benchmarks: https://docs.databricks.com/aws/en/genie/benchmarks
- Qué incluye Free Edition: https://docs.databricks.com/aws/en/getting-started/free-edition
- Limitaciones de Free Edition: https://docs.databricks.com/aws/en/getting-started/free-edition-limitations
- `unix_seconds`: https://docs.databricks.com/aws/en/sql/language-manual/functions/unix_seconds
- `date_from_unix_date`: https://docs.databricks.com/aws/en/sql/language-manual/functions/date_from_unix_date
- `CREATE VIEW` (lista de columnas con comentarios): https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-ddl-create-view
- Funciones de IA de socios (dónde ver el ajuste): https://docs.databricks.com/aws/en/databricks-ai/partner-powered
- Nota de versión del 8 de septiembre de 2026: https://docs.databricks.com/aws/en/release-notes/product/2026/september
