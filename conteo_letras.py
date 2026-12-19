"""Conteo verificable de letras en palabras explícitas, sin inferir la ortografía."""
import re
import unicodedata

_LETRA = r"""["'“”‘’«»]?([^\W\d_])["'“”‘’«»]?"""
_PALABRA = r"""["'“”‘’«»]?([^\W\d_]{1,120})["'“”‘’«»]?"""
_PATRONES = [
    (re.compile(rf"¿?cu[aá]ntas?\s+(?:letras?\s+)?{_LETRA}\s+(?:hay|aparecen|tiene|contiene)\s+(?:en\s+)?(?:(?:la\s+)?palabra\s+)?{_PALABRA}[?!.]?", re.I), False),
    (re.compile(rf"how many\s+(?:letters?\s+)?{_LETRA}(?:'s|s)?\s+(?:are there\s+|are\s+)?in\s+(?:the word\s+)?{_PALABRA}[?!.]?", re.I), True),
]


_NOMBRES = {"a":"a","be":"b","ce":"c","de":"d","e":"e","efe":"f","ge":"g","hache":"h","i":"i","jota":"j","ka":"k","ele":"l","eme":"m","ene":"n","eñe":"ñ","o":"o","pe":"p","cu":"q","erre":"r","ere":"r","ese":"s","te":"t","u":"u","uve":"v","doble uve":"w","equis":"x","ye":"y","i griega":"y","zeta":"z"}
_NOMBRE_LETRA = r"""["'“”‘’«»]?([^\W\d_]{1,12}(?: (?:uve|griega))?)["'“”‘’«»]?"""
_SEPARACION = re.compile(
    r"(?<=[?!.])\s*(?:separa(?:r)?(?:\s+la\s+palabra|\s+las\s+letras)?\s+"
    r"(?:letra\s+por\s+letra|car[aá]cter\s+por\s+car[aá]cter)"
    r"(?:\s+y\s+(?:cu[eé]ntalas|cu[eé]ntalos|cuenta(?:\s+las\s+letras)?))?[.!?]?)$", re.I)
_PATRON_NATURAL = re.compile(
    rf"¿?cu[aá]ntas?\s+veces\s+(?:aparece|se\s+repite|est[aá]|figura)\s+(?:la\s+)?"
    rf"(?:letra\s+)?{_NOMBRE_LETRA}\s+en\s+(?:(?:la\s+)?palabra\s+)?{_PALABRA}[?!.]?", re.I)


_INVERSION = re.compile(
    rf"(?:aura[, :]*\s+)?(?:por favor[, :]*\s+)?"
    rf"(?:escribe|escribir|invierte|invertir|pon|dime)\s+(?:(?:la\s+)?palabra\s+)?{_PALABRA}"
    rf"\s+(?:completamente\s+)?(?:al\s+rev[eé]s|en\s+orden\s+inverso|de\s+atr[aá]s\s+hacia\s+adelante)"
    rf"(?:\s*,?\s*(?:dejando|conservando|manteniendo|sin cambiar)\s+(?:la\s+)?(?:tilde|tildes|acentos|diacr[ií]ticos)(?:\s+(?:exactamente\s+)?en\s+(?:la\s+)?misma\s+letra)?)?[.!?]?", re.I)
_INVERSION_DIRECTA = re.compile(
    rf"(?:invierte|invertir)\s+(?:(?:la\s+)?palabra\s+)?{_PALABRA}[.!?]?", re.I)

def responder_conteo_letras(texto):
    """Atiende preguntas completas; cualquier otra consulta sigue el flujo habitual."""
    texto = unicodedata.normalize("NFC", texto.strip())
    texto = re.sub(r"^(?:aura[, :]*\s+|por favor[, :]*\s+)", "", texto, flags=re.I)
    inversion = _INVERSION.fullmatch(texto) or _INVERSION_DIRECTA.fullmatch(texto)
    if inversion:
        palabra = inversion[1]
        return palabra[::-1]
    texto = _SEPARACION.sub("", texto)
    for patron, ingles in [*_PATRONES, (_PATRON_NATURAL, False)]:
        m = patron.fullmatch(texto)
        if not m:
            continue
        letra, palabra = m.groups()
        letra = _NOMBRES.get(letra.casefold(), letra) if not ingles else letra
        if len(letra) != 1:
            return None
        if not letra.isalpha() or not palabra.isalpha():
            return None
        posiciones = [str(i) for i, c in enumerate(palabra, 1) if c.casefold() == letra.casefold()]
        secuencia = " – ".join(palabra)
        ubicacion = ", ".join(posiciones) if posiciones else ("none" if ingles else "ninguna")
        if ingles:
            return f"Letters: {secuencia}.\nPositions of {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
        return f"Secuencia: {secuencia}.\nPosiciones de {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
    return None
