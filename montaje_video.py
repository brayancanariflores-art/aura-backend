"""Montaje de clips originales, con límites explícitos y audio normalizado."""
import math
import re
import subprocess
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from fastapi.responses import Response

from estudio_medios import ejecutar, ffmpeg
from montaje_audio import opciones_reel, finalizar_audio
from plantillas_reel import plantilla_pedida, duracion_fundido

FORMATOS = {"video/mp4", "video/quicktime", "video/webm"}


def validar_clips(clips):
    if not isinstance(clips, list) or not 2 <= len(clips) <= 5:
        raise HTTPException(422, "Adjunta entre dos y cinco videos.")
    total = 0
    for clip in clips:
        if (not isinstance(clip, dict) or clip.get("tipo") not in FORMATOS
                or type(clip.get("bytes")) is not int or not 0 < clip["bytes"]):
            raise HTTPException(422, "Cada clip debe ser MP4, MOV o WebM y contener datos.")
        total += clip["bytes"]
    return total


def entrada(ruta, tipo):
    demux = ["-f", "matroska"] if tipo == "video/webm" else [
        "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0"]
    return ["-protocol_whitelist", "file,pipe", *demux, "-i", str(ruta)]


def inspeccionar_clip(ruta, tipo):
    info = subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", *entrada(ruta, tipo)],
                          capture_output=True, timeout=12).stderr.decode(errors="replace")
    reloj = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    dimensiones = re.search(r"Video: [^\n]*?\b(\d{2,5})x(\d{2,5})\b", info)
    if not reloj or not dimensiones:
        raise HTTPException(422, "Uno de los archivos no contiene un video legible.")
    h, m, s = reloj.groups()
    segundos = int(h)*3600 + int(m)*60 + float(s)
    w, alto = map(int, dimensiones.groups())
    if not .5 <= segundos <= 600 or w*alto > 4096*2304:
        raise HTTPException(422, "Cada clip debe durar entre medio segundo y diez minutos, hasta 4K.")
    return segundos, w, alto, bool(re.search(r"Stream[^\n]*Audio:", info))


def plan_montaje(texto, infos):
    pedido = texto.casefold()
    orden = list(range(len(infos)))
    orden_explicito = re.search(r"\borden\s*:?\s*(\d(?:\s*[,;-]\s*\d)+)", pedido)
    if orden_explicito:
        orden = [int(n)-1 for n in re.findall(r"\d", orden_explicito[1])]
        if sorted(orden) != list(range(len(infos))):
            raise HTTPException(422, "Indica todos los números de los clips, una vez cada uno.")
    elif re.search(r"\borden inverso\b", pedido):
        orden.reverse()
    total = sum(infos[i][0] for i in orden)
    match = re.search(r"\b(\d+(?:[.,]\d+)?|un|una)\s*(segundos?|minutos?)\b", pedido)
    reel, _, _ = opciones_reel(texto)
    estilo = plantilla_pedida(texto)
    objetivo = min(total,estilo.segundos if estilo else 60) if reel or estilo else total
    if match:
        valor = 1 if match[1] in {"un", "una"} else float(match[1].replace(",", "."))
        objetivo = valor * (60 if match[2].startswith("minuto") else 1)
    ultra = bool(re.search(r"\b(?:4k|uhd|ultra\s*hd)\b", pedido))
    if not math.isfinite(objetivo) or not .5*len(infos) <= objetivo <= (60 if ultra else 120):
        raise HTTPException(422, "El montaje admite hasta 60 segundos en 4K o 120 segundos en Full HD.")
    if objetivo > total + .05:
        raise HTTPException(422, "Los clips no contienen suficiente metraje para esa duración.")
    objetivo = min(total, objetivo)
    # Distribución proporcional, preservando al menos medio segundo de cada toma.
    duraciones = [.5 + (objetivo-.5*len(infos))*(infos[i][0]-.5)/(total-.5*len(infos))
                 if total > .5*len(infos) else .5 for i in orden]
    _, w, h, _ = infos[orden[0]]
    vertical = bool(re.search(r"\b(?:vertical|9\s*:\s*16)\b", pedido))
    horizontal = bool(re.search(r"\b(?:horizontal|16\s*:\s*9)\b", pedido))
    if vertical and horizontal:
        raise HTTPException(422, "Elige un formato vertical u horizontal.")
    if not vertical and not horizontal:
        vertical = reel or estilo is not None or h > w
    ancho, alto = (2160, 3840) if ultra and vertical else (3840, 2160) if ultra else (1080, 1920) if vertical else (1920, 1080)
    return orden, duraciones, ancho, alto, duracion_fundido(texto, estilo)


