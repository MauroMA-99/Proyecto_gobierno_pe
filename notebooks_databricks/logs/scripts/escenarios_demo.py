"""Procesos simulados como si fueran de producción, para ejercitar el análisis de monitoreo (los usa sembrar_historial.py).

Cada caso está puesto a propósito para que un análisis tenga algo que mostrar. Las fechas son relativas a hoy (hora de
Lima): el historial va desde el día 1 del mes anterior (o del anterior a ese, si hoy es antes del día 10) hasta ayer.
Los datos son deterministas: la misma fecha de ejecución produce exactamente las mismas corridas.

Equipos: SRV-BI y SRV-DB (servidores), PC-ANALISTA y PC-SOPORTE (estaciones). host_name es el equipo que LANZA la corrida.
Todas las filas llevan environment = 'PROD' y la marca "sembrado" en parametros, que solo sirve para poder borrarlas.
"""
import calendar
import json
import random
import uuid
from datetime import date, datetime, time, timedelta, timezone

ENTORNO = "PROD"
LIMA = timedelta(hours=-5)  # America/Lima = UTC-5 todo el año

SRV_BI, SRV_DB, PC_ANALISTA, PC_SOPORTE = "SRV-BI", "SRV-DB", "PC-ANALISTA", "PC-SOPORTE"
USUARIOS = {SRV_BI: "svc_etl", SRV_DB: "svc_bd", PC_ANALISTA: "analista", PC_SOPORTE: "soporte"}

PRESUPUESTO = "carga_presupuesto"   # el proceso principal: 8 pasos y entrega por correo
SP_BASE = "sp_carga_base"           # cadena de la madrugada: base -> transforma -> publica
SP_TRANSFORMA = "sp_transforma"
SP_PUBLICA = "sp_publica"
RESPALDO = "respaldo_nocturno"      # se degrada de verdad: tarda cada vez más con las mismas filas
ACTIVIDAD = "reporte_actividad"     # mismo código en dos equipos: uno programado y otro a mano
CONSUMO = "estadistica_consumo"     # solo a mano: reintentos, interrupciones y solapamientos
CATALOGO = "sync_catalogo"          # deja una corrida ABANDONADO y una colgada (INICIADO)
ANTIGUO = "export_antiguo"          # dejó de ejecutarse: debe verse como inactivo

PASO_ENVIO = "Envio del correo"
FERIADOS = {(1, 1), (5, 1), (6, 29), (7, 23), (7, 28), (7, 29), (8, 6), (8, 30), (10, 8), (11, 1), (12, 8), (12, 9), (12, 25)}

ERR_VOLUMEN = "RuntimeError: Validacion de volumen fallida: los ultimos 3 dias no alcanzan el umbral."
ERR_BLOQUEADO = "PermissionError: Archivo bloqueado: salida\\{archivo} (esta abierto en Excel)"
ERR_CONEXION = "OperationalError: ('08S01', 'Se perdio la conexion con el servidor de origen')"
ERR_COLUMNA = "ProgrammingError: ('42S22', \"Invalid column name 'COD_META'\")"
ERR_PERMISO = "ProgrammingError: ('42000', 'The EXECUTE permission was denied on the object sp_publica')"
ERR_VISTA = "ProgrammingError: ('42S02', \"Invalid object name 'vw_actividad'\")"
ERR_MANUAL = "KeyboardInterrupt: "


def paso(nombre, destino, tipo, accion, seg, filas=None, bytes_=None, reint=0):
    return dict(nombre=nombre, destino=destino, tipo=tipo, accion=accion, ms=max(1, int(seg * 1000)), filas=filas,
                bytes=bytes_, reint=reint, estado="EXITOSO", error=None)


def cortar(pasos, nombre, error, estado="FALLIDO", seg=None):
    """El paso `nombre` falla con una excepción: queda con su error y los pasos siguientes no llegan a ejecutarse."""
    i = next(i for i, p in enumerate(pasos) if p["nombre"] == nombre)
    malo = dict(pasos[i], estado=estado, error=error, filas=None, bytes=None)
    if seg is not None:
        malo["ms"] = int(seg * 1000)
    return pasos[:i] + [malo]


