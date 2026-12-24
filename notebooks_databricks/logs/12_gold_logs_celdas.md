# `12_gold_logs`: qué hace cada celda

El notebook toma la plata (`workspace.logs_silver`) y la resume en tres tablas de **oro** y una vista, en `workspace.logs_gold`. Son lo
que consulta el agente de Genie.

```
logs_silver.silver_log_corridas  ──►  gold_ejecuciones_proceso   (una fila por proceso, entorno y día)
                                 ──►  gold_ultima_corrida        (una fila por proceso y entorno)
logs_silver.silver_log_pasos     ──►  gold_pasos_lentos          (una fila por proceso, entorno y paso)
(sin tablas de origen)           ──►  v_fechas_lima              (vista de una fila: hoy, ayer, semana, mes en Lima)
```

## Resumen

| Celda | Tipo | En una frase |
|---|---|---|
| 1 | Texto | Presenta el notebook |
| 2 | Python | Crea los parámetros (catálogo y esquemas) |
| 3 | Python | Lee los parámetros y comprueba que los nombres sean válidos |
| 4 | Python | Crea el esquema `logs_gold` |
| 5 | SQL | Elige el catálogo |
| 6 | SQL | Elige el esquema de oro |
| 7 | SQL | Crea vacía la tabla `gold_ejecuciones_proceso` |
| 8 | SQL | La llena desde `silver_log_corridas` |
| 9 | SQL | Crea vacía la tabla `gold_ultima_corrida` |
| 10 | SQL | La llena con la corrida más reciente de cada proceso |
| 11 | SQL | Crea vacía la tabla `gold_pasos_lentos` |
| 12 | SQL | La llena desde `silver_log_pasos` |
| 13 | SQL | Crea la vista `v_fechas_lima` |
| 14 | SQL | Controla que el oro quedó bien |
| 15 | SQL | Muestra la última corrida de cada proceso |
| 16 | SQL | Muestra las fechas de la vista |
| 17 | SQL | Muestra el ejemplo del 20 de enero de 2026 |

Las celdas 1 a 6 preparan, las celdas 7 a 13 construyen las tablas y la vista, la celda 14 las revisa y las celdas 15 a 17 solo muestran resultados.

---

## Celda 1 · Presentación (texto)
No ejecuta nada. Explica qué tablas crea, por qué existe la vista, la regla de las fechas (siempre `fecha_lima`) y qué se valida.

## Celda 2 · Parámetros
Crea tres casillas (*widgets*): `catalogo` (`workspace`), `esquema_silver` (`logs_silver`, de dónde se lee) y `esquema_gold`
(`logs_gold`, dónde se escribe). Sirven para cambiar de esquema sin editar el código. Normalmente no se tocan.

## Celda 3 · Leer y validar los parámetros
Guarda cada valor en una variable y exige que solo tenga minúsculas, números y `_`. Si no, se detiene con un error. Se hace porque la
celda 4 arma una sentencia SQL pegando esos textos, y así un valor raro no puede romperla. Al final imprime la entrada y la salida.

## Celda 4 · Crear el esquema de oro
`CREATE SCHEMA IF NOT EXISTS` crea `workspace.logs_gold`, con un comentario. Si ya existe, no hace nada. Está en Python y no en SQL
porque la documentación no indica que `CREATE SCHEMA` acepte el nombre desde un parámetro con `IDENTIFIER()`.

## Celdas 5 y 6 · Elegir catálogo y esquema
`USE CATALOG` y `USE SCHEMA` fijan `workspace.logs_gold` para las celdas siguientes, que pueden escribir solo `gold_ultima_corrida` sin el
nombre completo. Valen para la sesión: si se reinicia, hay que volver a ejecutarlas.

A diferencia de `11_silver_logs`, este notebook no comprueba la zona horaria de la sesión: no convierte horas, solo agrupa lo que la plata
ya trae calculado. La vista `v_fechas_lima` tampoco depende de ella.

## Celda 7 · Definir `gold_ejecuciones_proceso`
`CREATE OR REPLACE TABLE` crea la tabla **vacía**, con cada columna, su tipo y un **comentario en español**. Los comentarios los lee
el agente. Por ejemplo, el de `duracion_prom_seg` avisa que ya es un promedio y que no se le debe aplicar `AVG` otra vez. Se declara
aparte porque `CREATE TABLE ... AS SELECT` no admite comentarios por columna.

## Celda 8 · Llenar `gold_ejecuciones_proceso`
Lee `silver_log_corridas` y agrupa por **proceso, entorno y día** (`fecha_lima`). Por cada grupo calcula:

| Columna | Cómo se calcula |
|---|---|
| `corridas` | todas las corridas que empezaron ese día, con cualquier estado |
| `exitosas`, `fallidas` | las que terminaron `EXITOSO` o `FALLIDO` |
| `otras` | el resto: `INTERRUMPIDO`, `ABANDONADO` o `INICIADO` |
| `duracion_prom_seg` | promedio de la duración, redondeado a 3 decimales |
| `duracion_max_seg` | la duración más larga |

Detalles:
- Los promedios solo cuentan corridas que tienen duración, es decir, las que cerraron. Las `INICIADO` y `ABANDONADO` no entran en el promedio.
- El promedio incluye las corridas fallidas.
- `INSERT OVERWRITE` reemplaza todo el contenido: repetir la celda no duplica filas.

