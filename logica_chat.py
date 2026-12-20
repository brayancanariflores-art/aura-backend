"""Comprobación local de un modelo proposicional, sin ejecutar código del LLM.

La formalización se propone en el chat. La enumeración, el diagnóstico y la
conclusión se calculan aquí, de forma independiente del borrador del modelo.
"""
import ast
import html
import itertools
import json
import re
import unicodedata
from evidencia_literal import cita_anclada, objeto_sin_duplicados

_MAX_VARIABLES = 8
_MAX_PREMISAS = 12
_ID = re.compile(r"[A-Z][A-Z0-9_]{0,7}")
_OPERACIONES = {
    "no": (1, 1, "¬"), "y": (2, 8, "∧"), "o": (2, 8, "∨"),
    "xor": (2, 2, "⊕"), "implica": (2, 2, "⇒"), "equivale": (2, 2, "⇔"),
}

HERRAMIENTA_LOGICA = {
    "type": "function",
    "function": {
        "name": "resolver_logica",
        "description": (
            "Comprueba exhaustivamente un problema proposicional autosuficiente. "
            "Declara hasta 8 variables booleanas. Formaliza TODAS las condiciones "
            "pertinentes, con una cita literal completa del enunciado para cada premisa; no inventes "
            "datos ni fijes como premisa la conclusión que se quiere demostrar. "
            "En las fórmulas usa identificadores, verdadero, falso y únicamente "
            "no(X), y(X,Y), o(X,Y), xor(X,Y), implica(X,Y), equivale(X,Y). "
            "Para un hablante siempre veraz o siempre mentiroso, traduce cada afirmación "
            "a una equivalencia entre su veracidad y lo que afirma. "
            "Si preguntan si una conclusión se deduce, envíala en objetivo, no en premisas. "
            "El servidor devolverá la comprobación y conclusión, no redactes un borrador."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "variables": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"id": {"type": "string"}, "significado": {"type": "string"}},
                        "required": ["id", "significado"],
                        "additionalProperties": False,
                    },
                },
                "objetivo": {
                    "type": "object",
                    "description": "Proposición opcional que se desea contrastar con las premisas, con cita literal.",
                    "properties": {"cita": {"type": "string"}, "formula": {"type": "string"}},
                    "required": ["cita", "formula"],
                    "additionalProperties": False,
                },
                "premisas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"cita": {"type": "string"}, "formula": {"type": "string"}},
                        "required": ["cita", "formula"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["variables", "premisas"],
            "additionalProperties": False,
        },
    },
}


def _normal(texto):
    return " ".join(unicodedata.normalize("NFC", texto).split())


def pide_logica_proposicional(texto):
    """Señales de un ejercicio formal, no una clasificación de hechos externos."""
    t = "".join(c for c in unicodedata.normalize("NFD", _normal(texto).casefold())
                if not unicodedata.combining(c))
    if re.search(r"\b(?:busca|consulta|investiga|navega)\b.{0,80}\b(?:internet|web|fuentes)\b", t):
        return False
    if (re.search(r"\b(?:logica proposicional|tabla de verdad|logica booleana|proposiciones)\b", t)
            and re.search(r"\b(?:resuelve|calcula|construye|elabora|determina|comprueba|"
                          r"verifica|deduce|demuestra|evalua|tabla de verdad (?:de|para))\b|[¬∧∨⇒⇔]", t)):
        return True
    # Una afirmación de alguien cuya veracidad está condicionada permite
    # expresar relaciones booleanas; no se presupone cuántas personas hay.
    return bool(re.search(r"\b(?:verdad|veraces|veraz)\b", t)
                and re.search(r"\b(?:mient\w*|mentiros\w*|fals\w*)\b", t)
                and re.search(r"\b(?:afirma\w*|dice\w*|declara\w*|asegura\w*|sostiene\w*)\b", t)
                and re.search(r"\?|\b(?:determina|resuelve|deduce|comprueba|identifica|quien|quienes)\b", t))


def _texto(valor, limite):
    if not isinstance(valor, str) or not valor.strip() or len(valor) > limite:
        raise ValueError("texto ausente o demasiado largo")
    if any(unicodedata.category(c) == "Cf" for c in valor):
        raise ValueError("caracteres de control")
    return _normal(valor)


