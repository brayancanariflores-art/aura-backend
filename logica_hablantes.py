"""Gramática cerrada para traducir declaraciones de dos veraces o mentirosos."""
import re

# Se requiere una población explícita, su regla de veracidad, dos declaraciones
# y una pregunta. Una cláusula adicional invalida toda la interpretación.
_DICHO = (r'((?-i:[A-Z]) (?:dice|afirma|declara|asegura)(?: *: *| )'
          r'(?:«[^«»]{1,120}»|“[^“”]{1,120}”|"[^"]{1,120}"|[^.?!«»“”"]{1,120}))'
          r'(?:\.|(?<=\.[»”"])) ')
_ENUNCIADO = re.compile(
    r'(?:(?:determina|resuelve) (?:la solución lógica|el acertijo) de (?:esta|la) isla\. )?'
    r'(?:en (?:esta|una|la) isla )?(?:(?:solo|sólo|solamente) hay|hay (?:solo|sólo|exactamente)) '
    r'dos (?:habitantes|personas)(?:,|:)? (?-i:([A-Z])) y (?-i:([A-Z]))\. '
    r'cada (?:uno|habitante|persona) (?:o )?siempre (?:dice la verdad o siempre miente|'
    r'miente o siempre dice la verdad)\. '
    + _DICHO + _DICHO +
    r'¿?qui[ée]n (?:dice la verdad(?: y qui[ée]n miente)?|miente|es veraz)\?'
    r'(?: (?:justifica|explica) si hay una solución única\.?)?', re.I)


def _contenido(frase, ids):
    """Traduce el predicado y el cuantificador, sin decidir su valor."""
    frase = frase.casefold()
    individual = re.fullmatch(r'([a-z]) (no )?(dice la verdad|es veraz|miente|es mentiroso)', frase)
    if individual:
        sujeto, negacion, predicado = individual.groups()
        sujeto = sujeto.upper()
        if sujeto not in ids:
            return None
        negativo = bool(negacion) ^ (predicado in ('miente', 'es mentiroso'))
        return f'no({sujeto})' if negativo else sujeto

    plural = re.fullmatch(r'(todos|ambos|los dos)(?: nosotros)? (somos mentirosos|'
                          r'somos veraces|mentimos|decimos la verdad)', frase)
    # _ENUNCIADO ya restringe el universo a exactamente dos personas.
    singular = re.fullmatch(r'(exactamente uno|solo uno|sólo uno|al menos uno|ninguno)'
                            r'(?: de (?:nosotros(?: dos)?|los dos))? '
                            r'(dice la verdad|es veraz|miente|es mentiroso)', frase)
    if not (plural or singular):
        return None
    cantidad, predicado = (plural or singular).groups()
    if plural or cantidad == 'ninguno':
        operador = 'y'
    else:
        operador = 'o' if cantidad == 'al menos uno' else 'xor'
    negativo = (cantidad == 'ninguno') ^ (predicado in ('mentimos', 'somos mentirosos', 'miente', 'es mentiroso'))
    valores = [f'no({i})' if negativo else i for i in ids]
    return f'{operador}({",".join(valores)})'


def formalizar_hablantes(pregunta):
    if not isinstance(pregunta, str) or len(pregunta) > 1500:
        return None
    datos = _ENUNCIADO.fullmatch(' '.join(pregunta.split()))
    if not datos:
        return None
    a, b, primera, segunda = datos.groups()
    if a == b or {primera[0], segunda[0]} != {a, b}:
        return None
    ids = (a, b)
    premisas = []
    for cita in (primera, segunda):
        frase = re.split(r'[: ]+', cita, maxsplit=2)[-1]
        if frase.startswith(('«', '“', '"')):
            frase = frase[1:-1].strip().removesuffix('.')
        formula = _contenido(frase, ids)
        if formula is None:
            return None
        # Mantener en la cita los espacios y saltos del texto original.
        literal = re.search(r'\s+'.join(map(re.escape, cita.split())), pregunta).group()
        if len(literal) > 500:
            return None
        premisas.append(dict(cita=literal, formula=f'equivale({cita[0]},{formula})'))
    return dict(variables=[dict(id=i, significado=f'{i} dice la verdad') for i in ids],
                premisas=premisas)
