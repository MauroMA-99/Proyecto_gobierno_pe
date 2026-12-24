# Caso de uso: dos semanas con el agente de monitoreo

Tutorial de uso del agente **Monitoreo de procesos**. No es una guía de instalación: para eso está `13_agente.md`. Aquí se ve
para qué sirve, siguiendo a la persona que responde por los procesos durante dos semanas de trabajo normal.

## El personaje y su problema

Eres el ingeniero de datos del área. Tienes a tu cargo **`carga_presupuesto`**: un proceso que todos los días hábiles, a las 08:00,
descarga la ejecución presupuestal, arma cuatro resúmenes, escribe un Excel y lo envía por correo a una lista de gente que lo
espera. Son 8 pasos.

No es lo único que corre en la casa. En los mismos servidores y estaciones viven otros seis procesos:

| Proceso | Equipo | Cuándo |
|---|---|---|
| `sp_carga_base` → `sp_transforma` → `sp_publica` | SRV-BI | cadena de la madrugada, 06:00 y 06:30 |
| `respaldo_nocturno` | SRV-DB | 22:00 |
| `reporte_actividad` | PC-ANALISTA (06:55) y PC-SOPORTE (a mano) | diario |
| `estadistica_consumo` | PC-ANALISTA | solo a mano |
| `sync_catalogo` | PC-SOPORTE | martes y viernes 14:30 |
| `export_antiguo` | SRV-DB | 20:00 |

Hasta ahora, cuando alguien preguntaba algo sobre estos procesos, la respuesta salía de abrir carpetas de logs, filtrar un Excel o
recordar. Desde esta semana tienes el agente: le preguntas en español y responde con los datos.

> **Sobre las fechas.** Los ejemplos usan "ayer", "esta semana" y "este mes", que funcionan si cargaste el historial hoy. Si tu carga
> es de otro día, cambia esas palabras por la fecha concreta: *"el 27 de noviembre"* en lugar de *"ayer"*. El agente entiende las dos
> formas.

---

## Día 1 (lunes) · "¿Cuánto se demora tu proceso?"

Tu jefatura está armando el plan de la migración de servidores y necesita saber cuánta ventana pedir.

**Preguntas al agente:**

```
¿Cuánto demora carga_presupuesto? Dame el promedio, el mínimo y el máximo.
```

Responde con una tabla de una fila: duración promedio, la corrida más rápida y la más lenta, todo en segundos. Ya tienes el número
para la reunión. Pero la pregunta de verdad es otra, porque la ventana hay que pedirla para todo:

```
¿Cuánto demora cada proceso en promedio? Ordénalos del más lento al más rápido.
```

Aquí aparece lo que no sabías: tu proceso no es el más pesado de la casa. `reporte_actividad` tarda casi un minuto por corrida y
corre muchas más veces al día; `respaldo_nocturno` está cerca de los 45 segundos. Y una tercera, para cerrar el punto:

```
De todos los procesos de ayer, ¿cuál fue el que más tiempo tomó?
```

> **Cómo lo resuelve:** `gold_pasos_lentos` guarda la duración promedio y máxima de cada paso de cada proceso, con una columna
> `posicion` donde 1 es el más lento. Para el total por corrida usa `v_an_corridas.duracion_seg`. Comparar procesos entre sí es
> gratis: todos viven en la misma tabla, aunque corran en máquinas distintas.

**Lo que te llevas:** 25 minutos de ventana, con el dato de que el pico no es tu proceso sino el respaldo de las 22:00.

---

## Día 2 (martes) · "No me llegó el correo"

A media mañana entra el mensaje de siempre: *"el reporte de presupuesto no llegó"*. Antes esto significaba abrir el log del día,
buscar la hora, ver si el Excel está en la carpeta de salida y preguntarle a la persona que lo recibe si revisó spam.

```
¿Se entregó el reporte de carga_presupuesto ayer?
```

El agente responde `NO ENTREGADO`. No es una interpretación tuya: es una columna calculada. Pero la respuesta que te resuelve el
día es la siguiente:

