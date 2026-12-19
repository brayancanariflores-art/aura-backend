"""Cliente de imágenes compartido por las fotos, los diseños y los reels."""
import logging
import os
import re
import time
from math import sqrt

from fastapi import HTTPException


def tamano_ultra(medidas):
    ancho, alto = medidas
    escala = min(3840 / max(ancho, alto), sqrt(8_294_400 / (ancho * alto)))
    return max(1, int(ancho * escala)), max(1, int(alto * escala))


def tamano_nativo_ultra(medidas):
    ancho, alto = medidas
    if not 1/3 <= ancho/alto <= 3:
        return None
    ancho, alto = tamano_ultra(medidas)
    ancho, alto = max(16, ancho // 16 * 16), max(16, alto // 16 * 16)
    if not 1/3 <= ancho/alto <= 3 or not 655_360 <= ancho*alto <= 8_294_400:
        return None
    return f"{ancho}x{alto}"


def pedir_imagen(cliente, prompt, size, *, image=None, quality="medium", medidas_ultra=None):
    modelo = os.getenv("AURA_MODELO_IMAGEN", "").strip() or "gpt-image-2.6-flare"
    if quality not in {"medium", "high"}:
        raise ValueError("Calidad de imagen no admitida.")
    # Las variantes con dimensiones personalizadas permiten un lienzo de hasta
    # 3840 px por lado y 8.294.400 píxeles. Otros modelos mantienen su tamaño estándar.
    if medidas_ultra and re.fullmatch(r"gpt-image-2\.[56]-(?:sunburst|flare)(?:-.*)?", modelo):
        size = tamano_nativo_ultra(medidas_ultra) or size
    imagenes = cliente.with_options(timeout=150, max_retries=0).images
    opciones = dict(model=modelo, prompt=prompt, size=size, quality=quality, output_format="jpeg", n=1)
    # Un solo reintento ante rechazo explícito por límite temporal.
    # No repetir timeouts ni errores ambiguos: podrían duplicar cargos.
    for intento in range(2):
        try:
            if image is None:
                return imagenes.generate(**opciones)
            return imagenes.edit(image=image, **opciones)
        except Exception as exc:
            estado = getattr(exc, "status_code", None)
            if not isinstance(estado, int):
                raise
            codigo = getattr(exc, "code", None)
            codigo = codigo if isinstance(codigo, str) and re.fullmatch(r"[a-z0-9_]{1,64}", codigo) else "desconocido"
            logging.getLogger(__name__).warning("Servicio de imágenes: modelo=%s HTTP=%d código=%s", modelo, estado, codigo)
            if codigo in {"billing_hard_limit_reached", "insufficient_quota"}:
                raise HTTPException(503, "El editor de AURA alcanzó el límite de la cuenta de imágenes.") from None
            if estado in {401, 403, 404} or codigo in {"model_not_found", "model_deprecated", "model_not_available"}:
                raise HTTPException(503, "El modelo de imágenes configurado en AURA no está disponible para esta cuenta.") from None
            if estado == 429:
                if intento == 0 and codigo == "rate_limit_exceeded":
                    time.sleep(2)
                    continue
                raise HTTPException(503, "El servicio de imágenes está ocupado. Reintenta en unos minutos.") from None
            if estado == 400:
                raise HTTPException(422, "El servicio de imágenes rechazó la solicitud de edición o generación.") from None
            raise
