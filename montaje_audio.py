"""Audio de reels: acompañamiento original y subtítulos de voz por intervalos."""
import io
import os
import re
import textwrap
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from estudio_medios import ejecutar
from plantillas_reel import plantilla_pedida


def opciones_reel(texto):
    normal = texto.casefold()
    reel = plantilla_pedida(texto) is not None or bool(re.search(r"\b(?:reels?|redes sociales|tiktok|shorts?)\b", normal))
    musica = not re.search(r"\b(?:sin|no (?:pongas|a[nñ]adas|quiero))\s+m[uú]sica\b", normal) and (
        reel or bool(re.search(r"\bm[uú]sica\b", normal)))
    subtitulos = not re.search(r"\b(?:sin|no (?:pongas|a[nñ]adas|quiero))\s+subt[ií]tulos?\b", normal) and (
        reel or bool(re.search(r"\bsubt[ií]tulos?\b", normal)))
    return reel, musica, subtitulos


def pista_original(destino, segundos, energia=False, bpm=None):
    """Sintetiza un acompañamiento instrumental propio, no imita canciones."""
    tasa = 24000
    total = max(1, int(segundos*tasa))
    audio = np.zeros(total, dtype=np.float32)
    pulso = 60/(bpm or (112 if energia else 84))
    # Acordes originales generados con osciladores; sin muestras de terceros.
    acordes = [(48,55,62,64), (45,52,59,65), (50,57,60,67), (43,55,59,62)]
    for i, inicio in enumerate(np.arange(0, segundos, pulso)):
        primero = int(inicio*tasa)
        n = min(total-primero, int(pulso*tasa*1.6))
        if n <= 0:
            continue
        t = np.arange(n,dtype=np.float32)/tasa
        envolvente = np.minimum(1,t/.035)*np.exp(-3*t/max(.1,pulso))
        acorde = acordes[(i//4)%len(acordes)]
        nota = acorde[i % len(acorde)]
        frecuencia = 440*2**((nota-69)/12)
        onda = np.sin(2*np.pi*frecuencia*t)+.15*np.sin(4*np.pi*frecuencia*t)
        audio[primero:primero+n] += .19*envolvente*onda
        if energia:
            # Percusión sintetizada propia, con bombo descendente y contratiempo.
            if i % 2 == 0:
                audio[primero:primero+n] += .24*np.sin(2*np.pi*(48*t+2.4*(1-np.exp(-30*t))))*np.exp(-16*t)
            else:
                ruido = np.random.default_rng(i).standard_normal(n).astype(np.float32)
                audio[primero:primero+n] += .065*ruido*np.exp(-30*t)
    rms = float(np.sqrt(np.mean(audio**2)))
    if rms > 0:
        audio *= min(5.0, .17/rms)
    audio = np.tanh(audio*1.2).astype(np.float32)
    fade = min(total//2, int(.5*tasa))
    if fade:
        audio[:fade] *= np.linspace(0,1,fade)
        audio[-fade:] *= np.linspace(1,0,fade)
    with wave.open(str(destino),"wb") as w:
        w.setparams((1,2,tasa,0,"NONE","not compressed"))
        w.writeframes((np.clip(audio,-1,1)*32767).astype("<i2").tobytes())


def reloj(segundos):
    ms = max(0, round(segundos*1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def intervalos_audio(datos, tasa):
    """Selecciona cortes de baja energía cerca de cada límite; tiempos medidos."""
    total = len(datos)
    inicio = 0
    while inicio < total:
        limite = min(total, inicio+7*tasa)
        if limite < total:
            candidatos = range(inicio+4*tasa, min(total, inicio+9*tasa), tasa//4)
            limite = min(candidatos, key=lambda x: float(np.mean(
                datos[max(inicio,x-tasa//8):min(total,x+tasa//8)].astype(np.float32)**2)))
        if limite <= inicio:
            break
        tramo = datos[inicio:limite]
        if len(tramo) >= tasa//3 and np.sqrt(np.mean(tramo.astype(np.float32)**2)) > 50:
            yield inicio/tasa, limite/tasa, tramo
        inicio = limite


def generar_srt(video, cliente, destino):
    wav = destino.with_suffix(".wav")
    ejecutar(["-v","error","-y","-i",str(video),"-map","0:a:0","-vn",
              "-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)], tiempo=35)
    with wave.open(str(wav),"rb") as archivo:
        tasa = archivo.getframerate()
        audio = np.frombuffer(archivo.readframes(archivo.getnframes()),dtype="<i2")
    segmentos = list(intervalos_audio(audio,tasa))
    if not segmentos:
        return False
    if cliente is None:
        raise HTTPException(503, "La transcripción no está configurada.")
    lector = cliente.with_options(timeout=45, max_retries=0).audio.transcriptions
    modelo = os.getenv("AURA_STT_MODEL", "gpt-transcribe")

    def transcribir(segmento):
        inicio, fin, muestras = segmento
        memoria = io.BytesIO()
        with wave.open(memoria,"wb") as w:
            w.setparams((1,2,tasa,0,"NONE","not compressed"))
            w.writeframes(muestras.tobytes())
        salida = lector.create(model=modelo,file=("fragmento.wav",memoria.getvalue(),"audio/wav"),
                              prompt="Transcribe solo la voz audible en su idioma. No agregues texto si no hay palabras claras.")
        texto = " ".join((getattr(salida,"text","") or "").split())
        return inicio, fin, texto[:360]

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            resultados = list(pool.map(transcribir,segmentos))
    except Exception:
        raise HTTPException(502, "No se pudieron generar los subtítulos. Reintenta o pide el montaje sin subtítulos.") from None
    bloques = []
    for inicio, fin, texto in resultados:
        if not texto:
            continue
        # El intervalo pertenece al fragmento de audio, no a tiempos de cada palabra.
        linea = "\n".join(textwrap.wrap(texto.replace("-->","→"),width=45))
        bloques.append(f"{len(bloques)+1}\n{reloj(inicio)} --> {reloj(fin)}\n{linea}\n")
    if not bloques:
        return False
    destino.write_text("\n".join(bloques),encoding="utf-8")
    return True


def finalizar_audio(video, carpeta, cliente, texto, duracion, con_musica, con_subtitulos):
    """Transcribe antes de añadir música; conserva el video sin recodificar."""
    srt = carpeta/"subtitulos.srt"
    hay_subtitulos = generar_srt(video, cliente, srt) if con_subtitulos else False
    if con_subtitulos and not hay_subtitulos and re.search(r"\bsubt[ií]tulos?\b", texto, re.I):
        raise HTTPException(422, "No se detectó voz clara para subtitular. Puedes pedir el montaje sin subtítulos.")
    if not con_musica and not hay_subtitulos:
        return video
    entradas = ["-i",str(video)]
    filtros = []
    if con_musica:
        pista = carpeta/"musica-original.wav"
        estilo = plantilla_pedida(texto)
        energia = estilo.energia if estilo else bool(re.search(r"\b(?:impactante|din[aá]mico|energ[eé]tico|viral)\b",texto,re.I))
        pista_original(pista,duracion,energia,bpm=estilo.bpm if estilo else None)
        # La pista ya tiene nivel RMS normalizado. Conserva contraste entre estilos,
        # pero evita que una ganancia de 0.14 y la compresión la vuelvan inaudible.
        volumen = min(1.0, max(.35, estilo.volumen_musica * 4.5)) if estilo else .72
        if re.search(r"\b(?:m[uú]sica (?:fuerte|alta|protagonista)|sube (?:el volumen de )?la m[uú]sica)\b", texto, re.I):
            volumen = 1.0
        entradas += ["-i",str(pista)]
        # La voz original actúa como señal de control: atenúa la música cuando suena.
        filtros = ["-filter_complex",
                   f"[0:a:0]asplit=2[original][control];[1:a:0]volume={volumen}[musica];"
                   "[musica][control]sidechaincompress=threshold=0.10:ratio=2.5:attack=45:release=400[base];"
                   "[original]volume=0.86[voz];[voz][base]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=false:latency=true[outa]"]
    mapas = ["-map","0:v:0","-map","[outa]" if con_musica else "0:a:0",
             "-c:v","copy","-c:a","aac" if con_musica else "copy"]
    if hay_subtitulos:
        indice = 2 if con_musica else 1
        entradas += ["-f","srt","-i",str(srt)]
        mapas += ["-map",f"{indice}:s:0","-c:s","mov_text","-disposition:s:0","default"]
    destino = carpeta/"reel-final.mp4"
    ejecutar(["-v","error","-y",*entradas,*filtros,*mapas,"-map_metadata","-1",
              "-movflags","+faststart",str(destino)],tiempo=75)
    return destino