```
¿En qué paso falló y con qué error?
```

Falló en **Validación de volumen**, el primer paso, con `RuntimeError: Validacion de volumen fallida: los ultimos 3 dias no
alcanzan el umbral`. Nadie reprocesó. El reporte no existe: no es un problema de correo ni de spam, es que el proceso se detuvo
antes de generar nada.

Y para saber si es un caso aislado:

```
¿Qué días no se entregó el reporte de carga_presupuesto este mes?
```

Aquí sale un segundo día, y es el interesante: ese día la corrida terminó **EXITOSO**, pero tampoco se entregó. Corrió sin enviar
el correo.

> **Cómo lo resuelve:** `v_an_entrega` no define "entregado" como "la corrida no falló". Lo define como corrida exitosa **con** el
> paso `Envio del correo`. Por eso distingue el día que falló del día que terminó bien pero sin entregar. Esa regla está escrita en
> SQL dentro de la vista, no en una instrucción que el agente pueda olvidar.

**Lo que te llevas:** dos incidentes con causas distintas que antes se veían iguales desde afuera ("no llegó el correo"), y la
respuesta en un minuto en vez de en media hora.

---

## Día 3 (miércoles) · "Hoy tardó una eternidad"

El proceso entregó, pero la gente que lo espera a las 08:05 lo recibió a las 08:06. Alguien lo comenta. Normalmente lo dejarías
pasar; hoy preguntas.

```
¿Dónde se va el tiempo en carga_presupuesto?
```

Sale el reparto por paso: `Envio del correo` y `Escritura del reporte` se llevan la mayor parte, los resúmenes son rápidos.
Es el retrato normal del proceso. Ahora la pregunta puntual:

```
¿Qué pasos de carga_presupuesto tardaron mucho más de lo normal?
```

Un día concreto, **Resumen por entidad** tardó unas diez veces su propia mediana, y la escritura del Excel, el doble. Las mismas
filas de siempre. Eso no es volumen: es la máquina o algo que compitió por ella ese rato.

> **Cómo lo resuelve:** `v_an_pasos` compara cada ejecución de un paso contra **su propia mediana histórica** y marca `paso_lento`
> cuando pasa de vez y media y de 5 segundos. Compara cada paso consigo mismo, no contra un umbral global: un paso que siempre tarda
> 40 segundos no se marca por tardar 40 segundos.

**Lo que te llevas:** una fecha y una hora exactas para ir a mirar qué más estaba pasando en esa máquina. Lo que lleva, justamente,
al día siguiente.

---

## Día 4 (jueves) · "¿Había algo más corriendo al mismo tiempo?"

Esta es la pregunta que no se puede responder leyendo el log de un solo proceso, porque la respuesta está en el log de otro.

```
¿Hubo procesos que se solaparon?
```

El agente devuelve los pares que se pisaron, cuántas veces y si fue en la misma máquina. El que importa:

```
¿Con qué proceso se solapó carga_presupuesto en la misma máquina?
```

**`estadistica_consumo`**, que alguien lanza a mano, arrancó 15 segundos después de tu corrida automática, en PC-ANALISTA, la misma
estación. Dos procesos pesados peleando por el mismo disco y la misma memoria. Eso explica el día lento de ayer.

Hay un segundo solapamiento, y conviene saber distinguirlo:

```
¿Qué procesos se solaparon pero en equipos distintos?
```

`reporte_actividad` desde PC-SOPORTE coincide en horario con tu proceso, pero corre en otra máquina. Coinciden en el reloj, no en
el recurso. Ese no te hace daño.

> **Cómo lo resuelve:** `v_an_solapamientos` cruza todas las corridas contra todas por rango de tiempo y marca el `ambito`: misma
> máquina o equipos distintos. Es la pregunta más cara de responder a mano, porque obliga a tener delante los logs de todos los
> procesos a la vez y ordenados por hora.

**Lo que te llevas:** una causa concreta y un acuerdo que proponer: que `estadistica_consumo` no se lance entre 08:00 y 08:30.

