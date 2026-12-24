# `11_silver_logs`: qué hace cada celda

El notebook toma los logs tal como los escribe el scraper (esquema `workspace.logs`) y crea una versión limpia, la **plata**
(esquema `workspace.logs_silver`), con la fecha en **hora de Lima**.

```
workspace.logs.log_principal  ──►  workspace.logs_silver.silver_log_corridas   (una fila por corrida)
workspace.logs.log_detalle    ──►  workspace.logs_silver.silver_log_pasos      (una fila por paso)
```

## Resumen

| Celda | Tipo | En una frase |
|---|---|---|
| 1 | Texto | Presenta el notebook |
| 2 | Python | Crea los parámetros (catálogo y esquemas) |
| 3 | Python | Lee los parámetros y comprueba que los nombres sean válidos |
| 4 | Python | Crea el esquema `logs_silver` |
| 5 | SQL | Comprueba que la sesión está en UTC |
| 6 | SQL | Elige el catálogo |
| 7 | SQL | Elige el esquema de plata |
| 8 | SQL | Crea vacía la tabla `silver_log_corridas` |
| 9 | SQL | La llena desde `log_principal` |
| 10 | SQL | Crea vacía la tabla `silver_log_pasos` |
| 11 | SQL | La llena desde `log_detalle`, unida a su corrida |
| 12 | SQL | Controla que la plata quedó bien |

Las celdas 1 a 7 preparan, las celdas 8 a 11 construyen las tablas y la celda 12 las revisa.

---

## Celda 1 · Presentación (texto)
No ejecuta nada. Explica qué entra, qué sale, la regla de las fechas y qué se valida.

## Celda 2 · Parámetros
Crea tres casillas (*widgets*) en la parte de arriba del notebook:

| Parámetro | Valor por defecto | Qué es |
|---|---|---|
| `catalogo` | `workspace` | dónde está todo |
| `esquema_origen` | `logs` | de dónde se lee |
| `esquema_silver` | `logs_silver` | dónde se escribe |

Sirven para cambiar de esquema sin editar el código. Normalmente no se tocan.

## Celda 3 · Leer y validar los parámetros
Guarda el valor de cada casilla en una variable y exige que solo tenga minúsculas, números y `_`. Si no, se detiene con un error.

**Por qué:** la celda 4 arma una sentencia SQL pegando esos textos. Validarlos evita que un valor raro rompa la sentencia o ejecute algo
no deseado. Al final imprime el origen y la salida.

## Celda 4 · Crear el esquema de plata
Ejecuta `CREATE SCHEMA IF NOT EXISTS` para crear `workspace.logs_silver`, con un comentario que lo describe. Si ya existe, no hace nada.

Está en Python (`spark.sql`) y no en una celda SQL porque la documentación no indica que `CREATE SCHEMA` acepte el nombre desde un
parámetro con `IDENTIFIER()`.

## Celda 5 · Comprobar la zona horaria
Mira la zona horaria de la sesión. Si es UTC, la muestra. Si no, se detiene con un error.

**Por qué:** las celdas 9 y 11 convierten las fechas a Lima con `from_utc_timestamp`, y el resultado solo sale bien si la sesión está en
UTC. Con otra zona, las horas quedarían desplazadas sin dar ningún error. Por eso se comprueba **antes** de crear las tablas.

## Celda 6 · Elegir el catálogo
`USE CATALOG` indica que a partir de aquí se trabaja en el catálogo del parámetro (`workspace`).

## Celda 7 · Elegir el esquema de plata
`USE SCHEMA` fija `logs_silver`. Gracias a esto, las celdas siguientes pueden escribir solo `silver_log_corridas` sin el nombre completo.

Las celdas 6 y 7 valen para la sesión: si se reinicia, hay que volver a ejecutarlas antes de las siguientes.

## Celda 8 · Definir `silver_log_corridas`
`CREATE OR REPLACE TABLE` crea la tabla **vacía**, con cada columna, su tipo y un **comentario en español**. Si ya existía, la reemplaza.

