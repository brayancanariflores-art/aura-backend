"""Conteo verificable de letras en palabras explícitas, sin inferir la ortografía."""
import re
import unicodedata

_LETRA = r"""["'“”‘’«»]?([^\W\d_])["'“”‘’«»]?"""
_PALABRA = r"""["'“”‘’«»]?([^\W\d_]{1,120})["'“”‘’«»]?"""
_PATRONES = [
    (re.compile(rf"¿?cu[aá]ntas?\s+(?:letras?\s+)?{_LETRA}\s+(?:hay|aparecen|tiene|contiene)\s+(?:en\s+)?(?:(?:la\s+)?palabra\s+)?{_PALABRA}[?!.]?", re.I), False),
    (re.compile(rf"how many\s+(?:letters?\s+)?{_LETRA}(?:'s|s)?\s+(?:are there\s+|are\s+)?in\s+(?:the word\s+)?{_PALABRA}[?!.]?", re.I), True),
]


def responder_conteo_letras(texto):
    """Atiende preguntas completas; cualquier otra consulta sigue el flujo habitual."""
    texto = unicodedata.normalize("NFC", texto.strip())
    for patron, ingles in _PATRONES:
        m = patron.fullmatch(texto)
        if not m:
            continue
        letra, palabra = m.groups()
        if not letra.isalpha() or not palabra.isalpha():
            return None
        posiciones = [str(i) for i, c in enumerate(palabra, 1) if c.casefold() == letra.casefold()]
        secuencia = " – ".join(palabra)
        ubicacion = ", ".join(posiciones) if posiciones else ("none" if ingles else "ninguna")
        if ingles:
            return f"Letters: {secuencia}.\nPositions of {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
        return f"Secuencia: {secuencia}.\nPosiciones de {letra}: {ubicacion}.\nTotal: {len(posiciones)}."
    return None
