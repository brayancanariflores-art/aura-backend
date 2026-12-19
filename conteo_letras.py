"""Conteo verificable de letras en palabras explícitas, sin inferir la ortografía."""
import re
import unicodedata

_LETRA = r"""["'“”‘’«»]?([^\W\d_])["'“”‘’«»]?"""
_PALABRA = r"""["'“”‘’«»]?([^\W\d_]{1,120})["'“”‘’«»]?"""
# Los textos de varias palabras deben estar delimitados explícitamente.
_TEXTO = r"""(?:"([^"\n]+)"|“([^”\n]+)”|«([^»\n]+)»|'([^'\n]+)')"""
_PATRON_TEXTO = re.compile(
    rf"¿?cu[aá]ntas?\s+(?:letras?\s+)?{_LETRA}\s+(?:hay|aparecen|tiene|contiene)\s+"
    rf"(?:en\s+)?(?:(?:la|el|esta|este)\s+(?:frase|texto|oraci[oó]n|palabra)\s*)?{_TEXTO}[?!.]?", re.I)
_PATRONES = [
    (re.compile(rf"¿?cu[aá]ntas?\s+(?:letras?\s+)?{_LETRA}\s+(?:hay|aparecen|tiene|contiene)\s+(?:en\s+)?(?:(?:la\s+)?palabra\s+)?{_PALABRA}[?!.]?", re.I), False),
    (re.compile(rf"how many\s+(?:letters?\s+)?{_LETRA}(?:'s|s)?\s+(?:are there\s+|are\s+)?in\s+(?:the word\s+)?{_PALABRA}[?!.]?", re.I), True),
]


_NOMBRES = {
    "be": "b", "ce": "c", "de": "d", "efe": "f", "ge": "g", "hache": "h",
    "jota": "j", "ka": "k", "ele": "l", "eme": "m", "ene": "n", "eñe": "ñ",
    "pe": "p", "cu": "q", "erre": "r", "ere": "r", "ese": "s", "te": "t",
    "uve": "v", "doble uve": "w", "equis": "x", "ye": "y", "i griega": "y", "zeta": "z",
}
_NOMBRE_LETRA = r"""["'“”‘’«»]?([^\W\d_]{1,12}(?: (?:uve|griega))?)["'“”‘’«»]?"""
_SEPARACION = re.compile(
    r"(?<=[?!.])\s*(?:separa(?:r)?(?:\s+la\s+palabra|\s+las\s+letras)?\s+"
    r"(?:letra\s+por\s+letra|car[aá]cter\s+por\s+car[aá]cter)"
    r"(?:\s+y\s+(?:cu[eé]ntalas|cu[eé]ntalos|cuenta(?:\s+las\s+letras)?))?[.!?]?)$", re.I)
_PATRON_NATURAL = re.compile(
    rf"¿?cu[aá]ntas?\s+veces\s+(?:aparece|se\s+repite|est[aá]|figura)\s+(?:la\s+)?"
    rf"(?:letra\s+)?{_NOMBRE_LETRA}\s+en\s+(?:(?:la\s+)?palabra\s+)?{_PALABRA}[?!.]?", re.I)
_PATRONES.append((_PATRON_NATURAL, False))


def responder_conteo_letras(texto):
    """Atiende preguntas completas; cualquier otra consulta sigue el flujo habitual."""
    texto = unicodedata.normalize("NFC", texto.strip())
    texto = re.sub(r"^(?:aura[, :]+|por favor[, :]+)", "", texto, flags=re.I)
    texto = _SEPARACION.sub("", texto)
    literal = _PATRON_TEXTO.fullmatch(texto)
    if literal:
        letra = literal[1]
        contenido = next(x for x in literal.groups()[1:] if x is not None)
        # Posiciones entre letras, no entre signos ni espacios.
        palabra = "".join(c for c in contenido if c.isalpha())
        if letra.isalpha():
            return _formatear(letra, palabra, False)
    for patron, ingles in _PATRONES:
        m = patron.fullmatch(texto)
        if not m:
            continue
        letra, palabra = m.groups()
        letra = _NOMBRES.get(letra.casefold(), letra) if not ingles else letra
        if len(letra) != 1:
            return None
        if not letra.isalpha() or not palabra.isalpha():
            return None
        return _formatear(letra, palabra, ingles)
    return None


def _formatear(letra, palabra, ingles):
    posiciones = [str(i) for i, c in enumerate(palabra, 1) if c.casefold() == letra.casefold()]
    secuencia = " – ".join(palabra) or ("none" if ingles else "ninguna")
    ubicacion = ", ".join(posiciones) if posiciones else ("none" if ingles else "ninguna")
    if ingles:
        return f"Letters: {secuencia}.\nPositions of {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
    return f"Secuencia: {secuencia}.\nPosiciones de {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
