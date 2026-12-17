"""Expresiones e igualdades numéricas cerradas en notación aritmética y LaTeX elemental."""
import operator
import re
from fractions import Fraction


TOKEN = re.compile(r'\s+|(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)|\\(?:frac|times|cdot|div)|[-+*/(){}=−×÷·]|.', re.DOTALL)


def operar(operacion, izquierda, derecha):
    if izquierda is None or derecha is None:
        return None
    try:
        return operacion(izquierda, derecha)
    except ZeroDivisionError:
        return None


def evaluar_aritmetica(texto, *, igualdad):
    """Devuelve los valores de la entrada completa. None por miembro indica división por cero."""
    if len(texto) > 384 or texto.count('=') != int(igualdad):
        return None
    equivalentes = {'−': '-', '×': '*', '÷': '/', '·': '*'}
    tokens = [equivalentes.get(t, t) for t in TOKEN.findall(texto) if not t.isspace()]
    if len(tokens) > 96:
        return None
    pendientes = iter(tokens)
    actual = next(pendientes, None)

    def tomar():
        nonlocal actual
        anterior, actual = actual, next(pendientes, None)
        return anterior

    def exigir(token):
        if actual != token:
            raise ValueError
        tomar()

    def grupo(inicio, fin):
        exigir(inicio)
        valor = suma()
        exigir(fin)
        return valor

    def factor():
        if actual in ('+', '-'):
            signo = tomar()
            valor = factor()
            return -valor if signo == '-' and valor is not None else valor
        if actual == '(':
            return grupo('(', ')')
        if actual == r'\frac':
            tomar()
            return operar(operator.truediv, grupo('{', '}'), grupo('{', '}'))
        if actual is None or len(actual) > 32 or not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)', actual):
            raise ValueError
        return Fraction(tomar())

    def producto():
        valor = factor()
        while actual in ('*', '/', r'\times', r'\cdot', r'\div'):
            operador = tomar()
            siguiente = factor()
            operacion = operator.truediv if operador in ('/', r'\div') else operator.mul
            valor = operar(operacion, valor, siguiente)
        return valor

    def suma():
        valor = producto()
        while actual in ('+', '-'):
            operador = tomar()
            siguiente = producto()
            valor = operar(operator.add if operador == '+' else operator.sub, valor, siguiente)
        return valor

    try:
        izquierda = suma()
        valores = (izquierda,)
        if igualdad:
            exigir('=')
            valores = (izquierda, suma())
        if actual is None:
            return valores
    except ValueError:
        pass
    return None


def miembros_exactos(texto):
    return evaluar_aritmetica(texto, igualdad=True)
