"""Cliente de imágenes compartido por las fotos, los diseños y los reels."""
import logging
import os
import re
import time

from fastapi import HTTPException


def pedir_imagen(cliente, prompt, size, *, image=None):
    modelo = os.getenv("AURA_MODELO_IMAGEN", "").strip() or "gpt-image-2.6-flare"
    imagenes = cliente.with_options(timeout=150, max_retries=0).images
    opciones = dict(model=modelo, prompt=prompt, size=size, quality="medium", output_format="jpeg", n=1)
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
