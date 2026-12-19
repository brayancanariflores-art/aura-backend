"""Local text operations and conservative web-intent routing for the chat."""
import re
import unicodedata
from dataclasses import dataclass
from fuentes_chat import pedido_fuentes, pide_omitir_busqueda

def normal(text):
    return unicodedata.normalize("NFC", text)

def palabras(text):
    return re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", normal(text), re.UNICODE)

def letras(text):
    return [c for c in normal(text) if c.isalpha()]

def clave(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c))

# Require a literal payload, rather than guessing which words the user meant.
_CONTEO = re.compile(
    r"""^\s*¿?\s*(?:cu[aá]ntas\s+(palabras|letras)\s+(?:hay|contiene|tiene)\s+(?:en\s+)?|(?:cuenta|contar|calcula)\s+(?:las\s+|el\s+n[uú]mero\s+de\s+)?(palabras|letras)\s+(?:de\s+|en\s+)?)"""
    r"""(?:(?:la|el|esta|este)\s+(?:frase|texto|palabra|oraci[oó]n)\s*)?"""
    r"""(?::\s*([^\n]+(?:\n[^\n]+)*)|(?:"([^"]+)"|“([^”]+)”|«([^»]+)»|'([^']+)')\s*[?.!]?|(?:(?:la|esta)\s+palabra\s+)?([^\W\d_]+)\s*[?.!]?)\s*$""", re.I | re.S)

_INVERTIR = re.compile(r"^\s*(?:invierte|escribe\s+al\s+rev[eé]s)\s+la\s+palabra\s+([^\W\d_]+)\s*[.!]?\s*$", re.I)

_INVERTIR_LITERAL = re.compile(
    r"""(?:escribe|invierte|pon)\s+la\s+palabra\s+(?:"([^\W\d_]+)"|“([^\W\d_]+)”|«([^\W\d_]+)»|'([^\W\d_]+)'|([^\W\d_]+))"""
    r"""\s+(?:completamente\s+)?(?:al\s+rev[eé]s|en\s+orden\s+inverso)"""
    r"""(?:,?\s+(?:conservando|dejando|manteniendo)\s+la\s+tilde(?:\s+exactamente)?\s+en\s+la\s+misma\s+letra)?[.!]?""",
    re.I,
)

_INVERTIR_FRASE = re.compile(
    r"""(?:invierte|escribe al rev[eé]s)\s+(?:la frase\s+|el texto\s+|la palabra\s+)?"""
    r"""(?:"([^"]+)"|“([^”]+)”|«([^»]+)»|'([^']+)')"""
    r"""(?:\s+(letra por letra|car[aá]cter por car[aá]cter|palabra por palabra))?[.!?]?""",
    re.I | re.S)

def responder_conteo_texto(texto):
    texto = normal(texto.strip())
    frase = _INVERTIR_FRASE.fullmatch(texto)
    if frase:
        dato = next(x for x in frase.groups()[:-1] if x is not None)
        if (frase[5] or "").casefold() == "palabra por palabra":
            # Reverse tokens while keeping the original whitespace positions.
            tokens = iter(reversed(re.findall(r"\S+", dato)))
            return re.sub(r"\S+", lambda _: next(tokens), dato)
        return dato[::-1]
    literal = _INVERTIR_LITERAL.fullmatch(texto)
    if literal:
        return next(x for x in literal.groups() if x is not None)[::-1]
    inv = _INVERTIR.fullmatch(texto)
    if inv:
        return inv[1][::-1]
    m = _CONTEO.fullmatch(normal(texto))
    if not m:
        return None
    tipo = (m[1] or m[2]).casefold()
    # An unquoted single word is only unambiguous for a letter count.
    if m[8] is not None and tipo != "letras":
        return None
    dato = next(x for x in m.groups()[2:] if x is not None)
    if m[3] is not None:
        dato = dato.strip()
        if len(dato) >= 2 and (dato[0], dato[-1]) in {('"','"'), ("'","'"), ("«","»"), ("“","”")}:
            dato = dato[1:-1]
    items = palabras(dato) if tipo == "palabras" else letras(dato)
    total = f"Total: {len(items)} {tipo}."
    if tipo == "letras" and len(items) <= 500:
        secuencia = " – ".join(items) or "ninguna"
        posiciones = ", ".join(str(i) for i in range(1, len(items)+1)) or "ninguna"
        return f"Secuencia: {secuencia}.\nPosiciones: {posiciones}.\n{total}"
    return total

# Limit generation validation to explicit prose requests.
_CREAR = re.compile(r"^(?:aura[,: ]+|por favor[,: ]+|puedes\s+|quiero que\s+)*(?:escribe|escribir|redacta|redactar|crea|crear|genera|generar|comp[oó]n|compone|haz|hacer|inventa|dame)\b", re.I)
# Una explicación puede tener restricciones formales sin nombrar un género.
_EXPLICAR = re.compile(
    r"^(?:(?:aura|por favor)[,: ]+|puedes\s+|quiero que\s+)*"
    r"(?:describe|describir|explica|explicar|define|definir|resume|resumir|"
    r"contesta|responde)\b", re.I)
