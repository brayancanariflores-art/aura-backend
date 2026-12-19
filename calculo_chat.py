"""Arithmetic verifier for proposed mathematical models; no execution of model code."""
import ast
from fractions import Fraction
from math import comb, perm, isqrt
import re
import unicodedata

def pide_calculo(texto):
    t = "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(c))
    return bool(re.search(r"\b(?:calcula|determina|cuanto|cuanta|cuantos|cuantas|cual|que probabilidad|halla|resuelve)\b", t)
        and re.search(r"\b(?:probabilidad|combinaciones|permutaciones|varianza|desviacion estandar|media ponderada|porcentaje|inflacion|area|perimetro|volumen|hipotenusa)\b", t)
        and not re.search(r"\b(?:actual|hoy|noticias|internet|web|fuentes|dibuja|diagrama|grafica|programa|codigo)\b", t))

def calcular(formula):
    """Parse a bounded expression and evaluate exact rational operations."""
    if not isinstance(formula, str) or not 1 <= len(formula) <= 500:
        raise ValueError("expresión fuera de límite")
    try:
        arbol = ast.parse(formula, mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("expresión inválida") from exc
    nodos = 0
    def limite(v):
        if v.numerator.bit_length() > 2048 or v.denominator.bit_length() > 2048:
            raise ValueError("resultado fuera de límite")
        return v
    def entero(v, maximo=1000):
        if v.denominator != 1 or not 0 <= v <= maximo:
            raise ValueError("entero fuera de límite")
        return int(v)
    def leer(n, nivel=0):
        nonlocal nodos
        nodos += 1
        if nodos > 100 or nivel > 14:
            raise ValueError("expresión demasiado compleja")
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            literal = ast.get_source_segment(formula, n)
            if not literal or not re.fullmatch(r"[0-9]{1,30}(?:\.[0-9]{1,30})?", literal):
                raise ValueError("literal inválido")
            return limite(Fraction(literal))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            v = leer(n.operand, nivel+1)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a,b = leer(n.left,nivel+1),leer(n.right,nivel+1)
            if isinstance(n.op, ast.Add): return limite(a+b)
            if isinstance(n.op, ast.Sub): return limite(a-b)
            if isinstance(n.op, ast.Mult): return limite(a*b)
            if isinstance(n.op, ast.Div):
                if not b: raise ValueError("división por cero")
                return limite(a/b)
            if isinstance(n.op, ast.Pow): return limite(a**entero(b,20))
            raise ValueError("operación no permitida")
        if isinstance(n, ast.Call) and isinstance(n.func,ast.Name) and not n.keywords:
            nombre=n.func.id
            valores=[leer(a,nivel+1) for a in n.args]
            if nombre in ("comb","perm") and len(valores)==2:
                a,b=map(entero,valores)
                if b>a: raise ValueError("selección mayor que población")
                return limite(Fraction((comb if nombre=="comb" else perm)(a,b)))
            if nombre in ("media","varianza","varianza_muestral") and 1<=len(valores)<=50:
                media=sum(valores)/len(valores)
                if nombre=="media": return limite(media)
                divisor=len(valores)-(nombre=="varianza_muestral")
                if not divisor: raise ValueError("muestra insuficiente")
                return limite(sum((v-media)**2 for v in valores)/divisor)
            if nombre=="raiz" and len(valores)==1 and valores[0]>=0:
                v=valores[0]; a,b=isqrt(v.numerator),isqrt(v.denominator)
                if a*a!=v.numerator or b*b!=v.denominator:
                    raise ValueError("raíz no racional; se necesita otro método")
                return Fraction(a,b)
        raise ValueError("operación no permitida")
    return leer(arbol)

import json
import html

HERRAMIENTA_CALCULO = {
    "type":"function",
    "function":{
        "name":"resolver_calculo",
        "description":"Propón una fórmula aritmética para un ejercicio autosuficiente. No inventes datos. "
            "Se permiten +,-,*,/,**, comb(n,k), perm(n,k), media(...), varianza(...), varianza_muestral(...), raiz(x) racional. "
            "Usa paréntesis y valores numéricos; cada dato debe tener cita literal. Si faltan datos o el método no cabe, no inventes fórmula.",
        "parameters":{"type":"object","properties":{
            "formula":{"type":"string"},
            "datos":{"type":"array","items":{"type":"string"}},
            "supuestos":{"type":"array","items":{"type":"string"}},
            "unidad":{"type":"string"}
        },"required":["formula","datos","supuestos","unidad"],"additionalProperties":False}
    }
}

def resolver_calculo(argumentos, pregunta):
    if not isinstance(argumentos,str) or len(argumentos)>8000:
        raise ValueError("argumentos fuera de límite")
    try: d=json.loads(argumentos)
    except (ValueError,RecursionError) as exc: raise ValueError("JSON inválido") from exc
    if not isinstance(d,dict) or set(d)!={"formula","datos","supuestos","unidad"}:
        raise ValueError("estructura inválida")
    for campo in ("datos","supuestos"):
        if not isinstance(d[campo],list) or len(d[campo])>12 or any(not isinstance(i,str) or not 1<=len(i)<=250 for i in d[campo]):
            raise ValueError("datos o supuestos inválidos")
    if not d["datos"] or any(i not in pregunta for i in d["datos"]):
        raise ValueError("faltan citas literales del enunciado")
    if not isinstance(d["unidad"],str) or len(d["unidad"])>40:
        raise ValueError("unidad inválida")
    v=calcular(d["formula"])
    seguro=lambda x: html.escape(x).replace("\n"," ").replace("`","")
    resultado=str(v)
    respuesta="**Cálculo local del modelo propuesto**\n\nDatos citados: "+ "; ".join(map(seguro,d["datos"]))
    if d["supuestos"]: respuesta+="\n\nSupuestos de la interpretación: "+"; ".join(map(seguro,d["supuestos"]))
    respuesta+="\n\nExpresión: `"+seguro(d["formula"])+"`\n\nResultado exacto: **"+resultado+"** "+seguro(d["unidad"])
    respuesta+="\n\nLa aritmética está comprobada; la interpretación del enunciado y los supuestos deben corresponder al problema."
    return {"respuesta":respuesta,"verificacion_calculo":{"estado":"aritmetica_verificada","resultado_exacto":resultado}}