---

## Día 5 (viernes) · "El reporte salió con menos datos de los que debería"

Llega un correo del área usuaria: el Excel de ayer tiene menos filas que el de la semana pasada. Nadie sabe si está mal el proceso
o si simplemente hubo menos ejecución presupuestal ese día.

```
¿Cuál es la banda normal de filas de cada paso de carga_presupuesto?
```

Para cada paso sale el piso y el techo de lo normal. Con eso ya puedes decir si el número de ayer cae dentro o fuera. La siguiente
pregunta lo confirma sin que tengas que comparar a ojo:

```
¿Hubo caídas o saltos bruscos de volumen en carga_presupuesto?
```

Aparece un día con **RETROCESO**: el detalle de ejecución bajó a la mitad de lo que venía trayendo. Y otro día con **SALTO
BRUSCO**, casi el doble. Los dos son sospechosos, por razones opuestas.

Y la trampa clásica, la que nadie detecta mirando si el proceso "terminó bien":

```
¿Qué paso de carga_presupuesto terminó bien pero sin filas?
```

**Resumen por departamento**, un día, salió `EXITOSO` con **0 filas**. El proceso no falló, el correo se envió, el Excel llegó. Con
una hoja vacía adentro. Nadie se enteró.

> **Cómo lo resuelve:** tres columnas de `v_an_pasos`, todas precalculadas: `alerta_volumen` (compara con el mismo paso del día
> anterior del mismo período), `exito_silencioso` (terminó EXITOSO con 0 filas donde se esperaban datos) y la vista
> `v_an_banda_filas` (promedio ± 2 desviaciones). La banda está calculada en SQL justamente para que el agente no invente su propia
> fórmula cada vez que se lo preguntas.

**Lo que te llevas:** el hallazgo más valioso de la semana, y es uno que nadie estaba buscando. "Terminó bien" no significa "trajo
datos".

---

## Día 6 (lunes) · "¿Esto lo lanza alguien o está programado?"

Entra una persona nueva al equipo y hay que explicarle qué se opera y qué está automatizado. Tú crees saberlo. Preguntas igual.

```
¿Qué está programado y qué se corre a mano?
```

La tabla deja ver algo incómodo: `reporte_actividad` está programado en PC-ANALISTA a las 06:55, **y además** alguien lo lanza a
mano desde PC-SOPORTE, decenas de veces. Dos equipos, el mismo proceso.

```
¿Cuántas veces se lanzó a mano reporte_actividad desde PC-SOPORTE?
```

Son 51 lanzamientos. Nadie lo había contado. Eso es tiempo de una persona haciendo a mano algo que ya está automatizado, o una
automatización que no está funcionando y alguien tapa a mano todos los días.

```
¿Qué procesos no están programados en ninguna máquina?
```

`estadistica_consumo` no tiene horario: todas sus corridas son a mano. Incluida la que te arruinó el miércoles.

> **Cómo lo resuelve:** `v_an_programacion` no lee ninguna configuración de tareas programadas: deduce el horario de los datos. Si un
> proceso arranca en el mismo minuto en 5 días o más, y eso cubre la mitad o más de los días en que corre en ese equipo, lo clasifica
> como PROGRAMADO. El resto es A MANO. La unidad es proceso + equipo, por eso ve que el mismo proceso está programado en una máquina
> y a mano en otra.

**Lo que te llevas:** el inventario real de lo que está automatizado, que no es el que estaba en la documentación.

---

## Día 7 (martes) · La cadena de la madrugada no publicó

06:40 de la mañana. El tablero del área comercial está vacío. La cadena es `sp_carga_base` → `sp_transforma` → `sp_publica`, tres
procesos encadenados en SRV-BI, cada uno arranca cuando termina el anterior.

```
Muéstrame la cadena de procesos de ayer.
```