def es_habil(d):
    return d.weekday() != 6 and (d.month, d.day) not in FERIADOS


def habiles_del_mes(anio, mes, hasta=31):
    ultimo = min(hasta, calendar.monthrange(anio, mes)[1])
    return sum(es_habil(date(anio, mes, i)) for i in range(1, ultimo + 1))


def hora(d, h, m, s=0, ms=0):
    return datetime.combine(d, time(h, m, s, ms * 1000))


class Historial:
    """Acumula corridas con la misma forma y las mismas reglas que escribe pipeline_logger."""

    def __init__(self):
        self.corridas = []   # (fila de log_principal, [filas de log_detalle])
        self.notas = []      # (fecha, proceso, qué se sembró): sirve para comprobar las respuestas del agente

    def nota(self, d, proceso, texto):
        self.notas.append((d, proceso, texto))

    def agregar(self, proceso, equipo, inicio, pasos, parametros, disparo="MANUAL", sin_cerrar=None, arranque_ms=None):
        """inicio: fecha y hora en Lima. Devuelve el fin en hora de Lima (None si la corrida no cerró)."""
        clave = f"{proceso}|{equipo}|{inicio.isoformat()}"
        r = random.Random(clave)
        run_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sembrado/{clave}"))
        a_utc = lambda t: (t - LIMA).replace(tzinfo=timezone.utc)
        iso = lambda t: a_utc(t).isoformat(timespec="milliseconds")
        params = json.dumps(dict(parametros, sembrado=True, disparo=disparo), ensure_ascii=False, sort_keys=True)
        usuario = USUARIOS[equipo]

        if sin_cerrar:  # INICIADO (colgada) o ABANDONADO: sin fin, sin totales y sin pasos
            error = "Proceso terminó sin cerrar el registro" if sin_cerrar == "ABANDONADO" else None
            self.corridas.append(((run_id, proceso, ENTORNO, sin_cerrar, iso(inicio), None, None, None, None, None, None,
                                   usuario, equipo, params, error, None), []))
            return None

        t = inicio + timedelta(milliseconds=r.randint(2, 20) if arranque_ms is None else arranque_ms)
        detalle, filas_total, bytes_total, fallidos = [], 0, 0, 0
        for n, p in enumerate(pasos, 1):
            fin_paso = t + timedelta(milliseconds=p["ms"])
            fallidos += p["estado"] != "EXITOSO"
            if p["estado"] == "EXITOSO" and p["accion"] == "WRITE" and p["filas"]:
                filas_total += p["filas"]
            if p["estado"] == "EXITOSO" and p["accion"] == "DOWNLOAD" and p["bytes"]:
                bytes_total += p["bytes"]
            detalle.append((run_id, n, p["nombre"], p["destino"], p["tipo"], p["accion"], p["filas"], p["bytes"], p["reint"],
                            p["estado"], p["error"], iso(t), iso(fin_paso), p["ms"], None))
            t = fin_paso + timedelta(milliseconds=r.randint(1, 3))
        fin = t + timedelta(milliseconds=r.randint(1, 3))
        if not pasos:
            fin = inicio + timedelta(milliseconds=r.randint(300, 900))
        malo = next((p for p in pasos if p["estado"] != "EXITOSO"), None)
        estado = "EXITOSO" if malo is None else malo["estado"]
        self.corridas.append(((run_id, proceso, ENTORNO, estado, iso(inicio), iso(fin),
                               int((fin - inicio).total_seconds() * 1000), filas_total, bytes_total, len(pasos), fallidos,
                               usuario, equipo, params, malo["error"] if malo else None, None), detalle))
        return fin


