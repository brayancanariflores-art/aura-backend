"""Local text operations and conservative web-intent routing for the chat."""
import re
import unicodedata
from dataclasses import dataclass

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
    r"""(?::\s*([^\n]+(?:\n[^\n]+)*)|[«“"'](.+?)[»”"']\s*[?.!]?|(?:(?:la|esta)\s+palabra\s+)?([^\W\d_]+)\s*[?.!]?)\s*$""", re.I | re.S)

_INVERTIR = re.compile(r"""^\s*(?:invierte|escribe\s+al\s+rev[eé]s)\s+(?:["'«“]([^\W\d_]+)["'»”]|la\s+palabra\s+([^\W\d_]+)|la\s+palabra\s+["'«“]([^\W\d_]+)["'»”])\s*[.!]?\s*$""", re.I)

_INVERTIR_LITERAL = re.compile(
    r"""(?:escribe|invierte|pon)\s+la\s+palabra\s+["'«“]?([^\W\d_]+)["'»”]?"""
    r"""\s+(?:completamente\s+)?(?:al\s+rev[eé]s|en\s+orden\s+inverso)"""
    r"""(?:,?\s+(?:conservando|dejando|manteniendo)\s+la\s+tilde(?:\s+exactamente)?\s+en\s+la\s+misma\s+letra)?[.!]?""",
    re.I,
)

def responder_conteo_texto(texto):
    texto = normal(texto.strip())
    # Permitir una frase literal completa y distinguir los dos tipos de inversión.
    frase = re.fullmatch(
        r"""(?:invierte|escribe al rev[eé]s)\s+(?:la frase\s+|el texto\s+)?([«“"'])(.+?)([»”"'])(?:\s+(?:letra por letra|car[aá]cter por car[aá]cter|palabra por palabra))?[.!]?""",
        texto, re.I | re.S)
    if frase and (frase[1], frase[3]) in {('«','»'), ('“','”'), ('"','"'), ("'","'")}:
        if re.search(r"palabra por palabra[.!]?$", texto, re.I):
            # Separar por espacios preservando los propios caracteres de cada palabra.
            return " ".join(reversed(frase[2].split()))
        return frase[2][::-1]
    literal = _INVERTIR_LITERAL.fullmatch(texto)
    if literal:
        return literal[1][::-1]
    inv = _INVERTIR.fullmatch(texto)
    if inv:
        return (inv[1] or inv[2] or inv[3])[::-1]
    m = _CONTEO.fullmatch(normal(texto))
    if not m:
        return None
    tipo = (m[1] or m[2]).casefold()
    # An unquoted single word is only unambiguous for a letter count.
    if m[5] is not None and tipo != "letras":
        return None
    dato = next(x for x in m.groups()[2:] if x is not None)
    if m[3] is not None:
        dato = dato.strip()
        if len(dato) >= 2 and (dato[0], dato[-1]) in {('"','"'), ("'","'"), ("«","»"), ("“","”")}:
            dato = dato[1:-1]
    items = palabras(dato) if tipo == "palabras" else letras(dato)
    if tipo == "letras":
        secuencia = " – ".join(items) or "ninguna"
        posiciones = ", ".join(str(i) for i in range(1, len(items)+1)) or "ninguna"
        return f"Secuencia: {secuencia}.\nPosiciones: {posiciones}.\nTotal: {len(items)} letras."
    return f"Total: {len(items)} {tipo}."

# Limit generation validation to explicit creative writing requests.
_CREAR = re.compile(r"^(?:aura[,: ]+|por favor[,: ]+|puedes\s+|quiero que\s+)*(?:escribe|escribir|redacta|redactar|crea|crear|genera|generar|comp[oó]n|compone|haz|hacer|inventa|dame)\b", re.I)
# La petición puede mencionar un género dentro del tema de las fuentes solicitadas.
_FUENTES_SOBRE = re.compile(
    r"^(?:(?:aura|por favor)[,: ]+)*(?:dame|mu[eé]strame|comparte)"
    r"\s+(?:(?:las|los|algunas|algunos)\s+)?(?:fuentes|referencias|enlaces)"
    r"(?:\s+(?:primarias|originales|fiables|verificables|documentales|acad[eé]micas))?"
    r"\s+(?:sobre|acerca de|para verificar|para contrastar)\b", re.I)
