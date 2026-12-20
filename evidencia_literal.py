"""Anclaje local de citas: coincidencia literal con límites léxicos.

Esto comprueba el origen de un fragmento, no su interpretación semántica.
"""
import re
import unicodedata

# Las cifras separadas por coma o punto sin espacios se tratan como un único
# tramo al comprobar los límites. No se puede citar solo la parte de un decimal.
_TRAMO_NUMERICO = re.compile(r"[0-9]+(?:[.,][0-9]+)*")


def _parte_de_palabra(c):
    return c.isalnum() or c == "_" or unicodedata.category(c).startswith("M")


def cita_anclada(cita, origen):
    """Hay al menos una ocurrencia completa, no un recorte de otro dato."""
    if not isinstance(cita, str) or not cita.strip():
        return False
    numeros = [m.span() for m in _TRAMO_NUMERICO.finditer(origen)]
    for m in re.finditer(re.escape(cita), origen):
        inicio, fin = m.span()
        if inicio and _parte_de_palabra(cita[0]) and _parte_de_palabra(origen[inicio - 1]):
            continue
        if fin < len(origen) and _parte_de_palabra(cita[-1]) and _parte_de_palabra(origen[fin]):
            continue
        if any(a < inicio < b or a < fin < b for a, b in numeros):
            continue
        return True
    return False


def objeto_sin_duplicados(pares):
    """Evita aceptar silenciosamente un campo JSON repetido del proveedor."""
    objeto = {}
    for clave, valor in pares:
        if clave in objeto:
            raise ValueError("argumento duplicado")
        objeto[clave] = valor
    return objeto