**Ejemplo:** el 20 de enero de 2026 hay 2 corridas de `scraper_gasto_mef` en DEMO, ambas exitosas, con promedio de unos 439 s y máximo de unos 830,5 s.
Una de ellas empezó a las 21:58 de Lima, que en UTC ya es el 21. Pero cuenta en el día 20 porque el agrupado usa `fecha_lima`.

## Celda 9 · Definir `gold_ultima_corrida`
Crea vacía la tabla de la última corrida, con comentarios. Incluye `run_id`, `status`, `inicio_lima`, `fin_lima`, `duracion_seg`, `steps_failed` y
`error_message`.

## Celda 10 · Llenar `gold_ultima_corrida`
Para cada proceso y entorno ordena sus corridas de la más reciente a la más antigua (`ROW_NUMBER` con `start_time DESC`) y se queda con
la primera (`rn = 1`). Si dos empezaran en el mismo instante, desempata por `run_id`.

Como no filtra por estado, la "última corrida" puede estar en `INICIADO` o `ABANDONADO` (sin duración): significa que la corrida más
reciente aún no cerró o quedó colgada. Por eso hay una fila por proceso **y entorno**: `scraper_gasto_mef` tiene una DEV real y otra DEMO.

## Celda 11 · Definir `gold_pasos_lentos`
Crea vacía la tabla de pasos, con comentarios. El de `duracion_prom_seg` dice que no se debe aplicar `AVG` sobre la columna y que, para
combinar filas, hay que ponderar por `ejecuciones`.

## Celda 12 · Llenar `gold_pasos_lentos`
Lee `silver_log_pasos` y agrupa por proceso, entorno y nombre del paso. Por cada grupo calcula:

| Columna | Cómo se calcula |
|---|---|
| `ejecuciones` | cuántas veces se ejecutó el paso |
| `fallos` | cuántas veces no terminó `EXITOSO` |
| `duracion_prom_seg`, `duracion_max_seg` | promedio y máximo de la duración del paso |
| `posicion` | lugar entre los pasos de su proceso y entorno, de más lento a más rápido: 1 = el más lento |

Excluye los pasos sin corrida (`project_name IS NULL`). El promedio incluye los pasos fallidos.

## Celda 13 · Crear la vista `v_fechas_lima`
Crea una vista, no una tabla: no guarda datos y se calcula **cada vez que se consulta**, así que siempre trae las fechas de hoy.

Calcula `hoy_lima` así: toma los segundos desde 1970 (`unix_seconds`), resta 18 000 (5 horas, el desfase de Lima), divide entre 86 400
(segundos de un día), se queda con la parte entera y lo convierte en fecha. A partir de ahí:

| Columna | Qué es |
|---|---|
| `hoy_lima` | la fecha de hoy en Lima |
| `ayer_lima` | hoy menos 1 día |
| `inicio_semana_lima` | hoy menos 6 días (los últimos 7 días contando hoy) |
| `inicio_mes_lima` | el primer día del mes |

**Por qué existe:** de noche (desde las 19:00 en Lima) la fecha UTC ya es la del día siguiente y Genie, calculando "hoy" por su cuenta,
se equivocaba un día. Con esta vista el agente toma la fecha de aquí. Como usa segundos desde 1970 UTC, no depende de la zona horaria de la sesión.

## Celda 14 · Control de calidad
Hace 7 chequeos, todos de gravedad ERROR: comparan lo esperado con lo obtenido.

| # | Comprueba |
|---|---|
| 1 | La suma de `corridas` del oro es igual a las filas de `silver_log_corridas` |
| 2 | En todas las filas, `exitosas + fallidas + otras = corridas` |
| 3 | Hay una fila por proceso, entorno y día |
| 4 | Hay una fila por proceso y entorno en `gold_ultima_corrida` |
| 5 | Ninguna corrida elegida como "última" tiene otra más reciente del mismo proceso y entorno |
| 6 | La suma de `ejecuciones` es igual a los pasos con corrida de `silver_log_pasos` |
| 7 | Ninguna fila tiene el promedio mayor que el máximo |

- **Todo bien:** muestra los 7 chequeos en `OK`.
- **Un ERROR:** `assert_true` detiene la celda con `Chequeo fallido: <nombre>`.

**Límites:** revisa cantidades y coherencias, no que cada valor sea correcto. No revisa la vista. Y no deshace nada: cuando se ejecuta, las
tablas ya están escritas. Si falla, el notebook se detiene y queda en rojo.

## Celdas 15, 16 y 17 · Resultados para mirar
Solo muestran, no cambian nada:
- **Celda 15:** la última corrida de cada proceso y entorno, la más reciente primero. La primera fila es la última que se ejecutó.
- **Celda 16:** la vista `v_fechas_lima`. `hoy_lima` debe ser la fecha de hoy en tu reloj, aunque en UTC ya sea otro día.
- **Celda 17:** las corridas del 20 de enero de 2026 en hora de Lima, la pregunta original del proyecto. Tiene filas si cargaste los
  datos DEMO.

---

## Cómo se ejecuta
Con **Run all**, de arriba abajo, **después** de `11_silver_logs`, porque lee sus tablas. Se puede repetir las veces que haga falta: las
tablas se reconstruyen completas desde la plata. En el Job de logs es la segunda tarea.
