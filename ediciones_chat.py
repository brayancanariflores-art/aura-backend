"""Trabajos privados de edición. Cada proceso y sus hijos comparten un grupo cancelable."""
import fcntl
import json
import os
import signal
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from fastapi.responses import Response, FileResponse
from starlette.background import BackgroundTask


def identificador(valor):
    try:
        return str(UUID(str(valor)))
    except ValueError:
        raise HTTPException(422, "Identificador de edición inválido.") from None


ETAPAS = frozenset({
    "preparando", "procesando", "inspeccionando_clips", "renderizando",
    "finalizando_audio", "preparando_resultado", "resultado_preparado",
    "fallido", "cancelada",
})


def raiz_control():
    return Path(tempfile.gettempdir()) / "aura-control-ediciones"


def informar_etapa(ruta, etapa):
    # Solo se conserva un estado fijo por UUID, sin textos, rutas ni archivos de usuario.
    if etapa not in ETAPAS:
        return
    temporal = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=ruta.parent, prefix=".etapa-", delete=False) as archivo:
            temporal = Path(archivo.name)
            archivo.write(etapa)
        temporal.replace(ruta.with_suffix(".etapa"))
    except OSError:
        # La telemetría es auxiliar: no interrumpir una edición válida por no poder escribirla.
        pass
    finally:
        if temporal is not None:
            try:
                temporal.unlink(missing_ok=True)
            except OSError:
                pass


def estado_edicion(valor):
    ruta = (raiz_control() / identificador(valor)).with_suffix(".etapa")
    try:
        if ruta.stat().st_mtime < time.time() - 3600:
            return {"estado": "sin_registro"}
        etapa = ruta.read_text()
    except OSError:
        etapa = None
    return {"estado": etapa if etapa in ETAPAS else "sin_registro"}


def control(valor):
    raiz = raiz_control()
    raiz.mkdir(mode=0o700, exist_ok=True)
    # Los marcadores también cubren una cancelación que llega antes del archivo.
    ahora = time.time()
    for archivo in raiz.iterdir():
        try:
            if archivo.stat().st_mtime < ahora - 3600:
                archivo.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    return raiz / identificador(valor)


def cancelar(valor):
    ruta = control(valor)
    ruta.with_suffix(".parar").touch()
    with ruta.open("a") as bloqueo:
        try:
            fcntl.flock(bloqueo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"estado": "cancelando"}
        return {"estado": "cancelada"}


def ejecutar_edicion(valor, accion, datos=b"", **parametros):
    ruta = control(valor)
    with ruta.open("a") as bloqueo, tempfile.TemporaryDirectory(prefix="aura-edicion-") as temporal:
        fcntl.flock(bloqueo, fcntl.LOCK_EX)
        detener = ruta.with_suffix(".parar")
        if detener.exists():
            informar_etapa(ruta, "cancelada")
            raise HTTPException(409, "Edición cancelada.")
        informar_etapa(ruta, "preparando")
        proceso = None
        etapa_final = "fallido"
        try:
            carpeta = Path(temporal)
            (carpeta / "pedido").write_text(json.dumps(parametros))
            if isinstance(datos, Path):
                shutil.move(str(datos), str(carpeta / "entrada"))
            else:
                (carpeta / "entrada").write_bytes(datos)
            proceso = subprocess.Popen([sys.executable, __file__, accion, temporal, str(ruta)],
                                       start_new_session=True, env={**os.environ, "TMPDIR": temporal})
            limite = time.monotonic() + (600 if accion in {"reel", "montaje"} else 160)
            while proceso.poll() is None:
                if detener.exists():
                    raise HTTPException(409, "Edición cancelada.")
                if time.monotonic() >= limite:
                    raise HTTPException(504, "La edición superó el tiempo de espera.")
                time.sleep(.1)
            if detener.exists():
                raise HTTPException(409, "Edición cancelada.")
            if proceso.returncode or not (carpeta / "estado").is_file():
                raise HTTPException(502, "El editor se interrumpió.")
            estado = json.loads((carpeta / "estado").read_text())
            if "error" in estado:
                raise HTTPException(estado["codigo"], estado["error"])
            if accion == "montaje":
                fd, resultado = tempfile.mkstemp(prefix="aura-resultado-", suffix=".mp4")
                os.close(fd)
                try:
                    shutil.move(str(carpeta / "salida"), resultado)
                except Exception:
                    Path(resultado).unlink(missing_ok=True)
                    raise
                respuesta = FileResponse(resultado, media_type=estado["tipo"],
                                         headers={"Cache-Control": "private, no-store"},
                                         background=BackgroundTask(Path(resultado).unlink, missing_ok=True))
            else:
                respuesta = Response((carpeta / "salida").read_bytes(), media_type=estado["tipo"],
                                     headers={"Cache-Control": "private, no-store"})
            etapa_final = "resultado_preparado"
            return respuesta
        except HTTPException as error:
            if error.status_code == 409 and detener.exists():
                etapa_final = "cancelada"
            raise
        finally:
            if proceso is not None and proceso.poll() is None:
                try:
                    os.killpg(proceso.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proceso.wait()
            informar_etapa(ruta, etapa_final)


def trabajador(accion, carpeta, ruta=None):
    def etapa(valor):
        if ruta is not None:
            informar_etapa(ruta, valor)

    parametros = json.loads((carpeta / "pedido").read_text())
    clave = os.getenv("OPENAI_API_KEY", "").strip()
    cliente = None
    if clave:
        from openai import OpenAI
        cliente = OpenAI(api_key=clave, timeout=30.0, max_retries=1)
    try:
        etapa("procesando")
        if accion == "reel":
            from reels_chat import renderizar_reel
            renderizar_reel(Path(parametros["destino"]), parametros["texto"], cliente, parametros["modelo"])
            salida = Response(b"")
        elif accion == "montaje":
            from montaje_video import montar_videos
            montar_videos(carpeta / "entrada", cliente=cliente, destino_final=carpeta / "salida",
                          informar=etapa, **parametros)
            salida = None
        else:
            from adjuntos import generar_diseno, procesar
            if accion == "diseno":
                salida = generar_diseno(parametros["texto"], cliente)
            else:
                salida = procesar(datos=(carpeta / "entrada").read_bytes(), cliente=cliente, **parametros)
        etapa("preparando_resultado")
        if accion == "montaje":
            estado = {"tipo": "video/mp4"}
        else:
            (carpeta / "salida").write_bytes(salida.body)
            estado = {"tipo": salida.media_type or "application/octet-stream"}
    except HTTPException as error:
        estado = {"error": error.detail, "codigo": error.status_code}
    except Exception as error:
        estado = {"error": "El editor no pudo completar la solicitud.",
                  "codigo": 422 if getattr(error, "status_code", 0) == 400 else 502}
    (carpeta / "estado").write_text(json.dumps(estado))


if __name__ == "__main__":
    trabajador(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