# ----------------------------------------------------------------------------------------------- proceso principal
def pasos_presupuesto(r, d, anio, mes, filas):
    excel = int(filas * 1.45) + 180
    return [
        paso("Validacion de volumen", "api/presupuesto/dias", "API", "VALIDATE", r.uniform(1.0, 2.0), filas=d.day),
        paso("Descarga", "api/presupuesto/ejecucion.csv", "ARCHIVO_CSV", "DOWNLOAD", 2 + filas / 20000 + r.random(),
             bytes_=filas * 210),
        paso("Resumen global", "rs_global", "RESULTSET", "TRANSFORM", r.uniform(1.4, 2.6), filas=1),
        paso("Resumen por departamento", "rs_departamento", "RESULTSET", "TRANSFORM", r.uniform(1.2, 2.2), filas=25),
        paso("Resumen por entidad", "rs_entidad", "RESULTSET", "TRANSFORM", r.uniform(1.6, 2.4),
             filas=150 + d.day * 2 + r.randint(0, 3)),
        paso("Detalle de ejecucion", "rs_detalle", "RESULTSET", "TRANSFORM", 1.2 + filas / 40000 + r.uniform(0, 0.6),
             filas=filas),
        paso("Escritura del reporte", f"salida/Presupuesto_{anio}_{mes:02d}.xlsx", "ARCHIVO_EXCEL", "WRITE",
             6 + excel * 0.00048 + r.uniform(-0.8, 0.8), filas=excel),
        paso(PASO_ENVIO, "lista_presupuesto", "CORREO", "SEND", r.uniform(8, 14)),
    ]


