"""Fechas de calendario para el chat, independientes del idioma del servidor."""

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre")
REFERENCIAS = {
    "anteayer": (-2, "anteayer fue"), "ayer": (-1, "ayer fue"),
    "hoy": (0, "hoy es"), "manana": (1, "mañana será"),
    "pasado manana": (2, "pasado mañana será"),
}
MOMENTO = r"pasado manana|manana|anteayer|ayer|hoy"
DIA_SEMANA = r"lunes|martes|miercoles|jueves|viernes|sabado|domingo"
PREGUNTA = re.compile(
    r"(?:que (?:dia(?: de la semana)?|fecha)(?: (?:es|sera|fue|era|cae|estamos|estaremos))?"
    r"|(?:en|a) que (?:dia|fecha) (?:estamos|estaremos)"
    r"|cual es la fecha|(?:la )?fecha)"
)
SALUDO = re.compile(
    r"^(?:(?:hola|oye|aura|y|buenos dias|buenas tardes|buenas noches|por favor|"
    r"quisiera saber|quiero saber|me gustaria saber|me puedes decir|puedes decirme|dime|"
    r"(?:estas )?segur[oa](?: de)? que|es (?:cierto|verdad) que) )+"
)


def hora_del_chat(zona, instante=None):
    instante = instante or datetime.now(timezone.utc)
    try:
        tz = ZoneInfo(zona) if zona else timezone.utc
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    return instante.astimezone(tz)


def fecha_larga(fecha):
    return f"{DIAS[fecha.weekday()]} {fecha.day} de {MESES[fecha.month - 1]} de {fecha.year}"


def contexto_fecha(ahora):
    hoy = ahora.date()
    return (f"Referencia de calendario ({ahora.tzinfo}): hoy es {fecha_larga(hoy)}; "
            f"mañana será {fecha_larga(hoy + timedelta(days=1))}. "
            "En el chat, cuando des una fecha concreta, escribe el nombre del día de la semana "
            "si lo conoces, el día del mes en cifras y el mes en palabras. Si incluyes el año, "
            "escríbelo en cifras. Aplica este formato también a los feriados. ")


_MES = "|".join(MESES)
_FECHA_H = rf"(\d{{1,2}}) de ({_MES})"
_TIPO = r"(no bisiesto|bisiesto|comun|normal)"
_VERBO = r"(?:cae|es|fuera|cayera) (?:en )?"
_PREGUNTA_H = rf"[, ]+(?:en )?que dia(?: de la semana)? (?:caera|cae|sera|seria) (?:el )?{_FECHA_H}(?: de ese mismo ano| del mismo ano| de ese ano)?[? ]*"
_HIPOTETICAS = (
    (re.compile(rf"si (?:el )?{_FECHA_H} (?:de|en) un ano {_TIPO} {_VERBO}({DIA_SEMANA})" + _PREGUNTA_H), (0,1,2,3,4,5)),
    (re.compile(rf"en un ano {_TIPO}[, ]+si (?:el )?{_FECHA_H} {_VERBO}({DIA_SEMANA})" + _PREGUNTA_H), (1,2,0,3,4,5)),
    (re.compile(rf"si (?:el )?{_FECHA_H} {_VERBO}({DIA_SEMANA}) (?:de|en) un ano {_TIPO}" + _PREGUNTA_H), (0,1,3,2,4,5)),
)

def calendario_hipotetico(consulta):
    consulta = re.sub(r"[,¿?]", " ", consulta.casefold())
    consulta = " ".join(consulta.translate(str.maketrans("áéíóúñ", "aeioun")).split())
    for patron, orden in _HIPOTETICAS:
        m = patron.fullmatch(consulta)
        if m:
            d1, mes1, tipo, dia, d2, mes2 = (m.groups()[i] for i in orden)
            break
    else:
        return None
    # Representative year only supplies month lengths, not the weekday.
    ano = 2000 if tipo == "bisiesto" else 2001
    try:
        inicio = date(ano, MESES.index(mes1) + 1, int(d1))
        fin = date(ano, MESES.index(mes2) + 1, int(d2))
    except ValueError:
        return "Una de las fechas no existe en el tipo de año indicado."
    diferencia = (fin - inicio).days
    dias_normalizados = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
    resultado = DIAS[(dias_normalizados.index(dia) + diferencia) % 7]
    return (f"El {int(d2)} de {mes2} cae en {resultado}. "
            f"La diferencia entre las fechas es de {diferencia} días "
            f"(desplazamiento de {diferencia % 7} días módulo 7).")

def respuesta_calendario(normal, ahora):
    """Recibe la pregunta normalizada y solo resuelve consultas completas de calendario."""
    consulta = SALUDO.sub("", normal).removesuffix(" por favor")
    hipotetica = calendario_hipotetico(consulta)
    if hipotetica is not None:
        return hipotetica
    principio = re.match(rf"^({MOMENTO}) ", consulta)
    final = re.search(rf" ({MOMENTO})$", consulta)
    if principio and final:
        return None
    referencia = "hoy"
    if principio:
        referencia = principio[1]
        consulta = consulta[principio.end():]
    elif final:
        referencia = final[1]
        consulta = consulta[:final.start()].removesuffix(" de")

    confirma = re.fullmatch(rf"(?:es|sera|fue|era) ({DIA_SEMANA})", consulta)
    if not confirma and not PREGUNTA.fullmatch(consulta):
        return None

    dias, inicio = REFERENCIAS[referencia]
    fecha = ahora.date() + timedelta(days=dias)
    prefijo = ""
    if confirma:
        dia = DIAS[fecha.weekday()].replace("é", "e").replace("á", "a")
        prefijo = "Sí, " if confirma[1] == dia else "No, "
    zona = " (UTC)" if str(ahora.tzinfo) == "UTC" else ""
    return f"{prefijo}{inicio if prefijo else inicio.capitalize()} {fecha_larga(fecha)}{zona}."

