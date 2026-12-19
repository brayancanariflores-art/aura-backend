"""Enrutamiento semántico conservador y verificación de restricciones explícitas."""
import re
import unicodedata
from dataclasses import dataclass

def normal(texto):
    return unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                   if not unicodedata.combining(c) or c == "\u0303"))

_NUMEROS = {"un":1,"una":1,"uno":1,"dos":2,"tres":3,"cuatro":4,"cinco":5,
            "seis":6,"siete":7,"ocho":8,"nueve":9,"diez":10,"once":11,
            "doce":12,"trece":13,"catorce":14,"quince":15,"dieciseis":16,
            "diecisiete":17,"dieciocho":18,"diecinueve":19,"veinte":20,
            "treinta":30,"cuarenta":40,"cincuenta":50,"cien":100}
_NOMBRES = {"erre":"r","ere":"r","ese":"s","ele":"l","eme":"m","ene":"n","eñe":"ñ",
            "hache":"h","equis":"x","zeta":"z","be":"b","ce":"c","de":"d","efe":"f",
            "ge":"g","jota":"j","ka":"k","pe":"p","cu":"q","te":"t","uve":"v","ye":"y"}
_NUM = r"(?:\d{1,3}|" + "|".join(_NUMEROS) + r")"
_ORDINALES = {"primera":1,"segunda":2,"tercera":3,"cuarta":4,"quinta":5,
              "sexta":6,"septima":7,"octava":8,"novena":9,"decima":10,
              "undecima":11,"duodecima":12}
_ORD = r"(?:\d{1,3}(?:[.ºª])?|" + "|".join(_ORDINALES) + r")"
def ordinal(t):
    return _ORDINALES[t] if t in _ORDINALES else int(t.rstrip(".ºª"))

def numero(t):
    return int(t) if t.isdigit() else _NUMEROS[t]

@dataclass(frozen=True)
class Restricciones:
    letra: str | None = None
    limite_palabras: int | None = None
    minimo_palabras: int | None = None
    posiciones: tuple[tuple[int, str], ...] = ()
    sin_repeticiones: bool = False

def restricciones(texto):
    t = normal(texto)
    if not re.search(r"\b(?:describe|escribe|redacta|define|explica|resume|crea|responde|cuenta|formula|dime|genera)\b",t):
        return None
    letra = re.search(r"\b(?:sin\s+(?:usar|utilizar|emplear|incluir|escribir|la)|no\s+(?:uses|utilices|incluyas|escribas))\s+(?:la\s+)?letra\s+[\"'«“]?([^\W\d_]+)\b",t)
    prohibida = _NOMBRES.get(letra[1],letra[1]) if letra else None
    if prohibida and len(prohibida)!=1:
        prohibida=None
    minimos = []
    maximos = []
    for rango in re.finditer(rf"\bentre\s+({_NUM})\s+y\s+({_NUM})\s+palabras\b", t):
        minimos.append(numero(rango[1]))
        maximos.append(numero(rango[2]))
    for limite in re.finditer(
        rf"\b(menos de|como maximo|maximo(?: de)?|hasta|exactamente|no mas de|al menos)\s+({_NUM})\s+palabras\b", t
    ):
        tipo, cantidad = limite.groups()
        n = numero(cantidad)
        if tipo in ("al menos", "exactamente"):
            minimos.append(n)
        if tipo != "al menos":
            maximos.append(n - 1 if tipo == "menos de" else n)
    minimo = max(minimos, default=None)
    maximo = min(maximos, default=None)
    # Conserva los diacríticos de la palabra solicitada para la comparación exacta.
    original = unicodedata.normalize("NFC", texto.casefold())
    def palabra_exacta(m):
        a,b = m.span(2)
        return original[a:b] if len(original)==len(t) else m[2]
    posiciones = tuple((ordinal(m[1]), palabra_exacta(m)) for m in re.finditer(
        rf"\b(?:la\s+)?({_ORD})\s+palabra\s+(?:sea|es|debe\s+ser|tiene\s+que\s+ser)\s+[\"'«“]?([^\W\d_]+)", t))
    posiciones += tuple((ordinal(m[1]), palabra_exacta(m)) for m in re.finditer(
        r"\bpalabra\s+(?:numero\s+)?(\d{1,3})\s+(?:sea|es|debe\s+ser)\s+[\"'«“]?([^\W\d_]+)", t))
    sin_repeticiones = bool(re.search(r"\b(?:sin\s+repetir(?:\s+(?:las|ninguna))?\s+palabras?|ninguna\s+palabra\s+se\s+repita|no\s+(?:se\s+)?repit(?:a|an|as|e|en)\s+(?:ninguna\s+)?palabras?|palabras\s+(?:distintas|diferentes|unicas))\b",t))
    if prohibida is None and maximo is None and minimo is None and not posiciones and not sin_repeticiones:
        return None
    return Restricciones(prohibida,maximo,minimo,posiciones,sin_repeticiones)

