"""Traducción de una sola extracción uniforme por color a aritmética citada."""
import re

_OBJETOS = {"una": {"ficha", "bola", "bolita", "canica", "pelota", "piedra"},
            "un": {"dado", "globo", "cubo", "disco"}}
_RECIPIENTE = r"(?:una (?:bolsa|urna|caja)|un (?:saco|recipiente))"
_PEDIDO = re.compile(
    r"(?:determina|calcula|halla|encuentra|¿?cuál es) la probabilidad de "
    r"(?:extraer|sacar|elegir|seleccionar)( al azar)? "
    r"(una?) ([a-z]+) ([a-zó]+)( al azar)?"
    rf"(?: de {_RECIPIENTE} (?:con|que contiene) ([^.?]+))?[.?]?", re.I)
_INVENTARIO = re.compile(rf"(?:en {_RECIPIENTE} hay|{_RECIPIENTE} contiene) ([^.]+)\. (.+)", re.I)
_LOTE = re.compile(r"([1-9][0-9]{0,11}) (?:([a-z]+) )?([a-zó]+)", re.I)


def _colores(femenino, plural):
    terminacion = "a" if femenino else "o"
    colores = {raiz + terminacion for raiz in ("roj", "negr", "blanc", "amarill", "morad")}
    colores.update(("verde", "azul", "gris", "marrón"))
    if not plural:
        return {c: c for c in colores}
    return {c.replace("ó", "o") + ("s" if c[-1] in "aeo" else "es"): c for c in colores}


def formalizar_extraccion(pregunta):
    """Solo admite un inventario completo, un objeto y una selección al azar."""
    if not isinstance(pregunta, str) or len(pregunta) > 800:
        return None
    texto = pregunta.strip()
    previo = _INVENTARIO.fullmatch(texto)
    pedido = _PEDIDO.fullmatch(previo[2] if previo else texto)
    if not pedido:
        return None
    antes, articulo, objeto, color, despues, inventario = pedido.groups()
    if bool(antes) == bool(despues) or bool(previo) == bool(inventario):
        return None
    articulo, objeto, color = articulo.lower(), objeto.lower(), color.lower()
    femenino = articulo == "una"
    if objeto not in _OBJETOS[articulo] or color not in _colores(femenino, False):
        return None
    partes = re.split(" y ", previo[1] if previo else inventario, flags=re.I)
    if len(partes) != 2:
        return None
    lotes = partes[0].split(", ") + [partes[1]]
    if len(lotes) > 12:
        return None
    cantidades = {}
    for n, lote in enumerate(lotes):
        grupo = _LOTE.fullmatch(lote)
        if not grupo:
            return None
        cantidad, nombre, tono = grupo.groups()
        plural = cantidad != "1"
        if not nombre and n == 0:
            return None
        if nombre and nombre.lower() != objeto + ("s" if plural else ""):
            return None
        clave = _colores(femenino, plural).get(tono.lower())
        if not clave or clave in cantidades:
            return None
        cantidades[clave] = cantidad
    if color not in cantidades:
        return None
    formula = cantidades[color] + "/(" + "+".join(cantidades.values()) + ")"
    return {"datos": lotes, "formula": formula, "unidad": "",
            "supuestos": ["El inventario es completo y cada objeto tiene la misma probabilidad de salir."]}