# No interceptar solicitudes descriptivas que requieren información externa.
_TEMA_EXTERNO = re.compile(
    r"\b(?:noticias (?:de hoy|recientes|actuales)|(?:clima|tiempo|tr[aá]fico|"
    r"precio|cotizaci[oó]n)(?: (?:actual|(?:de )?hoy|ahora))|en internet|en la web|"
    r"fuentes (?:externas|actuales|verificables)|cita (?:las |tus )?fuentes)\b", re.I)
# La petición puede mencionar un género dentro del tema de las fuentes solicitadas.
_FUENTES_SOBRE = re.compile(
    r"^(?:(?:aura|por favor)[,: ]+)*(?:dame|mu[eé]strame|comparte)"
    r"\s+(?:(?:las|los|algunas|algunos)\s+)?(?:fuentes|referencias|enlaces)"
    r"(?:\s+(?:primarias|originales|fiables|verificables|documentales|acad[eé]micas))?"
    r"\s+(?:sobre|acerca de|para verificar|para contrastar)\b", re.I)
_CLASE = re.compile(r"\b(?:frase|oraci[oó]n|p[aá]rrafo|texto|poema|cuento|relato|historia|lipograma|acrostico|acr[oó]stico|noticia ficticia)\b", re.I)
_PROHIBIDA = re.compile(r"""(?:sin\s+(?:usar\s+|utilizar\s+|incluir\s+|emplear\s+)?(?:la\s+)?letra\s+|ni\s+(?:la\s+)?letra\s+|(?:prohibid[ao]|evita)\s+(?:usar\s+)?(?:la\s+)?letra\s+)["'«“]?([^\W\d_])["'»”]?(?!\w)""", re.I)
_NUMEROS = dict(zip("cero una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve veinte".split(), range(21)))
_NUMEROS.update({"un": 1, "uno": 1, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "cien": 100})
_NUM = r"(?:\d{1,4}|" + "|".join(_NUMEROS) + r")"
_ORDINALES = dict(zip("primera segunda tercera cuarta quinta sexta séptima octava novena décima undécima duodécima".split(), range(1, 13)))
_ORD = r"(?:\d{1,3}(?:[ºª])?|" + "|".join(_ORDINALES) + r")"
def _numero(valor):
    return int(valor) if valor.isdigit() else _NUMEROS[valor.casefold()]

def _ordinal(valor):
    return int(valor.rstrip("ºª")) if valor.rstrip("ºª").isdigit() else _ORDINALES[valor.casefold()]

_EXACTAS = re.compile(rf"\b(?:exactamente\s+({_NUM})\s+palabras|(?:de|con|en)\s+({_NUM})\s+palabras(?:\s+exactas)?(?!\s+(?:o|como|aproximadamente)))\b", re.I)
_LIMITES = re.compile(rf"\b(menos de|como máximo|máximo(?: de)?|hasta|no más de|al menos)\s+({_NUM})\s+palabras\b", re.I)
_RANGO = re.compile(rf"\bentre\s+({_NUM})\s+y\s+({_NUM})\s+palabras\b", re.I)
_POSICIONES = re.compile(
    rf"\b(?:la\s+)?({_ORD})\s+palabra\s+(?:sea|debe\s+ser|tiene\s+que\s+ser)\s+"
    r"""["'«“]?([^\W_]+(?:[-’'][^\W_]+)*)""", re.I)
_POSICIONES_NUM = re.compile(
    r"""\bpalabra\s+(?:número\s+)?(\d{1,3})\s+(?:sea|debe\s+ser)\s+["'«“]?([^\W_]+(?:[-’'][^\W_]+)*)""", re.I)
_SIN_REPETIR = re.compile(
    r"\b(?:sin repetir (?:ninguna |las )?palabras?|no repitas (?:ninguna )?palabras?|"
    r"sin palabras repetidas|ninguna palabra se repita|palabras (?:distintas|diferentes|únicas)|cada palabra (?:solo|solamente) una vez)\b", re.I)

_PREFIJOS = re.compile(r"""\bninguna\s+palabra\s+(?:empiece|comience|empieza|comienza)\s+(?:con|por)\s+(?:(?:la letra|el prefijo)\s+)?["'«“]?([^\W\d_]+)""", re.I)

def _clave_prefijo(texto):
    return "".join(c if c == "ñ" else clave(c) for c in unicodedata.normalize("NFKC", texto).casefold())

