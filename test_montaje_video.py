"""Montajes sintéticos con FFmpeg real y sin llamadas a servicios de IA."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from estudio_medios import ejecutar
from montaje_video import montar_videos, plan_montaje


class MontajeVideoTest(unittest.TestCase):
    def test_eventos_solapa_colores_y_musica_audible(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            clips, contenido = [], bytearray()
            # Duración y FPS distintos: cinco tomas, sin audio original.
            for indice, (color, fps, segundos) in enumerate([
                ("red", 24, 1.1), ("blue", 25, 1.3), ("green", 30, 2.4),
                ("yellow", 15, 1.6), ("cyan", 29.97, 1.7),
            ]):
                clip = raiz / f"clip{indice}.mp4"
                ejecutar(["-v", "error", "-f", "lavfi", "-i",
                          f"color=c={color}:s=320x180:r={fps}:d={segundos}",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)])
                datos = clip.read_bytes()
                clips.append({"tipo": "video/mp4", "bytes": len(datos)})
                contenido.extend(datos)
            original = raiz / "original"
            original.write_bytes(contenido)
            salida = raiz / "resultado.mp4"

            def plan_reducido(texto, infos):
                orden, duraciones, _, _, fundido = plan_montaje(texto, infos)
                return orden, duraciones, 320, 180, fundido

            etapas = []
            with patch("montaje_video.plan_montaje", side_effect=plan_reducido):
                montar_videos(original, clips, "Plantilla Eventos, 8 segundos horizontal, música sin subtítulos",
                              destino_final=salida, informar=etapas.append)
            self.assertEqual(etapas, ["inspeccionando_clips", "renderizando", "finalizando_audio"])
            cuadros = ejecutar(["-v", "error", "-i", str(salida), "-an", "-vf",
                                "scale=64:36", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], salida=True)
            cuadros = np.frombuffer(cuadros, dtype=np.uint8).reshape(-1, 36, 64, 3)
            self.assertLessEqual(abs(len(cuadros) - 240), 1)
            # Una transición deslizante debe mostrar los dos clips a la vez.
            rojo = (cuadros[..., 0] > 140) & (cuadros[..., 2] < 90)
            azul = (cuadros[..., 2] > 140) & (cuadros[..., 0] < 90)
            self.assertTrue(np.any((rojo.mean(axis=(1, 2)) > .15) & (azul.mean(axis=(1, 2)) > .15)))
            audio = ejecutar(["-v", "error", "-i", str(salida), "-vn", "-ac", "1", "-ar", "24000",
                             "-f", "f32le", "-"], salida=True)
            audio = np.frombuffer(audio, dtype="<f4")
            self.assertLess(abs(len(audio)/24000 - 8), .08)
            self.assertGreater(float(np.sqrt(np.mean(audio**2))), .07)
            self.assertLess(float(np.max(np.abs(audio))), .99)
            self.assertEqual(original.read_bytes(), bytes(contenido))

    def test_cortes_directos_y_audio_original(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            clips, contenido = [], bytearray()
            for indice, frecuencia in enumerate((440, 550)):
                clip = raiz / f"clip{indice}.mp4"
                ejecutar(["-v", "error", "-f", "lavfi", "-i", "color=c=white:s=320x180:r=24:d=1",
                          "-f", "lavfi", "-i", f"sine=frequency={frecuencia}:duration=1",
                          "-af", "volume=3", "-c:v", "libx264", "-c:a", "aac", str(clip)])
                datos = clip.read_bytes()
                clips.append({"tipo": "video/mp4", "bytes": len(datos)})
                contenido.extend(datos)

            def plan_reducido(texto, infos):
                orden, duraciones, _, _, fundido = plan_montaje(texto, infos)
                return orden, duraciones, 320, 180, fundido

            for musica in ("sin música", "música fuerte"):
                with self.subTest(musica=musica), patch("montaje_video.plan_montaje", side_effect=plan_reducido):
                    salida = raiz / "resultado.mp4"
                    montar_videos(bytes(contenido), clips,
                                  f"Plantilla Eventos, 2 segundos horizontal, sin transiciones, {musica}, sin subtítulos",
                                  destino_final=salida)
                    audio = ejecutar(["-v", "error", "-i", str(salida), "-vn", "-ac", "1", "-ar", "24000",
                                     "-f", "f32le", "-"], salida=True)
                    muestras = np.frombuffer(audio, dtype="<f4")
                    for inicio, frecuencia in ((.25, 440), (1.25, 550)):
                        segmento = muestras[int(inicio*24000):int((inicio+.5)*24000)]
                        espectro = np.abs(np.fft.rfft(segmento)) * 2 / len(segmento)
                        self.assertGreater(float(espectro[frecuencia//2]), .08)
                    self.assertLess(float(np.max(np.abs(muestras))), .99)