Sale la secuencia del día con sus horas de inicio y fin. Y se ve el corte: `sp_carga_base` arrancó a las 06:00 y **falló**;
`sp_transforma` y `sp_publica` no llegaron a ejecutarse. No fallaron: no corrieron. Son dos cosas distintas y es la confusión más
común en una cadena.

```
¿En qué paso falló sp_carga_base y con qué error?
```

`Carga de tablas base`, con `OperationalError: Se perdio la conexion con el servidor de origen`. El problema está en el origen, no
en tu código. Y para saber si ya se resolvió:

```
¿Se relanzó sp_carga_base después?
```

Sí, a las 07:10, a mano, y esa vez completó la cadena. Para cerrar, la mirada del mes:

```
¿Cuál es el tipo de error más común este mes?
```

Ahí aparece la racha: tres días seguidos con `The EXECUTE permission was denied on the object sp_publica`. Un permiso que alguien
quitó y nadie repuso. Tres días del tablero desactualizado que nadie reportó.

> **Cómo lo resuelve:** `v_an_corridas` guarda por corrida el `paso_culpable`, la `familia_error` (el tipo de error, antes de los dos
> puntos) y `modo` (programada o a mano). Agrupando por familia salen las rachas; ordenando por hora sale la cadena. La misma vista
> responde "qué pasó anoche" y "qué nos está pasando este mes".

**Lo que te llevas:** la diferencia entre *falló* y *no corrió*, y un problema de permisos de tres días que estaba invisible.

---

## Día 8 (miércoles) · "El respaldo tarda cada vez más"

El área de infraestructura comenta de pasada que las copias de seguridad están demorando. No tienen números, es una sensación.

```
¿Cuánto ha demorado respaldo_nocturno cada día este mes?
```

La serie sube. Despacio, pero sube todos los días. Para descartar lo obvio:

```
¿Cuántas filas procesó respaldo_nocturno cada día?
```

Las mismas 120, siempre. Mismo trabajo, cada vez más tiempo. Eso es degradación real, no crecimiento de datos: disco fragmentado,
espacio que se acaba, un índice que se deterioró.

```
¿Cuál es el paso más lento de respaldo_nocturno?
```

`Respaldo completo`, que se lleva el 80 % del tiempo. Ahí es donde hay que mirar.

> **Cómo lo resuelve:** `v_an_pasos` tiene `seg_por_millar` (segundos por cada mil filas), que es la forma honesta de comparar
> rendimiento entre días con volúmenes distintos. Si las filas no cambian y los segundos suben, el problema es el entorno.

**Lo que te llevas:** una sensación convertida en una curva, que es lo que hace falta para pedir presupuesto o una ventana de
mantenimiento.

---

## Día 9 (jueves) · La revisión de salud de todos los procesos

Una vez al mes toca mirar el conjunto, no un proceso. Esta es la pregunta de una sola línea que reemplaza a esa revisión.

```
¿Cómo está cada proceso?
```

El semáforo devuelve tres cosas que nadie había reportado:

- **`sync_catalogo` — COLGADA.** Arrancó hace dos días a las 14:30 y sigue en `INICIADO`. Nunca cerró su registro. Nadie se dio
  cuenta porque un proceso colgado no manda correo de error: simplemente no manda nada.
- **`export_antiguo` — INACTIVO.** No corre desde hace semanas. O lo apagaron y nadie actualizó la documentación, o se cayó la tarea
  programada y nadie lo notó. Las dos posibilidades valen la pena.
- **`sync_catalogo`** además tiene una corrida vieja marcada **ABANDONADO**: murió sin cerrar y se detectó en el arranque siguiente.

```
¿Qué corridas llevan más de 12 horas abiertas?
```

```
¿Qué proceso lleva más días sin correr?
```

> **Cómo lo resuelve:** `v_an_programacion.semaforo` combina el estado de la última corrida con los días transcurridos: COLGADA si
> sigue en INICIADO, ATENCION si la última no terminó bien, INACTIVO si pasaron más de 7 días. El silencio es un síntoma, y es el
> único que no se ve en ningún log de errores: un proceso que no corre no escribe nada.

