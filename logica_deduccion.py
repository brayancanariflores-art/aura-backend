"""Traducción estricta de deducciones proposicionales breves. No decide su verdad."""
import re

# Los símbolos se distinguen por mayúscula, incluso con re.IGNORECASE.
_SIMBOLO = r"(?-i:[A-Z][0-9]{0,6})"
_LITERAL = rf"(?:no |¬ ?)?{_SIMBOLO}(?: es (?:verdader[ao]|fals[ao]))?"
_ATOMO = re.compile(rf"(no |¬ ?)?({_SIMBOLO})(?: es (verdader[ao]|fals[ao]))?", re.I)
_CONDICIONAL = re.compile(rf"si ({_LITERAL}),? entonces ({_LITERAL})", re.I)
_ENUNCIADO = re.compile(
    rf"(?:determina|verifica|comprueba) en lógica proposicional si "
    rf"(?:de estas (?:(dos|tres) )?premisas )?(se deduce ({_LITERAL}))"
    rf"(?:[.:] (Premisa .+?)| de las premisas «([^«»]+)» y «([^«»]+)»)"
    rf"[.?]?(?: (?:Verifica la conclusión|Explica si hay más de una posibilidad)\.?)?", re.I)
_NUMERADA = re.compile(r"Premisa ([1-9]|1[0-2]): ([^.]+)", re.I)


def formalizar_deduccion(pregunta):
    """Devuelve argumentos citados para resolver_logica o None sin omitir premisas."""
    if not isinstance(pregunta, str) or len(pregunta) > 2000:
        return None
    encontrado = _ENUNCIADO.fullmatch(pregunta.strip())
    if not encontrado:
        return None
    cantidad, cita, meta, lista, primera, segunda = encontrado.groups()
    if lista:
        textos = []
        for n, parte in enumerate(lista.split(". "), 1):
            premisa = _NUMERADA.fullmatch(parte)
            if not premisa or int(premisa[1]) != n:
                return None
            textos.append(premisa[2])
    else:
        if cantidad:
            return None
        textos = [primera, segunda]
    if (len(textos) > 12 or
            cantidad and len(textos) != {"dos": 2, "tres": 3}[cantidad.lower()]):
        return None

    variables = {}

    def literal(texto):
        coincidencia = _ATOMO.fullmatch(texto)
        if not coincidencia:
            return None
        prefijo, simbolo, valor = coincidencia.groups()
        variables[simbolo] = {"id": simbolo, "significado": f"Proposición {simbolo}"}
        negar = bool(prefijo) != (valor or "").lower().startswith("fals")
        return f"no({simbolo})" if negar else simbolo

    premisas = []
    for texto in textos:
        condicional = _CONDICIONAL.fullmatch(texto)
        if condicional:
            formula = f"implica({literal(condicional[1])},{literal(condicional[2])})"
        else:
            formula = literal(texto)
        if not formula:
            return None
        premisas.append({"cita": texto, "formula": formula})
    objetivo = {"cita": cita, "formula": literal(meta)}
    if len(variables) > 8:
        return None
    return {"variables": list(variables.values()), "premisas": premisas, "objetivo": objetivo}
