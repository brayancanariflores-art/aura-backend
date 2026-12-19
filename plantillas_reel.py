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
    "vlog": EstiloReel("Vlog",40,.18,1.02,1.05,96,.11,False),
    "viaje": EstiloReel("Viaje",45,.4,1.04,1.12,92,.14,False),
    "retro": EstiloReel("Retro",35,.35,1.12,.72,88,.13,False),
    "urbana": EstiloReel("Urbana",25,0,1.15,.93,120,.16,True),
    "tutorial": EstiloReel("Tutorial",60,.12,1.02,1.0,78,.055,False),
    "minimalista": EstiloReel("Minimalista",30,.45,1.0,.94,68,.065,False),
    "eventos": EstiloReel("Eventos",45,.48,1.06,1.10,108,.19,True),
    "deportiva": EstiloReel("Deportiva",25,0,1.12,1.1,128,.18,True),
}


def normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFD",texto.casefold())
                   if unicodedata.category(c) != "Mn")


def plantilla_pedida(texto):
    pedido = normalizar(texto)
    aliases = {"cinematografico":"cinematografica", "publicitario":"publicitaria",
               "urbano":"urbana", "deportivo":"deportiva", "deportes":"deportiva",
               "vlog diario":"vlog", "viajes":"viaje", "evento":"eventos",
               "retro vintage":"retro", "vintage":"retro"}
    claves = {**{nombre:nombre for nombre in PLANTILLAS}, **aliases}
    opciones = "|".join(re.escape(k) for k in sorted(claves,key=len,reverse=True))
    match = re.search(r"\b(?:plantilla|estilo)\s+(?:de\s+)?("+opciones+r")\b", pedido)
    return PLANTILLAS[claves[match[1]]] if match else None


def duracion_fundido(texto, estilo):
    pedido = normalizar(texto)
    if re.search(r"\b(?:sin (?:transiciones?|fundidos?)|cortes directos)\b",pedido):
        return 0.0
    if re.search(r"\b(?:transiciones?|fundidos?)\b",pedido):
        return estilo.fundido if estilo and estilo.fundido else .25
    return estilo.fundido if estilo else 0.0
