"""Aritmética acotada del modelo propuesto; no ejecuta código del proveedor."""
import ast
from decimal import Decimal, DecimalException, localcontext
from fractions import Fraction
from math import comb, perm, isqrt
import html
import json
import re
import unicodedata
from fuentes_chat import pide_omitir_busqueda
from evidencia_literal import cita_anclada, objeto_sin_duplicados

# Constante matemática, no dato inventado del enunciado.
_PI = Decimal("3.141592653589793238462643383279502884197")
_PRECISION = 40
_NUMEROS = dict(zip("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve veinte".split(), range(21)))
_NUMEROS.update(un=1, una=1, treinta=30, cuarenta=40, cincuenta=50, cien=100)
_LITERAL = re.compile(r"[0-9]{1,30}(?:\.[0-9]{1,30})?")
# Small conventional coefficients and conversion to percent. Their semantic
# interpretation is still not proven; other literals must occur in cited data.
_COEFICIENTES = {Fraction(n) for n in (0, 1, 2, 3, 4, 100)}

def _normal(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(c))

# Separate the requested operation/output from contextual words. A date is
# not an operand, and an explicitly offline calculation is not a web request.
_TIPO_CALCULO = r"(?:probabilidad(?:es)?|combinaciones|permutaciones|varianza|desviacion estandar|media ponderada|porcentaje|inflacion|area|perimetro|volumen|hipotenusa)"
_PEDIDO_CALCULO = re.compile(
    r"\b(?:calcula[rs]?|determina|cuanto|cuanta|cuantos|cuantas|cual|halla|resuelve|encuentra)\b"
    r"|\bque\s+" + _TIPO_CALCULO + r"\b"
)
_OPERANDO = re.compile(r"(?<![\w])[-+]?\d+(?:[.,]\d+)?(?![\w])")


def _premisa_cuantitativa(t):
    """Recognize supplied quantities, not a year and a request for live data.

    This is a conservative routing signal, not a proof of the interpretation;
    resolver_calculo still requires literal citations and validates the AST.
    """
    # A statement before the question, a conditional premise, or an explicit
    # numeric data relation provides context for self-contained computations.
    candidatos = []
    if "¿" in t and t.index("¿") > 0:
        candidatos.append(t.split("¿", 1)[0])
    if re.search(r"\b(?:si|supongamos|dados?|dadas?|con los datos|con los valores)\b", t):
        candidatos.append(t)
    if re.search(r"\b(?:calcula|calcular|determina|halla|resuelve)\b", t):
        candidatos.extend(m.group() for m in re.finditer(
            r"(?<!\w)\d+(?:[.,]\d+)?\s+(?:de|sobre|por)\s+\d+(?:[.,]\d+)?(?!\w)", t))
    for datos in candidatos:
        cantidades = [m.group() for m in _OPERANDO.finditer(datos)]
        # Bare years are not enough to establish numerical input.
        cantidades = [v for v in cantidades if not re.fullmatch(r"(?:19|20)\d{2}", v)]
        if len(cantidades) >= 2:
            return True
    return False


def pide_calculo(texto):
    t = _normal(texto)
    if not (_PEDIDO_CALCULO.search(t) and re.search(r"\b" + _TIPO_CALCULO + r"\b", t)):
        return False
    # The local numeric tool returns text and evidence, not diagrams or code.
    if re.search(r"\b(?:dibuja|diagrama|grafica|programa|codigo)\b", t):
        return False
    # Explicit source requests are handled first by procesar_chat. An offline
    # instruction must not disable a compatible local verification tool.
    # A bare suffix can also describe the population ("hogares sin
    # internet"). Only treat it as an instruction here with supplied operands.
    offline = pide_omitir_busqueda(texto) or (
        bool(re.search(r"\bsin internet\s*[.!?]*$", t)) and len(_OPERANDO.findall(t)) >= 2
    )
    if re.search(r"\b(?:internet|web|fuentes)\b", t) and not offline:
        return False
    # Factual inflation/current-statistics questions stay outside this tool
    # unless the user actually provides a mathematical premise.
    if re.search(r"\b(?:actual|hoy|noticias|inflacion)\b", t):
        return _premisa_cuantitativa(t) or (
            bool(re.search(r"\binflacion\b", t))
            and not re.search(r"\b(?:actual|hoy|noticias)\b", t)
            and bool(re.search(r"\b(?:calcula|calcular|determina|halla)\b", t))
        )
    return True