**Lo que te llevas:** dos procesos en mal estado que no habían generado ni una sola alerta, porque fallar hace ruido y dejar de
correr no.

---

## Día 10 (viernes) · El informe del mes

Toca reportar. Antes esto era una tarde de Excel.

```
¿Cuántas corridas hubo este mes y cuántas terminaron bien?
```

```
Muéstrame la línea de tiempo de fallas de los últimos 60 días.
```

```
¿En qué día de la semana y a qué hora se concentran las fallas?
```

```
¿Hubo reintentos del mismo período en carga_presupuesto?
```

Esta última destapa un día que parecía normal: **tres corridas del mismo período**, dos fallidas y la tercera buena. La primera
falló en la validación de volumen, la segunda en la escritura porque **el Excel estaba abierto en Excel** (`PermissionError:
Archivo bloqueado`), y la tercera, a las 08:47, entregó. Desde afuera, ese día el reporte llegó y nadie preguntó nada. Desde los
logs, costó tres intentos y 47 minutos.

```
¿Cuántas corridas se omitieron por ser día no laborable?
```

Un feriado, con la corrida registrada como `EXITOSO` sin pasos y el motivo `DIA_NO_LABORABLE`. Importa para el informe: ese día
no hubo reporte, y está bien que no lo hubiera. Un conteo de "días sin entrega" que no distinga eso miente.

> **Cómo lo resuelve:** `v_an_corridas` guarda el período procesado (`periodo_anio`, `periodo_mes`) aparte del día en que corrió.
> Por eso distingue un reintento del mismo período de un reproceso legítimo de un mes anterior, que también existe en el historial y
> no debe contarse como falla.

**Lo que te llevas:** el informe mensual en diez minutos, y dos hallazgos para la próxima reunión de equipo.

---

## Lo que cambió

| Pregunta | Antes | Con el agente |
|---|---|---|
| ¿Cuánto demora? | abrir el log, restar horas a mano | una pregunta |
| ¿Se entregó el reporte? | revisar carpeta de salida y preguntar por el correo | una pregunta, con la definición ya escrita |
| ¿Por qué tardó más hoy? | comparar a ojo con días anteriores | se compara contra su propia mediana |
| ¿Había algo corriendo en paralelo? | abrir los logs de los otros 6 procesos y cruzarlos por hora | una pregunta |
| ¿El volumen tiene sentido? | criterio personal | banda calculada, retroceso y salto marcados |
| ¿Qué está programado? | la documentación, que estaba desactualizada | se deduce de los datos |
| ¿Hay algo colgado o apagado? | nadie lo revisaba | el semáforo |

Y las tres preguntas que ningún log por separado contesta, porque la respuesta está en el cruce:

1. **¿Con qué se solapó mi proceso?** Está en el log del otro proceso.
2. **¿Mi proceso fue el que más tardó?** Está en la comparación con los otros seis.
3. **¿Qué dejó de correr?** No está en ningún log: es la ausencia de filas.

## Los límites, para no venderlo de más

- **No dice por qué.** Dice qué paso falló y con qué error. La causa (un permiso quitado, un disco lleno, un Excel abierto) la pones
  tú leyendo ese error.
- **No vigila lo que no está declarado.** La regla de entrega existe para `carga_presupuesto` y `scraper_desastres_2026`. Para otro
  proceso hay que agregarlo en `v_an_entrega` y volver a ejecutar `12_gold_logs`.
- **No predice.** Describe lo que ya pasó.
- **No avisa solo.** Hay que preguntarle. Es una herramienta de investigación, no un sistema de alertas.
- **Si el día no tiene corridas, lo dice.** No inventa un cero.

## Cómo seguir

Las preguntas de este tutorial están pensadas para copiarse y pegarse en el chat del agente, en orden o sueltas. El catálogo
completo, agrupado por tema, está en `ALCANCE.md`. Las ocho preguntas de ejemplo que el agente tiene configuradas y los ocho
benchmarks de control están en la parte 8 de `13_agente.md`.