def _formula(formula, ids):
    # ast.parse únicamente analiza sintaxis. Nunca se compila ni evalúa código.
    if not isinstance(formula, str) or not 1 <= len(formula) <= 300:
        raise ValueError("fórmula fuera del límite")
    if not re.fullmatch(r"[A-Za-z0-9_,() \t]+", formula):
        raise ValueError("carácter ajeno a la gramática proposicional")
    try:
        arbol = ast.parse(formula.strip(), mode="eval").body
    except (SyntaxError, RecursionError, ValueError) as exc:
        raise ValueError("sintaxis de fórmula inválida") from exc
    nodos = 0

    def leer(nodo, nivel=0):
        nonlocal nodos
        nodos += 1
        if nodos > 64 or nivel > 10:
            raise ValueError("fórmula demasiado compleja")
        if isinstance(nodo, ast.Name):
            if nodo.id in ids:
                return ("variable", nodo.id)
            if nodo.id in ("verdadero", "falso"):
                return ("constante", nodo.id == "verdadero")
            raise ValueError("variable no declarada")
        if not isinstance(nodo, ast.Call) or not isinstance(nodo.func, ast.Name) or nodo.keywords:
            raise ValueError("operación no permitida")
        op = nodo.func.id
        if op not in _OPERACIONES:
            raise ValueError("operación no permitida")
        minimo, maximo, _ = _OPERACIONES[op]
        if not minimo <= len(nodo.args) <= maximo:
            raise ValueError("número de operandos incorrecto")
        return (op, *(leer(n, nivel + 1) for n in nodo.args))

    return leer(arbol)


def _valor(arbol, valores):
    op, *args = arbol
    if op == "variable":
        return valores[args[0]]
    if op == "constante":
        return args[0]
    v = [_valor(a, valores) for a in args]
    if op == "no":
        return not v[0]
    if op == "y":
        return all(v)
    if op == "o":
        return any(v)
    if op == "xor":
        return v[0] != v[1]
    if op == "implica":
        return not v[0] or v[1]
    return v[0] == v[1]


def _visible(arbol):
    op, *args = arbol
    if op == "variable":
        return args[0]
    if op == "constante":
        return "V" if args[0] else "F"
    simbolo = _OPERACIONES[op][2]
    if op == "no":
        return simbolo + "(" + _visible(args[0]) + ")"
    return "(" + (" " + simbolo + " ").join(_visible(a) for a in args) + ")"


def _seguro(texto):
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", html.escape(texto))