def sembrar_presupuesto(h, dias, habiles, omitido):
    casos = {2: "reintentos", 4: "cero_filas", 5: "no_entregado", 8: "sin_correo", 11: "incompleto", 14: "lento",
             17: "retroceso", 20: "salto", 23: "sin_corrida", 26: "sin_automatica"}
    asignado = {habiles[-k]: v for k, v in casos.items()}
    lunes = [d for d in habiles if d.weekday() == 0 and d not in asignado]
    recientes = lunes[::-1]  # la laptop estaba apagada el lunes temprano: el último lunes libre y otro anterior
    tardes = dict(zip(recientes[:1] + (recientes[2:3] or recientes[1:2]), (39, 56)))
    automaticas = {}

    for d in dias:
        r = random.Random(f"{PRESUPUESTO}|{d}")
        base = {"anio": d.year, "mes": d.month}
        if d == omitido:
            h.agregar(PRESUPUESTO, PC_ANALISTA, hora(d, 8, 0, 2), [], {"omitido": "DIA_NO_LABORABLE"}, "AUTOMATICO")
            h.nota(d, PRESUPUESTO, "día no laborable: corrida EXITOSO sin pasos con omitido=DIA_NO_LABORABLE")
            continue
        if d not in habiles:
            continue
        caso = asignado.get(d)
        if caso == "sin_corrida":
            h.nota(d, PRESUPUESTO, "SIN CORRIDA: día hábil sin ninguna ejecución")
            continue
        filas = 500 + 1900 * habiles_del_mes(d.year, d.month, d.day) + r.randint(-120, 120)  # acumulado del mes
        if caso == "retroceso":
            filas = int(filas * 0.55)
            h.nota(d, PRESUPUESTO, "RETROCESO de volumen: el detalle cae a ~55 % (posible pérdida de datos)")
        if caso == "salto":
            filas = int(filas * 1.7)
            h.nota(d, PRESUPUESTO, "SALTO BRUSCO de volumen: el detalle sube ~70 %")
        pasos = pasos_presupuesto(r, d, d.year, d.month, filas)

        if caso == "sin_automatica":
            h.agregar(PRESUPUESTO, PC_ANALISTA, hora(d, 16, 40, 12), pasos, base)
            h.nota(d, PRESUPUESTO, "SIN AUTOMATICA: ese día solo hubo una corrida manual a las 16:40")
            continue
        params = dict(base)
        if caso == "no_entregado":
            pasos = cortar(pasos, "Validacion de volumen", ERR_VOLUMEN)
            h.nota(d, PRESUPUESTO, "NO ENTREGADO: falló la validación de volumen y nadie reprocesó")
        elif caso == "reintentos":
            pasos = cortar(pasos, "Validacion de volumen", ERR_VOLUMEN)
        elif caso == "sin_correo":
            pasos, params["envio"] = pasos[:-1], False
            h.nota(d, PRESUPUESTO, "CORRIO SIN ENTREGAR: terminó EXITOSO pero sin enviar el correo")
        elif caso == "incompleto":
            pasos = [p for p in pasos if p["nombre"] not in ("Resumen por departamento", "Resumen por entidad")]
            h.nota(d, PRESUPUESTO, "plantilla incompleta: 6 de 8 pasos (faltan los resúmenes por departamento y entidad)")
        elif caso == "cero_filas":
            pasos[3]["filas"] = 0
            h.nota(d, PRESUPUESTO, "éxito silencioso: 'Resumen por departamento' EXITOSO con 0 filas")
        elif caso == "lento":
            pasos[4]["ms"], pasos[6]["ms"] = 21000, pasos[6]["ms"] * 2
            h.nota(d, PRESUPUESTO, "corrida lenta: 'Resumen por entidad' ~10 veces su mediana y escritura al doble")

        atraso = tardes.get(d, 0)
        if atraso:
            h.nota(d, PRESUPUESTO, f"arranque tarde (lunes): {atraso} minutos después de las 08:00")
        inicio = hora(d, 8, atraso, r.randint(0, 4))
        automaticas[d] = inicio
        h.agregar(PRESUPUESTO, PC_ANALISTA, inicio, pasos, params, "AUTOMATICO")

        if caso == "reintentos":
            segundo = cortar(pasos_presupuesto(r, d, d.year, d.month, filas), "Escritura del reporte",
                             ERR_BLOQUEADO.format(archivo=f"Presupuesto_{d.year}_{d.month:02d}.xlsx"))
            h.agregar(PRESUPUESTO, PC_ANALISTA, hora(d, 8, 25, 10), segundo, base)
            h.agregar(PRESUPUESTO, PC_ANALISTA, hora(d, 8, 47, 5), pasos_presupuesto(r, d, d.year, d.month, filas), base)
            h.nota(d, PRESUPUESTO, "reintentos del mismo período: 3 corridas (2 fallidas) y se entrega en la tercera")

    # reprocesos manuales del mes anterior: traen el volumen completo de ese mes (no deben deformar la curva)
    ultimo = (habiles[-1].year, habiles[-1].month)
    libres = [d for d in habiles if (d.year, d.month) == ultimo and d not in asignado]
    for d in libres[1:4:2]:
        previo = date(d.year, d.month, 1) - timedelta(days=1)
        r = random.Random(f"reproceso|{d}")
        filas = 500 + 1900 * habiles_del_mes(previo.year, previo.month) + r.randint(-120, 120)
        h.agregar(PRESUPUESTO, PC_ANALISTA, hora(d, 15, 10, 8), pasos_presupuesto(r, d, previo.year, previo.month, filas),
                  {"anio": previo.year, "mes": previo.month})
        h.nota(d, PRESUPUESTO, f"reproceso manual del mes {previo:%Y-%m} lanzado en {d:%Y-%m}")
    return automaticas, tardes


