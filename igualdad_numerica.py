"""Expresiones e igualdades numéricas cerradas en notación aritmética y LaTeX elemental."""
import operator
import re
from fractions import Fraction


LIMITE_EXPRESION = 384
NUMERO = re.compile(r'(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE](?P<exponente>[-+−]?[0-9]+))?')
TOKEN = re.compile(r'\s+|' + NUMERO.pattern + r'|\\(?:frac|times|cdot|div)|[-+*/^(){}=−×÷·]|.', re.DOTALL)


def operar(operacion, izquierda, derecha):
    if izquierda is None or derecha is None:
        return None
    try:
        return operacion(izquierda, derecha)
    except ZeroDivisionError:
        return None


def evaluar_aritmetica(texto, *, igualdad):
    """Devuelve los valores de la entrada completa. None por miembro indica división por cero."""
    if len(texto) > LIMITE_EXPRESION or texto.count('=') != int(igualdad):
        return None
    equivalentes = {'−': '-', '×': '*', '÷': '/', '·': '*'}
    lexemas = (m.group() for m in TOKEN.finditer(texto))
    tokens = [equivalentes.get(t, t) for t in lexemas if not t.isspace()]
    expansion_disponible = LIMITE_EXPRESION - len(texto)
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
        nonlocal expansion_disponible
        if actual in ('+', '-'):
            signo = tomar()
            valor = factor()
            return -valor if signo == '-' and valor is not None else valor
        base = primario()
        if actual != '^':
            return base
        tomar()
        exponente = grupo('{', '}') if actual == '{' else factor()
        if exponente is None or base is None:
            return None
        if exponente.denominator != 1 or base == exponente == 0:
            raise ValueError
        n = exponente.numerator
        # Reserva el crecimiento antes de elevar, también para potencias anidadas.
        bits = base.numerator.bit_length() + base.denominator.bit_length()
        expansion_disponible -= (max(0, abs(n) - 1) * bits + 2) // 3
        if expansion_disponible < 0:
            raise ValueError
        if base == 0 and n < 0:
            return None
        return base ** n

    def primario():
        nonlocal expansion_disponible
        if actual == '(':
            return grupo('(', ')')
        if actual == r'\frac':
            tomar()
            return operar(operator.truediv, grupo('{', '}'), grupo('{', '}'))
        if actual is None or len(actual) > 32:
            raise ValueError
        numero = NUMERO.fullmatch(actual)
        if numero is None:
            raise ValueError
        if numero['exponente']:
            # Acota la expansión decimal acumulada antes de construir las fracciones.
            expansion_disponible -= abs(int(numero['exponente'].replace('−', '-')))
            if expansion_disponible < 0:
                raise ValueError
        return Fraction(tomar().replace('−', '-'))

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