_CLASE = re.compile(r"\b(?:frase|oraci[oó]n|p[aá]rrafo|texto|poema|cuento|relato|historia|lipograma|acrostico|acr[oó]stico|noticia ficticia)\b", re.I)
_PROHIBIDA = re.compile(r"""(?:sin\s+(?:usar\s+|utilizar\s+|incluir\s+|emplear\s+)?(?:la\s+)?letra\s+|ni\s+(?:la\s+)?letra\s+|(?:prohibid[ao]|evita)\s+(?:usar\s+)?(?:la\s+)?letra\s+)["'«“]?([^\W\d_])["'»”]?(?!\w)""", re.I)
_EXACTAS = re.compile(r"\b(?:exactamente\s+(\d{1,4})\s+palabras|(?:de|con)\s+(\d{1,4})\s+palabras(?:\s+exactas)?(?!\s+(?:o|como|aproximadamente)))\b", re.I)
@dataclass(frozen=True)
class Restriccion:
    prohibidas: tuple
    total: int | None
    sin_repetir: bool = False

    def errores(self, texto):
        # For lipograms, accented variants count as the same base letter.
        present = set(clave(normal(texto).casefold().replace('ñ', '\u0001')))
        errores = [f"aparece la letra prohibida {c}" for c in self.prohibidas if clave(c.replace('ñ', '\u0001')) in present]
        if self.total is not None and len(palabras(texto)) != self.total:
            errores.append(f"se obtuvieron {len(palabras(texto))} palabras; se requieren {self.total}")
        if self.sin_repetir:
            tokens = [p.casefold() for p in palabras(texto)]
            if len(set(tokens)) != len(tokens):
                errores.append("hay palabras repetidas")
        if not texto.strip():
            errores.append("el texto está vacío")
        return errores

def restriccion_creativa(texto):
    texto = normal(texto.strip().lstrip("¿"))
    if not (_CREAR.match(texto) and _CLASE.search(texto)):
        return None
    prohibidas = tuple(dict.fromkeys(m[1].casefold() for m in _PROHIBIDA.finditer(texto)))
    m = _EXACTAS.search(texto)
    total = int(m[1] or m[2]) if m else None
    if total is not None and not 1 <= total <= 500:
        return None
    sin_repetir = bool(re.search(
        r"\b(?:sin repetir (?:ninguna )?palabras?|no repitas (?:ninguna )?palabras?|"
        r"sin palabras repetidas|cada palabra (?:solo|solamente) una vez)\b",
        texto, re.I))
    return Restriccion(prohibidas, total, sin_repetir) if prohibidas or total is not None or sin_repetir else None

def ejercicio_textual(texto):
    texto = normal(texto.strip().lstrip("¿"))
    if _FUENTES_SOBRE.match(texto):
        return False
    return bool(restriccion_creativa(texto) or
                (_CREAR.match(texto) and _CLASE.search(texto)) or
                re.match(r"(?:traduce|corrige|reescribe|resume|invierte|deletrea|cuenta|analiza)\b.*(?:frase|palabra|texto|oraci[oó]n|letras?)\b", texto, re.I|re.S))

# Only bypass the model for explicit searches or unmistakable current requests.
def requiere_busqueda_directa(texto):
    if ejercicio_textual(texto):
        return False
    # Una expresión citada es un objeto lingüístico; la actualidad de sus palabras
    # no debe decidir el enrutamiento.
    if re.match(r"\s*¿?\s*(?:cu[aá]ntas?|qu[eé] significa|define|explica el significado|c[oó]mo se (?:escribe|pronuncia))\b", texto, re.I):
        return False
    t = clave(texto.strip().lstrip("¿¡"))
    t = re.sub(r"^(?:aura[, :]+|por favor[, :]+)+", "", t)
    if re.search(r"\b(?:busca|buscar|investiga|consulta|navega)\b.{0,100}\b(?:internet|web|en linea|fuentes externas)\b", t):
        return True
    # El tiempo como duración y los temas históricos no son un pronóstico.
    if re.match(r"(?:(?:dime|dame|explica|quiero saber)\s+)?(?:el |la |las )?(?:tiempo|clima|noticias)\s+(?:que (?:tarda|tardo|demora)|de (?:la epoca|la antiguedad|la edad|un viaje|una epoca)|como concepto|en (?:la antiguedad|la edad|el siglo))\b", t):
        return False
    return bool(re.match(
        r"(?:(?:dime|dame|muestrame|quiero(?: saber)?|cuales son|que hay de|que paso en|busca|buscar)\s+)?"
        r"(?:(?:las |los |el |la )?(?:ultimas? noticias|noticias(?: recientes)?|pronostico|clima|tiempo|trafico|cotizacion|precio actual|resultados recientes)"
        r"(?:\b.*)|(?:que (?:noticias|tiempo|clima) hay\b.*))$", t, re.S))
