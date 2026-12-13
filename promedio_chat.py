"""Media aritmética para listas explícitas y para ejemplos de programación."""
import builtins
import inspect
import keyword
import json
import re
from decimal import Decimal, DecimalException


def promedio(valores, *, omitir_nulos=False):
    """Devuelve la media como Decimal. Informa la posición del primer dato inválido."""
    from decimal import Decimal
    from statistics import mean

    numeros = []
    for posicion, valor in enumerate(valores, 1):
        if omitir_nulos and valor is None:
            continue
        if isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal)):
            raise ValueError(f"Se necesita un número en la posición {posicion}.")
        numero = valor if isinstance(valor, Decimal) else Decimal(str(valor))
        if not numero.is_finite():
            raise ValueError(f"Se necesita un número finito en la posición {posicion}.")
        # statistics.mean suma fracciones exactas antes de redondear el cociente.
        if abs(numero.as_tuple().exponent) > 2000 or len(numero.as_tuple().digits) > 2000:
            raise ValueError(f"El número de la posición {posicion} supera la precisión admitida.")
        numeros.append(numero)
    if not numeros:
        if omitir_nulos:
            raise ValueError("No quedan números para calcular el promedio.")
        raise ValueError("La lista está vacía. Se necesita al menos un número.")
    return mean(numeros)


def responder_promedio(texto):
    pedido = re.fullmatch(
        r"(?:¿)?(?:(?:calcula(?:me|r)?|dame|cu[aá]l es) )?(?:el |la )?"
        r"(?:promedio|media aritm[eé]tica)\s*(?:de\s*)?:?\s*(?P<lista>\[.*\])"
        r"(?P<omitir>\s*,?\s*(?:omite|omitiendo|ignora|ignorando|sin contar) "
        r"(?:los )?(?:valores )?nulos(?: y (?:di|indica|cuenta|informa) cu[aá]ntos "
        r"(?:omitiste|se omitieron|quedaron fuera))?)?[.?!\s]*",
        texto, re.I | re.S)
    if pedido:
        try:
            valores = json.loads(pedido["lista"], parse_int=Decimal, parse_float=Decimal, parse_constant=Decimal)
        except (ValueError, DecimalException, RecursionError):
            return 'Escribe una lista entre corchetes, con los valores separados por comas y los decimales con punto.'
        try:
            if pedido["omitir"]:
                omitidos = valores.count(None)
                usados = len(valores) - omitidos
                if not usados:
                    return f"No quedan números para calcular el promedio. Nulos omitidos: {omitidos}."
                resultado = promedio(valores, omitir_nulos=True)
                return f"El promedio es {resultado}. Valores usados: {usados}. Nulos omitidos: {omitidos}."
            resultado = promedio(valores)
        except ValueError as error:
            return str(error)
        return f"El promedio es {resultado} ({len(valores)} valores)."
    funcion = re.fullmatch(
        r"(?:escribe|genera|implementa|crea) una funci[oó]n (?:en |de )?python "
        r"(?:(?:llamada|con el nombre) (`?)(?P<nombre>(?a:[a-z_][a-z0-9_]*))\1 )?"
        r"(?:para calcular|que calcule) (?:el promedio|la media aritm[eé]tica) "
        r"de una lista(?: de n[uú]meros)?"
        r"(?P<pruebas>(?:,? (?:y (?:a[nñ]ade|agrega|genera|escribe|incluye)|con) "
        r"(?:pruebas(?: unitarias)?|tests)))?[.!]?", texto, re.I)
    if not funcion:
        return None
    nombre = funcion["nombre"] or "promedio"
    if keyword.iskeyword(nombre) or hasattr(builtins, nombre) or nombre.startswith("__"):
        return None
    codigo = inspect.getsource(promedio).replace("def promedio(", f"def {nombre}(", 1)
    descripcion = "La función devuelve la media como Decimal. Si encuentra un dato inválido, indica su posición."
    if funcion["pruebas"]:
        codigo += f'''\n\n__test__ = {{"entradas": """
>>> {nombre}([10, 20])
Decimal('15')
>>> {nombre}([10, "ausente", 20])
Traceback (most recent call last):
...
ValueError: Se necesita un número en la posición 2.
>>> {nombre}([])
Traceback (most recent call last):
...
ValueError: La lista está vacía. Se necesita al menos un número.
"""}}
'''
        descripcion += " Guarda el módulo como ejemplo.py y ejecuta python -m doctest -v ejemplo.py para probarlo."
    return descripcion + "\n\n```python\n" + codigo + "```"