# Los tramos se recorren completos antes de decidir su interpretación:
# 12,75 no contiene los operandos 12 y 75; 37e-2 tampoco contiene 37 o 2.
_CIFRA_CITADA = re.compile(r"(?:(?<!\w)[+−-])?[0-9]+(?:[.,][0-9]+)*(?:[eE][+-]?[0-9]+)?")
_LISTA_EXPLICITA = re.compile(
    r"\[\s*[+−-]?[0-9]+(?:\.[0-9]+)?(?:\s*,\s*[+−-]?[0-9]+(?:\.[0-9]+)?)+\s*\]")
_FORMATO_AMBIGUO = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")
_ENTORNO_LISTA = re.compile(
    r"\b(?:lista|valores|datos|media|promedio|varianza|desviacion|mediana|observaciones|numeros)\b")
FORMATO_CIFRAS = (
    "No separes una cifra decimal, agrupada ni en notación científica en operandos; conserva su signo. "
    "Cita la lista completa con sus corchetes si la coma separa elementos. "
    "Para una sola coma o punto seguida de tres cifras que admita dos convenciones, "
    "incluye en supuestos esa cifra literal y 'separador decimal' o 'separador de millares'. "
    "Usa su valor completo en notación decimal dentro de la fórmula, sin exponentes ni millares.")


def _convencion_literal(literal, supuestos):
    convenciones = set()
    for supuesto in supuestos:
        if not cita_anclada(literal, supuesto):
            continue
        texto = _normal(supuesto)
        if re.search(r"\bseparador decimal\b", texto):
            convenciones.add("decimal")
        if re.search(r"\bseparador (?:de )?(?:millares|miles)\b", texto):
            convenciones.add("millares")
    if len(convenciones) != 1:
        raise ValueError("una cifra con tres decimales o millares es ambigua; indica en supuestos "
                         "la cifra completa y separador decimal o separador de millares")
    return convenciones.pop()


def _valor_citado(literal, supuestos, contexto_lista):
    """Devuelve valores exactos de un tramo numérico; no de sus recortes."""
    signo = -1 if literal.startswith(("-", "−")) else 1
    partes_exponente = re.split(r"[eE]", literal.lstrip("+−-"))
    mantisa = partes_exponente[0]
    partes = re.split(r"[.,]", mantisa)
    if any(len(p) > 30 for p in partes):
        return set()
    potencia = 0
    if len(partes_exponente) == 2:
        exponente = partes_exponente[1]
        if not re.fullmatch(r"[+-]?[0-9]{1,2}", exponente) or abs(int(exponente)) > 60:
            return set()
        potencia = int(exponente)
        # En notación científica el separador único es decimal.
        if len(partes) > 2:
            return set()
        valor = Fraction(mantisa.replace(",", "."))
    elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+", mantisa):
        valor = Fraction(mantisa.replace(".", "").replace(",", "."))
    elif re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+", mantisa):
        valor = Fraction(mantisa.replace(",", ""))
    elif _FORMATO_AMBIGUO.fullmatch(mantisa):
        valor = Fraction("".join(partes) if _convencion_literal(literal, supuestos) == "millares"
                         else mantisa.replace(",", "."))
    elif len(partes) <= 2:
        valor = Fraction(mantisa.replace(",", "."))
    elif re.fullmatch(r"[0-9]{1,3}(?:([.,])[0-9]{3})(?:\1[0-9]{3})+", mantisa):
        valor = Fraction("".join(partes))
    elif "." not in mantisa and contexto_lista and literal[0].isdigit():
        # Más de dos elementos sin espacios solo se aceptan cuando el
        # enunciado pide una lista/estadística y no es un agrupamiento válido.
        return {signo * Fraction(p) for p in partes}
    else:
        return set()
    return {signo * valor * Fraction(10) ** potencia}


