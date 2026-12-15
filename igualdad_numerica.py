"""Igualdades numéricas cerradas en notación aritmética y LaTeX elemental."""
import re
from fractions import Fraction


TOKEN = re.compile(r'\s+|[0-9]+(?:\.[0-9]+)?|\\(?:frac|times|cdot|div)|[-+*/(){}=]|.', re.DOTALL)


def miembros_exactos(texto):
    """Devuelve dos racionales si se reconoce la igualdad completa dentro de los límites."""
    if len(texto) > 384 or texto.count('=') != 1:
        return None
    tokens = [t for t in TOKEN.findall(texto) if not t.isspace()]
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
            return -valor if signo == '-' else valor
        if actual == '(':
            return grupo('(', ')')
        if actual == r'\frac':
            tomar()
            return grupo('{', '}') / grupo('{', '}')
        if actual is None or len(actual) > 32 or actual[0] not in '0123456789':
            raise ValueError
        return Fraction(tomar())

    def producto():
        valor = factor()
        while actual in ('*', '/', r'\times', r'\cdot', r'\div'):
            operador = tomar()
            siguiente = factor()
            valor = valor / siguiente if operador in ('/', r'\div') else valor * siguiente
        return valor

    def suma():
        valor = producto()
        while actual in ('+', '-'):
            operador = tomar()
            siguiente = producto()
            valor = valor + siguiente if operador == '+' else valor - siguiente
        return valor

    try:
        izquierda = suma()
        exigir('=')
        derecha = suma()
        if actual is None:
            return izquierda, derecha
    except (ValueError, ZeroDivisionError):
        pass
    return None