- **Por qué los comentarios:** el agente de Genie los lee para entender qué significa cada columna. El más importante dice que para
  "el día X" se use `fecha_lima`.
- **Por qué no se crea y se llena en un solo paso:** la forma `CREATE TABLE ... AS SELECT` no admite comentarios por columna.

Si ejecutas solo esta celda, la tabla queda vacía hasta que ejecutes la 9.

## Celda 9 · Llenar `silver_log_corridas`
Lee `log_principal` y escribe una fila por corrida. `INSERT OVERWRITE` reemplaza todo el contenido, así que repetirla no duplica filas.

| Columna nueva o transformada | Cómo se calcula |
|---|---|
| `inicio_lima`, `fin_lima` | la hora UTC convertida a hora de Lima |
| `fecha_lima` | solo la fecha de `inicio_lima` |
| `duracion_seg` | `duration_ms` dividido entre 1000, con 3 decimales |
| números (`rows_total`, `steps_total`...) | se fija su tipo con `CAST` |

El resto de columnas se copian igual. `log_path` no se copia. En las corridas que no cerraron (`INICIADO`, `ABANDONADO`), el fin y la
duración quedan vacíos.

**Ejemplo:** una corrida que empezó el `2026-11-09 03:40:56` en UTC queda con `inicio_lima` = `2026-11-08 22:40:56` y
`fecha_lima` = `2026-11-08`.

## Celda 10 · Definir `silver_log_pasos`
Igual que la celda 8, para la tabla de pasos. Además de las columnas del paso, incluye datos de su corrida (`project_name`,
`environment`, `status_corrida`, `fecha_lima`, `inicio_corrida_lima`), para no tener que unir tablas al consultar.

El estado del paso se llama `status_paso`, para no confundirlo con `status_corrida`.

## Celda 11 · Llenar `silver_log_pasos`
Lee `log_detalle` y une cada paso con su corrida por `run_id`, usando la tabla de la celda 9. Por eso la 9 debe ejecutarse antes.

- Usa `LEFT JOIN`: **ningún paso se pierde**. Si un paso no encontrara su corrida, quedaría con esos datos vacíos y la celda 12 avisaría.
- Calcula `inicio_paso_lima` y `duracion_seg` del paso.
- `fecha_lima` es la fecha de la **corrida**: si una corrida cruzara la medianoche, todos sus pasos contarían en el día en que empezó.

## Celda 12 · Control de calidad
Compara lo que debería haber (`esperado`) con lo que hay (`obtenido`):

| # | Comprueba | Si falla |
|---|---|---|
| 1 | Hay las mismas corridas en el origen y en la plata | ERROR |
| 2 | Hay los mismos pasos en el origen y en la plata | ERROR |
| 3 | No hay `run_id` repetidos | ERROR |
| 4 | Ninguna corrida con inicio quedó sin `fecha_lima` | ERROR |
| 5 | Ninguna corrida `EXITOSO`, `FALLIDO` o `INTERRUMPIDO` quedó sin duración | ERROR |
| 6 | No hay pasos sin corrida | AVISO |

- **Todo bien:** muestra los 6 chequeos en `OK`.
- **Un ERROR:** `assert_true` detiene la celda con `Chequeo fallido: <nombre>`.
- **Un AVISO:** solo se muestra en la tabla.

**Límites:**
- Revisa cantidades, repetidos y campos vacíos, **no que cada valor sea correcto**.
- No deshace nada: cuando se ejecuta, las tablas ya están escritas. Si falla, el notebook se detiene, y en un Job las tareas que dependen
  de él (como `12_gold_logs`) no se ejecutan. La plata queda tal como se escribió, hasta que se corrija y se vuelva a ejecutar.

---

## Cómo se ejecuta
Con **Run all**, de arriba abajo. Se puede repetir las veces que haga falta: las tablas se reconstruyen completas desde `workspace.logs`.
Después se ejecuta `12_gold_logs`.