def errores_restricciones(respuesta, r):
    errores=[]
    respuesta = unicodedata.normalize("NFC", respuesta)
    t=normal(respuesta)
    if r.letra and r.letra in t:
        errores.append("contiene la letra prohibida")
    palabras=re.findall(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*", respuesta, flags=re.UNICODE)
    if r.limite_palabras is not None and len(palabras)>r.limite_palabras:
        errores.append("supera el número máximo de palabras")
    if r.minimo_palabras is not None and len(palabras)<r.minimo_palabras:
        errores.append("no alcanza el número mínimo de palabras")
    tokens = [unicodedata.normalize("NFC", p.casefold()) for p in palabras]
    for posicion, palabra in r.posiciones:
        if posicion < 1 or posicion > len(tokens) or tokens[posicion-1] != palabra:
            errores.append(f"la palabra en posición {posicion} debe ser {palabra}")
    if r.sin_repeticiones and len(set(tokens)) != len(tokens):
        errores.append("hay palabras repetidas")
    # Las barras, guiones bajos, dígitos incrustados y caracteres invisibles
    # no son sustitutos aceptables de una letra en palabras de prosa.
    if (r.letra or r.posiciones or r.sin_repeticiones) and (re.search(r"[_|¦/\\]",respuesta)
            or re.search(r"(?<=[^\W\d_])\d|\d(?=[^\W\d_])",respuesta)
            or any(unicodedata.category(c)=="Cf" for c in respuesta)):
        errores.append("contiene sustituciones tipográficas o caracteres invisibles")
    if not palabras:
        errores.append("no contiene palabras")
    return errores

def seleccionar_revision(borrador, candidato, reglas, fallos_previos):
    """Conserva un borrador válido si la revisión incumple una restricción."""
    if not candidato or not candidato.strip():
        return borrador, fallos_previos
    candidato = candidato.strip()
    fallos = errores_restricciones(candidato, reglas) if reglas else []
    if fallos and not fallos_previos:
        return borrador, fallos_previos
    return candidato, fallos


_EXPLICITA = re.compile(r"\b(?:busca(?:r|me)?\s+(?:en|por)\s+(?:internet|la web)|(?:consulta|investiga|verifica)\s+(?:en|por|con)\s+(?:internet|la web|fuentes)|dame\s+(?:las\s+)?(?:noticias|fuentes|enlaces)|noticias de (?:hoy|ayer)|busqueda web)\b")
_ACTUAL = re.compile(r"\b(?:noticias?|actualidad|cotizacion(?:es)?|pronostico|clima|tiempo meteorologico|trafico|resultados deportivos|precio actual|ultimas noticias|que paso hoy|que ocurrio hoy|que esta pasando)\b")
def es_autosuficiente(texto):
    t=normal(texto)
    if _EXPLICITA.search(t):
        return False
    if restricciones(texto):
        return True
    edad=bool(re.search(r"\b(?:edad(?:es)?|anos)\b",t)
        and re.search(r"\b(?:triple|doble|mitad|cuadruple|cuantos anos|cuantas anos|dentro de|hace)\b",t)
        and re.search(rf"\b{_NUM}\b",t)
        and re.search(r"\b(?:tiene|tendra|tenia|si|calcula)\b",t))
    logica=bool(re.search(r"\b(?:acertijo|supongamos|supone|sup[oó]n|imagina|hipotetic[oa]|en una carrera|si hoy|si ayer)\b",t))
    return edad or logica

def requiere_busqueda_directa(texto):
    t=normal(texto)
    if _EXPLICITA.search(t):
        return True
    if es_autosuficiente(texto):
        return False
    return bool(_ACTUAL.search(t) or re.search(r"\b(?:busca(?:r|me)?|investiga|navega|informacion actualizada|fuentes externas|enlaces actuales)\b",t))

def necesita_revision(texto):
    t=normal(texto)
    return bool(es_autosuficiente(texto) or re.search(r"\b(?:por que|premisa|anacronismo|cronologia|acertijo|razona|demuestra|razonamiento|siglo|en que posicion|en que ano|miente|mentimos|mentirosos|dicen siempre la verdad|guerra|causas de|al mismo tiempo|a la vez)\b",t))