def resolver_logica(argumentos, pregunta):
    """Devuelve evidencia local. La fidelidad semántica de las citas queda explícita."""
    if not isinstance(argumentos, str) or not 1 <= len(argumentos) <= 10000:
        raise ValueError("argumentos fuera del límite")
    try:
        datos = json.loads(argumentos, object_pairs_hook=objeto_sin_duplicados)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("argumentos JSON inválidos") from exc
    if (not isinstance(datos, dict)
            or not {"variables", "premisas"} <= set(datos) <= {"variables", "premisas", "objetivo"}):
        raise ValueError("estructura inválida")
    variables, premisas = datos["variables"], datos["premisas"]
    if not isinstance(variables, list) or not 1 <= len(variables) <= _MAX_VARIABLES:
        raise ValueError("cantidad de variables fuera del límite")
    if not isinstance(premisas, list) or not 1 <= len(premisas) <= _MAX_PREMISAS:
        raise ValueError("cantidad de premisas fuera del límite")
    nombres = {}
    for v in variables:
        if not isinstance(v, dict) or set(v) != {"id", "significado"}:
            raise ValueError("variable inválida")
        identificador = v["id"]
        if not isinstance(identificador, str) or not _ID.fullmatch(identificador) or identificador in nombres:
            raise ValueError("identificador inválido o repetido")
        nombres[identificador] = _texto(v["significado"], 120)

    origen = _normal(pregunta)
    def interpretar(p):
        if not isinstance(p, dict) or set(p) != {"cita", "formula"}:
            raise ValueError("proposición inválida")
        cita = _texto(p["cita"], 500)
        if not cita_anclada(cita, origen):
            raise ValueError("una proposición no cita un fragmento literal completo del enunciado")
        return cita, _formula(p["formula"], nombres)

    modelos = [interpretar(p) for p in premisas]
    objetivo = interpretar(datos["objetivo"]) if "objetivo" in datos else None

    ids = list(nombres)
    resultados = []
    for bits in itertools.product((False, True), repeat=len(ids)):
        valores = dict(zip(ids, bits))
        fallos = [i for i, (_, arbol) in enumerate(modelos, 1) if not _valor(arbol, valores)]
        resultados.append((bits, fallos))

    compatibles = [bits for bits, fallos in resultados if not fallos]
    lineas = [
        "**Comprobación proposicional local**",
        "",
        "Interpretación del enunciado (revisa que las variables y fórmulas reflejen lo que se quiso decir):",
        *[f"- `{i}`: {_seguro(nombres[i])}" for i in ids],
        "",
        "Premisas formalizadas:",
        *[f"- {n}. «{_seguro(cita)}» → `{_visible(arbol)}`"
          for n, (cita, arbol) in enumerate(modelos, 1)],
        "",
        f"Se comprobaron {len(resultados)} asignaciones; {len(compatibles)} "
        + ("cumple" if len(compatibles) == 1 else "cumplen") + " todas las premisas.",
    ]
    if objetivo:
        lineas.extend(["", f"Proposición a contrastar: «{_seguro(objetivo[0])}» → `{_visible(objetivo[1])}`."])
    if len(ids) <= 4:
        lineas.extend(["", "| " + " | ".join(ids) + " | Premisas |",
                       "| " + " | ".join(["---"] * (len(ids) + 1)) + " |"])
        for bits, fallos in resultados:
            estado = "Cumple" if not fallos else "Incumple " + ", ".join(map(str, fallos))
            lineas.append("| " + " | ".join("V" if b else "F" for b in bits) + " | " + estado + " |")
    fijas = {}
    if compatibles:
        for j, variable in enumerate(ids):
            valores = {fila[j] for fila in compatibles}
            if len(valores) == 1:
                fijas[variable] = valores.pop()
        lineas.extend(["", "**Conclusión según esta formalización:**"])
        for variable, significado in nombres.items():
            valor = ("verdadero" if fijas[variable] else "falso") if variable in fijas else "no determinado"
            lineas.append(f"- {_seguro(significado)}: **{valor}**.")
        estado = "solucion_unica" if len(compatibles) == 1 else "multiples_soluciones"
        if estado == "multiples_soluciones":
            lineas.append("No existe una asignación única con las premisas formalizadas.")
    else:
        estado = "sin_solucion"
        lineas.extend(["", "**Conclusión:** las premisas formalizadas son incompatibles; no existe una asignación que las satisfaga."])
    contraste = None
    if objetivo:
        verdaderas = sum(_valor(objetivo[1], dict(zip(ids, fila))) for fila in compatibles)
        falsas = len(compatibles) - verdaderas
        veredicto = ("indeterminado" if not compatibles or verdaderas and falsas
                     else "se_deduce" if verdaderas else "se_refuta")
        contraste = {"estado": veredicto, "verdaderas": verdaderas, "falsas": falsas}
        if compatibles:
            lineas.append(f"De las {len(compatibles)} posibilidades compatibles, el objetivo se cumple en {verdaderas} "
                          f"y es falso en {falsas}." if len(compatibles) > 1 else
                          "En la única posibilidad compatible, el objetivo es " +
                          ("verdadero." if verdaderas else "falso."))
            lineas.append({"se_deduce": "Se deduce de las premisas formalizadas.",
                           "se_refuta": "Su negación se deduce de las premisas formalizadas.",
                           "indeterminado": "No se puede decidir con esas premisas."}[veredicto])
        else:
            lineas.append("No se emite un veredicto sobre el objetivo porque las premisas son incompatibles.")
    lineas.extend(["", "La enumeración es determinista; no certifica por sí sola que la traducción del enunciado sea completa o correcta."])
    evidencia = {"estado": estado, "asignaciones": len(resultados), "compatibles": len(compatibles),
                 "valores_fijos": fijas, "premisas": len(modelos), "alcance": "formalizacion_propuesta"}
    if contraste is not None:
        evidencia["objetivo"] = contraste
    return {"respuesta": "\n".join(lineas), "verificacion_logica": evidencia}