# --------------------------------------------------------------------------------------------- cadena de la madrugada
def cadena(h, d, inicio, con_publica, filas, falla=None, equipo=SRV_BI, disparo="AUTOMATICO"):
    """base -> transforma -> publica, en fila india: cada uno arranca milisegundos después de que termina el anterior.
    Si uno falla, los siguientes no se ejecutan (fallas correlacionadas)."""
    r = random.Random(f"cadena|{inicio.isoformat()}")
    base = [paso("Carga de tablas base", "stg.base", "TABLA_SQL", "EXECUTE", r.uniform(12, 20), filas=filas),
            paso("Registro de control", "ctl.cargas", "TABLA_SQL", "WRITE", r.uniform(0.4, 1.2), filas=filas)]
    if falla == "base":
        base = cortar(base, "Carga de tablas base", ERR_CONEXION, seg=31)
    fin = h.agregar(SP_BASE, equipo, inicio, base, {}, disparo)
    if falla == "base":
        return
    transforma = [paso("Transformacion", "dw.hechos", "TABLA_SQL", "WRITE", r.uniform(0.3, 0.9), filas=filas - r.randint(5, 40))]
    if falla == "transforma":
        transforma = cortar(transforma, "Transformacion", ERR_COLUMNA)
    fin = h.agregar(SP_TRANSFORMA, equipo, fin + timedelta(milliseconds=3), transforma, {}, disparo, arranque_ms=1)
    if falla == "transforma" or not con_publica:
        return
    publica = [paso("Publicacion", "dm.publicado", "TABLA_SQL", "WRITE", r.uniform(0.3, 0.8), filas=filas // 10)]
    if falla == "publica":
        publica = cortar(publica, "Publicacion", ERR_PERMISO)
    h.agregar(SP_PUBLICA, equipo, fin + timedelta(milliseconds=4), publica, {}, disparo, arranque_ms=1)


def sembrar_cadena(h, dias):
    fallas = {dias[-9]: "base", dias[-18]: "transforma", dias[-13]: "publica", dias[-12]: "publica", dias[-11]: "publica"}
    for i, d in enumerate(dias):
        r = random.Random(f"cadena-dia|{d}")
        filas = 11800 + i * 12 + r.randint(-250, 250)
        falla = fallas.get(d)
        cadena(h, d, hora(d, 6, 0, 0, r.randint(10, 900)), True, filas, falla)
        cadena(h, d, hora(d, 6, 30, 0, r.randint(10, 900)), False, filas + r.randint(0, 90))
        if falla == "base":
            cadena(h, d, hora(d, 7, 10, 25), True, filas, disparo="MANUAL")
            h.nota(d, SP_BASE, "falla la carga base a las 06:00: transforma y publica no corren; se relanza a mano a las 07:10")
        elif falla == "transforma":
            h.nota(d, SP_TRANSFORMA, "falla transforma a las 06:00 (columna inválida): publica no corre")
        elif i % 7 == 3:  # alguien relanza la carga base a mano de vez en cuando, desde el mismo servidor
            h.agregar(SP_BASE, SRV_BI, hora(d, r.randint(11, 16), r.randint(0, 59), r.randint(0, 59)),
                      [paso("Carga de tablas base", "stg.base", "TABLA_SQL", "EXECUTE", r.uniform(12, 20), filas=filas),
                       paso("Registro de control", "ctl.cargas", "TABLA_SQL", "WRITE", r.uniform(0.4, 1.2), filas=filas)], {})
    h.nota(dias[-13], SP_PUBLICA, "racha de 3 días seguidos con permiso denegado en publica (causa externa)")


# ------------------------------------------------------------------------------------------------------ otros procesos
def sembrar_respaldo(h, dias):
    for i, d in enumerate(dias):
        r = random.Random(f"{RESPALDO}|{d}")
        total = 38 + 0.6 * i + r.uniform(-1.5, 1.5)
        h.agregar(RESPALDO, SRV_DB, hora(d, 22, 0, r.randint(0, 3)), [
            paso("Respaldo completo", "backup/dw.bak", "ARCHIVO", "BACKUP", total * 0.80, bytes_=850 * 1024 * 1024),
            paso("Verificacion del respaldo", "backup/dw.bak", "ARCHIVO", "VALIDATE", total * 0.15),
            paso("Copia al repositorio", "repositorio/dw.bak", "ARCHIVO", "WRITE", total * 0.05, filas=120),
        ], {}, "AUTOMATICO")
    h.nota(dias[-1], RESPALDO, "degradación real: la duración crece cada día con las mismas 120 filas")


def pasos_actividad(r):
    filas = 700 + r.randint(0, 200)
    return [paso("Consulta de actividad", "vw_actividad", "RESULTSET", "TRANSFORM", r.uniform(6, 14), filas=filas),
            paso("Generar reporte", "salida/actividad.xlsx", "ARCHIVO_EXCEL", "WRITE", r.uniform(18, 32), filas=filas),
            paso("Envio del correo", "lista_actividad", "CORREO", "SEND", r.uniform(8, 15))]


def sembrar_actividad(h, habiles, tardes):
    for d in habiles:
        r = random.Random(f"{ACTIVIDAD}|{d}")
        h.agregar(ACTIVIDAD, PC_ANALISTA, hora(d, 6, 55 + (3 if d in tardes else 0), r.randint(0, 4)), pasos_actividad(r), {},
                  "AUTOMATICO")
        if d == habiles[-7]:
            h.agregar(ACTIVIDAD, PC_SOPORTE, hora(d, 8, 19, 21), cortar(pasos_actividad(r), "Consulta de actividad", ERR_VISTA), {})
            h.agregar(ACTIVIDAD, PC_SOPORTE, hora(d, 11, 2, 40), pasos_actividad(r), {})
            h.agregar(ACTIVIDAD, PC_SOPORTE, hora(d, 15, 29, 19), pasos_actividad(r), {})
            h.nota(d, ACTIVIDAD, "vista inexistente a las 08:19 desde PC-SOPORTE y dos reintentos a mano")
        elif r.random() < 0.65:
            for minuto in r.sample(range(9 * 60 + 5, 17 * 60), r.choice([1, 1, 2])):
                h.agregar(ACTIVIDAD, PC_SOPORTE, hora(d, minuto // 60, minuto % 60, r.randint(0, 59)), pasos_actividad(r), {})
    d = habiles[-2]  # solapamiento entre equipos distintos: coincide con el tercer intento del proceso principal
    h.agregar(ACTIVIDAD, PC_SOPORTE, hora(d, 8, 47, 25), pasos_actividad(random.Random(f"solape|{d}")), {})
    h.nota(d, ACTIVIDAD, f"solapamiento con {PRESUPUESTO} desde OTRO equipo (08:47)")


def pasos_consumo(r):
    filas = 3000 + r.randint(0, 2500)
    return [paso("Extraccion de consumo", "vw_consumo", "RESULTSET", "TRANSFORM", r.uniform(4, 9), filas=filas),
            paso("Consolidado por especialidad", "rs_consolidado", "RESULTSET", "TRANSFORM", r.uniform(2, 6), filas=filas // 20),
            paso("Escritura del Excel", "salida/consumo.xlsx", "ARCHIVO_EXCEL", "WRITE", r.uniform(9, 18), filas=filas)]


def sembrar_consumo(h, habiles, automaticas):
    rafaga, interrumpidos, solapes = habiles[-16], {habiles[-6], habiles[-9], habiles[-10]}, [habiles[-3], habiles[-12]]
    for d in habiles:
        r = random.Random(f"{CONSUMO}|{d}")
        if d == rafaga:
            horas = [(18, 6), (18, 31), (18, 58), (19, 24), (19, 50), (20, 17), (20, 44), (21, 15), (22, 3), (22, 51), (23, 39)]
            for n, (hh, mm) in enumerate(horas):
                pasos = pasos_consumo(r)
                if n in (2, 6):
                    pasos = cortar(pasos, "Escritura del Excel", ERR_BLOQUEADO.format(archivo="consumo.xlsx"))
                h.agregar(CONSUMO, PC_ANALISTA, hora(d, hh, mm, r.randint(0, 59)), pasos, {})
            h.nota(d, CONSUMO, "11 corridas en una noche, 2 con el archivo bloqueado")
        elif d in interrumpidos:
            h.agregar(CONSUMO, PC_ANALISTA, hora(d, 10, 5, 27),
                      cortar(pasos_consumo(r), "Extraccion de consumo", ERR_MANUAL, "INTERRUMPIDO", seg=95), {})
            h.agregar(CONSUMO, PC_ANALISTA, hora(d, 10, 32, 28), pasos_consumo(r), {})
            h.nota(d, CONSUMO, "interrumpida a mano (KeyboardInterrupt) y relanzada")
        elif r.random() < 0.35:
            minuto = r.randrange(10 * 60, 19 * 60)
            h.agregar(CONSUMO, PC_ANALISTA, hora(d, minuto // 60, minuto % 60, r.randint(0, 59)), pasos_consumo(r), {})
    for d in solapes:
        if d in automaticas:
            h.agregar(CONSUMO, PC_ANALISTA, automaticas[d] + timedelta(seconds=15), pasos_consumo(random.Random(f"solape-c|{d}")), {})
            h.nota(d, CONSUMO, f"solapamiento con {PRESUPUESTO} en la MISMA máquina")


def sembrar_catalogo(h, dias, hoy):
    programadas = [d for d in dias if d.weekday() in (1, 4) and d < hoy - timedelta(days=2)]  # martes y viernes
    for n, d in enumerate(programadas):
        r = random.Random(f"{CATALOGO}|{d}")
        if n == len(programadas) - 4:
            h.agregar(CATALOGO, PC_SOPORTE, hora(d, 14, 30, 3), [], {}, "AUTOMATICO", sin_cerrar="ABANDONADO")
            h.nota(d, CATALOGO, "corrida ABANDONADO (murió sin cerrar el registro)")
            continue
        h.agregar(CATALOGO, PC_SOPORTE, hora(d, 14, 30, r.randint(0, 4)), [
            paso("Leer catalogo", "api/catalogo", "API", "DOWNLOAD", r.uniform(3, 7), bytes_=r.randint(2, 5) * 1024 * 1024),
            paso("Actualizar tabla", "dw.catalogo", "TABLA_SQL", "WRITE", r.uniform(2, 5), filas=4200 + n * 15),
        ], {}, "AUTOMATICO")
    d = hoy - timedelta(days=2)
    h.agregar(CATALOGO, PC_SOPORTE, hora(d, 14, 30, 2), [], {}, "AUTOMATICO", sin_cerrar="INICIADO")
    h.nota(d, CATALOGO, "corrida COLGADA: sigue en INICIADO")


def sembrar_antiguo(h, dias):
    for d in dias[:12]:
        r = random.Random(f"{ANTIGUO}|{d}")
        h.agregar(ANTIGUO, SRV_DB, hora(d, 20, 0, r.randint(0, 3)), [
            paso("Exportar datos", "export/legado.csv", "ARCHIVO_CSV", "WRITE", r.uniform(8, 14), filas=900 + r.randint(0, 60)),
        ], {}, "AUTOMATICO")
    h.nota(dias[11], ANTIGUO, "última corrida: desde entonces está inactivo")


def generar(hoy):
    """Devuelve (corridas, notas) del historial simulado hasta AYER respecto a `hoy` (fecha de Lima)."""
    inicio = (hoy.replace(day=1) - timedelta(days=1)).replace(day=1)
    if hoy.day < 10:
        inicio = (inicio - timedelta(days=1)).replace(day=1)
    dias = [inicio + timedelta(days=i) for i in range((hoy - inicio).days)]
    habiles = [d for d in dias if es_habil(d)]
    feriados = [d for d in dias if (d.month, d.day) in FERIADOS and d.weekday() != 6]
    omitido = feriados[-1] if feriados else habiles.pop(2)  # sin feriado en la ventana, se simula uno

    h = Historial()
    automaticas, tardes = sembrar_presupuesto(h, dias, habiles, omitido)
    sembrar_cadena(h, dias)
    sembrar_respaldo(h, dias)
    sembrar_actividad(h, habiles, tardes)
    sembrar_consumo(h, habiles, automaticas)
    sembrar_catalogo(h, dias, hoy)
    sembrar_antiguo(h, dias)
    h.corridas.sort(key=lambda c: c[0][4])
    return h.corridas, sorted(h.notas)