def _numeros_citados(citas, supuestos, pregunta):
    datos = set()
    contexto_lista = bool(_ENTORNO_LISTA.search(_normal(pregunta)))
    for cita in citas:
        # Un literal de lista delimitada tiene gramática propia: las comas
        # separan elementos y el punto decimal no es un agrupamiento.
        tramos_lista = []
        for lista in _LISTA_EXPLICITA.finditer(cita):
            valores = re.findall(r"[+−-]?[0-9]+(?:\.[0-9]+)?", lista.group())
            if all(_LITERAL.fullmatch(v.lstrip("+−-")) for v in valores):
                datos.update(Fraction(v.replace("−", "-")) for v in valores)
            tramos_lista.append(lista.span())
        for m in _CIFRA_CITADA.finditer(cita):
            if any(a <= m.start() < b for a, b in tramos_lista):
                continue
            if m.start() and (cita[m.start()-1].isalnum() or cita[m.start()-1] == "_"):
                continue
            datos.update(_valor_citado(m.group(), supuestos, contexto_lista))
        datos.update(Fraction(_NUMEROS[m]) for m in re.findall(r"[^\W\d_]+", _normal(cita)) if m in _NUMEROS)
    return datos

def calcular(formula, *, literales_permitidos=None, pasos=None):
    """Evaluate a size-limited tree. Rationals stay exact; pi/irrational roots are approximate."""
    if not isinstance(formula, str) or not 1 <= len(formula) <= 500:
        raise ValueError("expresión fuera de límite")
    try:
        arbol = ast.parse(formula, mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("expresión inválida") from exc
    nodos = 0
    def limite(v):
        if isinstance(v, Fraction):
            if v.numerator.bit_length() > 2048 or v.denominator.bit_length() > 2048:
                raise ValueError("resultado fuera de límite")
        elif not v.is_finite() or (v and not -620 <= v.adjusted() <= 620):
            raise ValueError("resultado aproximado fuera de límite")
        return v
    def entero(v, maximo=1000, minimo=0):
        if not isinstance(v, Fraction) or v.denominator != 1 or not minimo <= v <= maximo:
            raise ValueError("entero exacto fuera de límite")
        return int(v)
    def decimal(v):
        return Decimal(v.numerator) / Decimal(v.denominator) if isinstance(v, Fraction) else v
    def operar(op, a, b):
        if isinstance(op, ast.Pow):
            potencia = entero(b, 20, -20)
            if not a and potencia <= 0:
                raise ValueError("potencia de cero fuera del dominio")
            return limite(a**potencia)
        if isinstance(a, Decimal) or isinstance(b, Decimal):
            a, b = decimal(a), decimal(b)
        if isinstance(op, ast.Add): return limite(a+b)
        if isinstance(op, ast.Sub): return limite(a-b)
        if isinstance(op, ast.Mult): return limite(a*b)
        if isinstance(op, ast.Div):
            if not b: raise ValueError("división por cero")
            return limite(a/b)
        raise ValueError("operación no permitida")
    def suma(valores):
        v = Fraction(0)
        for otro in valores:
            v = operar(ast.Add(), v, otro)
        return v
    def registrar(n, resultado):
        # Intermediate values come from this same evaluator, not model prose.
        if pasos is not None and len(pasos) < 12:
            expresion = ast.get_source_segment(formula, n)
            valor = str(resultado) if isinstance(resultado,Fraction) else format(resultado, ".12g")
            if expresion and len(expresion) <= 180 and len(valor) <= 180:
                pasos.append((expresion, valor, isinstance(resultado,Decimal)))
        return resultado
    def leer(n, nivel=0):
        nonlocal nodos
        nodos += 1
        if nodos > 100 or nivel > 14:
            raise ValueError("expresión demasiado compleja")
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            literal = ast.get_source_segment(formula, n)
            if not literal or not _LITERAL.fullmatch(literal):
                raise ValueError("literal inválido")
            v = Fraction(literal)
            if literales_permitidos is not None and v not in literales_permitidos:
                raise ValueError("un operando no aparece en los datos citados")
            return limite(v)
        if isinstance(n, ast.Name) and n.id == "pi":
            return _PI
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            # Una cifra negativa citada es el dato completo: no requiere citar
            # también su magnitud positiva. La negación de una expresión sigue
            # funcionando cuando sus operandos positivos sí están fundamentados.
            if literales_permitidos is not None and isinstance(n.operand, ast.Constant):
                literal = ast.get_source_segment(formula, n.operand)
                if literal and _LITERAL.fullmatch(literal):
                    firmado = Fraction(literal) * (-1 if isinstance(n.op, ast.USub) else 1)
                    if firmado in literales_permitidos:
                        return limite(firmado)
            v = leer(n.operand, nivel+1)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            return registrar(n, operar(n.op, leer(n.left,nivel+1), leer(n.right,nivel+1)))
        if isinstance(n, ast.Call) and isinstance(n.func,ast.Name) and not n.keywords:
            nombre=n.func.id
            valores=[leer(a,nivel+1) for a in n.args]
            if nombre in ("comb","perm") and len(valores)==2:
                a,b=map(entero,valores)
                if b>a: raise ValueError("selección mayor que población")
                return registrar(n, limite(Fraction((comb if nombre=="comb" else perm)(a,b))))
            if nombre in ("media","varianza","varianza_muestral","desviacion","desviacion_muestral") and 1<=len(valores)<=50:
                media=operar(ast.Div(),suma(valores),Fraction(len(valores)))
                if nombre=="media": return registrar(n, media)
                divisor=len(valores)-(nombre.endswith("_muestral"))
                if not divisor: raise ValueError("muestra insuficiente")
                diferencias=[operar(ast.Sub(),v,media) for v in valores]
                varianza=operar(ast.Div(),suma(operar(ast.Mult(),v,v) for v in diferencias),Fraction(divisor))
                return registrar(n, raiz(varianza) if nombre.startswith("desviacion") else varianza)
            if nombre=="raiz" and len(valores)==1:
                return registrar(n, raiz(valores[0]))
        raise ValueError("operación no permitida")
    def raiz(v):
        if v < 0:
            raise ValueError("raíz real de valor negativo")
        if isinstance(v, Fraction):
            a,b=isqrt(v.numerator),isqrt(v.denominator)
            if a*a==v.numerator and b*b==v.denominator:
                return Fraction(a,b)
        return limite(decimal(v).sqrt())
    try:
        with localcontext() as contexto:
            contexto.prec = _PRECISION
            contexto.Emax = 620
            contexto.Emin = -620
            return leer(arbol)
    except (DecimalException, OverflowError, ZeroDivisionError) as exc:
        raise ValueError("resultado fuera del dominio o del límite") from exc

ERROR_CITAS = "faltan citas literales completas del enunciado"


def operandos_literales(pregunta):
    """Solo cifras independientes del turno. Las ambigüedades conservan la ruta habitual."""
    if not isinstance(pregunta, str) or not 1 <= len(pregunta) <= 250:
        return None
    # No convertir fechas, intervalos, fracciones ni listas compactas en
    # datos escalares sin una formalización explícita del enunciado.
    if re.search(r"[\[\]]|(?<!\d)\.\d|\d\.\d+\.\d|\d\s*[:/–-]\s*\d", pregunta):
        return None
    cifras = list(_CIFRA_CITADA.finditer(pregunta))
    if not 1 <= len(cifras) <= 12:
        return None
    # En una enumeración una coma pegada puede separar elementos o ser
    # decimal. No inventar esa decisión al proporcionar citas automáticas.
    # El mecanismo normal de propuestas sigue disponible para aclararla.
    contexto_lista = bool(_ENTORNO_LISTA.search(_normal(pregunta)))
    for m in cifras:
        token = m.group()
        if (re.fullmatch(r"[+−-]?(19|20)\d{2}", token)
                or token.count(",") + token.count(".") > 1
                or (contexto_lista and "," in token)
                or re.search(r"\w$", pregunta[:m.start()]) or re.match(r"\w", pregunta[m.end():])
                or not cita_anclada(token, pregunta)):
            return None
        try:
            # Solo cifras completas con interpretación única y dentro de los
            # límites del verificador. No se elige una convención por el modelo.
            if len(_valor_citado(token, [], False)) != 1:
                return None
        except ValueError:
            return None

    return [m.group() for m in cifras]


def proponer_con_operandos(contenido, citas):
    """Adjunta solo las citas del servidor. resolver_calculo aún valida toda la propuesta."""
    if not isinstance(contenido, str) or not 1 <= len(contenido) <= 8000:
        raise ValueError("propuesta fuera de límite")
    try:
        propuesta = json.loads(contenido, object_pairs_hook=objeto_sin_duplicados)
    except (ValueError, RecursionError) as exc:
        raise ValueError("propuesta JSON inválida") from exc
    if not isinstance(propuesta, dict) or set(propuesta) != {"formula", "unidad", "supuestos"}:
        raise ValueError("estructura inválida")
    if (not isinstance(propuesta["formula"], str) or not isinstance(propuesta["unidad"], str)
            or not isinstance(propuesta["supuestos"], list)
            or any(not isinstance(d, str) for d in propuesta["supuestos"])):
        raise ValueError("tipos inválidos")
    return json.dumps(dict(propuesta, datos=citas), ensure_ascii=False)


HERRAMIENTA_CALCULO = {
    "type":"function",
    "function":{
        "name":"resolver_calculo",
        "description":"Propón una fórmula aritmética para un ejercicio autosuficiente. No inventes datos. "
            "Operaciones: +,-,*,/,**, comb(n,k), perm(n,k), media(...), varianza(...), varianza_muestral(...), "
            "desviacion(...), desviacion_muestral(...), raiz(x), pi. Usa los números literales del enunciado, "
            "cita cada dato completo, sin recortar números o palabras, y escribe operaciones derivadas "
            "explícitas en vez de sus resultados intermedios. "
            + FORMATO_CIFRAS + " Los coeficientes convencionales 0,1,2,3,4,100 también se permiten. "
            "Si faltan datos o el modelo no cabe, envía fórmula vacía en lugar de inventarla.",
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
    try: d=json.loads(argumentos, object_pairs_hook=objeto_sin_duplicados)
    except (ValueError,RecursionError) as exc: raise ValueError("JSON inválido") from exc
    if not isinstance(d,dict) or set(d)!={"formula","datos","supuestos","unidad"}:
        raise ValueError("estructura inválida")
    for campo in ("datos","supuestos"):
        if not isinstance(d[campo],list) or len(d[campo])>12 or any(not isinstance(i,str) or not 1<=len(i)<=250 for i in d[campo]):
            raise ValueError("datos o supuestos inválidos")
    if not d["datos"] or any(not cita_anclada(i, pregunta) for i in d["datos"]):
        raise ValueError(ERROR_CITAS)
    if not isinstance(d["unidad"],str) or len(d["unidad"])>40:
        raise ValueError("unidad inválida")
    pasos=[]
    v=calcular(d["formula"], literales_permitidos=_numeros_citados(d["datos"], d["supuestos"], pregunta) | _COEFICIENTES, pasos=pasos)
    seguro=lambda x: html.escape(x).replace("\n"," ").replace("`","")
    respuesta="**Cálculo local del modelo propuesto**\n\nDatos citados: "+ "; ".join(map(seguro,d["datos"]))
    if d["supuestos"]: respuesta+="\n\nSupuestos de la interpretación: "+"; ".join(map(seguro,d["supuestos"]))
    respuesta+="\n\nExpresión: `"+seguro(d["formula"])+"`"
    verificacion={"estado":"aritmetica_verificada","interpretacion_verificada":False}
    if len(pasos)>1:
        respuesta+="\n\nPasos calculados:\n"+"\n".join(
            "- `"+seguro(exp)+"` "+("≈" if aproximado else "=")+" "+valor
            for exp,valor,aproximado in pasos)
    if isinstance(v,Fraction):
        resultado=str(v)
        respuesta+="\n\nResultado exacto: **"+resultado+"** "+seguro(d["unidad"])
        verificacion["resultado_exacto"]=resultado
    else:
        # The decimal is a numeric approximation with finite precision, not proof of exact equality.
        resultado=format(v, ".12g")
        respuesta+="\n\nResultado aproximado: **"+resultado+"** "+seguro(d["unidad"])
        verificacion["resultado_aproximado"]=resultado
    respuesta+="\n\nSe ha calculado la expresión; las citas no demuestran por sí solas que la fórmula represente correctamente el problema."
    return {"respuesta":respuesta,"verificacion_calculo":verificacion}
