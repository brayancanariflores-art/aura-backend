"""Parámetros editoriales reutilizables, aplicados a metraje real."""
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class EstiloReel:
    nombre: str
    segundos: int
    fundido: float
    contraste: float
    saturacion: float
    bpm: int
    volumen_musica: float
    energia: bool


PLANTILLAS = {
    "impactante": EstiloReel("Impactante",30,0,1.08,1.08,112,.18,True),
    "cinematografica": EstiloReel("Cinematográfica",45,.65,1.06,.88,74,.12,False),
    "publicitaria": EstiloReel("Publicitaria",30,.15,1.04,1.04,104,.14,True),
    "profesional": EstiloReel("Profesional",45,.25,1.01,1,84,.09,False),
}


def normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFD",texto.casefold())
                   if unicodedata.category(c) != "Mn")


def plantilla_pedida(texto):
    pedido = normalizar(texto)
    match = re.search(r"\b(?:plantilla|estilo)\s+(?:de\s+)?(impactante|cinematografic[oa]|publicitari[oa]|profesional)\b", pedido)
    if not match:
        return None
    clave = match[1]
    if clave == "cinematografico":
        clave = "cinematografica"
    if clave == "publicitario":
        clave = "publicitaria"
    return PLANTILLAS[clave]


def duracion_fundido(texto, estilo):
    pedido = normalizar(texto)
    if re.search(r"\b(?:sin (?:transiciones?|fundidos?)|cortes directos)\b",pedido):
        return 0.0
    if re.search(r"\b(?:transiciones?|fundidos?)\b",pedido):
        return estilo.fundido if estilo and estilo.fundido else .25
    return estilo.fundido if estilo else 0.0