def _errores_lipograma(texto, prohibidas):
    # Comparar formas tipográficas equivalentes y conservar la distinción n/ñ.
    caracteres = unicodedata.normalize("NFKC", texto).casefold()
    def letra_base(c):
        c = unicodedata.normalize("NFKC", c).casefold()
        return c if c == "ñ" else clave(c)

    presentes = {letra_base(c) for c in caracteres if c.isalpha()}
    errores = [f"aparece la letra prohibida {c}" for c in prohibidas
               if letra_base(c) in presentes]
    if not presentes:
        errores.append("el lipograma debe contener palabras")
    if (re.search(r"[_|¦]", caracteres)
            or re.search(r"(?<=[^\W\d_])\d|\d(?=[^\W\d_])", caracteres)):
        errores.append("usa palabras completas sin sustituir letras por cifras o barras")
    for token in palabras(caracteres):
        alfabetos = {"latino" if "LATIN" in unicodedata.name(c, "") else "otro"
                     for c in token if c.isalpha()}
        if len(alfabetos) > 1:
            errores.append("no sustituyas letras por caracteres similares de otro alfabeto")
            break
    return errores


@dataclass(frozen=True)
class Restriccion:
    prohibidas: tuple
    total: int | None
    minimo: int | None = None
    maximo: int | None = None
    posiciones: tuple = ()
    sin_repetir: bool = False
    prefijos_prohibidos: tuple = ()

    def conflicto(self):
        inferior = max(1, self.minimo or 0, *(p for p, _ in self.posiciones))
        superior = min(500, self.maximo if self.maximo is not None else 500)
        if self.total is not None:
            inferior = max(inferior, self.total)
            superior = min(superior, self.total)
        if inferior > superior or any(p < 1 for p, _ in self.posiciones):
            return True
        por_posicion = {}
        for p, palabra in self.posiciones:
            clave_palabra = palabra.casefold()
            if p in por_posicion and por_posicion[p] != clave_palabra:
                return True
            por_posicion[p] = clave_palabra
            if any(_clave_prefijo(palabra).startswith(_clave_prefijo(p)) for p in self.prefijos_prohibidos):
                return True
            if self.prohibidas and _errores_lipograma(palabra, self.prohibidas):
                return True
        return self.sin_repetir and len(set(por_posicion.values())) != len(por_posicion)

    def errores(self, texto):
        errores = _errores_lipograma(texto, self.prohibidas) if self.prohibidas else []
        tokens = [p.casefold() for p in palabras(texto)]
        n = len(tokens)
        if self.total is not None and n != self.total:
            errores.append(f"se obtuvieron {n} palabras; se requieren {self.total}")
        if self.minimo is not None and n < self.minimo:
            errores.append(f"se requieren al menos {self.minimo} palabras; se obtuvieron {n}")
        if self.maximo is not None and n > self.maximo:
            errores.append(f"se permiten como máximo {self.maximo} palabras; se obtuvieron {n}")
        for posicion, palabra in self.posiciones:
            if not 1 <= posicion <= n or tokens[posicion - 1] != palabra.casefold():
                errores.append(f"la palabra en posición {posicion} debe ser {palabra}")
        for prefijo in self.prefijos_prohibidos:
            infractoras = [t for t in tokens if _clave_prefijo(t).startswith(_clave_prefijo(prefijo))]
            if infractoras:
                errores.append(f"palabras con prefijo prohibido {prefijo}: " + ", ".join(infractoras))
        if self.sin_repetir and len(set(tokens)) != n:
            errores.append("hay palabras repetidas")
        if any(unicodedata.category(c) == "Cf" for c in texto):
            errores.append("contiene caracteres invisibles")
        if not any(c.isalpha() for c in normal(texto)):
            errores.append("el texto está vacío o no contiene palabras")
        return errores

def restriccion_creativa(texto):
    texto = normal(texto.strip().lstrip("¿"))
    creativo = _CREAR.match(texto) and _CLASE.search(texto)
    explicativo = (_EXPLICAR.match(texto) and not _TEMA_EXTERNO.search(texto)
                   and not pedido_fuentes(texto)[0])
    if not (creativo or explicativo) or _FUENTES_SOBRE.match(texto):
        return None
    prohibidas = tuple(dict.fromkeys(m[1].casefold() for m in _PROHIBIDA.finditer(texto)))
    minimos, maximos = [], []
    # First consume ranges/bounds, so "menos de cinco" isn't also parsed
    # as an exact "de cinco" restriction.
    rangos = list(_RANGO.finditer(texto))
    limites = list(_LIMITES.finditer(texto))
    ocupados = [m.span() for m in (*rangos, *limites)]
    exactos = [_numero(m[1] or m[2]) for m in _EXACTAS.finditer(texto)
               if not any(m.start() < fin and inicio < m.end() for inicio, fin in ocupados)]
    total = exactos[0] if exactos else None
    minimos.extend(exactos[1:])
    maximos.extend(exactos[1:])
    for rango in rangos:
        minimos.append(_numero(rango[1]))
        maximos.append(_numero(rango[2]))
    for limite in limites:
        tipo, n = limite[1].casefold(), _numero(limite[2])
        if tipo == "al menos":
            minimos.append(n)
        else:
            maximos.append(n - 1 if tipo == "menos de" else n)
    minimo, maximo = max(minimos, default=None), min(maximos, default=None)
    posiciones = tuple((_ordinal(p[1]), p[2]) for p in _POSICIONES.finditer(texto))
    posiciones += tuple((int(p[1]), p[2]) for p in _POSICIONES_NUM.finditer(texto))
    sin_repetir = bool(_SIN_REPETIR.search(texto))
    prefijos = tuple(dict.fromkeys(m[1].casefold() for m in _PREFIJOS.finditer(texto)))
    if not (prefijos or prohibidas or total is not None or minimo is not None or maximo is not None or posiciones or sin_repetir):
        return None
    return Restriccion(prohibidas, total, minimo, maximo, posiciones, sin_repetir, prefijos)

