"""Resolución exacta y verificada de ecuaciones lineales de una incógnita."""
import ast
import operator
import re
from fractions import Fraction
from soluciones import Desarrollo, Paso


class FueraDeAlcance(ValueError):
    """La expresión no pertenece al subconjunto algebraico soportado."""


def analizar(texto):
    texto = texto.replace("−", "-").replace("×", "*").replace("÷", "/")
    # "1/2x" puede indicar (1/2)*x o 1/(2*x); no elegir sin aclaración.
    if re.search(r"/\s*(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*[x(]", texto):
        raise FueraDeAlcance()
    # Multiplicación implícita habitual: 2x, 2(x+1), (x+1)2, (x+1)(x-1).
    texto = re.sub(r"(?<=[0-9x)])\s*(?=[x(])|(?<=\))\s*(?=[0-9])", "*", texto)
    if not re.fullmatch(r"[0-9x+\-*/().\s]+", texto) or "**" in texto or "//" in texto:
        raise FueraDeAlcance()
    texto = texto.strip()
    raiz = ast.parse(texto, mode="eval").body
    if sum(1 for _ in ast.walk(raiz)) > 200:
        raise FueraDeAlcance()
    return texto, raiz


def numero_literal(texto, nodo):
    literal = ast.get_source_segment(texto, nodo)
    if not literal or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", literal):
        raise FueraDeAlcance()
    return Fraction(literal)


def coeficientes(texto, nodo):
    """Representa cada subexpresión como a*x+b sin aproximaciones."""
    cero = Fraction(0)
    if isinstance(nodo, ast.Constant):
        return cero, numero_literal(texto, nodo)
    if isinstance(nodo, ast.Name) and nodo.id == "x":
        return Fraction(1), cero
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, (ast.UAdd, ast.USub)):
        a, b = coeficientes(texto, nodo.operand)
        return (-a, -b) if isinstance(nodo.op, ast.USub) else (a, b)
    if not isinstance(nodo, ast.BinOp):
        raise FueraDeAlcance()
    a, b = coeficientes(texto, nodo.left)
    c, d = coeficientes(texto, nodo.right)
    if isinstance(nodo.op, ast.Add):
        return a+c, b+d
    if isinstance(nodo.op, ast.Sub):
        return a-c, b-d
    if isinstance(nodo.op, ast.Mult) and not (a and c):
        return a*d+b*c, b*d
    if isinstance(nodo.op, ast.Div) and not c:
        return a/d, b/d
    raise FueraDeAlcance()


def sustituir(texto, nodo, valor):
    """Evalúa por separado la expresión original con la incógnita sustituida."""
    if isinstance(nodo, ast.Constant):
        return numero_literal(texto, nodo)
    if isinstance(nodo, ast.Name) and nodo.id == "x":
        return valor
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, (ast.UAdd, ast.USub)):
        dato = sustituir(texto, nodo.operand, valor)
        return -dato if isinstance(nodo.op, ast.USub) else dato
    operaciones = {ast.Add: operator.add, ast.Sub: operator.sub,
                   ast.Mult: operator.mul, ast.Div: operator.truediv}
    if isinstance(nodo, ast.BinOp) and type(nodo.op) in operaciones:
        return operaciones[type(nodo.op)](sustituir(texto, nodo.left, valor),
                                          sustituir(texto, nodo.right, valor))
    raise FueraDeAlcance()


def presentar(numero):
    if numero.denominator == 1:
        return str(numero.numerator)
    signo = "-" if numero < 0 else ""
    return rf"{signo}\frac{{{abs(numero.numerator)}}}{{{numero.denominator}}}"


def termino(a, b):
    return f"{presentar(a)}x {'+' if b >= 0 else '-'} {presentar(abs(b))}"


def desarrollar_ecuacion_lineal(pregunta):
    # Sólo ecuaciones explícitas en x; los problemas en prosa y otros formatos
    # continúan por la ruta general del chat sin respuestas prefabricadas.
    if len(pregunta) > 320:
        return None
    pedido = re.fullmatch(
        r"\s*(?:(?:resuelve|resolver|soluciona|calcula)\s+(?:(?:la\s+)?ecuaci[oó]n\s*:?\s*)?)?"
        r"(?P<izq>[0-9x+\-−*/×÷().\s]+)=(?P<der>[0-9x+\-−*/×÷().\s]+)\s*\??\s*",
        pregunta, re.I)
    if not pedido or "x" not in pregunta.lower():
        return None
    try:
        izq, nodo_i = analizar(pedido["izq"].lower())
        der, nodo_d = analizar(pedido["der"].lower())
        a, b = coeficientes(izq, nodo_i)
        c, d = coeficientes(der, nodo_d)
        coef, constante = a-c, d-b
    except ZeroDivisionError:
        aviso = "La ecuación contiene una división entre cero y no está definida."
        return Desarrollo(pasos=[], exacto="", aproximacion="", nota=aviso, lectura=aviso)
    except (FueraDeAlcance, SyntaxError, ValueError, RecursionError):
        return None
    pasos = [
        Paso(explicacion="Simplifica ambos miembros.",
             formula=rf"{termino(a,b)}={termino(c,d)}"),
        Paso(explicacion="Agrupa los términos de la incógnita.",
             formula=rf"{presentar(coef)}x={presentar(constante)}")
    ]
    if not coef:
        veredicto = ("Todos los números reales son soluciones." if not constante
                     else "No existe solución real: se obtiene una contradicción.")
        return Desarrollo(pasos=pasos, exacto="", aproximacion="", nota=veredicto, lectura=veredicto)
    x = constante/coef
    valor_i = sustituir(izq, nodo_i, x)
    valor_d = sustituir(der, nodo_d, x)
    if valor_i != valor_d:
        aviso = "No pude verificar una solución exacta para esta ecuación."
        return Desarrollo(pasos=[], exacto="", aproximacion="", nota=aviso, lectura=aviso)
    exacto = rf"x={presentar(x)}"
    pasos.append(Paso(explicacion="Divide por el coeficiente.", formula=exacto))
    pasos.append(Paso(explicacion="Comprueba sustituyendo el resultado: la igualdad se cumple.",
                      formula=rf"{presentar(valor_i)}={presentar(valor_d)}"))
    lectura = f"x = {x}. Al sustituir, ambos miembros valen {valor_i}; la igualdad se cumple."
    return Desarrollo(pasos=pasos, exacto=exacto, aproximacion="", nota="", lectura=lectura)


def responder_ecuacion_lineal(pregunta):
    desarrollo = desarrollar_ecuacion_lineal(pregunta)
    if desarrollo is None:
        return None
    bloques = [rf"{i}. {paso.explicacion} \[{paso.formula}\]"
               for i, paso in enumerate(desarrollo.pasos, 1)]
    if desarrollo.exacto:
        bloques.append(rf"**Resultado:** \[{desarrollo.exacto}\]")
    if desarrollo.nota:
        bloques.append(desarrollo.nota)
    return "\n\n".join(bloques)