def montar_videos(datos, clips, texto, cliente=None, destino_final=None, informar=None):
    es_archivo = isinstance(datos, Path)
    if (datos.stat().st_size if es_archivo else len(datos)) != validar_clips(clips):
        raise HTTPException(422, "La carga de los videos quedó incompleta.")
    # No se anuncian capacidades todavía no implementadas.
    if re.search(r"\b(?:narraci[oó]n nueva|selecciona las mejores escenas|m[uú]sica comercial|canci[oó]n de)\b", texto, re.I):
        raise HTTPException(422, "Se admite música instrumental original y subtítulos de voz; selección semántica de escenas o pistas comerciales no están disponibles.")
    _, con_musica, con_subtitulos = opciones_reel(texto)
    if informar:
        informar("inspeccionando_clips")
    with TemporaryDirectory(prefix="aura-montaje-") as carpeta:
        raiz = Path(carpeta)
        fuentes, infos = [], []
        pos = 0
        for i, clip in enumerate(clips):
            ruta = raiz / f"clip-{i}"
            siguiente = pos + clip["bytes"]
            if es_archivo:
                with datos.open("rb") as origen, ruta.open("wb") as salida:
                    origen.seek(pos)
                    pendientes = clip["bytes"]
                    while pendientes:
                        bloque = origen.read(min(pendientes, 1024 * 1024))
                        if not bloque:
                            raise HTTPException(422, "La carga quedó incompleta.")
                        salida.write(bloque)
                        pendientes -= len(bloque)
            else:
                ruta.write_bytes(datos[pos:siguiente])
            pos = siguiente
            fuentes.append(ruta)
            infos.append(inspeccionar_clip(ruta, clip["tipo"]))
        orden, duraciones, ancho, alto, fundidos = plan_montaje(texto, infos)
        estilo = plantilla_pedida(texto)
        argumentos, filtros, salidas = [], [], []
        # Los cortes se alinean a fotogramas de 30 fps. Se distribuye el error
        # de redondeo entre cortes, sin acumularlo a lo largo de cinco clips.
        finales, acumulado = [0], 0.0
        for d in duraciones:
            acumulado += d
            finales.append(round(acumulado * 30))
        fotogramas = [b - a for a, b in zip(finales, finales[1:])]
        duraciones = [n / 30 for n in fotogramas]
        solapes = [min(round(fundidos * 30), a // 4, b // 4)
                   for a, b in zip(fotogramas, fotogramas[1:])]
        usar_transiciones = bool(fundidos and all(n >= 2 for n in solapes))
        transiciones = (("slideleft", "smoothup", "slideright", "fade")
                        if estilo and estilo.nombre == "Eventos" else ("fade",))
        sin_audio = bool(re.search(r"\b(?:sin audio|silencia(?:r|lo)?|quita(?:le)? el audio)\b", texto, re.I))
        if sin_audio:
            con_musica = con_subtitulos = False
        for n, (i, cuadros) in enumerate(zip(orden, fotogramas)):
            argumentos += ["-threads", "2", *entrada(fuentes[i], clips[i]["tipo"])]
            ext = solapes[n] if usar_transiciones and n < len(solapes) else 0
            total_cuadros = cuadros + ext
            dur = f"{total_cuadros/30:.6f}"
            video = (f"[{n}:v:0]setpts=PTS-STARTPTS,fps=30,trim=end_frame={total_cuadros},"
                     f"scale={ancho}:{alto}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={ancho}:{alto}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p")
            if usar_transiciones:
                # Un clip puede tener menos fotogramas que su duración de
                # contenedor (p. ej. cuando el audio termina más tarde).
                # Garantiza el tramo solapado sin interpolar fotogramas.
                video += (f",tpad=stop_mode=clone:stop={total_cuadros},"
                          f"trim=end_frame={total_cuadros},settb=AVTB")
            if estilo:
                video += f",eq=contrast={estilo.contraste}:saturation={estilo.saturacion}"
            filtros.append(video+f"[v{n}]")
            if sin_audio or not infos[i][3]:
                filtros.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={dur},asetpts=PTS-STARTPTS[a{n}]")
            else:
                filtros.append(f"[{n}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                               f"apad,atrim=duration={dur},asetpts=PTS-STARTPTS[a{n}]")
            salidas.append(f"[v{n}][a{n}]")
        if usar_transiciones:
            previo_v, previo_a = "v0", "a0"
            for k, cuadros_solape in enumerate(solapes):
                f = cuadros_solape / 30
                offset = finales[k + 1] / 30
                siguiente_v = "outv" if k == len(solapes)-1 else f"xv{k}"
                siguiente_a = "outa" if k == len(solapes)-1 else f"xa{k}"
                efecto = transiciones[k % len(transiciones)]
                filtros.append(f"[{previo_v}][v{k+1}]xfade=transition={efecto}:duration={f:.6f}:offset={offset:.6f}[{siguiente_v}]")
                filtros.append(f"[{previo_a}][a{k+1}]acrossfade=d={f:.6f}:c1=tri:c2=tri[{siguiente_a}]")
                previo_v, previo_a = siguiente_v, siguiente_a
        else:
            filtros.append("".join(salidas)+f"concat=n={len(orden)}:v=1:a=1[outv][outa]")
        destino = raiz / "montaje.mp4"
        if informar:
            informar("renderizando")
        try:
            ejecutar(["-v", "error", "-y", *argumentos, "-filter_complex", ";".join(filtros),
                      "-map", "[outv]", "-map", "[outa]", "-c:v", "libx264", "-threads", "2",
                      "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                      "-c:a", "aac", "-b:a", "160k", "-map_metadata", "-1", "-movflags", "+faststart",
                      str(destino)], tiempo=540)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise HTTPException(422, "No se pudo completar el montaje. Prueba clips más cortos o Full HD.") from None
        if not destino.is_file() or destino.stat().st_size < 1024:
            raise HTTPException(422, "El montaje no produjo un video válido.")
        if con_musica or con_subtitulos:
            if informar:
                informar("finalizando_audio")
            destino = finalizar_audio(destino, raiz, cliente, texto, sum(duraciones), con_musica, con_subtitulos)
        if destino_final is not None:
            shutil.move(str(destino), str(destino_final))
            return None
        return Response(destino.read_bytes(), media_type="video/mp4")