def generar_texto_verificado(regla, generar, *, max_intentos=3):
    """Bounded feedback loop. The callback receives only the last failed draft
    and concrete diagnostics; no tools or side effects are executed here."""
    if regla.conflicto():
        return None, ("restricciones incompatibles o fuera del límite",)
    candidato, errores = "", ()
    for _ in range(min(3, max(0, max_intentos))):
        mensaje = generar(candidato, errores)
        candidato = mensaje.content or ""
        errores = tuple(regla.errores(candidato))
        if not errores:
            return mensaje, ()
    return None, errores


def ejercicio_textual(texto):
    texto = normal(texto.strip().lstrip("¿"))
    if _FUENTES_SOBRE.match(texto):
        return False
    return bool(restriccion_creativa(texto) or
                (_CREAR.match(texto) and _CLASE.search(texto)) or
                re.match(r"(?:traduce|corrige|reescribe|resume|invierte|deletrea|cuenta|analiza)\b.*(?:frase|palabra|texto|oraci[oó]n|letras?)\b", texto, re.I|re.S))

# Only bypass the model for explicit searches or unmistakable current requests.
def requiere_busqueda_directa(texto):
    if ejercicio_textual(texto) or pide_omitir_busqueda(texto):
        return False
    t = clave(texto.strip().lstrip("¿¡"))
    t = re.sub(r"^(?:aura[, :]+|por favor[, :]+)+", "", t)
    if re.search(r"\b(?:busca|buscar|investiga|consulta|navega)\b.{0,100}\b(?:internet|web|en linea|fuentes externas)\b", t):
        return True
    # A direct request to analyze external sources is not a local project analysis.
    if re.match(r"(?:analiza|analizar|analice|examina|examina[r]?|revisa)\s+(?:en|por)\s+(?:internet|la web|la red)\b", t):
        return True
    # Definitions and quoted expressions are not a request for live news.
    if re.match(r"(?:que significa|define|explica el significado|como se (?:escribe|pronuncia))\b", t):
        return False
    # Clear requests to establish an invention's chronology need evidence.
    # Hypotheses/fiction and the existing no-web preference stay local.
    if not re.search(r"\b(?:imagina|supongamos|ficcion|cuento|historia ficticia)\b", t):
        contraste = bool(re.search(r"\b(?:premisa falsa|anacronismo|anacronico|verifica|contrasta|comprueba)\b", t)
                         and re.search(r"\b(?:siglo|viaje|historia|invent[oa]|tecnologia|epoca|cronologia)\b", t))
        fecha_invento = bool(re.match(r"(?:cuando|en que ano|en que siglo|en que fecha) (?:se )?"
                                     r"(?:invento|inventaron|creo|crearon|aparecio|introdujo)\b", t))
        if contraste or fecha_invento:
            return True
    # Duration/historical meaning is not a live weather/news query. Explicit
    # online requests above still take precedence.
    if re.match(
        r"(?:(?:dime|dame|explica|quiero saber)\s+)?(?:el |la |las )?"
        r"(?:tiempo|clima|noticias)\s+(?:que (?:tarda|tardo|demora|lleva)|"
        r"(?:en|de) (?:la epoca|la antiguedad|la edad|el siglo)|como concepto)\b", t):
        return False
    return bool(re.match(
        r"(?:(?:dime|dame|muestrame|quiero(?: saber)?|cuales son|que hay de|que paso en|busca|buscar)\s+)?"
        r"(?:(?:las |los |el |la )?(?:ultimas? noticias|noticias(?: recientes)?|pronostico|clima|tiempo|trafico|cotizacion|precio actual|resultados recientes)"
        r"(?:\b.*)|(?:que (?:noticias|tiempo|clima) hay\b.*))$", t, re.S))
