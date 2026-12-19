import base64
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image, ImageDraw

from adjuntos import conectar_adjuntos, Solucion, Soluciones, generar_diseno, procesar
from soluciones import Desarrollo, Paso
from ediciones_chat import cancelar, ejecutar_edicion


class EdicionAdjuntos(unittest.TestCase):
    def setUp(self):
        im = Image.new("RGB", (130, 120), "#f8f8f8")
        dibujo = ImageDraw.Draw(im)
        dibujo.ellipse((20, 10, 110, 100), fill="white", outline="black", width=4)
        muestra = io.BytesIO()
        im.save(muestra, "JPEG")
        self.datos = muestra.getvalue()

    def test_foto_de_pocos_bytes_y_muchos_pixeles(self):
        muestra = io.BytesIO()
        with Image.new("L", (5712, 4284)) as foto:
            foto.save(muestra, "JPEG")
        self.assertLess(len(muestra.getvalue()), 5 * 1024 * 1024)
        for modo in ("editar", "consultar"):
            with self.subTest(modo=modo), self.assertRaises(HTTPException) as fallo:
                procesar("image/jpeg", muestra.getvalue(), "Prueba", None, "test", modo=modo)
            self.assertEqual(fallo.exception.status_code, 422)
            self.assertIn("24 megapíxeles", fallo.exception.detail)

    def test_distingue_formato_incompatible_de_archivo_corrupto(self):
        muestra = io.BytesIO()
        with Image.new("L", (8, 8)) as foto:
            foto.save(muestra, "GIF")
        for archivo, mensaje in [(muestra.getvalue(), "Formato de imagen incompatible"),
                                 (b"incompleto", "no se puede abrir")]:
            with self.subTest(mensaje=mensaje), self.assertRaises(HTTPException) as fallo:
                procesar("image/jpeg", archivo, "Prueba", None, "test")
            self.assertEqual(fallo.exception.status_code, 422)
            self.assertIn(mensaje, fallo.exception.detail)

    def test_foto_redimensionada_aceptada_sin_proveedor(self):
        muestra = io.BytesIO()
        with Image.new("RGB", (2048, 1536)) as foto:
            foto.save(muestra, "JPEG")
        salida = procesar("image/jpeg", muestra.getvalue(), "Ponla en blanco y negro", None, "test")
        with Image.open(io.BytesIO(salida.body)) as resultado:
            self.assertEqual(resultado.size, (2048, 1536))

    @patch.dict("os.environ", {"AURA_MODELO_IMAGEN": ""})
    def test_editor_envia_la_foto_y_devuelve_un_jpeg_en_su_tamano(self):
        cliente = Mock()
        editor = cliente.with_options.return_value.images
        respuesta = SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(self.datos).decode())])
        editor.edit.return_value = respuesta
        pedido = "Mejora la luz y conserva el encuadre."
        salida = procesar("image/jpeg", self.datos, pedido, cliente, "test")
        parametros = editor.edit.call_args.kwargs
        self.assertEqual(parametros["model"], "gpt-image-2.6-flare")
        self.assertNotIn("input_fidelity", parametros)
        self.assertIn(pedido, parametros["prompt"])
        nombre, datos, tipo = parametros["image"]
        self.assertEqual((nombre, tipo), ("foto.png", "image/png"))
        with Image.open(io.BytesIO(datos)) as enviada, Image.open(io.BytesIO(salida.body)) as recibida:
            self.assertEqual(enviada.size, (130, 120))
            self.assertEqual((recibida.format, recibida.size), ("JPEG", enviada.size))
        self.assertEqual(salida.media_type, "image/jpeg")

    @patch.dict("os.environ", {"AURA_MODELO_IMAGEN": "modelo-de-prueba"})
    def test_modelo_configurado_y_error_de_disponibilidad(self):
        cliente = Mock()
        servicio = cliente.with_options.return_value.images
        error = RuntimeError("detalle privado")
        error.status_code, error.code = 400, "model_not_found"
        servicio.generate.side_effect = error
        with self.assertRaises(HTTPException) as fallo, self.assertLogs("imagenes_ia", level="WARNING") as registro:
            generar_diseno("Dibuja un círculo.", cliente)
        self.assertEqual(servicio.generate.call_args.kwargs["model"], "modelo-de-prueba")
        self.assertNotIn("image", servicio.generate.call_args.kwargs)
        self.assertEqual(fallo.exception.status_code, 503)
        self.assertNotIn("detalle privado", str(registro.output) + fallo.exception.detail)

    def test_solo_reintenta_limite_temporal_explicito(self):
        from imagenes_ia import pedir_imagen
        for codigo, estado, intentos in [("rate_limit_exceeded", 429, 2),
                                         ("insufficient_quota", 429, 1),
                                         ("otro", 429, 1), ("timeout", 504, 1)]:
            with self.subTest(codigo=codigo), patch("imagenes_ia.time.sleep") as espera:
                cliente = Mock()
                servicio = cliente.with_options.return_value.images
                error = RuntimeError("sin datos del usuario")
                error.code, error.status_code = codigo, estado
                servicio.edit.side_effect = [error, "respuesta"]
                args = (cliente, "Iluminar", "1024x1024")
                if intentos == 2:
                    self.assertEqual(pedir_imagen(*args, image=self.datos), "respuesta")
                else:
                    with self.assertRaises(HTTPException if estado == 429 else RuntimeError):
                        pedir_imagen(*args, image=self.datos)
                self.assertEqual(servicio.edit.call_count, intentos)
                self.assertEqual(espera.call_count, intentos-1)
                self.assertEqual(cliente.with_options.call_args.kwargs["max_retries"], 0)

    def test_marca_y_revision_conservan_la_figura(self):
        salida = procesar("image/jpeg", self.datos, "Marca de agua", None, "test", "marca")
        marca = Image.open(io.BytesIO(salida.body))
        self.assertEqual(marca.size, (130, 120))
        self.assertEqual(marca.getpixel((0, 0))[3], 0)
        self.assertEqual(marca.getpixel((60, 60))[3], 163)
        revision = procesar("image/png", salida.body, "Hazla más visible", None, "test", "marca")
        alfa = Image.open(io.BytesIO(revision.body)).getchannel("A")
        self.assertEqual(alfa.getextrema(), (0, 209))

    def test_consulta_incluye_la_imagen(self):
        class Vision:
            def create(self, **datos):
                self.entrada = datos["input"][0]["content"]
                return SimpleNamespace(status="completed", output_text="Un círculo.")
        vision = Vision()
        salida = procesar("image/jpeg", self.datos, "¿Qué ves?", SimpleNamespace(responses=vision), "test", "consultar")
        self.assertEqual(salida, {"respuesta": "Un círculo."})
        self.assertTrue(vision.entrada[0]["image_url"].startswith("data:image/png;base64,"))

    def test_consulta_rechaza_texto_parcial_o_vacio(self):
        cliente = Mock()
        for estado, texto in (("incomplete", "Fragmento"), ("failed", "Fragmento"),
                              (None, "Fragmento"), ("completed", "   ")):
            with self.subTest(estado=estado):
                cliente.responses.create.return_value = SimpleNamespace(status=estado, output_text=texto)
                with self.assertRaises(HTTPException) as fallo:
                    procesar("image/jpeg", self.datos, "Describe la foto", cliente, "test", "consultar")
                self.assertEqual(fallo.exception.status_code, 502)
                self.assertNotIn("Fragmento", fallo.exception.detail)

    def test_ejercicios_entregan_cada_resultado_y_conservan_las_pistas(self):
        class Vision:
            def parse(self, **datos):
                self.consulta = datos
                return SimpleNamespace(status="completed", output_parsed=Soluciones(ejercicios=[
                    Solucion(ejercicio="1", viga=None, fuerzas=None, esquemas=None, desarrollo=Desarrollo(
                        pasos=[Paso(explicacion="Dividimos ambos lados entre dos.", formula=r"x=\frac{6}{2}")],
                        exacto="x=3", aproximacion="", nota="", lectura="Respuesta: x = 3.")),
                    Solucion(ejercicio="2", viga=None, fuerzas=None, esquemas=None, desarrollo=Desarrollo(pasos=[], exacto="", aproximacion="",
                        nota="Falta la longitud de la viga.", lectura="Falta la longitud de la viga."))]))
            def create(self, **datos):
                return SimpleNamespace(status="completed", output_text="Identifica los apoyos primero.")
        vision = Vision()
        cliente = SimpleNamespace(responses=vision)
        cliente.with_options = lambda **opciones: cliente
        solucion = procesar("image/jpeg", self.datos, "Ayúdame a resolver estos ejercicios", cliente, "test", "consultar")
        self.assertEqual(vision.consulta["input"][0]["content"][0]["detail"], "high")
        self.assertIn("Respuesta: x = 3", solucion["respuesta"])
        self.assertIn("Falta la longitud", solucion["respuesta"])
        self.assertEqual(solucion["ejercicios"][0]["pasos"][0]["formula"], r"x=\frac{6}{2}")
        self.assertEqual(solucion["ejercicios"][1]["exacto"], "")
        corta = procesar("image/jpeg", self.datos, "Solo el resultado del ejercicio", cliente, "test", "consultar")
        self.assertEqual(corta["ejercicios"][0]["pasos"], [])
        pista = procesar("image/jpeg", self.datos, "Solo dame una pista para el ejercicio", cliente, "test", "consultar")
        self.assertEqual(pista["respuesta"], "Identifica los apoyos primero.")

    def test_foto_con_apartado_incompleto_conserva_las_otras_soluciones(self):
        cliente = Mock()
        lector = cliente.with_options.return_value.responses.parse
        resuelto = Solucion(ejercicio="B", viga=None, fuerzas=None, esquemas=None,
                            desarrollo=Desarrollo(pasos=[], exacto="9", aproximacion="", nota="", lectura="Resultado: 9."))
        pendiente = Solucion(ejercicio="A", viga=None, fuerzas=None, esquemas=None, desarrollo=None)
        for elementos in ([pendiente, resuelto], [resuelto, pendiente]):
            with self.subTest(orden=[item.ejercicio for item in elementos]):
                lector.reset_mock()
                lector.return_value = SimpleNamespace(status="completed", output_parsed=Soluciones(ejercicios=elementos))
                salida = procesar("image/jpeg", self.datos, "Resuelve los ejercicios y dibuja diagramas",
                                  cliente, "test", "consultar")
                self.assertEqual([r["ejercicio"] for r in salida["ejercicios"]], [item.ejercicio for item in elementos])
                por_nombre = {r["ejercicio"]: r for r in salida["ejercicios"]}
                self.assertEqual(por_nombre["B"]["exacto"], "9")
                self.assertEqual(por_nombre["A"]["exacto"], "")
                self.assertNotIn("esquemas", por_nombre["A"])
                self.assertIn("transcribe", por_nombre["A"]["nota"])
                self.assertIn("Resultado: 9.", salida["respuesta"])
                lector.assert_called_once()
        lector.return_value = SimpleNamespace(status="incomplete", output_parsed=Soluciones(ejercicios=[resuelto]))
        with self.assertRaises(HTTPException) as fallo:
            procesar("image/jpeg", self.datos, "Resuelve los ejercicios", cliente, "test", "consultar")
        self.assertEqual(fallo.exception.status_code, 502)

    def test_estado_de_edicion_sin_crear_trabajos_y_con_autenticacion(self):
        # Entorno temporal, proveedor explícitamente deshabilitado y foto sintética.
        with TemporaryDirectory() as tmp, patch("ediciones_chat.tempfile.gettempdir", return_value=tmp), patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            app = FastAPI()
            def autorizar(authorization: str = Header(default="")):
                if authorization != "Bearer prueba":
                    raise HTTPException(401)
            conectar_adjuntos(app, autorizar, None, "test")
            cliente = TestClient(app)
            orden = uuid4()
            cabecera = {"Authorization": "Bearer prueba"}
            ruta = "/chat/edicion/estado"
            self.assertEqual(cliente.post(ruta, json={"id": str(orden)}).status_code, 401)
            self.assertEqual(cliente.post(ruta, json={"id": "../fuera"}, headers=cabecera).status_code, 422)
            self.assertEqual(cliente.post(ruta, json={"id": str(orden)}, headers=cabecera).json(),
                             {"estado": "sin_registro"})
            self.assertFalse((Path(tmp) / "aura-control-ediciones").exists())
            resultado = ejecutar_edicion(orden, "foto", self.datos, tipo="image/jpeg",
                                         texto="Ponla en blanco y negro", modelo="test", modo="editar")
            self.assertIn(resultado.media_type, {"image/jpeg", "image/png"})
            with Image.open(io.BytesIO(resultado.body)) as imagen:
                self.assertEqual(imagen.size, (130, 120))
            estado = cliente.post(ruta, json={"id": str(orden)}, headers=cabecera)
            self.assertEqual(estado.json(), {"estado": "resultado_preparado"})
            self.assertIn("no-store", estado.headers["cache-control"])
            otro = uuid4()
            with self.assertRaises(HTTPException):
                ejecutar_edicion(otro, "foto", b"corrupto", tipo="image/jpeg",
                                 texto="Ponla en blanco y negro", modelo="test", modo="editar")
            self.assertEqual(cliente.post(ruta, json={"id": str(otro)}, headers=cabecera).json(),
                             {"estado": "fallido"})
            cancelado = uuid4()
            cancelar(cancelado)
            with self.assertRaises(HTTPException):
                ejecutar_edicion(cancelado, "foto", self.datos)
            self.assertEqual(cliente.post(ruta, json={"id": str(cancelado)}, headers=cabecera).json(),
                             {"estado": "cancelada"})

    def test_cancelacion_incluso_si_llega_antes_del_trabajo(self):
        orden = uuid4()
        self.assertEqual(cancelar(orden)["estado"], "cancelada")
        with self.assertRaises(HTTPException) as fallo:
            ejecutar_edicion(orden, "foto", self.datos)
        self.assertEqual(fallo.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
