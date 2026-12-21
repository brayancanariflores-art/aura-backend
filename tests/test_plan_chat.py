"""Pruebas de la ruta autenticada con datos temporales y proveedor local."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
from PIL import Image


class Servicio(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        datos = self.rfile.read(int(self.headers['Content-Length']))
        if self.path == '/v1/images/edits':
            self.server.fotos.append(datos)
            respuesta = {'created': 1, 'data': [{'b64_json': self.server.foto}]}
        elif self.path == '/v1/chat/completions':
            consulta = json.loads(json.loads(datos)['messages'][-1]['content'])
            self.server.entradas.append(consulta)
            if 'observaciones_para_revision' in consulta:
                criterio = 'Cotejar la etiqueta' if consulta['observaciones_para_revision'] else getattr(self.server, 'criterio_inicial', '')
                plan = {'pasos': [{'tipo': 'revisar_tarea_existente', 'descripcion': 'Verificar etiqueta',
                                   'criterio_verificacion': criterio, 'evidencia_ids': [consulta['tareas'][0]['id']]}]}
            else:
                plan = {'debilidades': ['Falta el criterio']}
            respuesta = {'model': 'prueba', 'object': 'chat.completion', 'id': 'test', 'created': 1,
                         'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {
                             'role': 'assistant', 'content': json.dumps(plan)}}]}
            if 'auditoria_estructural' in consulta and hasattr(self.server, 'opciones_auditor'):
                respuesta['choices'] = self.server.opciones_auditor
        else:
            self.send_error(404)
            return
        cuerpo = json.dumps(respuesta).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


class ChatPrivado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        carpeta = cls.enterClassContext(TemporaryDirectory())
        servidor = cls.enterClassContext(ThreadingHTTPServer(('127.0.0.1', 0), Servicio))
        cls.servicio = servidor
        servidor.entradas, servidor.fotos = [], []
        Thread(target=servidor.serve_forever, daemon=True).start()
        cls.addClassCleanup(servidor.shutdown)
        cls.enterClassContext(patch.dict(os.environ, {
            'AURA_DATA_DIR': carpeta, 'AURA_ACCESS_TOKEN': 'solo-pruebas',
            'OPENAI_API_KEY': 'prueba-local', 'OPENAI_MODEL': 'prueba',
            'OPENAI_BASE_URL': f'http://127.0.0.1:{servidor.server_port}/v1',
            'AURA_MODELO_IMAGEN': '', 'ANONYMIZED_TELEMETRY': 'False',
            'NO_PROXY': '127.0.0.1,localhost'}))
        ruta = Path(__file__).resolve().parents[1] / 'main.py'
        spec = importlib.util.spec_from_file_location('aura_temporal', ruta)
        cls.aura = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.aura)
        # La recuperación real debe acabar antes de cambiar las rutas SQLite en cada caso.
        terminada = Event()
        recuperar = cls.aura.ejecuciones.recuperar
        def recuperar_al_inicio():
            recuperar()
            terminada.set()
        with patch.object(cls.aura.ejecuciones, 'recuperar', side_effect=recuperar_al_inicio):
            cls.chat = cls.enterClassContext(TestClient(cls.aura.app))
            if not terminada.wait(10):
                raise RuntimeError('No terminó la recuperación de la base temporal')
        cls.headers = {'Authorization': 'Bearer solo-pruebas'}
        cls.aura.guardar_tarea('Proyecto Centinela', 'Localizar una caja')
        cls.aura.guardar_tarea('Estrella Azul', 'Separar una referencia ajena')

    def test_turno_aislado_no_lee_ni_escribe_datos_persistentes(self):
        # La autorización sigue siendo obligatoria y el modo no permite espacios persistentes.
        from contextlib import ExitStack, nullcontext
        operaciones = (
            "guardar_en_historial", "guardar_memorias_automaticas", "cargar_historial_reciente",
            "buscar_recuerdos", "resolver_referencia_proyecto", "procesar_cambio_explicito",
            "comando_memoria", "comando_tareas", "espacio_persistente", "buscar_documentos_locales",
            "registrar_tarea_natural_verificada", "proyectos_mencionados", "cargar_ultimas_fuentes_web",
        )
        mensaje = SimpleNamespace(content="Respuesta sintética para comprobar el aislamiento.", tool_calls=[])
        cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])

        class Flujo:
            def __iter__(self):
                yield SimpleNamespace(type="content.delta", delta=mensaje.content)

            def get_final_completion(self):
                return cierre

        with ExitStack() as stack:
            llamadas_prohibidas = [
                stack.enter_context(patch.object(self.aura, nombre, side_effect=AssertionError(nombre)))
                for nombre in operaciones
            ]
            modelo = stack.enter_context(patch.object(
                self.aura.ai_client.chat.completions, "create", return_value=cierre))
            flujo = stack.enter_context(patch.object(
                self.aura.ai_client.chat.completions, "stream", return_value=nullcontext(Flujo())))
            for texto, esperado, extras in (
                ("¿Cuánto es 13 × 7? No guardes memorias.", "91", {}),
                ("¿Cuántas erres hay en ferrocarrilería?", "5", {"aislado": True}),
                ("¿Cuánto es 1/4 + 1/2? No modifiques memorias.", "3/4", {"progresivo": True}),
            ):
                with self.subTest(texto=texto):
                    r = self.chat.post("/chat", headers=self.headers, json={"texto": texto, **extras})
                    r.raise_for_status()
                    self.assertIn(esperado, r.json()["respuesta"])
            modelo.assert_not_called()
            flujo.assert_not_called()

            # No pasa a comandos reales aun cuando el usuario mencione una operación autorizada.
            r = self.chat.post("/chat", headers=self.headers, json={
                "texto": "Explica el sonido de una campana. No guardes memorias.",
                "aislado": True, "espacio_proyecto": "Proyecto Centinela"})
            self.assertEqual(r.status_code, 422)
            for progresivo in (False, True):
                r = self.chat.post("/chat", headers=self.headers, json={
                    "texto": "Explica el sonido de una campana. No actualices memorias.",
                    "progresivo": progresivo})
                r.raise_for_status()
                if progresivo:
                    eventos = [json.loads(linea) for linea in r.text.splitlines()]
                    self.assertEqual(eventos[-1], {"fin": True})
                    self.assertIn({"respuesta": mensaje.content}, eventos)
                    mensajes = flujo.call_args.kwargs["messages"]
                else:
                    self.assertEqual(r.json(), {"respuesta": mensaje.content})
                    mensajes = modelo.call_args.kwargs["messages"]
                self.assertEqual(mensajes[-1], {
                    "role": "user", "content": "Explica el sonido de una campana."})
                self.assertIn("turno aislado", mensajes[0]["content"])
                self.assertNotIn("Proyecto Centinela", str(mensajes))
                self.assertNotIn("Estrella Azul", str(mensajes))
            for llamada in llamadas_prohibidas:
                llamada.assert_not_called()

    def test_chat_elige_aritmetica_exacta_sin_pedir_un_bloque(self):
        from espacio_chat import resolver_espacio
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo, \
             patch.object(self.aura.ai_client.chat.completions, 'stream') as flujo:
            for texto, progresivo, estado, dato in (
                ('¿Cuánto es (3/4 − .25) × 6?', True, 'calculada', '3'),
                ('Verifica esta igualdad: 1/3 + 1/6 = 0.6', False, 'requiere_revision', '3/5'),
                ('1/10 + 0.2 = .3', True, 'igualdad_comprobada', '3/10'),
                ('Calcula -2^2 + (1/2)^{-3}', True, 'calculada', '= 4'),
                ('Comprueba 2^3^2 = 512', False, 'igualdad_comprobada', '512'),
                ('Calcula 0^(-2)', False, 'requiere_revision', 'división por cero'),
                ('Calcula 1 ÷ (2 − 2)', False, 'requiere_revision', 'división por cero'),
            ):
                with self.subTest(texto=texto):
                    respuesta = self.chat.post('/chat', headers=self.headers, json={
                        'texto': texto, 'progresivo': progresivo})
                    respuesta.raise_for_status()
                    datos = respuesta.json()
                    bloque, = datos['espacio']
                    self.assertEqual((bloque['tipo'], bloque['estado']), ('formula', estado))
                    self.assertIn(dato, datos['respuesta'])
            modelo.assert_not_called()
            flujo.assert_not_called()
        for texto in ('Calcula 2^(1/2)', 'Calcula 2^2^999', 'Calcula 0^0', '2026-12-18', 'Calcula mi presupuesto del proyecto', 'Verifica si x=2',
                      'Calcula 2+3 y explica cómo demostrarlo', 'Calcula ' + '1+' * 100 + '1'):
            self.assertIsNone(resolver_espacio(texto))

    def test_corrige_igualdad_en_el_espacio_del_proyecto(self):
        def enviar(texto, **campos):
            respuesta = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', **campos})
            respuesta.raise_for_status()
            return respuesta.json()

        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            inicial = enviar('Espacio de trabajo\n```latex\n1/2 = 1/3\n```', espacio_envio=str(uuid.uuid4()))
            self.assertEqual(inicial['espacio'][0]['estado'], 'requiere_revision')
            anterior = inicial['revision_espacio']['id']
            corregida = enviar(f'Corregir bloque 1 de {anterior}\n1/2 = 0.5')
            self.assertEqual(corregida['espacio'][0]['estado'], 'igualdad_comprobada')
            self.assertIn('valores exactos de ambos miembros coinciden', enviar('Estado del espacio de trabajo')['respuesta'])
            modelo.assert_not_called()

    def test_chat_distingue_cuota_del_proveedor_de_fallo_de_conexion(self):
        import httpx
        from openai import RateLimitError, APITimeoutError, APIConnectionError, AuthenticationError
        req = httpx.Request("POST", "https://proveedor.invalid/v1/chat/completions")
        def api_error(tipo, estado, codigo, mensaje):
            return tipo(mensaje + " DATO_INTERNO_NO_PUBLICAR",
                        response=httpx.Response(estado, request=req), body={"code": codigo})
        casos = (
            (api_error(RateLimitError, 429, "insufficient_quota", "Error de cuota"), 503, "proveedor_cuota"),
            (api_error(RateLimitError, 429, None, "You have no credits remaining"), 503, "proveedor_cuota"),
            (api_error(RateLimitError, 429, "rate_limit_exceeded", "Demasiadas solicitudes"), 503, "proveedor_limite"),
            (api_error(AuthenticationError, 401, "invalid_api_key", "Clave rechazada"), 502, "proveedor_autenticacion"),
            (APITimeoutError(request=req), 504, "proveedor_tiempo"),
            (APIConnectionError(request=req), 502, "proveedor_conexion"),
        )
        for exc, estado, codigo in casos:
            for progresivo in (False, True):
                with self.subTest(codigo=codigo, progresivo=progresivo), \
                     patch.object(self.aura.ai_client.chat.completions, "stream", side_effect=exc) as flujo, \
                     patch.object(self.aura.ai_client.chat.completions, "create", side_effect=exc) as modelo, \
                     patch.object(self.aura, "guardar_memorias_automaticas") as memorias, \
                     patch.object(self.aura, "guardar_en_historial") as historial:
                    r = self.chat.post("/chat", headers=self.headers, json={
                        "texto": "Ejercicio hipotético, no realices cambios. Calcula qué porcentaje representa 37e-2 de 1,48.",
                        "progresivo": progresivo})
                    if progresivo:
                        r.raise_for_status()
                        evento, = [json.loads(x) for x in r.text.splitlines()]
                        self.assertEqual(evento["codigo_error"], codigo)
                        self.assertIn("error", evento)
                        self.assertNotIn("respuesta", evento)
                    else:
                        self.assertEqual(r.status_code, estado)
                        self.assertEqual(r.headers["X-Aura-Codigo-Error"], codigo)
                        self.assertIn("detail", r.json())
                    self.assertNotIn("DATO_INTERNO_NO_PUBLICAR", r.text)
                    self.assertEqual(flujo.call_count + modelo.call_count, 1)
                    memorias.assert_not_called()
                    historial.assert_not_called()

    def test_chat_limita_diagnosticos_y_registros_de_cuota(self):
        import httpx
        req = httpx.Request("POST", "https://proveedor.invalid/v1/chat/completions")
        for codigo, pista in (
            ("credit_balance_exhausted", "créditos prepagados"),
            ("organization_usage_limit_exceeded", "organización alcanzó su límite de uso"),
            ("organization_spend_limit_exceeded", "organización alcanzó su límite mensual de gasto"),
            ("project_spend_limit_exceeded", "proyecto alcanzó su límite mensual de gasto"),
            ("api_key_spend_limit_exceeded", "clave de API alcanzó su límite mensual de gasto"),
            ("billing_hard_limit_reached", "cuota disponible"),
            ("credits_exhausted", "cuota disponible"),
            ("rate_limit_exceeded", "temporal"),
            ("CODIGO_NO_PUBLICAR", "sin especificar"),
            ({"interno": "CODIGO_NO_PUBLICAR"}, "sin especificar"),
            (None, "cuota disponible"),
        ):
            cuerpo = {"code": codigo}
            if codigo is None:
                cuerpo["type"] = "insufficient_quota"
            error = self.aura.RateLimitError("DETALLE_INTERNO_NO_PUBLICAR",
                response=httpx.Response(429, request=req), body=cuerpo)
            esperado = "proveedor_limite" if pista in ("temporal", "sin especificar") else "proveedor_cuota"
            with self.subTest(codigo=codigo), self.assertLogs(self.aura.logger, "WARNING") as registro, \
                 patch.object(self.aura.ai_client.chat.completions, "stream", side_effect=error), \
                 patch.object(self.aura, "guardar_en_historial") as historial:
                r = self.chat.post("/chat", headers=self.headers, json={
                    "texto": "Explica el origen de las estaciones del año.", "progresivo": True})
                r.raise_for_status()
                evento, = [json.loads(x) for x in r.text.splitlines()]
                self.assertEqual(evento["codigo_error"], esperado)
                self.assertIn(pista, evento["error"])
                logs = "\n".join(registro.output)
                self.assertNotIn("NO_PUBLICAR", r.text + logs)
                if esperado == "proveedor_cuota" and codigo:
                    self.assertIn("codigo=" + codigo, logs)
                    self.assertNotIn(codigo, r.text)
                historial.assert_not_called()

    def test_chat_no_confunde_fallo_de_recuperacion_con_propuesta_invalida(self):
        from contextlib import nullcontext
        import httpx
        from openai import RateLimitError, APIConnectionError
        req = httpx.Request("POST", "https://proveedor.invalid/v1/chat/completions")
        cuota = RateLimitError("INFORMACION_PRIVADA_DEL_PROVEEDOR",
                              response=httpx.Response(429, request=req),
                              body={"code": "insufficient_quota"})
        conexion = APIConnectionError(message="INFORMACION_PRIVADA_DEL_PROVEEDOR", request=req)
        pregunta = "Calcula el área de un rectángulo de 17 por 13 cm."
        borrador = "BORRADOR SIN COMPROBAR"
        def propuesta(formula=None, datos=None):
            llamadas = None if formula is None else [SimpleNamespace(function=SimpleNamespace(
                name="resolver_calculo", arguments=json.dumps(dict(
                    formula=formula, datos=datos, supuestos=[], unidad="cm²"))))]
            return SimpleNamespace(choices=[SimpleNamespace(
                finish_reason="tool_calls" if llamadas else "stop",
                message=SimpleNamespace(content=borrador, tool_calls=llamadas))])
        casos = (
            (propuesta(), "recuperación de la respuesta"),
            (propuesta("17*13", ["dato inventado"]), "faltan citas literales completas"),
            (propuesta("997*13", ["17", "13"]), "un operando no aparece"),
        )
        for inicial, diagnostico in casos:
            class Flujo:
                def __iter__(self):
                    yield SimpleNamespace(type="content.delta", delta=borrador)
                def get_final_completion(self):
                    return inicial
            for exc, estado, codigo in ((cuota, 503, "proveedor_cuota"),
                                         (conexion, 502, "proveedor_conexion")):
                for progresivo in (False, True):
                    with self.subTest(diagnostico=diagnostico, codigo=codigo, flujo=progresivo), \
                         patch.object(self.aura, "cargar_historial_reciente", return_value=[]), \
                         patch.object(self.aura, "buscar_recuerdos") as recuerdos, \
                         patch.object(self.aura, "guardar_memorias_automaticas") as memoria, \
                         patch.object(self.aura, "guardar_en_historial") as historial, \
                         patch.object(self.aura, "web_search") as web, \
                         patch.object(self.aura.ai_client.chat.completions, "stream",
                                      return_value=nullcontext(Flujo())) as flujo, \
                         patch.object(self.aura.ai_client.chat.completions, "create",
                                      side_effect=[exc] if progresivo else [inicial, exc]) as crear:
                        r = self.chat.post("/chat", headers=self.headers, json={
                            "texto": pregunta, "progresivo": progresivo})
                        if progresivo:
                            r.raise_for_status()
                            evento, = [json.loads(x) for x in r.text.splitlines()]
                            self.assertEqual(evento["codigo_error"], codigo)
                            self.assertNotIn("respuesta", evento)
                            self.assertIn(diagnostico, evento["error"])
                        else:
                            self.assertEqual(r.status_code, estado)
                            self.assertEqual(r.headers["X-Aura-Codigo-Error"], codigo)
                            self.assertIn(diagnostico, r.json()["detail"])
                        self.assertNotIn(borrador, r.text)
                        self.assertNotIn("INFORMACION_PRIVADA_DEL_PROVEEDOR", r.text)
                        self.assertEqual(crear.call_count + flujo.call_count, 2)
                        recuerdos.assert_not_called()
                        historial.assert_not_called()
                        memoria.assert_not_called()
                        web.assert_not_called()

    def test_chat_calculo_verificado_sin_publicar_borrador(self):
        from contextlib import nullcontext
        pregunta = "¿Cuál es la probabilidad de extraer una ficha azul de una bolsa con 7 azules y 9 rojas?"
        argumentos = {"formula":"7/(7+9)","datos":["7 azules","9 rojas"],"supuestos":["extracción uniforme"],"unidad":"proporción"}
        llamada = SimpleNamespace(function=SimpleNamespace(name="resolver_calculo",arguments=json.dumps(argumentos)))
        mensaje = SimpleNamespace(content="BORRADOR NO VERIFICADO",tool_calls=[llamada])
        completion = SimpleNamespace(choices=[SimpleNamespace(message=mensaje,finish_reason="tool_calls")])
        class Flujo:
            def __iter__(self):
                yield SimpleNamespace(type="content.delta",delta=mensaje.content)
            def get_final_completion(self):
                return completion
        with patch.object(self.aura, "cargar_historial_reciente", return_value=[]), \
             patch.object(self.aura, "buscar_recuerdos", return_value=""), \
             patch.object(self.aura, "guardar_memorias_automaticas"), \
             patch.object(self.aura, "guardar_en_historial") as historial, \
             patch.object(self.aura, "web_search") as web, \
             patch.object(self.aura.ai_client.chat.completions, "create",return_value=completion) as crear, \
             patch.object(self.aura.ai_client.chat.completions, "stream",return_value=nullcontext(Flujo())) as flujo:
            for progresivo in (False, True):
                r = self.chat.post("/chat",headers=self.headers,json={"texto":pregunta,"progresivo":progresivo})
                r.raise_for_status()
                self.assertNotIn("BORRADOR NO VERIFICADO",r.text)
                if progresivo:
                    resultado = json.loads(r.text.splitlines()[0])
                    self.assertEqual(json.loads(r.text.splitlines()[-1]),{"fin":True})
                    self.assertEqual(flujo.call_args.kwargs["tool_choice"]["function"]["name"],"resolver_calculo")
                else:
                    resultado = r.json()
                    self.assertEqual(crear.call_args.kwargs["tool_choice"]["function"]["name"],"resolver_calculo")
                self.assertEqual(resultado["verificacion_calculo"]["resultado_exacto"],"7/16")
                self.assertFalse(resultado["verificacion_calculo"]["interpretacion_verificada"])
            llamada.function.arguments = json.dumps(dict(argumentos,formula="999/(7+9)"))
            r = self.chat.post("/chat",headers=self.headers,json={"texto":pregunta})
            self.assertEqual(r.json()["verificacion_calculo"]["estado"],"sin_verificar")
            web.assert_not_called()
            self.assertNotIn("BORRADOR NO VERIFICADO",str(historial.call_args_list))

    def test_chat_revisa_herramienta_rechazada_con_un_solo_reintento(self):
        from contextlib import nullcontext
        pregunta = "Calcula la probabilidad de extraer una ficha azul de una bolsa con 7 azules y 9 rojas"
        def propuesta(formula, *, fin="tool_calls", negativa=None):
            args = {"formula": formula, "datos": ["7 azules", "9 rojas"],
                    "supuestos": ["extracción uniforme"], "unidad": "proporción"}
            mensaje = SimpleNamespace(content="BORRADOR SIN COMPROBAR", refusal=negativa,
                tool_calls=[SimpleNamespace(function=SimpleNamespace(
                    name="resolver_calculo", arguments=json.dumps(args)))])
            return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason=fin)])

        mala, buena = propuesta("999/(7+9)"), propuesta("7/(7+9)")
        vacia = propuesta("")
        truncada = propuesta("7/(7+9)", fin="length")
        rechazada = propuesta("7/(7+9)", fin="content_filter")
        negativa = propuesta("7/(7+9)", negativa="No puedo responder")
        for inicial, nueva, total, esperado in (
                (propuesta("7/(7+9)", fin="stop"), None, 1, "aritmetica_verificada"),
                (propuesta("999/(7+9)", fin="stop"), mala, 2, "sin_verificar"),
                (mala, buena, 2, "aritmetica_verificada"),
                (mala, mala, 2, "sin_verificar"),
                (vacia, None, 1, "sin_verificar"),
                (truncada, mala, 2, "sin_verificar"),
                (rechazada, None, 1, "error"),
                (negativa, None, 1, "error")):
            for progresivo in (False, True):
                class Flujo:
                    def __iter__(self):
                        yield SimpleNamespace(type="content.delta", delta=inicial.choices[0].message.content)
                    def get_final_completion(self):
                        return inicial
                with self.subTest(inicial=inicial.choices[0].finish_reason, esperado=esperado,
                                  progresivo=progresivo), patch.object(
                        self.aura, "cargar_historial_reciente", return_value=[]), patch.object(
                        self.aura, "buscar_recuerdos", return_value=""), patch.object(
                        self.aura, "guardar_memorias_automaticas") as memoria, patch.object(
                        self.aura, "guardar_en_historial") as historial, patch.object(
                        self.aura, "web_search") as web, patch.object(
                        self.aura.ai_client.chat.completions, "stream", return_value=nullcontext(Flujo())) as flujo, patch.object(
                        self.aura.ai_client.chat.completions, "create",
                        side_effect=[nueva] if progresivo and total == 2 else [] if progresivo
                        else [inicial, nueva] if total == 2 else [inicial]) as crear:
                    r = self.chat.post("/chat", headers=self.headers, json={
                        "texto": pregunta, "progresivo": progresivo})
                    self.assertEqual(crear.call_count + flujo.call_count, total)
                    self.assertNotIn("BORRADOR SIN COMPROBAR", r.text)
                    web.assert_not_called()
                    if esperado == "error":
                        if progresivo:
                            self.assertIn("error", json.loads(r.text.splitlines()[-1]))
                        else:
                            self.assertEqual(r.status_code, 502)
                        historial.assert_not_called()
                        memoria.assert_not_called()
                        continue
                    r.raise_for_status()
                    datos = json.loads(r.text.splitlines()[0]) if progresivo else r.json()
                    evidencia = datos["verificacion_calculo"]
                    self.assertEqual(evidencia["estado"], esperado)
                    if progresivo:
                        self.assertEqual(json.loads(r.text.splitlines()[-1]), {"fin": True})
                    if inicial is mala or (inicial.choices[0].finish_reason == "stop" and total == 2):
                        recibo = evidencia["revision_herramienta"]
                        self.assertEqual(recibo["estado"], "corregida" if nueva is buena else "sin_verificar")
                        self.assertIn("operando", recibo["diagnostico_inicial"])
                        opciones = crear.call_args.kwargs
                        self.assertIn("operando", opciones["messages"][-1]["content"])
                        self.assertEqual(opciones["tool_choice"]["function"]["name"], "resolver_calculo")
                        if nueva is buena:
                            self.assertEqual(evidencia["resultado_exacto"], "7/16")
                            self.assertFalse(evidencia["interpretacion_verificada"])
                    else:
                        self.assertNotIn("revision_herramienta", evidencia)
                    self.assertEqual(historial.call_count, 2)
                    memoria.assert_called_once()

    def test_chat_recupera_cifras_completas_no_operandos_recortados(self):
        # El proveedor simulado propone primero un fragmento de un decimal
        # (antes pasaba) y después la expresión con el valor íntegro.
        pregunta = "Calcula el porcentaje de 12,75 sobre 17."
        def propuesta(formula):
            argumentos = dict(formula=formula, datos=["12,75", "17"],
                              supuestos=[], unidad="%")
            llamada = SimpleNamespace(function=SimpleNamespace(
                name="resolver_calculo", arguments=json.dumps(argumentos)))
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="tool_calls",
                message=SimpleNamespace(tool_calls=[llamada], content="BORRADOR NO COMPROBADO"))])
        with patch.object(self.aura.ai_client.chat.completions, "create",
                side_effect=[propuesta("75/17*100"), propuesta("12.75/17*100")]) as modelo, \
             patch.object(self.aura, "guardar_memorias_automaticas"), \
             patch.object(self.aura, "guardar_en_historial"), \
             patch.object(self.aura, "web_search") as web:
            r = self.chat.post("/chat", headers=self.headers, json={"texto":pregunta})
            r.raise_for_status()
        dato = r.json()["verificacion_calculo"]
        self.assertEqual(dato["resultado_exacto"], "75")
        self.assertEqual(dato["revision_herramienta"]["estado"], "corregida")
        self.assertIn("operando", dato["revision_herramienta"]["diagnostico_inicial"])
        self.assertNotIn("BORRADOR NO COMPROBADO", r.text)
        self.assertEqual(modelo.call_count, 2)
        web.assert_not_called()

    def test_recupera_citas_numericas_solo_del_turno(self):
        from contextlib import nullcontext
        from types import SimpleNamespace as NS
        mala = json.dumps(dict(formula="999*9", datos=["ancho=999"], supuestos=[], unidad="cm²"))
        llamada = NS(function=NS(name="resolver_calculo", arguments=mala))
        primero = NS(choices=[NS(finish_reason="stop", message=NS(tool_calls=[llamada], content=None))])
        class Flujo:
            def __iter__(self):
                return iter(())
            def get_final_completion(self):
                return primero
        area = "Determina el área de un rectángulo de 7 cm de ancho por 9 cm de alto."
        grupo = "Determina cuántas combinaciones de 3 personas se pueden elegir entre 8."
        decimal = "Calcula el porcentaje de 83,42 sobre 166,84."
        cientifico = "Calcula el porcentaje de 37e-2 sobre 1,48."
        for pregunta, formula, esperado in ((area, "7*9", "63"), (grupo, "comb(8,3)", "56"),
                                            (decimal, "83.42/166.84*100", "50"),
                                            (cientifico, "0.37/1.48*100", "25"),
                                            (cientifico, "37/1.48*100", None),
                                            (area, "999*9", None), (area, "", None)):
            texto = json.dumps(dict(formula=formula, unidad="cm²" if pregunta == area else "", supuestos=[]))
            segunda = NS(choices=[NS(finish_reason="stop", message=NS(tool_calls=None, content=texto))])
            for prog in (False, True):
                with self.subTest(formula=formula, flujo=prog), \
                     patch.object(self.aura, "cargar_historial_reciente", return_value=[
                         {"role": "assistant", "content": "Otro problema con 999"}]), \
                     patch.object(self.aura, "buscar_recuerdos") as buscar, \
                     patch.object(self.aura, "guardar_memorias_automaticas"), \
                     patch.object(self.aura, "guardar_en_historial") as historial, \
                     patch.object(self.aura.ai_client.chat.completions, "stream",
                                  return_value=nullcontext(Flujo())) as flujo, \
                     patch.object(self.aura.ai_client.chat.completions, "create",
                                  side_effect=[segunda] if prog else [primero, segunda]) as crear:
                    r = self.chat.post("/chat", headers=self.headers, json={"texto": pregunta, "progresivo": prog})
                    r.raise_for_status()
                    self.assertEqual(crear.call_count + flujo.call_count, 2)
                    self.assertEqual(crear.call_args.kwargs["response_format"], {"type": "json_object"})
                    self.assertNotIn("999", str(crear.call_args_list + flujo.call_args_list + historial.call_args_list))
                    buscar.assert_not_called()
                    datos = json.loads(r.text.splitlines()[0]) if prog else r.json()
                    e = datos["verificacion_calculo"]
                    self.assertEqual(e.get("resultado_exacto"), esperado)
                    self.assertEqual(e["estado"], "aritmetica_verificada" if esperado else "sin_verificar")
                    if esperado:
                        self.assertFalse(e["interpretacion_verificada"])
                        self.assertEqual(e["revision_herramienta"]["estado"], "corregida")

    def test_stop_no_habilita_llamadas_externas_ni_propuestas_parciales(self):
        mensaje = SimpleNamespace(content="texto", tool_calls=[SimpleNamespace(function=None)])
        for motivo, seleccion in (("stop", "auto"), ("stop", None), ("length", {
                "type": "function", "function": {"name": "resolver_logica"}}),
                ("stop", {"type": "function", "function": {"name": "web_search"}})):
            with self.subTest(motivo=motivo, seleccion=seleccion), self.assertRaises(
                    self.aura.RespuestaModeloIncompleta):
                self.aura.mensaje_de_chat_completo(SimpleNamespace(choices=[
                    SimpleNamespace(message=mensaje, finish_reason=motivo)]),
                    permite_herramientas=True, seleccion=seleccion)

    def test_chat_formaliza_enunciados_completos_sin_proveedor_ni_memorias(self):
        isla = ("Determina la solución lógica de esta isla. Solo hay dos habitantes, A y B. "
                "Cada uno o siempre dice la verdad o siempre miente. A afirma «Todos somos mentirosos». "
                "B afirma «Exactamente uno de nosotros dice la verdad». ¿Quién dice la verdad? "
                "Justifica si hay una solución única.")
        directa = ("Determina en lógica proposicional si de estas dos premisas se deduce Q. "
                   "Premisa 1: si P entonces Q. Premisa 2: P es verdadera. Verifica la conclusión.")
        inversa = directa.replace("se deduce Q", "se deduce P").replace("P es verdadera", "Q es verdadera")
        extraccion = ("Determina la probabilidad de extraer una ficha azul al azar de una bolsa "
                      "con 7 fichas azules y 9 fichas rojas.")
        with patch.object(self.aura, "ai_client", None), \
             patch.object(self.aura, "guardar_memorias_automaticas") as memoria, \
             patch.object(self.aura, "buscar_recuerdos") as recuerdos, \
             patch.object(self.aura, "guardar_en_historial") as historial, \
             patch.object(self.aura, "web_search") as web:
            for pregunta, campo, esperado in (
                    (isla, "valores_fijos", {"A": False, "B": True}),
                    (directa, "valores_fijos", {"P": True, "Q": True}),
                    (inversa, "compatibles", 2),
                    (extraccion, "resultado_exacto", "7/16")):
                for progresivo in (False, True):
                    with self.subTest(pregunta=pregunta, progresivo=progresivo):
                        historial.reset_mock()
                        r = self.chat.post("/chat", headers=self.headers,
                                           json={"texto": pregunta, "progresivo": progresivo})
                        self.assertEqual(r.status_code, 200)
                        contenido = r.json()
                        clave = "verificacion_calculo" if pregunta == extraccion else "verificacion_logica"
                        self.assertEqual(contenido[clave][campo], esperado)
                        self.assertEqual(contenido[clave]["origen"], "gramatica_local")
                        if pregunta == inversa:
                            self.assertEqual(contenido[clave]["objetivo"]["estado"], "indeterminado")
                        self.assertEqual(historial.call_count, 2)
                        historial.assert_called_with("assistant", contenido["respuesta"])
            memoria.assert_not_called()
            recuerdos.assert_not_called()
            web.assert_not_called()

    def test_chat_recupera_propuesta_ausente_sin_publicar_prosa(self):
        from contextlib import nullcontext
        from types import SimpleNamespace as NS

        def salida(texto, motivo="stop", negativa=None):
            mensaje = NS(tool_calls=None, content=texto, refusal=negativa)
            return NS(choices=[NS(message=mensaje, finish_reason=motivo)])

        borrador = "BORRADOR NO COMPROBADO"
        inicial = salida(borrador)
        class Flujo:
            def __iter__(self):
                yield NS(type="content.delta", delta=borrador)

            def get_final_completion(self):
                return inicial

        isla = ("Determina la solución lógica de esta isla. Cada habitante siempre dice la verdad "
                "o siempre miente. A afirma «Todos somos mentirosos». "
                "B afirma «Exactamente uno de nosotros dice la verdad». ¿Quién dice la verdad?")
        deduccion = ("Determina en lógica proposicional si se deduce Q a partir de las condiciones dadas. "
                     "Premisa 1: si P entonces Q. Premisa 2: P es verdadera.")
        variables = lambda ids: [{"id": i, "significado": f"{i} es veraz"} for i in ids]
        a = dict(variables=variables("AB"), premisas=[
            dict(cita="Todos somos mentirosos", formula="equivale(A,y(no(A),no(B)))"),
            dict(cita="Exactamente uno de nosotros dice la verdad", formula="equivale(B,xor(A,B))")])
        b = dict(variables=variables("PQ"), premisas=[
            dict(cita="si P entonces Q", formula="implica(P,Q)"),
            dict(cita="P es verdadera", formula="P")], objetivo=dict(cita="se deduce Q", formula="Q"))
        area = "Determina el área de un rectángulo de 7 por 9 cm."
        c = dict(datos=["7 por 9 cm"], formula="7*9", supuestos=[], unidad="cm²")
        for pregunta, propuesta, esperado in (
                (isla, salida(json.dumps(a)), {"A": False, "B": True}),
                (deduccion, salida(json.dumps(b)), {"P": True, "Q": True}),
                (area, salida(json.dumps(c)), "63"),
                (isla, salida(json.dumps(a).replace("Todos somos mentirosos", "cita inventada")), None),
                (isla, salida('{"premisas": [], "premisas": []}'), None),
                (isla, salida("No tengo datos"), None), (isla, salida("...", "length"), None),
                (isla, salida(json.dumps(a), negativa="No"), None)):
            for progresivo in (False, True):
                with self.subTest(q=pregunta, esperado=esperado, flujo=progresivo), \
                     patch.object(self.aura, "cargar_historial_reciente", return_value=[]), \
                     patch.object(self.aura, "buscar_recuerdos", return_value=""), \
                     patch.object(self.aura, "guardar_memorias_automaticas") as memoria, \
                     patch.object(self.aura, "guardar_en_historial") as historial, \
                     patch.object(self.aura, "web_search") as web, \
                     patch.object(self.aura.ai_client.chat.completions, "stream",
                                  return_value=nullcontext(Flujo())) as flujo, \
                     patch.object(self.aura.ai_client.chat.completions, "create",
                                  side_effect=[propuesta] if progresivo else [inicial, propuesta]) as crear:
                    r = self.chat.post("/chat", headers=self.headers,
                                       json={"texto": pregunta, "progresivo": progresivo})
                    r.raise_for_status()
                    self.assertNotIn(borrador, r.text + str(historial.call_args_list))
                    self.assertEqual(crear.call_count + flujo.call_count, 2)
                    original = (flujo.call_args if progresivo else crear.call_args_list[0]).kwargs
                    self.assertIs(original["parallel_tool_calls"], False)
                    alternativa = crear.call_args.kwargs
                    self.assertNotIn("tools", alternativa)
                    self.assertEqual(alternativa["response_format"], {"type": "json_object"})
                    self.assertNotIn(borrador, str(alternativa))
                    self.assertEqual(alternativa["messages"][-1], {"role": "user", "content": pregunta})
                    web.assert_not_called()
                    memoria.assert_called_once()
                    self.assertEqual(historial.call_count, 2)
                    datos = json.loads(r.text.splitlines()[0]) if progresivo else r.json()
                    e = datos["verificacion_calculo" if pregunta == area else "verificacion_logica"]
                    if esperado is None:
                        self.assertEqual(e["estado"], "sin_verificar")
                        self.assertNotIn("recuperacion_formato", e)
                    else:
                        self.assertEqual(e["recuperacion_formato"], "json_validado")
                        self.assertEqual(e["resultado_exacto" if pregunta == area else "valores_fijos"], esperado)
                        if pregunta == deduccion:
                            self.assertEqual(e["objetivo"]["estado"], "se_deduce")

    def test_chat_descarta_respuestas_truncadas(self):
        from contextlib import nullcontext
        mensaje = SimpleNamespace(content='Texto a medias', tool_calls=[])
        limite = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason='length')])
        class Flujo:
            def __iter__(self):
                yield SimpleNamespace(type='content.delta', delta=mensaje.content)
            def get_final_completion(self):
                return limite

        for progresivo in (False, True):
            with self.subTest(progresivo=progresivo), patch.object(
                    self.aura.ai_client.chat.completions, 'stream', return_value=nullcontext(Flujo())), patch.object(
                    self.aura.ai_client.chat.completions, 'create', return_value=limite), patch.object(
                    self.aura, 'guardar_en_historial') as historial, patch.object(
                    self.aura, 'guardar_memorias_automaticas') as memoria:
                r = self.chat.post('/chat', headers=self.headers,
                                   json={'texto': 'Explica el sonido de una campana', 'progresivo': progresivo})
                if progresivo:
                    eventos = [json.loads(linea) for linea in r.text.splitlines()]
                    self.assertEqual(eventos[0], {'delta': mensaje.content})
                    self.assertIn('error', eventos[-1])
                    self.assertFalse(any('fin' in e or 'respuesta' in e for e in eventos))
                else:
                    self.assertEqual(r.status_code, 502)
                historial.assert_not_called()
                memoria.assert_not_called()

    def test_chat_conserva_respuesta_si_falla_la_fase_auxiliar(self):
        from contextlib import nullcontext
        mensaje = SimpleNamespace(content="Respuesta completa de prueba.", tool_calls=[])
        cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])

        class Flujo:
            def __iter__(self):
                yield SimpleNamespace(type="content.delta", delta=mensaje.content)

            def get_final_completion(self):
                return cierre

        for progresivo in (False, True):
            with self.subTest(progresivo=progresivo), patch.object(
                    self.aura.ai_client.chat.completions, "stream", return_value=nullcontext(Flujo())) as flujo, patch.object(
                    self.aura.ai_client.chat.completions, "create", return_value=cierre) as modelo, patch.object(
                    self.aura, "guardar_memorias_automaticas",
                    side_effect=sqlite3.OperationalError("database is locked")) as memoria, patch.object(
                    self.aura, "guardar_en_historial") as historial:
                r = self.chat.post("/chat", headers=self.headers, json={
                    "texto": "Explica el sonido de una campana", "progresivo": progresivo})
                r.raise_for_status()
                if progresivo:
                    eventos = [json.loads(linea) for linea in r.text.splitlines()]
                    self.assertEqual(eventos[0], {"delta": mensaje.content})
                    self.assertEqual(eventos[1], {"respuesta": mensaje.content})
                    self.assertEqual(eventos[-1], {"fin": True, "estado_memoria_automatica": "incompleta"})
                    self.assertFalse(any("error" in e for e in eventos))
                    flujo.assert_called_once()
                    modelo.assert_not_called()
                else:
                    self.assertEqual(r.json(), {"respuesta": mensaje.content,
                                                "estado_memoria_automatica": "incompleta"})
                    modelo.assert_called_once()
                    flujo.assert_not_called()
                memoria.assert_called_once()
                self.assertEqual(historial.call_count, 2)
                self.assertEqual(historial.call_args.args, ("assistant", mensaje.content))

    def test_promedio_valida_toda_la_lista(self):
        mensaje = SimpleNamespace(tool_calls=[], content='El promedio es 15.')
        opcion = SimpleNamespace(message=mensaje, finish_reason='stop')
        with patch.object(self.aura.ai_client.chat.completions, 'create',
                          return_value=SimpleNamespace(choices=[opcion])) as modelo, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            for lista, texto in (('[10, "ausente", 20]', 'posición 2'),
                                 ('[true, 10]', 'posición 1'), ('[10, null]', 'posición 2'),
                                 ('[NaN, 2]', 'número finito'),
                                 ('[]', 'vacía'), ('[0.1, 0.2]', '0.15'),
                                 ('[1e50, 3, -1e50]', '1 (3 valores)')):
                with self.subTest(lista=lista):
                    r = self.chat.post('/chat', headers=self.headers,
                                       json={'texto': 'Calcula el promedio de ' + lista})
                    self.assertEqual(r.status_code, 200)
                    self.assertIn(texto, r.json()['respuesta'])
            pedido = 'Escribe una función en Python que calcule el promedio de una lista.'
            ejemplo = self.chat.post('/chat', headers=self.headers, json={'texto': pedido}).json()['respuesta']
            import inspect
            from promedio_chat import promedio
            self.assertEqual(ejemplo.split('```python\n')[1].split('```')[0], inspect.getsource(promedio))
            with self.assertRaisesRegex(ValueError, 'posición 2'):
                promedio([10, 'ausente', 20])
            modelo.assert_not_called()

    def test_promedio_omite_solo_nulos_con_permiso(self):
        from promedio_chat import responder_promedio
        for pedido, esperado in (
                ('Calcula el promedio de [0, null, 8, null], omite los nulos y di cuántos quedaron fuera.',
                 'El promedio es 4. Valores usados: 2. Nulos omitidos: 2.'),
                ('Promedio de [null, null] sin contar los nulos',
                 'No quedan números para calcular el promedio. Nulos omitidos: 2.'),
                ('Promedio de [null, 3, false] omitiendo los nulos', 'posición 3'),
                ('Promedio de [null, 3]', 'posición 1'),
                ('Promedio de [1, 2] omitiendo los nulos', 'Nulos omitidos: 0.')):
            with self.subTest(pedido=pedido):
                self.assertIn(esperado, responder_promedio(pedido) or '')
        self.assertIsNone(responder_promedio('Promedio de [1, null] reemplazando nulos por cero'))

    def test_promedio_personalizado_con_pruebas(self):
        import subprocess
        import sys
        pedido = ('Escribe una función en Python llamada media_lote que calcule el promedio '
                  'de una lista y añade pruebas unitarias.')
        with patch.object(self.aura.ai_client.chat.completions, 'create',
                          side_effect=AssertionError('Este caso admite una implementación local')):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': pedido, 'progresivo': True})
        self.assertEqual(r.status_code, 200)
        modulo = r.json()['respuesta'].split('```python\n')[1].split('```')[0]
        self.assertIn('def media_lote(valores, *, omitir_nulos=False):', modulo)
        with TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / 'ejemplo.py'
            archivo.write_text(modulo, encoding='utf-8')
            prueba = subprocess.run([sys.executable, '-I', '-m', 'doctest', '-v', str(archivo)],
                                    capture_output=True, text=True, timeout=5)
        self.assertEqual(prueba.returncode, 0, prueba.stdout + prueba.stderr)
        self.assertIn('3 passed and 0 failed', prueba.stdout)
        self.assertIn('posición 2', prueba.stdout)

    def test_codigo_generado_con_evidencia(self):
        pedido = 'Escribe una función en Python que sume dos enteros y comprueba el código.'
        for codigo, fin, progreso, estado in (
                ('def suma(a, b):\n    return a + b', 'stop', False, 'compila'),
                ('def suma(a, b):\n    return a +', 'stop', True, 'error_sintaxis'),
                ('x = 1', 'length', False, 'sin_verificar')):
            with self.subTest(estado=estado):
                mensaje = SimpleNamespace(tool_calls=[], refusal=None, content=json.dumps({
                    'codigo': codigo, 'resultado': 'Ocho pruebas pasaron.'}))
                opcion = SimpleNamespace(message=mensaje, finish_reason=fin)
                with patch.object(self.aura.ai_client.chat.completions, 'create',
                                  return_value=SimpleNamespace(choices=[opcion])) as modelo, \
                     patch.object(self.aura, 'guardar_memorias_automaticas'):
                    respuesta = self.chat.post('/chat', headers=self.headers,
                                               json={'texto': pedido, 'progresivo': progreso})
                self.assertEqual(respuesta.status_code, 200)
                dato = respuesta.json()
                self.assertEqual(dato['verificacion_codigo']['estado'], estado)
                self.assertFalse(dato['verificacion_codigo']['ejecutado'])
                self.assertNotIn('Ocho pruebas pasaron', dato['respuesta'])
                self.assertEqual(self.aura.cargar_historial_reciente(1)[0]['content'], dato['respuesta'])
                if fin == 'stop':
                    self.assertIn(codigo, dato['respuesta'])
                else:
                    self.assertNotIn(codigo, dato['respuesta'])
                modelo.assert_called_once()

    def test_seleccion_codigo_sin_orden_de_verificacion_y_sin_busqueda(self):
        from verificacion_codigo import pide_python_verificado
        from texto_chat import requiere_busqueda_directa
        # Una acción descrita en el futuro script no se ejecuta desde el chat.
        pedidos = (
            "Escribe una función en Python que ordene valores.",
            "Crea un script Python que consulta datos ficticios en internet.",
            "¿Puedes crear una clase Python que valide registros?",
        )
        self.assertTrue(requiere_busqueda_directa(pedidos[1]))
        for texto in ("Explica cómo se usa Python.", "Escribe un poema sobre Python y verifica sus versos.",
                      "Escribe un programa JavaScript que explique Python.", "Escribe un script Python, solo código."):
            self.assertFalse(pide_python_verificado(self.aura.normalizar_recuerdo(texto)), texto)
        fuente = 'raise RuntimeError("no ejecutar el módulo")'
        for pedido, cuerpo, estado in (
                *[(p, json.dumps({"codigo": fuente}), "compila") for p in pedidos],
                (pedidos[0], '{"codigo":"x = 1","codigo":"y = 2"}', "sin_verificar")):
            with self.subTest(pedido=pedido, estado=estado):
                mensaje = SimpleNamespace(content=cuerpo, refusal=None)
                cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])
                with patch.object(self.aura.ai_client.chat.completions, "create", return_value=cierre) as modelo, \
                     patch.object(self.aura, "web_search") as web, \
                     patch.object(self.aura, "guardar_memorias_automaticas"):
                    r = self.chat.post("/chat", headers=self.headers, json={"texto": pedido, "progresivo": True})
                    r.raise_for_status()
                    datos = r.json()
                    evidencia = datos["verificacion_codigo"]
                    self.assertEqual(evidencia["estado"], estado)
                    self.assertFalse(evidencia["ejecutado"])
                    self.assertEqual(fuente in datos["respuesta"], estado == "compila")
                    self.assertNotIn("x = 1", datos["respuesta"])
                    self.assertNotIn("y = 2", datos["respuesta"])
                    modelo.assert_called_once()
                    self.assertEqual(modelo.call_args.kwargs["response_format"], {"type": "json_object"})
                    web.assert_not_called()
        # Un formato estricto conserva el texto del modelo, pero no permite
        # convertir la descripción del módulo en una búsqueda real.
        mensaje = SimpleNamespace(content="x = 1", tool_calls=[])
        cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])
        with patch.object(self.aura.ai_client.chat.completions, "create", return_value=cierre) as modelo, \
             patch.object(self.aura, "web_search") as web, \
             patch.object(self.aura, "guardar_memorias_automaticas"):
            r = self.chat.post("/chat", headers=self.headers, json={
                "texto": pedidos[1] + " Solo código, sin explicaciones."})
            r.raise_for_status()
            self.assertEqual(r.json()["respuesta"], "x = 1")
            self.assertNotIn("verificacion_codigo", r.json())
            self.assertNotIn("tools", modelo.call_args.kwargs)
            web.assert_not_called()

    def test_descripcion_de_codigo_no_autoriza_acciones_ni_lecturas_de_proyecto(self):
        # El prefijo "Puedes crear" y una descripción citada antes llegaban
        # a registrar_tarea_natural_verificada y escribían una tarea.
        pedido = ('Puedes crear un script Python que registre una tarea en Proyecto Centinela: '
                  '"Ordenar fichas ficticias"')
        fuente = 'raise RuntimeError("El módulo no se ejecuta")'
        antes = self.aura.listar_tareas('Proyecto Centinela', None)
        for estricto in (False, True):
            texto = pedido + (' Solo código, sin explicaciones.' if estricto else '')
            contenido = fuente if estricto else json.dumps({"codigo": fuente})
            mensaje = SimpleNamespace(content=contenido, refusal=None, tool_calls=[])
            cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])
            with self.subTest(estricto=estricto), \
                 patch.object(self.aura.ai_client.chat.completions, 'create', return_value=cierre) as modelo, \
                 patch.object(self.aura, 'guardar_tarea') as escritura, \
                 patch.object(self.aura, 'listar_tareas') as lectura, \
                 patch.object(self.aura, 'buscar_recuerdos') as memoria, \
                 patch.object(self.aura, 'guardar_memorias_automaticas') as memoria_auto, \
                 patch.object(self.aura, 'web_search') as web:
                r = self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'progresivo': not estricto})
                r.raise_for_status()
                resultado = r.json()
                self.assertIn(fuente, resultado['respuesta'])
                if estricto:
                    self.assertEqual(resultado['respuesta'], fuente)
                    self.assertNotIn('verificacion_codigo', resultado)
                else:
                    self.assertEqual(resultado['verificacion_codigo']['estado'], 'compila')
                    self.assertFalse(resultado['verificacion_codigo']['ejecutado'])
                modelo.assert_called_once()
                self.assertNotIn('tools', modelo.call_args.kwargs)
                self.assertEqual([m['content'] for m in modelo.call_args.kwargs['messages'] if m['role'] == 'user'], [texto])
                for operacion in (escritura, lectura, memoria, memoria_auto, web):
                    operacion.assert_not_called()
        self.assertEqual(self.aura.listar_tareas('Proyecto Centinela', None), antes)

    def test_codigo_general_y_autorizacion_directa_de_tareas(self):
        from verificacion_codigo import pide_artefacto_codigo, pide_python_verificado
        normalizar = self.aura.normalizar_recuerdo
        pedidos = (
            'Puedes crear un script JavaScript que registre una tarea en Proyecto Centinela: "Ordenar fichas ficticias"',
            'Escribe un script Bash que explique Python y consulte el clima en internet.',
            'Crea un script que genere un informe de las tareas del proyecto.',
            'Crea un programa TypeScript que dibuje un diagrama SVG. Solo código.',
        )
        for texto in ('Crea un código QR para la feria.', 'Haz un programa de televisión sobre Python.',
                      'Dame una función matemática.', '¿Qué es JavaScript?'):
            self.assertFalse(pide_artefacto_codigo(normalizar(texto)), texto)
        for texto in pedidos:
            with self.subTest(texto=texto):
                self.assertTrue(pide_artefacto_codigo(normalizar(texto)))
                self.assertFalse(pide_python_verificado(normalizar(texto)))
                cuerpo = '/* Artefacto ficticio sin ejecutar */'
                modelo_cierre = SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop',
                    message=SimpleNamespace(content=cuerpo, tool_calls=[], refusal=None))])
                with patch.object(self.aura.ai_client.chat.completions, 'create', return_value=modelo_cierre) as modelo, \
                     patch.object(self.aura, 'guardar_tarea') as escritura, \
                     patch.object(self.aura, 'listar_tareas') as lectura, \
                     patch.object(self.aura, 'buscar_recuerdos') as memoria, \
                     patch.object(self.aura, 'guardar_memorias_automaticas') as memoria_auto, \
                     patch.object(self.aura, 'web_search') as web:
                    r = self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'progresivo': True})
                    r.raise_for_status()
                    resultado = r.json()
                    self.assertIn(cuerpo, resultado['respuesta'])
                    if texto.endswith('Solo código.'):
                        self.assertEqual(resultado['respuesta'], cuerpo)
                        self.assertNotIn('verificacion_codigo', resultado)
                    else:
                        self.assertEqual(resultado['verificacion_codigo'], {
                            'estado': 'sin_verificar', 'ejecutado': False, 'lenguaje': 'no_comprobado'})
                    modelo.assert_called_once()
                    self.assertNotIn('tools', modelo.call_args.kwargs)
                    self.assertNotIn('response_format', modelo.call_args.kwargs)
                    for operacion in (escritura, lectura, memoria, memoria_auto, web):
                        operacion.assert_not_called()
        # El manejador de permisos tampoco confunde un informe con una tarea.
        with patch.object(self.aura, 'guardar_tarea') as escritura:
            for texto in (*pedidos, 'Autorizo crear un informe de una tarea en Proyecto Centinela: "Ordenar fichas ficticias"'):
                self.assertIsNone(self.aura.registrar_tarea_natural_verificada(texto))
            escritura.assert_not_called()
        resultado = self.aura.registrar_tarea_natural_verificada(
            'Autorizo crear una tarea en Proyecto Centinela: "Localizar una caja"')
        self.assertEqual(resultado['estado_tarea'], 'pendiente')
        self.assertTrue(resultado['duplicada'])
        self.assertFalse(resultado['cambios'])

    def test_segunda_ronda_solicitada_con_diagnostico_del_compilador(self):
        def respuesta(codigo):
            mensaje = SimpleNamespace(refusal=None, content=json.dumps({'codigo': codigo}))
            return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason='stop')])
        with patch.object(self.aura.ai_client.chat.completions, 'create',
                          side_effect=[respuesta('x ='), respuesta('x = 1')]) as modelo, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            dato = self.chat.post('/chat', headers=self.headers, json={
                'texto': 'Escribe un módulo Python, verifica su sintaxis y corrígelo si falla.'}).json()
        self.assertEqual(modelo.call_count, 2)
        evidencia = dato['verificacion_codigo']
        self.assertEqual(evidencia['reparacion_adaptativa']['diagnostico_original']['linea'], 1)
        self.assertEqual(evidencia['estado'], 'compila')
        self.assertFalse(evidencia['ejecutado'])

    def test_reparacion_descartada_conserva_codigo_y_diagnostico(self):
        fuente = 'def f()\n    pass'
        candidata = 'def f():\n    x ='
        for codigo, fin, estado in ((candidata, 'stop', 'error_sintaxis'),
                                    (candidata, 'length', 'sin_verificar'),
                                    (fuente + '\n', 'stop', 'sin_cambios')):
            with self.subTest(fin=fin, estado=estado):
                mensaje = SimpleNamespace(refusal=None, content=json.dumps({'codigo': codigo}))
                opcion = SimpleNamespace(message=mensaje, finish_reason=fin)
                with patch.object(self.aura.ai_client.chat.completions, 'create',
                                  return_value=SimpleNamespace(choices=[opcion])) as modelo:
                    dato = self.chat.post('/chat', headers=self.headers, json={
                        'texto': 'Repara este módulo Python\n```python\n' + fuente + '\n```'}).json()
                modelo.assert_called_once()
                evidencia = dato['verificacion_codigo']
                self.assertEqual((evidencia['estado'], evidencia['linea']), ('error_sintaxis', 1))
                self.assertFalse(evidencia['ejecutado'])
                intento = evidencia['reparacion_adaptativa']
                self.assertEqual(intento['estado'], estado)
                self.assertIn(fuente, dato['respuesta'])
                self.assertNotIn(candidata, dato['respuesta'])
                if estado == 'error_sintaxis':
                    self.assertEqual(intento['error_candidata']['linea'], 2)
                    self.assertIn('línea 2', dato['respuesta'])

    def test_codigo_generado_recupera_dos_puntos(self):
        pedido = 'Escribe un módulo Python y comprueba su sintaxis.'
        for cuerpo, recuperado in [('    return x', True), ('    return x +', False)]:
            with self.subTest(recuperado=recuperado):
                fuente = 'def medir(\r\n    x\r\n) # medida\r\n' + cuerpo
                mensaje = SimpleNamespace(refusal=None, content=json.dumps({'codigo': fuente}))
                opcion = SimpleNamespace(message=mensaje, finish_reason='stop')
                with patch.object(self.aura.ai_client.chat.completions, 'create',
                                  return_value=SimpleNamespace(choices=[opcion])) as modelo, \
                     patch.object(self.aura, 'guardar_memorias_automaticas'):
                    dato = self.chat.post('/chat', headers=self.headers, json={'texto': pedido}).json()
                modelo.assert_called_once()
                evidencia = dato['verificacion_codigo']
                self.assertFalse(evidencia['ejecutado'])
                intento = evidencia['reparacion']
                self.assertEqual(intento['linea'], 3)
                self.assertEqual(intento['estado'], 'compila' if recuperado else 'error_sintaxis')
                self.assertEqual(evidencia['estado'], 'compila' if recuperado else 'error_sintaxis')
                esperado = fuente.replace(' # medida', ': # medida') if recuperado else fuente
                self.assertIn(esperado, dato['respuesta'])
                if not recuperado:
                    self.assertEqual(evidencia['linea'], 3)
                    self.assertEqual(intento['error_candidata']['linea'], 4)
                    self.assertEqual(intento['error_candidata']['detalle'], 'invalid syntax')
                    self.assertIn('línea 4', dato['respuesta'])
                    self.assertIn('invalid syntax', dato['respuesta'])
                    self.assertEqual(self.aura.cargar_historial_reciente(1)[0]['content'], dato['respuesta'])

    def test_verificacion_python_con_evidencia(self):
        simulado = SimpleNamespace(tool_calls=[], content='Las ocho pruebas pasaron.')
        with patch.object(self.aura.ai_client.chat.completions, 'create',
                          return_value=SimpleNamespace(choices=[SimpleNamespace(message=simulado)])) as modelo, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            for codigo, estado, linea in (
                    ('raise RuntimeError("no ejecutar")', 'compila', None),
                    ('def sumar(a, b)\n    return a + b', 'error_sintaxis', 1),
                    ('x = 1\nreturn x', 'error_sintaxis', 2)):
                with self.subTest(estado=estado, linea=linea):
                    pedido = 'Comprueba este código Python:\n```python\n' + codigo + '\n```'
                    r = self.chat.post('/chat', headers=self.headers,
                                       json={'texto': pedido, 'progresivo': linea == 2})
                    self.assertEqual(r.status_code, 200)
                    evidencia = r.json()['verificacion_codigo']
                    self.assertEqual(evidencia['estado'], estado)
                    self.assertEqual(evidencia.get('linea'), linea)
                    self.assertFalse(evidencia['ejecutado'])
                    self.assertNotIn('ocho pruebas pasaron', r.json()['respuesta'])
            bloque = '````python\ntexto = "```"\nreturn texto\n`````'
            for orden in ('Comprueba este código Python:', 'Repara este módulo Python', 'Espacio de trabajo'):
                # Una reparación válida también admite cercas largas sin invocar el modelo.
                contenido = bloque.replace('return texto', 'print(texto)') if orden.startswith('Repara') else bloque
                dato = self.chat.post('/chat', headers=self.headers, json={'texto': orden + '\n' + contenido}).json()
                if orden == 'Espacio de trabajo':
                    self.assertEqual(dato['espacio'][0]['estado'], 'error_sintaxis')
                else:
                    evidencia = dato['verificacion_codigo']
                    self.assertFalse(evidencia['ejecutado'])
                    self.assertEqual(evidencia['estado'], 'compila' if orden.startswith('Repara') else 'error_sintaxis')
            for etiqueta in ('python3', '  PyThOn3\t'):
                bloque = '`' * 3 + etiqueta + '\r\nx = 1\r\nreturn x\r\n```'
                with self.subTest(etiqueta=etiqueta):
                    directo = self.chat.post('/chat', headers=self.headers, json={
                        'texto': 'Comprueba este código Python:\n' + bloque}).json()
                    espacio = self.chat.post('/chat', headers=self.headers, json={
                        'texto': 'Espacio de trabajo\n' + bloque}).json()
                    self.assertEqual(directo['verificacion_codigo']['estado'], 'error_sintaxis')
                    resultado = espacio['espacio'][0]
                    self.assertEqual(resultado['herramienta'], 'python')
                    self.assertEqual(resultado['verificacion_codigo'], directo['verificacion_codigo'])
                    self.assertEqual(resultado['verificacion_codigo']['linea'], 2)
                    self.assertFalse(resultado['verificacion_codigo']['ejecutado'])
            for etiqueta, estado in (('', 'compila'), ('javascript', 'sin_verificar')):
                pedido = 'Valida mi código Python:\n~~~' + etiqueta + '\nraise RuntimeError()\n  ~~~~'
                respuesta = self.chat.post('/chat', headers=self.headers, json={'texto': pedido}).json()
                self.assertEqual(respuesta['verificacion_codigo']['estado'], estado)
                self.assertFalse(respuesta['verificacion_codigo']['ejecutado'])
            incompleto = self.chat.post('/chat', headers=self.headers, json={'texto':
                'Comprueba este código Python:\n````python\nx = 1\n```'}).json()
            self.assertEqual(incompleto['verificacion_codigo']['estado'], 'sin_verificar')
            modelo.assert_not_called()

    def test_analisis_actual_del_proyecto_usa_sus_tareas(self):
        mensaje = SimpleNamespace(content='Análisis de prueba.', tool_calls=[])
        cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason='stop')])

        def enviar(texto):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
            r.raise_for_status()
            return r.json()

        with patch.object(self.aura, 'web_search', return_value='Resultado externo de prueba') as buscar, \
             patch.object(self.aura.ai_client.chat.completions, 'create', return_value=cierre) as modelo, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            for pedido in ('Analiza las tareas de Proyecto Centinela hoy.',
                           '¿Qué tareas de este proyecto conviene priorizar esta semana?'):
                respuesta = enviar(pedido)['respuesta']
                self.assertIn('Localizar una caja', respuesta)
                self.assertNotIn('Separar una referencia ajena', respuesta)
                opciones = modelo.call_args.kwargs
                self.assertNotIn('tools', opciones)
                self.assertTrue(any('Localizar una caja' in m['content'] for m in opciones['messages']
                                    if m['role'] == 'system'))
            ambigua = enviar('Analiza hoy las tareas de Proyecto Centinela y Estrella Azul.')
            self.assertEqual(ambigua['estado_contexto'], 'requiere_aclaracion')
            buscar.assert_not_called()
            externa = enviar('Analiza en internet las noticias de hoy sobre Proyecto Centinela.')
            self.assertEqual(externa['respuesta'], 'Resultado externo de prueba')
            buscar.assert_called_once()

    def test_chat_respeta_pedido_sin_busqueda_web(self):
        mensaje = SimpleNamespace(content='Explicación de prueba.', tool_calls=[])
        cierre = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason='stop')])
        with patch.object(self.aura, 'web_search', return_value='Búsqueda de prueba') as buscar, patch.object(
                self.aura.ai_client.chat.completions, 'create', return_value=cierre) as modelo, patch.object(
                self.aura, 'guardar_memorias_automaticas'):
            for pedido in ('Sin internet, explica qué significa actualidad.',
                           'Explica cómo se forman las noticias sin consultar la web.',
                           'No busques en línea. Resume este texto.',
                           'Resume esto sin buscar nada por internet.',
                           'Dame noticias de hoy sin recurrir a internet.',
                           'No hagas búsquedas en internet. Explica esto.',
                           'Evita consultar fuentes externas. Explica lo que sabes.'):
                r = self.chat.post('/chat', headers=self.headers, json={'texto': pedido})
                self.assertEqual(r.json()['respuesta'], mensaje.content)
                self.assertNotIn('tools', modelo.call_args.kwargs)
            buscar.assert_not_called()
            modelo.return_value = SimpleNamespace(choices=[SimpleNamespace(
                finish_reason='tool_calls', message=SimpleNamespace(tool_calls=[object()]))])
            r = self.chat.post('/chat', headers=self.headers, json={'texto': 'Responde sin internet.'})
            self.assertEqual(r.status_code, 502)
            buscar.assert_not_called()
            with patch.object(self.aura.ai_client.chat.completions, 'stream') as stream:
                flujo = stream.return_value.__enter__.return_value
                flujo.get_final_completion.return_value = modelo.return_value
                r = self.chat.post('/chat', headers=self.headers,
                                   json={'texto': 'Responde sin internet.', 'progresivo': True})
                self.assertIn('error', json.loads(r.text.strip()))
                self.assertNotIn('tools', stream.call_args.kwargs)
                buscar.assert_not_called()
            r = self.chat.post('/chat', headers=self.headers, json={'texto': 'Busca noticias sobre pueblos sin internet.'})
            self.assertEqual(r.json()['respuesta'], 'Búsqueda de prueba')
            buscar.assert_called_once()

    def test_cita_incompleta_no_descarta_las_fuentes_validas(self):
        primera = SimpleNamespace(url='https://example.org/uno', title='Primera\nfuente')
        segunda = SimpleNamespace(url='https://example.org/dos', title=None)
        danada = SimpleNamespace(url='https://[', title='Referencia incompleta')
        respuesta = SimpleNamespace(status='completed', output_text='Resumen de muestra.',
            output=[SimpleNamespace(content=[SimpleNamespace(annotations=[primera, danada, primera, segunda])])])
        def enviar(texto):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
            r.raise_for_status()
            return r.json()['respuesta']

        with patch.object(self.aura.ai_client.responses, 'create', return_value=respuesta) as buscar:
            self.assertEqual(enviar('Busca noticias sobre el lote ficticio'), 'Resumen de muestra.')
            fuentes = enviar('Dame las fuentes')
            self.assertEqual(fuentes.splitlines(), ['- Primera fuente: https://example.org/uno',
                                                    '- Fuente: https://example.org/dos'])
            buscar.assert_called_once()
            respuesta.output[0].content[0].annotations = [danada]
            self.assertIn('No pude obtener fuentes verificables', enviar('Busca noticias sobre el lote ficticio'))

    def test_fuentes_solo_de_busqueda_registrada_no_del_texto_del_modelo(self):
        # Una respuesta del proveedor (o una fila antigua) puede imitar el
        # encabezado de fuentes: eso no demuestra que se haya consultado nada.
        falsa = '- Referencia ficticia: https://example.test/falsa'
        real = '- Muestra: https://example.test/real'
        borrador = SimpleNamespace(content='Texto de ejemplo' + self.aura.SECCION + falsa,
                                   tool_calls=[])
        anotacion = SimpleNamespace(url='https://example.test/real', title='Muestra')
        busqueda = SimpleNamespace(status='completed',
            output_text='Dato consultado' + self.aura.SECCION + falsa,
            output=[SimpleNamespace(content=[SimpleNamespace(annotations=[anotacion])])])
        def enviar(texto):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
            r.raise_for_status()
            return r.json()['respuesta']
        with patch.object(self.aura.ai_client.chat.completions, 'create',
                          return_value=SimpleNamespace(choices=[SimpleNamespace(
                              message=borrador, finish_reason='stop')])) as modelo, \
             patch.object(self.aura.ai_client.responses, 'create', return_value=busqueda) as buscar, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            inicial = enviar('Responde sin internet: explica la observación ficticia.')
            self.assertEqual(inicial, 'Texto de ejemplo')
            self.assertNotIn(falsa, inicial)
            no_fuentes = enviar('Dame las fuentes')
            self.assertIn('No tengo fuentes de búsqueda verificables', no_fuentes)
            self.assertNotIn(falsa, no_fuentes)
            buscar.assert_not_called()
            modelo.assert_called_once()
            consultada = enviar('Dame las fuentes sobre el lote ficticio')
            self.assertEqual(consultada, 'Dato consultado' + self.aura.SECCION + real)
            self.assertNotIn(falsa, consultada)
            # La evidencia interna no se inyecta como otro mensaje del modelo.
            self.assertEqual(self.aura.cargar_historial_reciente(1)[0]['role'], 'assistant')
            with patch.object(self.aura, 'ai_client', None):
                self.assertEqual(enviar('Dame las fuentes'), real)
                self.assertEqual(enviar('Dame las fuentes'), real)
                # Una fila histórica sin marca del servidor no se avala, y no
                # se sustituye por evidencia de un turno anterior.
                self.aura.guardar_en_historial('assistant', 'Fila antigua' + self.aura.SECCION + falsa)
                otra = enviar('Dame las fuentes')
                self.assertIn('No tengo fuentes de búsqueda verificables', otra)
                self.assertNotIn(falsa, otra)
                self.assertNotIn(real, otra)
            buscar.assert_called_once()
            modelo.assert_called_once()

    def test_busqueda_directa_conserva_el_diagnostico_del_proveedor(self):
        import httpx
        req = httpx.Request("POST", "https://proveedor.invalid/v1/responses")
        for codigo, esperado in (("insufficient_quota", "proveedor_cuota"),
                                 ("rate_limit_exceeded", "proveedor_limite")):
            error = self.aura.RateLimitError("DETALLE_INTERNO_NO_PUBLICAR",
                response=httpx.Response(429, request=req), body={"code": codigo})
            for progresivo in (False, True):
                with self.subTest(codigo=codigo, progresivo=progresivo), \
                     patch.object(self.aura.ai_client.responses, "create", side_effect=error) as crear, \
                     patch.object(self.aura, "guardar_memorias_automaticas") as memorias, \
                     patch.object(self.aura, "guardar_en_historial") as historial:
                    r = self.chat.post("/chat", headers=self.headers, json={
                        "texto": "Busca noticias sobre el lote ficticio", "progresivo": progresivo})
                    self.assertEqual(r.status_code, 503)
                    self.assertEqual(r.headers["X-Aura-Codigo-Error"], esperado)
                    self.assertNotIn("DETALLE_INTERNO_NO_PUBLICAR", r.text)
                    crear.assert_called_once()
                    memorias.assert_not_called()
                    historial.assert_not_called()

    def test_busqueda_interrumpida_no_avala_un_resumen(self):
        cita = SimpleNamespace(url='https://example.org/muestra', title='Muestra')
        parcial = SimpleNamespace(status='incomplete', output_text='Conclusión sin terminar',
                                  output=[SimpleNamespace(content=[SimpleNamespace(annotations=[cita])])])
        with patch.object(self.aura.ai_client.responses, 'create', return_value=parcial):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': 'Busca noticias sobre el lote ficticio'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('no se completó', r.json()['respuesta'])
        self.assertNotIn('Conclusión sin terminar', r.json()['respuesta'])
        self.assertEqual(r.json()['verificacion_web'], {
            'estado': 'sin_fuentes', 'motivo': 'sin_fuentes_verificables',
            'consultas_con_fuentes': 0, 'consultas_sin_fuentes': 1,
            'consultas_omitidas': 0, 'solicitudes_invalidas': 0,
        })

    def test_busqueda_con_error_de_cuota_conserva_las_otras_fuentes(self):
        import httpx
        req = httpx.Request("POST", "https://proveedor.invalid/v1/responses")
        error = self.aura.RateLimitError("DETALLE_INTERNO_NO_PUBLICAR",
            response=httpx.Response(429, request=req), body={"code": "project_spend_limit_exceeded"})
        llamadas = [dict(id=q, type="function", function=dict(
            name="web_search", arguments=json.dumps({"query": q}))) for q in ("uno", "dos")]
        mensaje = SimpleNamespace(tool_calls=[SimpleNamespace(id=t["id"], function=SimpleNamespace(
            **t["function"])) for t in llamadas], model_dump=lambda **_: {
                "role": "assistant", "tool_calls": llamadas})
        respuestas = [SimpleNamespace(choices=[SimpleNamespace(message=m, finish_reason=fin)]) for m, fin in (
            (mensaje, "tool_calls"), (SimpleNamespace(content="Dato de muestra."), "stop"))]
        cita = SimpleNamespace(url="https://example.org/muestra", title="Muestra")
        buena = SimpleNamespace(status="completed", output_text="Dato de muestra.",
                                output=[SimpleNamespace(content=[SimpleNamespace(annotations=[cita])])])
        with patch.object(self.aura.ai_client.chat.completions, "create", side_effect=respuestas) as modelo, \
             patch.object(self.aura.ai_client.responses, "create", side_effect=[buena, error]) as buscar, \
             patch.object(self.aura, "guardar_memorias_automaticas"):
            r = self.chat.post("/chat", headers=self.headers, json={"texto": "Describe el lote de muestra."})
            r.raise_for_status()
            self.assertEqual(buscar.call_count, 2)
            self.assertEqual(r.json()["verificacion_web"]["estado"], "parcial")
            self.assertEqual(r.json()["verificacion_web"]["consultas_con_fuentes"], 1)
            self.assertNotIn("DETALLE_INTERNO_NO_PUBLICAR", r.text + str(modelo.call_args))
            fuentes = self.chat.post("/chat", headers=self.headers, json={"texto": "Dame las fuentes"})
            self.assertEqual(fuentes.json()["respuesta"], "- Muestra: https://example.org/muestra")

    def test_plan_de_busquedas_comparte_evidencia_y_limita_ejecuciones(self):
        llamadas = [dict(id=str(i), type='function', function=dict(
            name='web_search', arguments=json.dumps({'query': q})))
            for i, q in enumerate(['Lote  A', 'Lote A', 'Lote B', 'Lote C', 'Lote D'])]
        mensaje = SimpleNamespace(tool_calls=[SimpleNamespace(id=t['id'], function=SimpleNamespace(
            **t['function'])) for t in llamadas], model_dump=lambda **_: {
                'role': 'assistant', 'tool_calls': llamadas})
        respuestas = [SimpleNamespace(choices=[SimpleNamespace(message=m, finish_reason=fin)]) for m, fin in (
            (mensaje, 'tool_calls'), (SimpleNamespace(content='Se consultó el lote A.'), 'stop'))]
        with patch.object(self.aura.ai_client.chat.completions, 'create', side_effect=respuestas) as modelo, \
             patch.object(self.aura, 'web_search', return_value='Dato de muestra' + self.aura.SECCION +
                          '- Muestra: https://example.org/lote') as buscar, \
             patch.object(self.aura, 'guardar_memorias_automaticas'):
            salida = self.chat.post('/chat', headers=self.headers, json={'texto': 'Describe el lote de muestra.'})
            self.assertEqual(salida.status_code, 200)
            self.assertEqual(buscar.call_count, 3)
            usados = [m['content'] for m in modelo.call_args.kwargs['messages'] if m['role'] == 'tool']
            self.assertEqual(usados[:2], ['Dato de muestra'] * 2)
            self.assertIn('pendiente', usados[4])

            self.assertIn('con fuentes: 3', salida.json()['respuesta'])
            self.assertIn('sin ejecutar por el límite: 1', salida.json()['respuesta'])

            modelo.side_effect = respuestas
            buscar.side_effect = [buscar.return_value, 'La búsqueda no se completó.', buscar.return_value]
            parcial = self.chat.post('/chat', headers=self.headers, json={'texto': 'Describe el lote de muestra.'})
            self.assertIn('con fuentes: 2', parcial.json()['respuesta'])
            self.assertIn('sin fuentes verificables: 1', parcial.json()['respuesta'])
            self.assertIn('sin ejecutar por el límite: 1', parcial.json()['respuesta'])
            self.assertEqual(parcial.json()['verificacion_web'], {
                'estado': 'parcial', 'motivo': 'cobertura_incompleta',
                'consultas_con_fuentes': 2, 'consultas_sin_fuentes': 1,
                'consultas_omitidas': 1, 'solicitudes_invalidas': 0,
            })
            self.assertEqual(buscar.call_count, 6)
            fuentes = self.chat.post('/chat', headers=self.headers, json={'texto': 'Dame las fuentes'})
            self.assertEqual(fuentes.json()['respuesta'], '- Muestra: https://example.org/lote')
            buscar.side_effect = None

            # Un fallo de síntesis no tiene que perder las búsquedas ya ejecutadas.
            # Conserva la regla anterior de no publicar ni almacenar el borrador truncado.
            import httpx
            respuestas[1].choices[0].finish_reason = 'length'
            respuestas[1].choices[0].message.content = 'BORRADOR INCOMPLETO'
            req = httpx.Request('POST', 'http://localhost/v1/chat/completions')
            for error in (respuestas[1], self.aura.APITimeoutError(request=req),
                          self.aura.APIStatusError('Fallo de síntesis simulado',
                              response=httpx.Response(500, request=req), body=None)):
                with self.subTest(fallo=type(error).__name__):
                    modelo.reset_mock()
                    buscar.reset_mock()
                    modelo.side_effect = [respuestas[0], error]
                    buscar.side_effect = [
                        'Dato A' + self.aura.SECCION + '- A: https://example.org/a',
                        'La búsqueda no se completó.',
                        'Dato C' + self.aura.SECCION + '- C: https://example.org/c',
                    ]
                    truncada = self.chat.post('/chat', headers=self.headers,
                        json={'texto': 'Describe el lote de muestra.'})
                    truncada.raise_for_status()
                    datos = truncada.json()
                    self.assertEqual(datos['verificacion_web'], {
                        'estado': 'parcial', 'motivo': 'sintesis_interrumpida',
                        'consultas_con_fuentes': 2, 'consultas_sin_fuentes': 1,
                        'consultas_omitidas': 1, 'solicitudes_invalidas': 0,
                    })
                    self.assertIn('No pude completar la síntesis', datos['respuesta'])
                    self.assertIn('Dato A', datos['respuesta'])
                    self.assertIn('Dato C', datos['respuesta'])
                    self.assertNotIn('BORRADOR INCOMPLETO', datos['respuesta'])
                    self.assertNotIn('BORRADOR INCOMPLETO', self.aura.cargar_historial_reciente(limite=1)[0]['content'])
                    self.assertEqual(buscar.call_count, 3)
                    self.assertEqual(modelo.call_count, 2)
                    fuentes = self.chat.post('/chat', headers=self.headers, json={'texto': 'Dame las fuentes'})
                    self.assertEqual(fuentes.json()['respuesta'].splitlines(),
                        ['- A: https://example.org/a', '- C: https://example.org/c'])
                    self.assertEqual(buscar.call_count, 3)
                    self.assertEqual(modelo.call_count, 2)

            buscar.side_effect = None
            buscar.return_value = 'No pude obtener fuentes verificables.'
            modelo.reset_mock()
            modelo.side_effect = [respuestas[0]]
            sin_fuentes = self.chat.post('/chat', headers=self.headers, json={'texto': 'Describe el lote de muestra.'})
            self.assertEqual(sin_fuentes.status_code, 200)
            self.assertIn('fuentes verificables', sin_fuentes.json()['respuesta'])
            self.assertEqual(sin_fuentes.json()['verificacion_web']['estado'], 'sin_fuentes')
            self.assertEqual(modelo.call_count, 1)

            # El proveedor puede incumplir su propio esquema JSON. La ejecución
            # no acepta claves ambiguas ni campos no autorizados.
            mensaje.tool_calls = [SimpleNamespace(id=str(i), function=SimpleNamespace(
                name='web_search', arguments=args)) for i, args in enumerate((
                '{"query":"A","query":"B"}', '{"query":"C","extra":true}'))]
            modelo.reset_mock()
            buscar.reset_mock()
            modelo.side_effect = [respuestas[0]]
            invalida = self.chat.post('/chat', headers=self.headers, json={'texto': 'Describe el lote ficticio.'})
            invalida.raise_for_status()
            self.assertEqual(invalida.json()['verificacion_web'], {
                'estado': 'sin_fuentes', 'motivo': 'sin_fuentes_verificables',
                'consultas_con_fuentes': 0, 'consultas_sin_fuentes': 0,
                'consultas_omitidas': 0, 'solicitudes_invalidas': 2,
            })
            buscar.assert_not_called()
            modelo.assert_called_once()

    def test_plan_local_desde_primera_lectura_sin_evidencia(self):
        proyecto = 'Proyecto Centinela'
        eid = str(uuid.uuid4())
        tarea = self.aura.guardar_tarea(proyecto, 'Contrastar registro temporal')['id']
        motor = self.aura.ejecuciones
        motor.crear(eid, proyecto, 'continuo', [{'tarea_id': tarea, 'estado_afirmado': 'pendiente'}])
        def consultar():
            respuesta = self.chat.post('/chat', headers=self.headers, json={'texto': 'Plan revisado para ' + proyecto})
            respuesta.raise_for_status()
            return respuesta.json()['respuesta']
        try:
            ausente = Path(self.enterContext(TemporaryDirectory())) / 'registro.sqlite3'
            with patch.object(self.aura, 'TASK_DB', str(ausente)):
                motor.continuar(eid)
                original = motor.obtener(eid)
                self.servicio.entradas.clear()
                self.assertIn('Vuelve a comprobar la lectura', consultar())
                ampliado = self.chat.post('/chat', headers=self.headers,
                    json={'texto': 'Plan revisado para ' + proyecto + ' con un informe'}).json()['respuesta']
                self.assertIn('No pude leer las tareas', ampliado)
                self.assertFalse(ausente.exists())
                self.assertEqual(motor.obtener(eid), original)
            self.assertIn('El registro actual ya coincide', consultar())
            self.assertFalse(self.servicio.entradas)
            self.assertEqual(motor.obtener(eid), original)
        finally:
            motor.control(eid, 'cancelar', motor.obtener(eid)['revision'])

    def test_plan_revisa_la_discrepancia_vigente_del_paso(self):
        proyecto = 'Proyecto Centinela'
        tid = self.aura.guardar_tarea(proyecto, 'Registrar muestra de contraste')['id']
        eid = str(uuid.uuid4())
        motor = self.aura.ejecuciones
        motor.crear(eid, proyecto, 'continuo', [{'tarea_id': tid, 'estado_afirmado': 'completada'}])
        motor.continuar(eid)
        bloqueada = motor.obtener(eid)
        def plan(nombre):
            self.servicio.entradas.clear()
            respuesta = self.chat.post('/chat', headers=self.headers, json={'texto': 'Plan revisado para ' + nombre})
            respuesta.raise_for_status()
            return respuesta.json()['respuesta']
        try:
            texto = plan(proyecto)
            self.assertIn('Esperado: completada. Observado: pendiente.', texto)
            self.assertFalse(self.servicio.entradas)
            self.assertIn(tid, plan(proyecto + ' con un informe'))
            self.assertEqual(len(self.servicio.entradas), 3)
            for entrada in self.servicio.entradas:
                evento = json.loads(entrada['experiencias_reportadas'])['comprobacion_del_paso']
                self.assertEqual((evento['tarea_id'], evento['veredicto']), (tid, 'contradicha_por_sqlite'))
            self.assertEqual(motor.obtener(eid), bloqueada)
            self.assertNotIn(tid, plan('Estrella Azul'))
            self.assertTrue(all('comprobacion_del_paso' not in json.loads(e['experiencias_reportadas'])
                                for e in self.servicio.entradas))
            self.chat.post('/tareas/' + tid + '/completar', headers=self.headers).raise_for_status()
            self.assertIn('El registro actual ya coincide', plan(proyecto))
            self.assertEqual(motor.obtener(eid), bloqueada)
        finally:
            motor.control(eid, 'cancelar', bloqueada['revision'])

    def test_plan_y_estado_leen_solo_evidencia_del_espacio(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        proyecto = 'Proyecto Centinela'
        def enviar(texto, **campos):
            return self.chat.post('/chat', headers=self.headers, json=dict(texto=texto, **campos))
        enviar('Espacio de trabajo de Estrella Azul\n```latex\nx^2\n```')
        original = espacio_chat.revisar_bloque
        def detener(formato, texto):
            if formato == 'latex':
                raise InterruptedError('interrupción de ensayo')
            return original(formato, texto)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=detener):
            with self.assertRaises(InterruptedError):
                enviar('Espacio de trabajo de Proyecto Centinela\n```csv\nPrivado,Valor\nA,1\n```\n```latex\nx\n```')
        self.servicio.entradas.clear()
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=AssertionError('Reejecución')):
            estado = enviar('Estado del espacio de trabajo de Proyecto Centinela').json()
            self.assertIn('estructura de la tabla', estado['respuesta'])
            self.assertIn('pendiente', estado['respuesta'])
            self.assertFalse(self.servicio.entradas)
            respuesta = enviar('Plan revisado para ' + proyecto).json()['respuesta']
            self.assertIn('estructura de la tabla', respuesta)
            self.assertEqual(len(self.servicio.entradas), 3)
            for entrada in self.servicio.entradas:
                evidencia = json.loads(entrada['experiencias_reportadas'])['revision_del_espacio']
                self.assertIn('pendiente', evidencia)
                self.assertNotIn('Privado', evidencia)
                self.assertNotIn('Fórmula presentada', evidencia)

    def test_recuperacion_automatica_solo_de_revisiones_autorizadas_y_vigentes(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        ruta = Path(carpeta) / 'espacios.sqlite3'
        def enviar(texto, proyecto='Proyecto Centinela', **campos):
            return self.chat.post('/chat', headers=self.headers, json=dict(texto=texto, espacio_proyecto=proyecto, **campos))
        revisar = espacio_chat.revisar_bloque
        def interrumpir(formato, fuente):
            if formato == 'latex':
                raise InterruptedError()
            return revisar(formato, fuente)
        def iniciar(proyecto, recuperar, formula):
            with patch.object(espacio_chat, 'revisar_bloque', side_effect=interrumpir):
                with self.assertRaises(InterruptedError):
                    enviar('Espacio de trabajo\n```csv\nA,B\n1,2\n```\n```latex\n'+formula+'\n```', proyecto,
                           espacio_envio=str(uuid.uuid4()), espacio_recuperacion=recuperar)
            return enviar('Estado del espacio de trabajo', proyecto).json()['revision_espacio']
        espacio_chat.recuperar_espacios(ruta)
        self.assertFalse(ruta.exists())
        pendiente = iniciar('Proyecto Centinela', True, 'a')
        self.assertTrue(pendiente['recuperacion_automatica'])
        iniciar('Estrella Azul', True, 'b')
        iniciar('Estrella Azul', False, 'c')
        with patch.object(espacio_chat, 'revisar_bloque', wraps=revisar) as lector:
            espacio_chat.recuperar_espacios(ruta)
            espacio_chat.recuperar_espacios(ruta)
            lector.assert_called_once_with('latex', 'a\n')
        self.assertEqual(enviar('Estado del espacio de trabajo', 'Estrella Azul').json()['revision_espacio']['bloque'], 2)
        pendiente = iniciar('Proyecto Centinela', True, 'd')
        self.assertEqual(enviar('Desactivar recuperación '+pendiente['id']).status_code, 200)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=AssertionError('Retirada')):
            espacio_chat.recuperar_espacios(ruta)
        self.assertNotIn('recuperacion_automatica', enviar('Estado del espacio de trabajo').json()['revision_espacio'])

    def test_registro_ocupado_al_retomar_una_revision_autorizada(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        ruta = Path(carpeta) / 'espacios.sqlite3'
        envio = str(uuid.uuid4())
        campos = {'espacio_proyecto': 'Proyecto Centinela'}
        revisar = espacio_chat.revisar_bloque
        def interrumpir(formato, fuente):
            if formato == 'latex':
                raise InterruptedError()
            return revisar(formato, fuente)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=interrumpir):
            with self.assertRaises(InterruptedError):
                self.chat.post('/chat', headers=self.headers, json={
                    **campos, 'texto': 'Espacio de trabajo\n```csv\nA,B\n1,2\n```\n```latex\n1=1\n```',
                    'espacio_envio': envio, 'espacio_recuperacion': True})

        conectar = sqlite3.connect
        def conexion_rapida(destino, *args, **kwargs):
            if destino == ruta:
                kwargs['timeout'] = 0
            return conectar(destino, *args, **kwargs)
        with conectar(ruta) as escritor, patch.object(sqlite3, 'connect', side_effect=conexion_rapida):
            escritor.execute('BEGIN IMMEDIATE')
            with self.subTest('chat ocupado'):
                cliente = TestClient(self.aura.app, raise_server_exceptions=False)
                try:
                    respuesta = cliente.post('/chat', headers=self.headers, json={
                        **campos, 'texto': 'Retomar revisión ' + envio})
                finally:
                    cliente.close()
                self.assertEqual(respuesta.status_code, 503)
                self.assertIn('Retry-After', respuesta.headers)
            persistir = espacio_chat.espacio_persistente
            def liberar_al_vencer_la_espera(*args, **kwargs):
                try:
                    return persistir(*args, **kwargs)
                except sqlite3.OperationalError:
                    escritor.rollback()
                    raise
            with patch.object(espacio_chat, 'espacio_persistente', side_effect=liberar_al_vencer_la_espera), \
                 patch.object(espacio_chat, 'revisar_bloque', wraps=revisar) as lector:
                espacio_chat.recuperar_espacios(ruta)
                lector.assert_called_once_with('latex', '1=1\n')
            self.assertEqual(escritor.execute('SELECT count(*) FROM recuperaciones').fetchone()[0], 0)
            resultados, = escritor.execute('SELECT resultados FROM revisiones WHERE envio=?', (envio,)).fetchone()
            self.assertEqual([r['estado'] for r in json.loads(resultados)],
                             ['estructura_comprobada', 'igualdad_comprobada'])

    def test_reintento_pendiente_exige_revision_vigente(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))

        def enviar(envio, texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', 'espacio_envio': envio})

        primero, pendiente, ultimo = (str(uuid.uuid4()) for _ in range(3))
        completo = 'Espacio de trabajo\n```latex\n1+1=2\n```'
        dos_bloques = completo + '\n```python\nx = 3\n```'
        original = enviar(primero, completo).json()
        def interrumpir(_):
            raise InterruptedError()

        with patch.dict(espacio_chat.HERRAMIENTAS, python=interrumpir):
            with self.assertRaises(InterruptedError):
                enviar(pendiente, dos_bloques)
        enviar(ultimo, completo).raise_for_status()
        with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as lector:
            self.assertEqual(enviar(pendiente, dos_bloques).status_code, 409)
            self.assertEqual(enviar(primero, completo).json(), original)
            lector.assert_not_called()

    def test_recuperacion_se_detiene_si_falta_evidencia(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        ruta = Path(carpeta) / 'espacios.sqlite3'
        def enviar(texto, **campos):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', **campos}).json()
        envio = str(uuid.uuid4())
        texto = 'Espacio de trabajo\n```csv\nA,B\n1,2\n```\n```python\nx = 3\n```\n```latex\nx^2\n```'
        campos = dict(espacio_envio=envio, espacio_recuperacion=True)
        def interrumpir(_):
            raise InterruptedError()
        with patch.dict(espacio_chat.HERRAMIENTAS, python=interrumpir):
            with self.assertRaises(InterruptedError):
                enviar(texto, **campos)
        inconcluso = {'tipo':'codigo', 'estado':'sin_verificar', 'detalle':'Compilador sin respuesta.'}
        with patch.dict(espacio_chat.HERRAMIENTAS, python=lambda _: inconcluso), patch.object(
                espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as verificar:
            espacio_chat.recuperar_espacios(ruta)
            espacio_chat.recuperar_espacios(ruta)
            parcial = enviar(texto, **campos)
            self.assertEqual([r['estado'] for r in parcial['espacio']], ['estructura_comprobada', 'sin_verificar'])
            decision = parcial['revision_espacio']
            verificar.assert_called_once_with('python', 'x = 3\n')
        self.assertEqual((decision['id'], decision['accion'], decision['bloque']), (envio, 'retomar', 3))
        estado = enviar('Estado del espacio de trabajo')
        self.assertEqual(estado['revision_espacio']['bloques_sin_verificar'], [2])
        self.assertNotIn('recuperacion_automatica', estado['revision_espacio'])
        with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as verificar:
            final = enviar('Retomar revisión ' + envio)
            verificar.assert_called_once_with('latex', 'x^2\n')
        self.assertEqual([r['estado'] for r in final['espacio']],
                         ['estructura_comprobada', 'sin_verificar', 'presentada'])

    def test_retomar_se_detiene_ante_otro_bloque_inconcluso(self):
        import espacio_chat
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto, **campos):
            respuesta = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', **campos})
            respuesta.raise_for_status()
            return respuesta.json()

        plan = 'Espacio de trabajo\n```python\nx = 1\n```\n```python\ny = 2\n```\n```latex\n1=1\n```'
        fallo = {'tipo': 'codigo', 'estado': 'sin_verificar', 'detalle': 'Tiempo agotado.'}
        with patch.dict(espacio_chat.HERRAMIENTAS, python=lambda _: fallo):
            parcial = enviar(plan, espacio_recuperacion=True, espacio_envio=str(uuid.uuid4()))
            origen = parcial['revision_espacio']['id']
            orden = 'Retomar revisión ' + origen
            with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as lector:
                segunda = enviar(orden + ' desde el bloque 2')
                self.assertEqual(segunda['revision_espacio'].get('bloque'), 3)
                lector.assert_called_once_with('python', 'y = 2\n')
                repetida = self.chat.post('/chat', headers=self.headers, json={
                    'texto': orden + ' desde el bloque 2', 'espacio_proyecto': 'Proyecto Centinela'})
                self.assertEqual(repetida.status_code, 409)
                lector.assert_called_once_with('python', 'y = 2\n')
            final = enviar(orden + ' desde el bloque 3')
        self.assertEqual([r['estado'] for r in final['espacio']],
                         ['sin_verificar', 'sin_verificar', 'igualdad_comprobada'])

    def test_decision_de_continuidad_vinculada_a_la_revision(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers,
                                  json={'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})
        def estado():
            return enviar('Estado del espacio de trabajo').json()['revision_espacio']
        revisar = espacio_chat.revisar_bloque
        def interrumpir(formato, fuente):
            if formato == 'latex':
                raise InterruptedError()
            return revisar(formato, fuente)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=interrumpir):
            with self.assertRaises(InterruptedError):
                enviar('Espacio de trabajo\n```python\nx = (\n```\n```latex\nx^2\n```')
        decision = estado()
        self.assertEqual((decision['accion'], decision['bloque']), ('retomar', 2))
        orden = 'Retomar revisión ' + decision['id']
        with patch.object(espacio_chat, 'revisar_bloque', wraps=revisar) as herramienta:
            self.assertEqual(len(enviar(orden).json()['espacio']), 2)
            siguiente = estado()
            self.assertEqual((siguiente['accion'], siguiente['bloque']), ('corregir', 1))
            self.assertEqual(enviar(orden).status_code, 200)
            herramienta.assert_called_once()
        enviar('Espacio de trabajo\n```latex\ny^2\n```')
        self.assertNotIn('accion', estado())
        self.assertEqual(enviar(orden).status_code, 409)

    def test_espacio_retoma_desde_el_primer_bloque_pendiente(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')))
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        self.aura.inicializar_agente()
        proyecto = 'Proyecto Centinela'
        with self.aura.agente_db() as db:
            mision = self.aura._guardar_mision_agente(db, 'Ensayo', {
                'proyecto': proyecto, 'plan': {}, 'auditoria': {}})
        def enviar(texto, nombre=proyecto, mid=mision):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': nombre, 'espacio_mision': mid})
        original = espacio_chat.revisar_bloque
        def interrumpir(formato, texto):
            if formato == 'latex':
                raise InterruptedError('Interrupción simulada')
            return original(formato, texto)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=interrumpir):
            with self.assertRaises(InterruptedError):
                enviar('Espacio de trabajo\n```csv\nA,B\n1,2\n```\n```latex\nx^2\n```')
        with patch.object(espacio_chat, 'revisar_bloque', wraps=original) as revisar:
            self.assertEqual(enviar('Retomar espacio de trabajo', 'Estrella Azul').status_code, 404)
            self.assertFalse(enviar('Retomar espacio de trabajo', mid=None).json().get('espacio'))
            resultado = enviar('Retomar espacio de trabajo').json()
            self.assertEqual([r['tipo'] for r in resultado['espacio']], ['tabla', 'formula'])
            self.assertEqual(enviar('Retomar espacio de trabajo').json(), resultado)
            self.assertEqual([c.args[0] for c in revisar.call_args_list], ['latex'])

    def test_corregir_solo_un_bloque_conserva_criterios_y_evidencia(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        def enviar(texto, proyecto='Proyecto Centinela'):
            return self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})
        inicial = enviar('Espacio de trabajo\n```python\nx=1\n```\n```csv\nA,B\n1,2\n```\n'
                         '```criterios-tabla\n{"filas":2}\n```').json()
        base = inicial['revision_espacio']['id']
        texto = f'Corregir bloque 2 de {base}\nA,B\n1,2\n2,3'
        with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as herramienta:
            self.assertEqual(enviar(texto, 'Estrella Azul').status_code, 409)
            corregido = enviar(texto).json()
            self.assertEqual(corregido['espacio'][0], inicial['espacio'][0])
            self.assertEqual(corregido['espacio'][1]['estado'], 'criterios_cumplidos')
            self.assertEqual(enviar(texto).json(), corregido)
            self.assertEqual(enviar(texto + '\n9,8').status_code, 409)
            self.assertEqual(enviar('Retomar espacio de trabajo').json(), corregido)
            herramienta.assert_called_once_with('csv', 'A,B\n1,2\n2,3', {'filas':2})

    def test_chat_reintenta_una_verificacion_local_inconclusa(self):
        from unittest.mock import Mock
        import espacio_chat
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'}).json()
        entrada = 'Espacio de trabajo\n```python\nx = 1\n```\n```latex\nx^2\n```'
        fallo = {'tipo': 'codigo', 'estado': 'sin_verificar', 'detalle': 'Tiempo agotado.'}
        correcto = espacio_chat.revisar_python('x = 2\n')
        self.servicio.entradas.clear()
        for segundo in (fallo, correcto):
            with self.subTest(estado=segundo['estado']), patch.dict(espacio_chat.HERRAMIENTAS,
                    python=Mock(side_effect=[fallo, segundo])):
                revision = enviar(entrada)
                bloque = revision['espacio'][0]
                self.assertEqual(espacio_chat.HERRAMIENTAS['python'].call_count, 2)
                self.assertEqual(bloque['estado'], segundo['estado'])
                self.assertEqual([i['motivo'] for i in bloque['intentos_previos']], ['sin_verificar'])
                plan = enviar('Plan revisado del espacio de trabajo' if segundo is fallo else 'Estado del espacio de trabajo')
                if segundo is fallo:
                    self.assertEqual(plan['revision_espacio']['bloques_sin_verificar'], [1])
                    self.assertNotIn('La revisión local terminó', plan['respuesta'])
                else:
                    self.assertNotIn('bloques_sin_verificar', plan['revision_espacio'])
                    self.assertIn('reintento', plan['respuesta'])
                    self.assertNotIn('cambiar de lector', plan['respuesta'])
                entrada = entrada.replace('x = 1', 'x = 2')
        self.assertFalse(self.servicio.entradas)

    def test_recuperacion_de_respuesta_incompleta_del_compilador(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        for salida in (b'null', b'{}', b'{"estado":"error_sintaxis"}', b'{"estado":"pendiente"}'):
            with self.subTest(salida=salida), patch('verificacion_codigo.subprocess.run',
                    return_value=SimpleNamespace(stdout=salida)) as compilador:
                respuesta = self.chat.post('/chat', headers=self.headers, json={
                    'texto': 'Espacio de trabajo\n```python\nx = 1\n```\n```latex\nx\n```',
                    'espacio_proyecto': 'Proyecto Centinela', 'espacio_recuperacion': True,
                    'espacio_envio': str(uuid.uuid4())})
                respuesta.raise_for_status()
                parcial = respuesta.json()
                self.assertEqual(compilador.call_count, 2)
                self.assertEqual(parcial['espacio'][0]['verificacion_codigo'],
                                 {'estado': 'sin_verificar', 'ejecutado': False})
                self.assertEqual(parcial['revision_espacio']['bloque'], 2)

    def test_reintento_expreso_de_un_bloque_inconcluso_conserva_los_demas(self):
        import espacio_chat
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto, **campos):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', **campos})

        fuente = 'x = 1'
        texto = f'Espacio de trabajo\n```csv\nA,B\n1,2\n```\n```python\n{fuente}\n```'
        for usar_guardado in (False, True):
            with self.subTest(usar_guardado=usar_guardado):
                with patch.dict(espacio_chat.HERRAMIENTAS, python=lambda _: {
                        'tipo': 'codigo', 'estado': 'sin_verificar', 'detalle': 'Tiempo agotado.'}):
                    inicial = enviar(texto, espacio_envio=str(uuid.uuid4())).json()
                origen = inicial['revision_espacio']['id']
                guardada = inicial['espacio'][1]['fuente']
                self.assertEqual(guardada, fuente + '\n')
                reintento = f'Reintentar bloque 2 de {origen}'
                orden = reintento if usar_guardado else f'Corregir bloque 2 de {origen}\n{guardada}'
                self.assertIn(reintento, enviar('Estado del espacio de trabajo').json()['respuesta'])
                self.assertEqual(enviar(reintento + '\notro = 2').status_code, 422)
                self.assertEqual(enviar(f'Reintentar bloque 1 de {origen}').status_code, 409)
                with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as lector:
                    estado = enviar('Estado del espacio de trabajo').json()['revision_espacio']
                    self.assertEqual((estado.get('accion'), estado.get('bloque')), ('corregir', 2))
                    lector.assert_not_called()
                    respuesta = enviar(orden)
                    respuesta.raise_for_status()
                    final = respuesta.json()
                    self.assertEqual(final['espacio'][0], inicial['espacio'][0])
                    self.assertEqual(final['espacio'][1]['estado'], 'compila')
                    self.assertNotEqual(final['revision_espacio']['id'], origen)
                    self.assertEqual(enviar(orden).json(), final)
                    lector.assert_called_once_with('python', guardada)

    def test_relectura_conjunta_recalcula_pendientes(self):
        import espacio_chat
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto, proyecto='Proyecto Centinela'):
            return self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})
        entrada = ('Espacio de trabajo\n```json\nA,B\n1,2\n```\n```criterios-tabla\n{"filas":2}\n```\n'
                   '```latex\nx^2\n```\n```json\n{"A":1}\n{"A":2}\n```')
        inicial = enviar(entrada).json()
        id_base = inicial['revision_espacio']['id']
        self.servicio.entradas.clear()
        plan = enviar('Plan revisado del espacio de trabajo').json()
        self.assertEqual(plan['revision_espacio']['bloques_relectura'], [1, 3])
        orden = 'Aplicar lectores propuestos de ' + id_base
        self.assertEqual(enviar(orden, 'Estrella Azul').status_code, 409)
        verificar = espacio_chat.revisar_bloque
        def interrumpir(formato, *args):
            if formato == 'jsonl':
                raise RuntimeError('Interrupción simulada')
            return verificar(formato, *args)
        with patch.object(espacio_chat, 'revisar_bloque', side_effect=interrumpir):
            with self.assertRaisesRegex(RuntimeError, 'Interrupción simulada'):
                enviar(orden)
        self.assertEqual(enviar('Retomar espacio de trabajo').json(), inicial)
        with patch.object(espacio_chat, 'revisar_bloque', wraps=verificar) as lector:
            resultado = enviar(orden).json()
            self.assertEqual(enviar(orden).json(), resultado)
            self.assertEqual([c.args[0] for c in lector.call_args_list], ['csv', 'jsonl'])
        self.assertEqual(resultado['espacio'][1], inicial['espacio'][1])
        self.assertEqual(resultado['espacio'][0]['estado'], 'criterios_incumplidos')
        siguiente = enviar('Plan revisado del espacio de trabajo').json()
        self.assertEqual(siguiente['revision_espacio']['bloque'], 1)
        self.assertNotIn('bloques_relectura', siguiente['revision_espacio'])
        self.assertFalse(self.servicio.entradas)
        enviar('Espacio de trabajo\n```latex\ny\n```')
        self.assertEqual(enviar(orden).status_code, 409)

    def test_reseleccion_de_lector_sobre_fuente_guardada(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto, proyecto='Proyecto Centinela'):
            return self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})
        inicial = enviar('Espacio de trabajo\n```json\nA,B\n1,2\n```\n'
                         '```criterios-tabla\n{"filas":2}\n```\n```latex\nx^2\n```').json()
        orden = 'Detectar formato del bloque 1 de ' + inicial['revision_espacio']['id']
        self.assertEqual(inicial['espacio'][0]['estado'], 'requiere_revision')
        self.assertEqual(enviar(orden, 'Estrella Azul').status_code, 409)
        nueva = enviar(orden).json()
        tabla = nueva['espacio'][0]
        self.assertEqual((tabla['herramienta'], tabla['estado']), ('csv', 'criterios_incumplidos'))
        self.assertEqual(tabla['filas'], [['1', '2']])
        self.assertEqual(nueva['espacio'][1], inicial['espacio'][1])
        self.assertEqual(enviar(orden).json(), nueva)
        self.assertEqual(tabla['fuente'], 'A,B\n1,2\n')
        with patch.object(self.aura.ai_client.chat.completions, 'create', side_effect=AssertionError('Modelo')):
            plan = enviar('Plan revisado del espacio de trabajo').json()
        self.assertIn('Filas observadas: 1 de 2', plan['respuesta'])
        self.assertIn('filas faltantes (1)', plan['respuesta'])
        self.assertEqual(plan['revision_espacio']['bloque'], 1)
        self.assertEqual(enviar('Retomar espacio de trabajo').json(), nueva)
        self.assertEqual(enviar(orden.replace('bloque 1', 'bloque 2')).status_code, 409)
        corregir = 'Corregir bloque 1 de ' + nueva['revision_espacio']['id']
        final = enviar(corregir + '\nA,B\n1,2\n3,4').json()
        self.assertEqual(final['espacio'][0]['estado'], 'criterios_cumplidos')
        self.assertNotIn('filas faltantes', enviar('Estado del espacio de trabajo').json()['respuesta'])

    def test_chat_cambia_lector_segun_diagnostico(self):
        def revisar(formato, contenido):
            texto = ('Espacio de trabajo\n```' + formato + '\n' + contenido +
                     '\n```\n```criterios-tabla\n{"columnas":["Serie"],"filas":2}\n```')
            return self.chat.post('/chat', headers=self.headers, json={'texto':texto}).json()['espacio'][0]
        registros = '{"Serie":"A"}\n{"Serie":"B"}'
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            resultado = revisar('', registros)
            self.assertEqual((resultado['herramienta'], resultado['estado']), ('jsonl', 'criterios_cumplidos'))
            self.assertEqual([i['herramienta'] for i in resultado['intentos_previos']], ['json'])
            self.assertEqual(revisar('json', registros)['estado'], 'requiere_revision')
            fallo = revisar('', registros + '\n{"Serie":')
            self.assertIn('línea 3', fallo['detalle'])
            self.assertNotIn('filas', fallo)
            tabla = revisar('', '|Serie|Zona|\n|:---|---:|\n|A|N\\|E|\n|B|S|')
            self.assertEqual(tabla['filas'][0], ['A', 'N|E'])
            self.assertEqual(tabla['estado'], 'criterios_cumplidos')
            modelo.assert_not_called()

    def test_registro_json_individual_en_el_espacio(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto):
            r = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})
            r.raise_for_status()
            return r.json()

        registro = '{\n  "Serie": "001",\n  "Medida": 0.12500\n}'
        def revisar(etiqueta):
            return enviar(f'Espacio de trabajo\n```{etiqueta}\n{registro}\n```\n'
                          '```criterios-tabla\n{"columnas":["Serie","Medida"],"filas":1}\n```')

        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            directo = revisar('')['espacio'][0]
            self.assertEqual(directo['estado'], 'criterios_cumplidos')
            self.assertEqual(directo['herramienta'], 'json')
            self.assertEqual(directo['filas'], [['001', '0.12500']])
            inicial = revisar('csv')
            self.assertEqual(inicial['espacio'][0]['lector_sugerido'], 'json')
            corregida = enviar('Detectar formato del bloque 1 de ' + inicial['revision_espacio']['id'])
            self.assertEqual(corregida['espacio'][0], directo)
            self.assertEqual(enviar('Retomar revisión ' + corregida['revision_espacio']['id']), corregida)
            modelo.assert_not_called()

    def test_espacio_diagnostica_unicode_incompleto_y_conserva_pares_validos(self):
        from espacio_chat import leer_criterios

        for formato, fuente, lugar in (
                ('json', r'[{"\ud800":"A"}]', 'cabecera'),
                ('jsonl', r'{"zona":"N"}' + '\n' + r'{"zona":{"valor":"\udfff"}}', 'fila de datos 2')):
            with self.subTest(formato=formato):
                r = self.chat.post('/chat', headers=self.headers, json={
                    'texto': f'Espacio de trabajo\n```{formato}\n{fuente}\n```'})
                r.raise_for_status()
                bloque = r.json()['espacio'][0]
                self.assertEqual(bloque['estado'], 'requiere_revision')
                self.assertIn(lugar, bloque['detalle'].lower())
                self.assertNotIn('filas', bloque)
        with self.assertRaisesRegex(ValueError, 'Unicode'):
            leer_criterios(r'{"columnas":["\ud800"]}')

        fuente = r'[{"zona":"\ud83d\udce6"}]'
        r = self.chat.post('/chat', headers=self.headers, json={
            'texto': 'Espacio de trabajo\n```json\n' + fuente + '\n```'})
        r.raise_for_status()
        self.assertEqual(r.json()['espacio'][0]['filas'], [['📦']])

    def test_tablas_json_conservan_precision_y_rechazan_constantes_invalidas(self):
        def revisar(formato, registro):
            contenido = '[' + registro + ']' if formato == 'json' else registro
            texto = f'Espacio de trabajo\n```{formato}\n{contenido}\n```'
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
            r.raise_for_status()
            return r.json()['espacio'][0]

        for formato in ('json', 'jsonl'):
            with self.subTest(formato=formato):
                registro = '{"medida":0.12345678901234567890,"serie":[1e400,"1e400",{"cero":-0}]}'
                tabla = revisar(formato, registro)
                self.assertEqual(tabla['estado'], 'estructura_comprobada')
                self.assertEqual(tabla['filas'][0], ['0.12345678901234567890', '[1e400, "1e400", {"cero": -0}]'])
                for constante in ('NaN', 'Infinity', '-Infinity'):
                    fallo = revisar(formato, '{"valor":' + constante + '}')
                    self.assertEqual(fallo['estado'], 'requiere_revision')
                    self.assertNotIn('filas', fallo)
                    if formato == 'jsonl':
                        self.assertIn('línea 1', fallo['detalle'])

    def test_csv_conserva_texto_literal_al_retomar(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        def enviar(texto):
            respuesta = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})
            respuesta.raise_for_status()
            return respuesta.json()

        casos = [
            ("Serie,Valor\nA,'001'\nB,'002'", [["A", "'001'"], ["B", "'002'"]]),
            ("Serie; Valor\nA; 001\nB;  002", [["A", " 001"], ["B", "  002"]]),
            ("Serie,Valor\nA,'uno,dos'\nB,tres", [["A", "uno,dos"], ["B", "tres"]]),
        ]
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            for fuente, filas in casos:
                with self.subTest(fuente=fuente):
                    inicial = enviar('Espacio de trabajo\n```csv\n' + fuente + '\n```')
                    self.assertEqual(inicial['espacio'][0]['filas'], filas)
                    recibo = inicial['revision_espacio']['id']
                    self.assertEqual(enviar('Retomar revisión ' + recibo)['espacio'], inicial['espacio'])
            modelo.assert_not_called()

    def test_corrige_fila_csv_cuando_falla_la_deteccion_del_separador(self):
        def enviar(texto, **campos):
            respuesta = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela', **campos})
            respuesta.raise_for_status()
            return respuesta.json()

        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            for separador in (',', ';'):
                with self.subTest(separador=separador):
                    fuente = ('Serie|Valor\nA|1\nB|2|3').replace('|', separador)
                    revision = enviar(f'Espacio de trabajo\n```csv\n{fuente}\n```',
                                      espacio_envio=str(uuid.uuid4()))
                    bloque = revision['espacio'][0]
                    self.assertEqual(bloque['estado'], 'requiere_revision')
                    self.assertIn('Fila de datos 2: se esperaban 2 columnas y se leyeron 3', bloque['detalle'])
                    self.assertNotIn('filas', bloque)
                    recibo = revision['revision_espacio']['id']
                    self.assertEqual(bloque.get('fuente'), fuente + '\n')
                    retomada = enviar('Retomar revisión ' + recibo)['espacio'][0]
                    self.assertEqual(retomada['fuente'], bloque['fuente'])
                    corregida = enviar(f'Corregir bloque 1 de {recibo}\n' + retomada['fuente'].rsplit(separador, 1)[0])
                    self.assertEqual(corregida['espacio'][0]['filas'], [['A', '1'], ['B', '2']])
            modelo.assert_not_called()

    def test_tsv_respeta_columnas_y_detecta_filas_incompletas(self):
        def revisar(ultima):
            texto = ('Espacio de trabajo\n```tsv\nSerie\tZona, sector\tCantidad\n'
                     'A\tNorte, interior\t2\n' + ultima +
                     '\n```\n```criterios-tabla\n{"filas":2}\n```')
            respuesta = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
            respuesta.raise_for_status()
            return respuesta.json()['espacio'][0]

        incompleta = revisar('B\tSur, exterior')
        self.assertEqual(incompleta['estado'], 'requiere_revision')
        self.assertIn('Fila de datos 2', incompleta['detalle'])
        self.assertNotIn('filas', incompleta)
        self.assertNotIn('lector_sugerido', incompleta)
        completa = revisar('B\tSur, exterior\t')
        self.assertEqual(completa['estado'], 'criterios_cumplidos')
        self.assertEqual(completa['herramienta'], 'tsv')
        self.assertEqual(completa['cabeceras'], ['Serie', 'Zona, sector', 'Cantidad'])
        self.assertEqual(completa['filas'][1], ['B', 'Sur, exterior', ''])

    def test_tabla_pegada_en_chat_conserva_celdas_al_retomar(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        fuente = 'Serie\tValor\nA\t1\nB\t'
        proyecto = 'Proyecto Centinela'
        for cabecera, campos in [('Espacio de trabajo', {}), ('Espacio de trabajo', {'espacio_proyecto': proyecto}),
                                 ('Espacio de trabajo de ' + proyecto, {})]:
            with self.subTest(cabecera=cabecera, campos=campos):
                pedido = {'texto': cabecera + '\n' + fuente, **campos}
                if campos or cabecera.endswith(proyecto):
                    pedido['espacio_envio'] = str(uuid.uuid4())
                def enviar(datos):
                    return self.chat.post('/chat', headers=self.headers, json=datos)
                inicial = enviar(pedido).json()
                self.assertEqual(inicial['espacio'][0].get('filas'), [['A', '1'], ['B', '']])
                if 'espacio_envio' in pedido:
                    retomada = enviar({'texto': 'Retomar espacio de trabajo de ' + proyecto})
                    self.assertEqual(retomada.json(), inicial)
                    self.assertEqual(enviar({**pedido, 'texto': pedido['texto'].rstrip()}).status_code, 409)

    def test_corregir_tsv_conserva_la_ultima_celda_vacia(self):
        def enviar(texto):
            respuesta = self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})
            respuesta.raise_for_status()
            return respuesta.json()

        fuente = 'Serie\tCantidad\nA'
        inicial = enviar(f'Espacio de trabajo\n```tsv\n{fuente}\n```')
        self.assertEqual(inicial['espacio'][0]['estado'], 'requiere_revision')
        orden = 'Corregir bloque 1 de ' + inicial['revision_espacio']['id'] + '\n' + fuente + '\t'
        corregida = enviar(orden)
        self.assertEqual(corregida['espacio'][0].get('filas'), [['A', '']])
        self.assertEqual(enviar(orden), corregida)
        self.assertEqual(enviar('Retomar espacio de trabajo'), corregida)

    def test_retomar_rechaza_resultados_guardados_incompletos(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        inicial = enviar('Espacio de trabajo\n```csv\nA,B\n1,2\n```').json()
        envio = inicial['revision_espacio']['id']
        import espacio_chat
        with sqlite3.connect(Path(carpeta) / 'espacios.sqlite3') as db, \
             patch.object(espacio_chat, 'revisar_bloque') as lector:
            for guardado in ('{}', '[', '[{"tipo":"tabla"}]', '[null, null]'):
                db.execute('UPDATE revisiones SET resultados=? WHERE envio=?', (guardado, envio))
                db.commit()
                estado = enviar('Estado del espacio de trabajo').json()
                self.assertNotIn('revision_espacio', estado)
                self.assertEqual(enviar('Retomar espacio de trabajo').status_code, 409)
                self.assertEqual(enviar(f'Corregir bloque 1 de {envio}\nA,B\n1,3').status_code, 409)
                registrado, = db.execute('SELECT resultados FROM revisiones WHERE envio=?', (envio,)).fetchone()
                self.assertEqual(registrado, guardado)
            lector.assert_not_called()

    def test_retomar_tabla_sin_criterios_contrasta_la_fuente(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        self.enterContext(patch.object(self.aura, 'ai_client', None))

        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        inicial = enviar('Espacio de trabajo\n```csv\nSerie,Valor\nA,3\n```').json()
        tabla, = inicial['espacio']
        with sqlite3.connect(Path(carpeta) / 'espacios.sqlite3') as db:
            for cambios, codigo in (({'detalle': 'Tres filas.'}, 200), ({'filas': [['A', '8']]}, 409),
                                    ({'comprobaciones': {'filas': True}}, 409)):
                with self.subTest(cambios=cambios):
                    db.execute('UPDATE revisiones SET resultados=?', (json.dumps([{**tabla, **cambios}]),))
                    db.commit()
                    respuesta = enviar('Retomar espacio de trabajo')
                    self.assertEqual(respuesta.status_code, codigo)
                    if codigo == 200:
                        self.assertEqual(respuesta.json(), inicial)

    def test_retomar_python_contrasta_el_diagnostico_con_el_bloque(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))

        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        inicial = enviar('Espacio de trabajo\n```py\nvalor = 3\n```').json()
        valido, = inicial['espacio']
        envio = inicial['revision_espacio']['id']
        self.assertEqual(valido['estado'], 'compila')
        with sqlite3.connect(Path(carpeta) / 'espacios.sqlite3') as db, \
             patch('espacio_chat.comprobar_compilacion') as compilador:
            self.assertEqual(enviar('Retomar espacio de trabajo').json(), inicial)
            db.execute('UPDATE revisiones SET resultados=? WHERE envio=?',
                       (json.dumps([{**valido, 'detalle': 'Programa ejecutado con éxito.'}]), envio))
            db.commit()
            self.assertEqual(enviar('Retomar espacio de trabajo').json(), inicial)
            for campo, valor in (
                ('verificacion_codigo', None),
                ('verificacion_codigo', {'estado': 'sin_verificar', 'ejecutado': False}),
                ('verificacion_codigo', {'estado': 'compila', 'ejecutado': True}),
                ('fuente', 'otro = 3'),
                ('tipo', 'formula'),
                ('estado', 'estructura_comprobada'),
                ('estado', 'error_sintaxis'),
            ):
                with self.subTest(campo=campo, valor=valor):
                    db.execute('UPDATE revisiones SET resultados=? WHERE envio=?',
                               (json.dumps([{**valido, campo: valor}]), envio))
                    db.commit()
                    self.assertEqual(enviar('Retomar espacio de trabajo').status_code, 409)
                    self.assertNotIn('revision_espacio', enviar('Estado del espacio de trabajo').json())
            compilador.assert_not_called()

    def test_retomar_tabla_contrasta_las_celdas_y_el_veredicto(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))

        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        original = enviar('Espacio de trabajo\n```csv\nSerie,Valor\nA,3\n```\n'
                          '```criterios-tabla\n{"filas":2}\n```').json()
        envio = original['revision_espacio']['id']
        self.assertEqual(enviar('Retomar espacio de trabajo').json(), original)
        with sqlite3.connect(Path(carpeta) / 'espacios.sqlite3') as db:
            datos, = db.execute('SELECT resultados FROM revisiones WHERE envio=?', (envio,)).fetchone()
            tabla, = json.loads(datos)
            db.execute('UPDATE revisiones SET resultados=? WHERE envio=?',
                       (json.dumps([{**tabla, 'detalle': 'Cumple todos los criterios.'}]), envio))
            db.commit()
            self.assertEqual(enviar('Retomar espacio de trabajo').json(), original)
            for cambio in (
                {'estado': 'criterios_cumplidos', 'comprobaciones': {'filas': True}},
                {'estado': 'estructura_comprobada'},
                {'comprobaciones': {'filas': 0}},
                {'filas': [['B', '3']]},
                {'cabeceras': ['Serie', 'Precio']},
                {'herramienta': 'python'},
            ):
                with self.subTest(cambio=cambio):
                    db.execute('UPDATE revisiones SET resultados=? WHERE envio=?',
                               (json.dumps([{**tabla, **cambio}]), envio))
                    db.commit()
                    self.assertEqual(enviar('Retomar espacio de trabajo').status_code, 409)
                    self.assertNotIn('revision_espacio', enviar('Estado del espacio de trabajo').json())

    def test_diagrama_guardado_debe_corresponder_a_su_fuente(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))

        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        inicial = enviar('Espacio de trabajo\n```dependencias\nPreparar -> Revisar\n```').json()
        envio = inicial['revision_espacio']['id']
        valido, = inicial['espacio']
        self.assertEqual(enviar('Retomar espacio de trabajo').json(), inicial)
        with sqlite3.connect(Path(carpeta) / 'espacios.sqlite3') as db:
            for cambio in ({'etapas': []}, {'dependencias': {'Preparar': [], 'Revisar': []},
                                            'etapas': [['Preparar', 'Revisar']]}):
                with self.subTest(cambio=cambio):
                    db.execute('UPDATE revisiones SET resultados=? WHERE envio=?',
                               (json.dumps([{**valido, **cambio}]), envio))
                    db.commit()
                    self.assertNotIn('revision_espacio', enviar('Estado del espacio de trabajo').json())
                    self.assertEqual(enviar('Retomar espacio de trabajo').status_code, 409)

    def test_recuperacion_comprueba_el_plan_antes_de_usar_lectores(self):
        import espacio_chat
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        ruta = Path(carpeta) / 'espacios.sqlite3'
        def enviar(texto, proyecto):
            return self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})

        proyectos = ('Proyecto Centinela', 'Estrella Azul')
        tabla = 'Espacio de trabajo\n```csv\nA,B\n1,2\n```'
        with sqlite3.connect(ruta) as db:
            for proyecto in proyectos:
                envio = enviar(tabla, proyecto).json()['revision_espacio']['id']
                db.execute("UPDATE revisiones SET resultados='[]' WHERE envio=?", (envio,))
                db.execute("INSERT INTO recuperaciones VALUES(?,?,?)", (proyecto, '', envio))
                db.commit()
            # El primer bloque es válido y el segundo tiene criterios ilegibles.
            plan = json.dumps([['csv', 'A,B\n1,2'], ['csv', 'A,B\n3,4', {'filas': True}]])
            db.execute('UPDATE revisiones SET plan=? WHERE proyecto=?', (plan, proyectos[0]))
            db.commit()
            with patch.object(espacio_chat, 'revisar_bloque', wraps=espacio_chat.revisar_bloque) as lector:
                espacio_chat.recuperar_espacios(ruta)
                self.assertEqual(lector.call_count, 1)
                self.assertEqual(enviar('Retomar espacio de trabajo', proyectos[0]).status_code, 409)
                self.assertNotIn('revision_espacio', enviar('Estado del espacio de trabajo', proyectos[0]).json())
                self.assertEqual(lector.call_count, 1)
            registros = dict(db.execute('SELECT proyecto,resultados FROM revisiones'))
            self.assertEqual(registros[proyectos[0]], '[]')
            self.assertEqual(json.loads(registros[proyectos[1]])[0]['estado'], 'estructura_comprobada')

    def test_criterios_de_tabla_por_chat_y_evidencia_guardada(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        modelo = self.enterContext(patch.object(self.aura.ai_client.chat.completions, 'create'))
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers,
                                  json={'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'})

        csv = 'Espacio de trabajo\n```csv\nSerie,Serie\nA,B\n```'
        reglas = '\n```criterios-tabla\n{"columnas":["Serie","Zona"],"filas":2}\n```'
        fallo = enviar(csv + reglas).json()['espacio'][0]
        self.assertEqual(fallo['estado'], 'criterios_incumplidos')
        self.assertEqual(fallo['comprobaciones'], {'columnas': False, 'filas': False})
        self.assertIn('Columnas ausentes: Zona', fallo['detalle'])
        self.assertIn('Cabeceras repetidas: Serie', fallo['detalle'])
        self.assertEqual(enviar('Retomar espacio de trabajo').json()['espacio'], [fallo])
        estado = enviar('Estado del espacio de trabajo').json()['respuesta']
        self.assertIn('Columnas obligatorias: requiere corrección', estado)
        self.assertNotIn('Serie', estado)
        self.assertIn('Ausentes: 1. Repetidas: 1.', estado)
        self.assertEqual(enviar(csv + reglas.replace('"filas":2', '"filas":true')).status_code, 422)
        corregida = 'Espacio de trabajo\n```\n[{"Serie":"A","Zona":"N"},{"Serie":"B","Zona":"S"}]\n```'
        tabla = enviar(corregida + reglas).json()['espacio'][0]
        self.assertEqual(tabla['estado'], 'criterios_cumplidos')
        self.assertEqual(tabla['herramienta'], 'json')
        self.assertIn('Cantidad de filas: cumple', enviar('Estado del espacio de trabajo').json()['respuesta'])
        for formato, datos, lector in [('csv', '"Serie",Zona\nA,N\nB,S', 'csv'),
                                       ('', '[{"Serie":"A","Zona":"N"},{"Serie":"B","Zona":"S"}]', 'json')]:
            with self.subTest(formato=lector):
                datos = datos.replace('A', 'A\ufeffZ')
                texto = f'Espacio de trabajo\n```{formato}\n\ufeff{datos}\n```'
                tabla = enviar(texto + reglas).json()['espacio'][0]
                self.assertEqual(tabla['estado'], 'criterios_cumplidos')
                self.assertEqual(tabla['herramienta'], lector)
                self.assertEqual(tabla['filas'][0][0], 'A\ufeffZ')
                estado = enviar('Estado del espacio de trabajo').json()['respuesta']
                self.assertIn('Columnas obligatorias: cumple', estado)
                self.assertIn('Cantidad de filas: cumple', estado)
        modelo.assert_not_called()

    def test_ejecucion_reconoce_una_igualdad_solo_tras_corregirla_y_autorizarla(self):
        proyecto = 'Proyecto Centinela'
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        tarea = self.aura.guardar_tarea(proyecto, 'Comprobar la medida')['id']
        def chat(texto):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})
            r.raise_for_status()
            return r.json()
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            espacio = chat(f'Espacio de trabajo\n```dependencias\n{tarea}\n```\n```latex\n1/2 = 1/3\n```')
            origen = espacio['revision_espacio']['id']
            eid = str(uuid.uuid4())
            r = self.chat.post('/autonomia/ejecuciones', headers=self.headers, json={
                'id_envio': eid, 'proyecto': proyecto, 'modo': 'continuo', 'confirmar': True,
                'diagrama': {'revision': origen, 'bloque': 1},
                'afirmaciones': [{'tarea_id': tarea, 'estado_afirmado': 'pendiente', 'bloque_evidencia': 2}]})
            r.raise_for_status()
            motor = self.aura.ejecuciones
            bloqueo = motor.obtener(eid)
            self.assertEqual(bloqueo['estado'], 'bloqueada')
            self.assertEqual(bloqueo['evidencias'][0]['resultado_bloque'], 'requiere_revision')
            nueva = chat(f'Corregir bloque 2 de {origen}\n1/2 = 0.5')['revision_espacio']['id']
            propuesta = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)
            self.assertEqual(propuesta['estado'], 'bloqueada')
            self.assertEqual(propuesta['comprobacion_actual'].get('revision_propuesta'), nueva)
            vinculada = motor.renovar_revision(eid, bloqueo['revision'], nueva, True)
            motor.control(eid, 'reanudar', vinculada['revision'])
            motor.continuar(eid)
            final = motor.obtener(eid)
            self.assertEqual(final['estado'], 'finalizada')
            self.assertEqual([(e['resultado_bloque'], e['veredicto']) for e in final['evidencias']],
                             [('requiere_revision', 'registro_no_disponible'), ('igualdad_comprobada', 'verificada')])
            modelo.assert_not_called()

    def test_continuo_exige_evidencia_del_bloque_autorizado(self):
        proyecto = 'Proyecto Centinela'
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        primera, segunda, dependiente = [self.aura.guardar_tarea(proyecto, t)['id'] for t in ('Revisar medidas', 'Revisar código', 'Cerrar revisión')]
        self.chat.post('/tareas/' + primera + '/completar', headers=self.headers).raise_for_status()
        def chat(texto):
            return self.chat.post('/chat', headers=self.headers, json={'texto':texto,'espacio_proyecto':proyecto}).json()
        revision = chat(f'Espacio de trabajo\n```dependencias\n{primera} -> {dependiente}\n{segunda}\n```\n'
                        '```csv\nA,B\n1,2\n```\n```criterios-tabla\n{"filas":2}\n```\n```python\nx=3\n```')
        eid = str(uuid.uuid4())
        pedido = dict(id_envio=eid, proyecto=proyecto, modo='continuo', confirmar=True,
            afirmaciones=[{'tarea_id':t,'estado_afirmado':'completada' if t == primera else 'pendiente','bloque_evidencia':n}
                          for t,n in ((primera,2),(segunda,3),(dependiente,3))])
        def autorizar():
            return self.chat.post('/autonomia/ejecuciones', headers=self.headers, json=pedido)
        pedido['diagrama'] = {'revision':revision['revision_espacio']['id'],'bloque':1}
        autorizar().raise_for_status()
        resultado = self.aura.ejecuciones.obtener(eid)
        self.assertEqual(resultado['estado'], 'bloqueada')
        self.assertEqual([e['resultado_bloque'] for e in resultado['evidencias']], ['criterios_incumplidos','compila'])
        self.assertEqual([p['tarea_id'] for p in resultado['pendientes']], [primera, dependiente])
        self.assertIn('bloque 2', chat('Plan revisado del espacio de trabajo')['respuesta'])
        pedido.pop('diagrama')
        self.assertEqual(autorizar().status_code, 422)
        origen = revision['revision_espacio']['id']
        nueva = chat('Corregir bloque 2 de ' + origen + '\nA,B\n1,2\n3,4')['revision_espacio']['id']
        motor = self.aura.ejecuciones
        actual = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)
        self.assertEqual(actual['comprobacion_actual']['revision_propuesta'], nueva)
        def renovar(destino, confirmar):
            return self.chat.post(f'/autonomia/ejecuciones/{eid}/revision-espacio', headers=self.headers,
                                  json={'revision':resultado['revision'], 'destino':destino, 'confirmar':confirmar})
        self.assertEqual(renovar('r-' + str(uuid.uuid4()), True).status_code, 409)
        self.assertEqual(renovar(nueva, False).json()['pasos'], [1, 2, 3])
        self.assertEqual(motor.obtener(eid), resultado)
        vinculada = renovar(nueva, True).json()
        self.assertEqual(vinculada['estado'], 'bloqueada')
        self.assertEqual(vinculada['evidencias'], resultado['evidencias'])
        self.assertEqual(renovar(nueva, True).status_code, 409)
        motor.control(eid, 'reanudar', vinculada['revision'])
        motor.continuar(eid)
        final = motor.obtener(eid)
        self.assertEqual(final['estado'], 'finalizada')
        self.assertEqual([e['diagrama']['revision'] for e in final['evidencias']], [origen, origen, nueva, nueva, nueva])
        revalidada, = [e['detalle'] for e in final['historial'] if e['evento'] == 'anticipacion_revalidada']
        self.assertEqual((revalidada['tarea_id'], revalidada['diagrama']['revision']), (segunda, nueva))


    def test_borrador_prioriza_la_tarea_con_requisitos_comprobados(self):
        from espacio_chat import borrador_para_vinculo, revisar_dependencias
        tareas = [dict(id=n, descripcion=n, estado='pendiente') for n in ('R', 'A', 'B')]
        actual = revisar_dependencias('R')
        anterior = revisar_dependencias('R -> A\nB')
        propuesta = borrador_para_vinculo(actual, anterior, tareas, {'A': 'ausente', 'B': 'ausente'})
        self.assertEqual(propuesta['tarea_id'], 'B')
        self.assertEqual(propuesta['requisitos_pendientes'], [])
        tareas[0]['estado'] = 'completada'
        self.assertEqual(borrador_para_vinculo(actual, anterior, tareas,
                         {'A': 'ausente', 'B': 'ausente'})['tarea_id'], 'A')

    def test_cambio_de_alcance_exige_elegir_tareas_de_nuevo(self):
        proyecto = 'Estrella Azul'
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        tareas = [self.aura.guardar_tarea(proyecto, n)['id'] for n in ('Comprobar tabla', 'Firmar guía')]
        def chat(texto):
            r = self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto})
            r.raise_for_status()
            return r.json()
        def espacio(diagrama, filas):
            return chat(f'Espacio de trabajo\n```dependencias\n{diagrama}\n```\n'
                        f'```csv\nA,B\n1,2\n```\n```criterios-tabla\n{{"filas":{filas}}}\n```')['revision_espacio']['id']
        origen = espacio(' -> '.join(tareas), 2)
        eid = str(uuid.uuid4())
        self.chat.post('/autonomia/ejecuciones', headers=self.headers, json={
            'id_envio': eid, 'proyecto': proyecto, 'modo': 'continuo', 'confirmar': True,
            'diagrama': {'revision': origen, 'bloque': 1}, 'afirmaciones': [
                {'tarea_id': tarea, 'estado_afirmado': 'pendiente', 'bloque_evidencia': 2} for tarea in tareas]}).raise_for_status()
        motor = self.aura.ejecuciones
        anterior = motor.obtener(eid)
        self.addCleanup(motor.control, eid, 'cancelar', anterior['revision'])
        nueva = espacio('Preparar muestra -> ' + tareas[0], 1)
        actual = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)['comprobacion_actual']
        self.assertEqual(actual['diagrama_para_preparar'], {'revision': nueva, 'bloque': 1})
        self.assertEqual(actual['cambios_alcance'], [
            'Bloque 1: cambió la fuente del diagrama de dependencias.',
            'Bloque 2: filas exigidas de 2 a 1.'])
        self.assertEqual(actual['vinculos_pendientes'], [
            {'tarea_id': tareas[0], 'vinculada': True}, {'tarea_id': tareas[1], 'vinculada': False, 'motivo': 'ausente'}])
        propuesta = actual['borrador_diagrama']
        self.assertEqual(propuesta['revision'], nueva)
        self.assertEqual(propuesta['tarea_id'], tareas[1])
        self.assertEqual(set(propuesta['fuente'].splitlines()), {'Preparar muestra -> ' + tareas[0], ' -> '.join(tareas)})
        self.assertNotIn('revision_propuesta', actual)
        respuesta = chat('Plan revisado del espacio de trabajo')['respuesta']
        self.assertIn(' -> '.join(tareas), respuesta)
        self.assertIn('Ausente del diagrama', respuesta)
        self.assertIn('Vincula el requisito sin registro de la etapa 1', respuesta)
        self.assertEqual(propuesta['requisitos_pendientes'],
                         [{'etapa': 1, 'posicion': 1, 'estado': 'sin_vinculo'}])
        self.assertEqual(actual['vinculos_pendientes'][1]['motivo'], 'ausente')
        def guardar(fuente, bloque=1, base=nueva):
            return self.chat.post('/chat', headers=self.headers, json={'espacio_proyecto': proyecto,
                'texto': f'Guardar diagrama {bloque} de {base}\n{fuente}'})
        self.assertEqual(guardar('A -> A').status_code, 422)
        self.assertEqual(guardar(propuesta['fuente'], 2).status_code, 422)
        def anticipar(fuente):
            return self.chat.post('/chat', headers=self.headers, json={'espacio_proyecto': proyecto,
                'texto': f'Previsualizar diagrama 1 de {nueva}\n{fuente}'})
        vista = anticipar(tareas[0] + ' -> Ensayar\nAislado')
        vista.raise_for_status()
        cambios = vista.json()['vista_diagrama']
        self.assertEqual(cambios['revision'], nueva)
        self.assertEqual(cambios['impacto_pendiente'], [{
            'tarea_id': tareas[0], 'vinculo_anterior': 'vinculada', 'vinculo_propuesto': 'vinculada',
            'requisitos_agregados': [], 'requisitos_retirados': ['Preparar muestra']}])
        self.assertIn('Comprobar tabla', vista.json()['respuesta'])
        externa = self.aura.guardar_tarea(proyecto, 'Tarea fuera del alcance')['id']
        ajena = anticipar('Preparar muestra -> ' + tareas[0] + '\nControl nuevo -> ' + externa)
        self.assertEqual(ajena.json()['vista_diagrama']['impacto_pendiente'], [])
        cadena = anticipar('Control nuevo -> Preparar muestra\nPreparar muestra -> ' + tareas[0])
        self.assertEqual(cadena.json()['vista_diagrama']['impacto_pendiente'][0]['requisitos_agregados'], ['Control nuevo'])
        recuperada = anticipar(propuesta['fuente']).json()['vista_diagrama']['impacto_pendiente']
        self.assertEqual([(t['tarea_id'], t['vinculo_anterior'], t['vinculo_propuesto']) for t in recuperada],
                         [(tareas[1], 'ausente', 'vinculada')])
        self.assertEqual(cambios['pasos_agregados'], ['Aislado', 'Ensayar'])
        self.assertEqual(cambios['pasos_retirados'], ['Preparar muestra'])
        self.assertEqual(cambios['relaciones_agregadas'], [[tareas[0], 'Ensayar']])
        self.assertEqual(cambios['relaciones_retiradas'], [['Preparar muestra', tareas[0]]])
        self.assertEqual(anticipar('A -> A').status_code, 422)
        guardado = guardar(propuesta['fuente'])
        guardado.raise_for_status()
        destino = guardado.json()['revision_espacio']['id']
        self.assertNotEqual(destino, nueva)
        self.assertEqual(anticipar('A').status_code, 409)
        self.assertEqual(guardado.json()['espacio'][1]['estado'], 'criterios_cumplidos')
        self.assertEqual(guardar(propuesta['fuente']).json()['revision_espacio']['id'], destino)
        self.assertEqual(guardar('Otra tarea').status_code, 409)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as editores:
            intentos = list(editores.map(lambda n: guardar(propuesta['fuente'] + '\n' + n, base=destino),
                                        ('Comprobar sello', 'Comprobar fecha')))
        self.assertEqual(sorted(r.status_code for r in intentos), [200, 409])
        self.assertEqual(motor.obtener(eid), anterior)
        duplicada = self.aura.guardar_tarea(proyecto, 'Firmar GUÍA')['id']
        self.assertNotEqual(duplicada, tareas[1])
        ambigua = espacio('Firmar guía -> ' + tareas[0], 2)
        vigente = self.aura.verificar_estados_sqlite(proyecto, [{'tarea_id': tareas[1], 'estado_afirmado': 'pendiente',
            'diagrama': {'bloque': 1, 'revision': ambigua}, 'consultar_vinculos': tareas}])[0]
        self.assertEqual(vigente['borrador_diagrama']['fuente'], ' -> '.join(reversed(tareas)))
        self.assertEqual((vigente['veredicto'], vigente['causa_vinculo']), ('registro_no_disponible', 'nombre_ambiguo'))
        ambiguas = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)['comprobacion_actual']['vinculos_pendientes']
        propuesta = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)['comprobacion_actual']['borrador_diagrama']
        self.assertEqual(propuesta['fuente'], ' -> '.join(reversed(tareas)))
        self.assertEqual(ambiguas[1]['motivo'], 'nombre_ambiguo')
        self.assertNotIn(duplicada, str(ambiguas))
        self.assertIn('Sustituye el nombre compartido por el ID', chat('Plan revisado del espacio de trabajo')['respuesta'])
        espacio('Comprobar tabla -> ' + tareas[0], 2)
        repetida = motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)['comprobacion_actual']['vinculos_pendientes']
        self.assertEqual(repetida[0]['motivo'], 'varios_nodos')
        # Unificar los extremos de una misma arista introduciría un ciclo.
        self.assertNotIn('borrador_diagrama', motor.ultima_del_proyecto(proyecto, revisar_bloqueo=True)['comprobacion_actual'])
        for cambio in actual['cambios_alcance']:
            self.assertIn(cambio, respuesta)
        # Corregir después la tabla no convierte las nuevas dependencias en un alcance autorizado.
        cambiada = espacio(' -> '.join(reversed(tareas)), 3)
        corregida = chat('Corregir bloque 2 de ' + cambiada + '\nA,B\n1,2\n3,4\n5,6')['revision_espacio']['id']
        renovar = self.chat.post(f'/autonomia/ejecuciones/{eid}/revision-espacio', headers=self.headers,
                                 json={'revision': anterior['revision'], 'destino': corregida, 'confirmar': True})
        self.assertEqual(renovar.status_code, 409)
        self.assertEqual(motor.obtener(eid), anterior)

    def test_continuo_verifica_pasos_disponibles_durante_espera(self):
        proyecto = 'Proyecto Centinela'
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        previo, dependiente, independiente, otro_dependiente = [self.aura.guardar_tarea(proyecto, n)['id']
            for n in ('Preparar pieza', 'Medir pieza', 'Revisar inventario', 'Revisar dimensiones')]
        revision = self.chat.post('/chat', headers=self.headers, json={'espacio_proyecto': proyecto,
            'texto': f'Espacio de trabajo\n```dependencias\n{previo} -> {dependiente}\n{previo} -> {otro_dependiente}\n{independiente}\n```'}).json()
        eid = str(uuid.uuid4())
        pedido = dict(id_envio=eid, proyecto=proyecto, modo='continuo', confirmar=True,
            afirmaciones=[{'tarea_id': t, 'estado_afirmado': 'pendiente'} for t in (dependiente, independiente, otro_dependiente)],
            diagrama={'revision': revision['revision_espacio']['id'], 'bloque': 1})
        self.chat.post('/autonomia/ejecuciones', headers=self.headers, json=pedido).raise_for_status()
        motor = self.aura.ejecuciones
        espera = motor.obtener(eid)
        self.assertEqual(espera['estado'], 'espera_requisitos')
        self.assertEqual([p['tarea_id'] for p in espera['pendientes']], [dependiente, otro_dependiente])
        motor.recuperar()
        self.assertEqual(motor.obtener(eid), espera)
        plan = self.chat.post('/chat', headers=self.headers, json={'texto':'Plan revisado para ' + proyecto}).json()
        self.assertIn('Pasos ya verificados durante la espera: 2', plan['respuesta'])
        self.chat.post('/tareas/' + previo + '/completar', headers=self.headers).raise_for_status()
        final = motor.obtener(eid)
        self.assertEqual((final['estado'], final['siguiente'], final['pendientes']), ('finalizada', 3, []))
        # El paso anticipado se acredita como vigente solo después de volver
        # a leerlo cuando llega su turno; no se borra la evidencia histórica.
        self.assertEqual([e['paso'] for e in final['evidencias'] if e['veredicto'] == 'verificada'], [2, 1, 2, 3])
        revalidados = [e['detalle'] for e in final['historial'] if e['evento'] == 'anticipacion_revalidada']
        self.assertEqual([e['tarea_id'] for e in revalidados], [independiente])
        self.assertEqual(final['pendientes_revalidacion'], [])

    def test_continuo_retoma_los_requisitos_del_proyecto(self):
        proyecto = 'Proyecto Centinela'
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        motor = self.aura.Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
        for accion in ('continuar', 'api', 'pausar', 'cancelar', 'pasar_a_supervisado', 'reiniciar'):
            with self.subTest(accion=accion):
                nombre = 'Preparar muestra ' + accion
                previo = self.aura.guardar_tarea(proyecto, nombre)['id']
                tarea = self.aura.guardar_tarea(proyecto, 'Verificar muestra ' + accion)['id']
                texto = f'Espacio de trabajo\n```dependencias\n{previo} -> {tarea}\n```'
                if accion == 'continuar':
                    segundo = self.aura.guardar_tarea(proyecto, 'Registrar segunda muestra')['id']
                    texto = texto.removesuffix('```') + f'{segundo} -> {tarea}\n```'
                revision = self.chat.post('/chat', headers=self.headers, json={
                    'texto': texto, 'espacio_proyecto': proyecto}).json()['revision_espacio']['id']
                eid = str(uuid.uuid4())
                self.chat.post('/autonomia/ejecuciones', headers=self.headers, json={
                    'id_envio': eid, 'proyecto': proyecto, 'modo': 'continuo', 'confirmar': True,
                    'afirmaciones': [{'tarea_id': tarea, 'estado_afirmado': 'pendiente'}],
                    'diagrama': {'revision': revision, 'bloque': 1}}).raise_for_status()
                try:
                    espera = motor.obtener(eid)
                    self.assertEqual(espera['estado'], 'espera_requisitos')
                    if accion == 'continuar':
                        self.servicio.entradas.clear()
                        plan = self.chat.post('/chat', headers=self.headers,
                                              json={'texto': 'Plan revisado para ' + proyecto}).json()['respuesta']
                        self.assertIn('cuando se complete una tarea del proyecto', plan)
                        self.assertFalse(self.servicio.entradas)
                        self.assertEqual(motor.obtener(eid), espera)
                    if accion in ('pausar', 'cancelar', 'pasar_a_supervisado'):
                        motor.control(eid, accion, espera['revision'])
                    if accion == 'reiniciar':
                        # La tarea se confirmó justo antes de detener el proceso.
                        with self.aura.conectar_tareas() as db:
                            db.execute("UPDATE tareas SET estado='completada' WHERE id=?", (previo,))
                        motor.recuperar()
                    elif accion == 'continuar':
                        self.chat.post('/tareas/' + segundo + '/completar', headers=self.headers).raise_for_status()
                        parcial = motor.obtener(eid)
                        self.assertEqual((parcial['estado'], parcial['siguiente']), ('espera_requisitos', 0))
                        self.assertEqual([r['tarea_id'] for r in parcial['evidencias'][-1]['requisitos_faltantes']], [previo])
                        orden = f'Marca como completada la tarea {nombre} en {proyecto}'
                        respuesta = self.chat.post('/chat', headers=self.headers, json={'texto': orden})
                        respuesta.raise_for_status()
                    else:
                        self.chat.post('/tareas/' + previo + '/completar', headers=self.headers).raise_for_status()
                    final = motor.obtener(eid)
                    metas = {'pausar': 'pausada', 'cancelar': 'cancelada',
                             'pasar_a_supervisado': 'espera_decision'}
                    self.assertEqual(final['estado'], metas.get(accion, 'finalizada'))
                    self.assertEqual(final['siguiente'], int(final['estado'] == 'finalizada'))
                    if final['siguiente']:
                        self.assertEqual(final['evidencias'][-1]['veredicto'], 'verificada')
                    self.chat.post('/tareas/' + previo + '/completar', headers=self.headers).raise_for_status()
                    self.assertEqual(motor.obtener(eid), final)
                finally:
                    actual = motor.obtener(eid)
                    if actual['estado'] not in ('cancelada', 'finalizada'):
                        motor.control(eid, 'cancelar', actual['revision'])

    def test_paso_supervisado_revalida_diagrama_y_registro(self):
        self.enterContext(patch.object(self.aura, 'DATA_DIR', self.enterContext(TemporaryDirectory())))
        proyecto = 'Proyecto Centinela'
        previo = self.aura.guardar_tarea(proyecto, 'Preparar ensayo aislado')['id']
        tarea = self.aura.guardar_tarea(proyecto, 'Revisar ensayo aislado')['id']
        def chat(texto):
            return self.chat.post('/chat', headers=self.headers, json={'texto': texto, 'espacio_proyecto': proyecto}).json()
        intermedio = self.aura.guardar_tarea(proyecto, 'Contrastar muestras de ensayo')['id']
        self.chat.post('/tareas/' + intermedio + '/completar', headers=self.headers).raise_for_status()
        texto = f'Espacio de trabajo\n```dependencias\n{previo} -> {intermedio}\n{intermedio} -> {tarea}\n{previo} -> {tarea}\n```'
        revision = chat(texto)['revision_espacio']['id']
        eid = str(uuid.uuid4())
        ruta = '/autonomia/ejecuciones'
        def control(accion, rev):
            return self.chat.post(f'{ruta}/{eid}/control', headers=self.headers,
                json={'accion': accion, 'revision': rev, 'confirmar': True}).json()
        motor = self.aura.Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
        self.enterContext(patch.object(self.aura, 'ejecuciones', motor))
        dato = {'id_envio': eid, 'proyecto': proyecto, 'modo': 'supervisado', 'confirmar': True,
                'afirmaciones': [{'tarea_id': tarea, 'estado_afirmado': 'pendiente'}],
                'diagrama': {'revision': revision, 'bloque': 1}}
        self.chat.post(ruta, headers=self.headers, json=dato).raise_for_status()
        try:
            bloqueada = control('aprobar', 0)
            self.assertEqual(bloqueada['estado'], 'bloqueada')
            self.assertEqual(bloqueada['evidencias'][-1]['motivo'], 'requisitos_pendientes')
            with patch.object(self.aura.ai_client.chat.completions, 'create', side_effect=AssertionError('Modelo')):
                resumen = self.chat.post('/chat', headers=self.headers,
                                         json={'texto': '¿Qué bloquea el Proyecto Centinela?'}).json()['respuesta']
            self.assertIn('Preparar ensayo aislado', resumen)
            self.assertNotIn(intermedio, resumen)
            self.assertEqual(motor.obtener(eid)['revision'], bloqueada['revision'])
            faltantes = bloqueada['evidencias'][-1].get('requisitos_faltantes')
            self.assertEqual(faltantes, [{'nombre': 'Preparar ensayo aislado', 'tarea_id': previo,
                                          'estado': 'pendiente'}])
            def lectura():
                return self.chat.get(ruta, headers=self.headers, params={
                    'proyecto': proyecto, 'revisar_bloqueo': True}).json()['ejecucion']
            self.assertEqual(lectura()['comprobacion_actual']['requisitos_faltantes'], faltantes)
            with sqlite3.connect(Path(self.aura.DATA_DIR) / 'espacios.sqlite3') as db:
                original, = db.execute('SELECT resultados FROM revisiones WHERE envio=?', (revision,)).fetchone()
                alterado = json.loads(original)
                alterado[0]['dependencias'] = {nombre: [] for nombre in (previo, intermedio, tarea)}
                alterado[0]['etapas'] = [[previo, intermedio, tarea]]
                db.execute('UPDATE revisiones SET resultados=? WHERE envio=?', (json.dumps(alterado), revision))
                db.commit()
                self.assertEqual(lectura()['comprobacion_actual']['motivo'], 'diagrama_no_vigente')
                db.execute('UPDATE revisiones SET resultados=? WHERE envio=?', (original, revision))

            self.chat.post('/tareas/' + previo + '/completar', headers=self.headers).raise_for_status()
            vigente = lectura()
            self.assertEqual(vigente['comprobacion_actual']['veredicto'], 'verificada')
            self.assertEqual(vigente['historial'], bloqueada['historial'])
            with patch.object(self.aura.ai_client.chat.completions, 'create', side_effect=AssertionError('Modelo')):
                respuesta = chat('¿Sigue bloqueado?')['respuesta']
            self.assertIn('Puedes reanudar', respuesta)
            self.assertEqual(motor.obtener(eid), bloqueada)
            espera = control('reanudar', bloqueada['revision'])
            fin = control('aprobar', espera['revision'])
            self.assertEqual(fin['estado'], 'finalizada')
            self.assertEqual(fin['evidencias'][0]['requisitos_faltantes'], faltantes)
            self.assertNotIn('requisitos_faltantes', fin['evidencias'][-1])
            self.assertEqual(fin['evidencias'][-1]['estado_observado'], 'pendiente')
            eid = str(uuid.uuid4())
            dato['id_envio'] = eid
            self.chat.post(ruta, headers=self.headers, json=dato).raise_for_status()
            chat(texto + '\n```latex\nx\n```')
            # Al reiniciar, el modo continuo aplica la misma referencia autorizada.
            motor.control(eid, 'pasar_a_continuo', 0)
            self.aura.Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite).recuperar()
            tras_reinicio = motor.obtener(eid)
            self.assertEqual(tras_reinicio['estado'], 'bloqueada')
            self.assertEqual(tras_reinicio['evidencias'][-1]['motivo'], 'diagrama_no_vigente')
        finally:
            actual = motor.obtener(eid)
            if actual['estado'] not in ('finalizada', 'cancelada'):
                control('cancelar', actual['revision'])

    def test_dependencias_contrastadas_con_tareas_del_proyecto(self):
        carpeta = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(self.aura, 'DATA_DIR', carpeta))
        proyecto = 'Proyecto Centinela'
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': proyecto}).json()['respuesta']
        previo = self.aura.guardar_tarea(proyecto, 'Contar muestras')['id']
        siguiente = self.aura.guardar_tarea(proyecto, 'Sellar muestras')['id']
        ajena = self.aura.guardar_tarea('Estrella Azul', 'Revisar etiquetas')['id']
        enviar(f'Espacio de trabajo\n```dependencias\nContar muestras -> {siguiente}\nRevisar etiquetas -> Archivar\n```')
        estado = 'Estado del espacio de trabajo'
        inicial = enviar(estado)
        self.assertIn('Disponibles según el registro: ' + previo, inicial)
        self.assertIn('Esperan requisitos: ' + siguiente, inicial)
        self.assertIn('Pasos sin vínculo único: 2', inicial)
        self.assertNotIn(ajena, inicial)
        self.chat.post('/tareas/' + previo + '/completar', headers=self.headers).raise_for_status()
        actualizado = enviar(estado)
        self.assertIn('Disponibles según el registro: ' + siguiente, actualizado)
        self.assertIn(siguiente, {t['id'] for t in self.aura.listar_tareas(proyecto)})
        enviar(f'Espacio de trabajo\n```dependencias\nSin registro -> {previo}\n{previo} -> {siguiente}\n```')
        inconsistente = enviar(estado)
        self.assertIn('Figuran completadas con requisitos sin acreditar: ' + previo, inconsistente)
        self.assertIn('Esperan requisitos: ' + siguiente, inconsistente)

    def test_plan_de_dependencias_detecta_ciclo_y_revisa_la_correccion(self):
        def enviar(texto):
            return self.chat.post('/chat', headers=self.headers, json={
                'texto': texto, 'espacio_proyecto': 'Proyecto Centinela'}).json()
        fallo = enviar('Espacio de trabajo\n```dependencias\nFinal\n\nTres -> Final\n'
                       'Uno -> Dos\nDos -> Tres\nTres -> Uno\n```')
        self.assertIn('ciclo', fallo['espacio'][0]['detalle'])
        self.assertIn('Líneas del ciclo: 4, 5, 6.', fallo['respuesta'])
        estado = enviar('Estado del espacio de trabajo')['revision_espacio']
        self.assertEqual(estado['accion'], 'corregir')
        revisada = enviar('Corregir bloque 1 de ' + estado['id'] +
                          '\nUno -> Tres\nDos -> Tres\nTres -> Cuatro')
        grafo = revisada['espacio'][0]
        self.assertEqual(grafo['etapas'], [['Uno', 'Dos'], ['Tres'], ['Cuatro']])
        self.assertEqual(grafo['dependencias']['Tres'], ['Uno', 'Dos'])
        self.assertEqual(enviar('Retomar espacio de trabajo')['espacio'][0], grafo)
        resumen = enviar('Estado del espacio de trabajo')['respuesta']
        self.assertIn('2 pasos iniciales', resumen)
        self.assertNotIn('Uno', resumen)

    def test_espacio_revisa_bloques_con_herramientas_locales(self):
        texto = ("Espacio de trabajo\n```csv\nSerie;Valor\nA;2\nB;5\n```\n"
                 "```python\nprint(\n```\n```latex\nx^2\n```")
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            datos = self.chat.post('/chat', headers=self.headers, json={'texto': texto}).json()
            tabla, codigo, formula = datos['espacio']
            self.assertEqual(tabla['filas'], [['A', '2'], ['B', '5']])
            self.assertEqual(codigo['estado'], 'error_sintaxis')
            self.assertEqual(formula['estado'], 'presentada')
            auto = self.chat.post('/chat', headers=self.headers, json={
                'texto': 'Revisa estos bloques:\n```\nGrupo,Unidades\nA,4\n```'}).json()['espacio'][0]
            self.assertEqual(auto['herramienta'], 'csv')
            self.assertEqual(auto['intentos_previos'][0]['herramienta'], 'json')
            modelo.assert_not_called()

    def test_intencion_documental_en_chat(self):
        mensaje = SimpleNamespace(content='Solución simulada del ejercicio.', tool_calls=[])
        salida = SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason='stop')])
        with TemporaryDirectory() as carpeta, patch.object(self.aura, 'DATA_DIR', carpeta), \
             patch.object(self.aura, 'buscar_documentos_locales', wraps=self.aura.buscar_documentos_locales) as buscar, \
             patch.object(self.aura.ai_client.chat.completions, 'create', return_value=salida) as modelo, \
             patch.object(self.aura, 'guardar_memorias_automaticas'), \
             patch.object(self.aura, 'web_search') as web:
            def preguntar(texto):
                r = self.chat.post('/chat', headers=self.headers, json={'texto': texto})
                self.assertEqual(r.status_code, 200)
                return r.json()['respuesta']

            for pedido in ('Escribe una función que lee un archivo CSV y calcula la media.',
                           'Redacta un documento que explique por qué 3 + 4 es igual a 7.'):
                with self.subTest(pedido=pedido):
                    self.assertEqual(preguntar(pedido), mensaje.content)
                    buscar.assert_not_called()
                    self.assertEqual(modelo.call_args.kwargs['messages'][-1]['content'], pedido)
            self.assertEqual(modelo.call_count, 2)
            documentos = Path(carpeta) / 'documentos'
            documentos.mkdir()
            archivo = documentos / 'muestra.txt'
            archivo.write_text('Referencia sintética\n\nLa cuota del lote es 12.\n', encoding='utf-8')
            self.assertIn('muestra.txt, línea 3: La cuota del lote es 12.',
                          preguntar('¿Qué cuota consta en mis archivos?'))
            buscar.assert_called_once()
            archivo.unlink()
            self.assertIn('fragmento', preguntar('Busca la cuota en mis archivos.'))
            self.assertEqual(buscar.call_count, 2)
            self.assertEqual(modelo.call_count, 2)
            web.assert_not_called()

    def test_auditor_incompleto_permite_reintentar_el_mismo_ciclo(self):
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')):
            self.aura.inicializar_agente()
            self.aura.autonomia_inicializar()
            objetivo = self.chat.post('/autonomia/objetivos', headers=self.headers, json={
                'proyecto': 'Proyecto Centinela', 'objetivo': 'Verificar las etiquetas',
                'confirmar': True}).json()['objetivo_id']
            def ciclo():
                return self.chat.post('/autonomia/ciclo', headers=self.headers,
                                      json={'objetivo_id': objetivo})
            def opcion(contenido, fin='stop', **campos):
                return [{'index': 0, 'finish_reason': fin, 'message': {
                    'role': 'assistant', 'content': contenido, **campos}}]
            for nombre, opciones in (
                    ('sin opciones', []),
                    ('mensaje ausente', [{'index': 0, 'finish_reason': 'stop'}]),
                    ('sin contenido', opcion(None)),
                    ('objeto vacío', opcion('{}')),
                    ('truncada', opcion('{"debilidades":[]}', 'length')),
                    ('rechazo', opcion('{"debilidades":[]}', refusal='detalle ficticio'))):
                with self.subTest(nombre=nombre), patch.object(
                        self.servicio, 'opciones_auditor', opciones, create=True):
                    self.servicio.entradas.clear()
                    respuesta = ciclo()
                    self.assertEqual(respuesta.status_code, 502)
                    self.assertNotIn('detalle ficticio', respuesta.text)
                    self.assertEqual(len(self.servicio.entradas), 2)
                    self.assertIsNone(self.aura.autonomia_objetivo(objetivo)['ultimo_ciclo'])
                    with self.aura.agente_db() as db:
                        for tabla in ('misiones_agente', 'ciclos_autonomos'):
                            self.assertEqual(db.execute('SELECT COUNT(*) FROM '+tabla).fetchone()[0], 0)
            recuperado = ciclo().json()
            self.assertEqual(recuperado['estado'], 'pendiente_revision_humana')
            self.assertTrue(recuperado['requiere_autorizacion'])
            self.assertFalse(recuperado['modificaciones_externas'])
            self.assertEqual(ciclo().json()['estado'], 'no_corresponde_aun')

    def test_chat_recupera_revision_despues_de_respuesta_vacia(self):
        pedido = {'texto': 'Plan revisado para Proyecto Centinela', 'progresivo': True}
        tareas = self.aura.listar_tareas(None, None)
        self.servicio.entradas.clear()
        with patch.object(self.servicio, 'opciones_auditor', [], create=True):
            interrumpido = self.chat.post('/chat', headers=self.headers, json=pedido)
        self.assertEqual(interrumpido.status_code, 200)
        self.assertIn('No pude completar la revisión', interrumpido.json()['respuesta'])
        self.assertEqual(len(self.servicio.entradas), 2)
        self.servicio.entradas.clear()
        recuperado = self.chat.post('/chat', headers=self.headers, json=pedido)
        self.assertEqual(recuperado.status_code, 200)
        self.assertIn('Cotejar la etiqueta', recuperado.json()['respuesta'])
        self.assertEqual(len(self.servicio.entradas), 3)
        self.assertEqual(tareas, self.aura.listar_tareas(None, None))

    def test_chat_conserva_plan_parcial_y_respeta_rechazo_del_proveedor(self):
        pedido = {'texto': 'Plan revisado para Proyecto Centinela', 'progresivo': True}
        tareas = self.aura.listar_tareas(None, None)
        with patch.object(self.servicio, 'criterio_inicial', 'Cotejar la etiqueta', create=True):
            for opciones, mostrar in (
                    ([], True),
                    ([{'index': 0, 'finish_reason': 'content_filter', 'message': {
                        'role': 'assistant', 'content': None}}], False),
                    ([{'index': 0, 'finish_reason': 'stop', 'message': {
                        'role': 'assistant', 'content': None, 'refusal': 'detalle ficticio'}}], False)):
                self.servicio.entradas.clear()
                with patch.object(self.servicio, 'opciones_auditor', opciones, create=True):
                    respuesta = self.chat.post('/chat', headers=self.headers, json=pedido)
                self.assertEqual(respuesta.status_code, 200)
                texto = respuesta.json()['respuesta']
                self.assertIn('No pude completar la revisión', texto)
                self.assertNotIn('detalle ficticio', texto)
                self.assertEqual('Cotejar la etiqueta' in texto, mostrar)
                self.assertEqual(len(self.servicio.entradas), 2)
        self.assertEqual(tareas, self.aura.listar_tareas(None, None))

    def test_seguimiento_autorizado_espera_tareas_sin_abrir_chat(self):
        carpeta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(self.aura, 'TASK_DB', str(carpeta / 'tareas.db')))
        self.enterContext(patch.object(self.aura, 'AGENT_DB', str(carpeta / 'agente.db')))
        self.aura.inicializar_tareas()
        motor = self.aura.Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
        self.enterContext(patch.object(self.aura, 'ejecuciones', motor))
        proyecto = 'Proyecto Centinela'
        ids = [self.aura.guardar_tarea(proyecto, t)['id'] for t in ('Verificar el inventario', 'Contrastar el informe')]
        ruta = '/autonomia/ejecuciones'
        eid = str(uuid.uuid4())
        pedido = dict(proyecto=proyecto, modo='hasta_completar', id_envio=eid, confirmar=True,
                      afirmaciones=[dict(tarea_id=t, estado_afirmado='completada') for t in ids])
        self.assertEqual(self.chat.post(ruta, json=pedido).status_code, 401)
        previa = self.chat.post(ruta, headers=self.headers, json={**pedido, 'confirmar': False})
        self.assertEqual(previa.json()['estado'], 'vista_previa')
        self.assertIsNone(motor.ultima_del_proyecto(proyecto))
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            recibo = self.chat.post(ruta, headers=self.headers, json=pedido)
            recibo.raise_for_status()
            self.assertTrue(recibo.json()['esperar_finalizacion'])
            self.assertEqual(motor.obtener(eid)['estado'], 'espera_requisitos')
            self.assertEqual(len(self.aura.listar_tareas(proyecto, 'pendiente')), 2)
            r = self.chat.post('/chat', headers=self.headers, json={'texto': '¿Qué bloquea el Proyecto Centinela?'})
            self.assertIn('sigue pendiente', r.json()['respuesta'])
            for i, tarea in enumerate(ids, 1):
                self.chat.post(f'/tareas/{tarea}/completar', headers=self.headers).raise_for_status()
                self.assertEqual(motor.obtener(eid)['siguiente'], i)
            self.assertEqual(motor.obtener(eid)['estado'], 'finalizada')
            modelo.assert_not_called()

    def test_chat_y_api_revisan_cierre_actual_sin_cambiar_la_ejecucion(self):
        carpeta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(self.aura, 'TASK_DB', str(carpeta / 'tareas.db')))
        self.enterContext(patch.object(self.aura, 'AGENT_DB', str(carpeta / 'agente.db')))
        self.aura.inicializar_tareas()
        motor = self.aura.Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
        self.enterContext(patch.object(self.aura, 'ejecuciones', motor))
        proyecto = 'Proyecto Centinela'
        tareas = [self.aura.guardar_tarea(proyecto, t)['id'] for t in ('Ensayo A', 'Ensayo B')]
        ajena = self.aura.guardar_tarea('Estrella Azul', 'Ensayo ajeno')['id']
        eid = str(uuid.uuid4())
        ruta = '/autonomia/ejecuciones'
        self.chat.post(ruta, headers=self.headers, json={
            'proyecto': proyecto, 'modo': 'continuo', 'id_envio': eid, 'confirmar': True,
            'afirmaciones': [{'tarea_id': t, 'estado_afirmado': 'pendiente'} for t in tareas]
        }).raise_for_status()
        historico = motor.obtener(eid)
        self.assertEqual(historico['estado'], 'finalizada')
        parametros = {'proyecto': proyecto, 'revisar_cierre': True}
        self.assertEqual(self.chat.get(ruta, params=parametros).status_code, 401)
        def leer():
            r = self.chat.get(ruta, params=parametros, headers=self.headers)
            r.raise_for_status()
            return r.json()['ejecucion']['comprobacion_cierre']
        self.assertEqual(leer()['estado'], 'coincide')
        self.chat.post('/tareas/' + tareas[0] + '/completar', headers=self.headers).raise_for_status()
        cierre = leer()
        self.assertEqual((cierre['estado'], cierre['verificadas'], cierre['total']), ('requiere_revision', 1, 2))
        self.assertEqual(cierre['verificaciones'][0]['estado_observado'], 'completada')
        with patch.object(self.aura.ai_client.chat.completions, 'create') as modelo:
            r = self.chat.post('/chat', headers=self.headers, json={'texto': 'Verificar cierre de ' + proyecto})
            r.raise_for_status()
            respuesta = r.json()['respuesta']
            self.assertIn('1 de 2', respuesta)
            self.assertIn(tareas[0], respuesta)
            self.assertIn('requiere revisión', respuesta)
            self.assertNotIn(ajena, respuesta)
            modelo.assert_not_called()
        self.assertEqual(motor.obtener(eid), historico)
        self.assertIsNone(self.chat.get(ruta, headers=self.headers, params={
            'proyecto': 'Estrella Azul', 'revisar_cierre': True}).json()['ejecucion'])

    def test_ejecucion_continua_verifica_solo_el_alcance_confirmado(self):
        from ejecucion_proyecto import Ejecuciones
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')):
            motor = Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
            tid = self.aura.listar_tareas('Proyecto Centinela', None)[0]['id']
            eid = str(uuid.uuid4())
            ruta = '/autonomia/ejecuciones'
            solicitud = {'proyecto': 'Proyecto Centinela', 'modo': 'continuo', 'id_envio': eid,
                         'afirmaciones': [{'tarea_id': tid, 'estado_afirmado': 'pendiente'},
                                         {'tarea_id': tid, 'estado_afirmado': 'completada'}]}
            with patch.object(self.aura, 'ejecuciones', motor):
                self.assertEqual(self.chat.post(ruta, json=solicitud).status_code, 401)
                self.assertEqual(self.chat.post(ruta, headers=self.headers, json=solicitud).json()['estado'],
                                 'vista_previa')
                self.assertEqual(self.chat.get(f'{ruta}/{eid}', headers=self.headers).status_code, 404)
                self.chat.post(ruta, headers=self.headers, json={**solicitud, 'confirmar': True}).raise_for_status()
                final = self.chat.get(f'{ruta}/{eid}', headers=self.headers).json()
                self.assertEqual((final['estado'], final['siguiente']), ('bloqueada', 1))
                self.assertEqual([e['veredicto'] for e in final['evidencias']],
                                 ['verificada', 'contradicha_por_sqlite'])
                corregir = f'{ruta}/{eid}/correccion'
                pedido = {'paso': 2, 'estado_esperado': 'pendiente', 'revision': final['revision']}
                self.assertEqual(self.chat.post(corregir, json=pedido).status_code, 401)
                self.assertEqual(self.chat.post(corregir, headers=self.headers,
                                                json={**pedido, 'tarea_id': tid}).status_code, 422)
                previa = self.chat.post(corregir, headers=self.headers, json=pedido).json()
                self.assertEqual((previa['estado'], previa['anterior']), ('vista_previa', 'completada'))
                original = final
                final = self.chat.post(corregir, headers=self.headers, json={**pedido, 'confirmar': True}).json()
                self.assertEqual((final['estado'], final['evidencias']), ('bloqueada', original['evidencias']))
                self.assertEqual(final['pendientes'], [solicitud['afirmaciones'][0]])
                control = f'{ruta}/{eid}/control'
                cambio = {'accion': 'pasar_a_supervisado', 'revision': final['revision']}
                self.assertEqual(self.chat.post(control, headers=self.headers, json=cambio).json()['estado'],
                                 'vista_previa')
                self.assertEqual(self.chat.get(f'{ruta}/{eid}', headers=self.headers).json(), final)
                confirmado = self.chat.post(control, headers=self.headers, json={**cambio, 'confirmar': True}).json()
                self.assertEqual((confirmado['modo'], confirmado['estado']), ('supervisado', 'bloqueada'))
                self.assertEqual(confirmado['evidencias'], final['evidencias'])
                decision = {'accion': 'cancelar', 'revision': confirmado['revision'], 'confirmar': True}
                cancelada = self.chat.post(f'{ruta}/{eid}/control', headers=self.headers, json=decision).json()
                self.assertEqual(cancelada['estado'], 'cancelada')

    def test_reinicio_y_auditoria_exigen_estado_reconocido(self):
        from ejecucion_proyecto import Ejecuciones
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')), patch.object(
                self.aura, 'TASK_DB', str(Path(carpeta) / 'tareas.db')):
            self.aura.inicializar_tareas()
            proyecto = 'Proyecto Centinela'
            self.aura.guardar_tarea(proyecto, 'Contar muestras')
            tareas = self.aura.listar_tareas(proyecto, None)
            tid = tareas[0]['id']
            motor = Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
            motor.crear('simulada', proyecto, 'continuo',
                        [{'tarea_id': tid, 'estado_afirmado': 'pendiente'}])
            for estado in ('sin clasificar', b'ilegible'):
                with self.subTest(estado=estado):
                    with sqlite3.connect(self.aura.TASK_DB) as db:
                        db.execute('UPDATE tareas SET estado=? WHERE id=?', (estado, tid))
                    propuesta, = self.aura.auditar_plan_cognitivo(proyecto, tareas, [{'evidencia_ids': [tid]}], 1)
                    self.assertEqual(propuesta['tareas_ya_completadas'], [])
                    self.assertEqual(propuesta['calidad_evidencia'], 'requiere_revision_de_evidencia')
                    self.assertEqual(propuesta['verificacion_sqlite'][0]['veredicto'], 'registro_no_disponible')
                    preparacion = self.aura.evaluar_preparacion_propuesta(propuesta)
                    self.assertEqual(preparacion['motivos'], ['estado_registrado_no_reconocido'])
                    self.assertFalse(preparacion['autoriza_ejecucion'])
            with sqlite3.connect(self.aura.TASK_DB) as db:
                db.execute('UPDATE tareas SET estado=? WHERE id=?', ('sin clasificar', tid))
            motor.recuperar()
            bloqueada = motor.obtener('simulada')
            self.assertEqual((bloqueada['estado'], bloqueada['siguiente']), ('bloqueada', 0))
            self.assertEqual(bloqueada['evidencias'][0]['veredicto'], 'registro_no_disponible')
            self.assertEqual(bloqueada['evidencias'][0]['motivo'], 'estado_registrado_no_reconocido')
            with sqlite3.connect(self.aura.TASK_DB) as db:
                db.execute('UPDATE tareas SET estado=? WHERE id=?', ('pendiente', tid))
            motor.control('simulada', 'reanudar', bloqueada['revision'])
            motor.recuperar()
            final = motor.obtener('simulada')
            self.assertEqual(final['estado'], 'finalizada')
            self.assertEqual([e['veredicto'] for e in final['evidencias']], ['registro_no_disponible', 'verificada'])

    def test_reinicio_aisla_tareas_con_estado_ilegible(self):
        from ejecucion_proyecto import Ejecuciones
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')), patch.object(
                self.aura, 'TASK_DB', str(Path(carpeta) / 'tareas.db')):
            self.aura.inicializar_tareas()
            motor = Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
            for proyecto in ('Proyecto Centinela', 'Estrella Azul'):
                self.aura.guardar_tarea(proyecto, 'Contar muestras')
                tid = self.aura.listar_tareas(proyecto, None)[0]['id']
                motor.crear(proyecto, proyecto, 'continuo',
                            [{'tarea_id': tid, 'estado_afirmado': 'pendiente'}])
            with sqlite3.connect(self.aura.TASK_DB) as db:
                db.execute("UPDATE tareas SET estado=? WHERE proyecto='Proyecto Centinela'", (b'ilegible',))
            motor.recuperar()
            motor.recuperar()
            mala = motor.obtener('Proyecto Centinela')
            self.assertEqual((mala['estado'], mala['siguiente'], mala['revision']), ('bloqueada', 0, 1))
            self.assertEqual(mala['evidencias'][0]['veredicto'], 'registro_no_disponible')
            self.assertIsNone(mala['evidencias'][0]['estado_observado'])
            buena = motor.obtener('Estrella Azul')
            self.assertEqual((buena['estado'], buena['siguiente'], buena['revision']), ('finalizada', 1, 1))
            self.assertEqual(buena['evidencias'][0]['veredicto'], 'verificada')

    def test_recuperar_ejecucion_por_proyecto_desde_un_cliente_nuevo(self):
        from ejecucion_proyecto import Ejecuciones
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')):
            motor = Ejecuciones(self.aura.agente_db, self.aura.verificar_estados_sqlite)
            ruta = '/autonomia/ejecuciones'
            proyecto = {'proyecto': 'Proyecto Centinela'}
            with patch.object(self.aura, 'ejecuciones', motor):
                def consultar():
                    r = self.chat.get(ruta, params=proyecto, headers=self.headers)
                    self.assertEqual(r.status_code, 200)
                    return r.json()['ejecucion']
                self.assertEqual(self.chat.get(ruta, params=proyecto).status_code, 401)
                self.assertIsNone(consultar())
                alcance = [{'tarea_id': 'aura_task_' + '0'*32, 'estado_afirmado': 'pendiente'}]
                motor.crear('primera', 'Proyecto Centinela', 'supervisado', alcance)
                motor.control('primera', 'cancelar', 0)
                self.assertEqual(consultar()['estado'], 'cancelada')
                motor.crear('segunda', 'Proyecto Centinela', 'supervisado', alcance)
                motor.control('segunda', 'pausar', 0)
                motor.crear('ajena', 'Estrella Azul', 'continuo', alcance)
                self.assertEqual(consultar(), motor.obtener('segunda'))
                self.assertEqual(self.chat.get(ruta, headers=self.headers).status_code, 422)

    def test_chat_consulta_ultima_revision_guardada_por_proyecto(self):
        with TemporaryDirectory() as carpeta, patch.object(
                self.aura, 'AGENT_DB', str(Path(carpeta) / 'agente.db')):
            self.aura.inicializar_agente()
            self.aura.autonomia_inicializar()
            pregunta = '¿Cómo quedó la última revisión de Proyecto Centinela?'
            def consultar(texto):
                return self.chat.post('/chat', headers=self.headers, json={
                    'texto': texto, 'zona_horaria': 'America/New_York'}).json()['respuesta']
            self.assertEqual(self.chat.post('/chat', json={'texto': pregunta}).status_code, 401)
            with patch.object(self.aura, 'consulta_ia_json', side_effect=AssertionError('Consulta de lectura')):
                self.assertIn('ninguna revisión', consultar(pregunta))
            for proyecto, objetivo in [('Proyecto Centinela', 'Contar las etiquetas'),
                                      ('Proyecto Centinela', 'Verificar el listado'),
                                      ('Estrella Azul', 'Detalle de otro proyecto')]:
                oid = self.chat.post('/autonomia/objetivos', headers=self.headers, json={
                    'proyecto': proyecto, 'objetivo': objetivo, 'confirmar': True}).json()['objetivo_id']
                ciclo = self.chat.post('/autonomia/ciclo', headers=self.headers,
                                       json={'objetivo_id': oid}).json()
                with self.aura.agente_db() as db:
                    db.execute("UPDATE ciclos_autonomos SET creado='2026-12-11 03:30:00' WHERE id=?",
                               (ciclo['ciclo_id'],))
            self.servicio.entradas.clear()
            with self.aura.agente_db() as db:
                antes = list(db.iterdump())
            respuesta = consultar(pregunta)
            self.assertIn('Verificar el listado', respuesta)
            self.assertIn('pendiente de revisión humana', respuesta)
            self.assertIn('10 de diciembre', respuesta)
            self.assertIn('22:30', respuesta)
            self.assertNotIn('Contar las etiquetas', respuesta)
            self.assertNotIn('Detalle de otro proyecto', respuesta)
            for texto in ('Estado del último ciclo', 'Estado del último ciclo de Proyecto Centinela y Estrella Azul'):
                self.assertIn('un solo proyecto', consultar(texto))
            self.assertEqual(self.servicio.entradas, [])
            with self.aura.agente_db() as db:
                self.assertEqual(antes, list(db.iterdump()))
                db.execute("UPDATE ciclos_autonomos SET creado='fecha antigua'")
            recuperada = consultar(pregunta)
            self.assertIn('Verificar el listado', recuperada)
            self.assertIn('Al guardarse quedó pendiente de revisión humana', recuperada)

    def test_plan_por_chat_aislado(self):
        pedido = {'texto': 'AURA, prepara un plan revisado para Proyecto Centinela', 'progresivo': True}
        tareas = self.aura.listar_tareas(None, None)
        self.assertEqual(self.chat.post('/chat', json=pedido).status_code, 401)
        self.servicio.entradas.clear()
        respuesta = self.chat.post('/chat', json=pedido, headers=self.headers)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('Cotejar la etiqueta', respuesta.json()['respuesta'])
        self.assertEqual(len(self.servicio.entradas), 3)
        self.assertNotIn('referencia ajena', json.dumps(self.servicio.entradas))
        self.assertTrue(self.servicio.entradas[-1]['observaciones_para_revision']['errores_estructurales'])
        self.assertEqual(tareas, self.aura.listar_tareas(None, None))
        self.assertEqual(self.aura.listar_recuerdos(), [])
        with self.aura.agente_db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM misiones_agente').fetchone()[0], 0)

    def test_plan_sin_evidencias_o_ambiguo(self):
        for proyecto, texto in [('Estrella Azul y Proyecto Centinela', 'un solo proyecto'),
                                ('Nebulosa Digital', 'No hay tareas')]:
            with self.subTest(proyecto=proyecto):
                self.servicio.entradas.clear()
                r = self.chat.post('/chat', headers=self.headers, json={'texto':'Plan revisado para ' + proyecto})
                self.assertIn(texto, r.json()['respuesta'])
                self.assertFalse(self.servicio.entradas)

    def test_autorrevision_por_chat(self):
        objetivo = 'Proyecto Centinela'
        for caso in ('omite', 'duplicadas', 'sin criterio', 'ajena', 'porcentaje', 'sin opciones',
                     'conservar', 'pregunta natural', 'tres'):
            with self.subTest(caso=caso):
                revisiones = []

                def modelo(sistema, datos):
                    if 'observaciones_para_revision' not in datos:
                        return {'debilidades': ['Faltan opciones']}
                    revision = datos['observaciones_para_revision']
                    ref = datos['tareas'][0]['id']
                    paso = {'descripcion': 'Cotejar el informe', 'tipo': 'revisar_tarea_existente',
                            'criterio_verificacion': 'Localizar la meta y su medición', 'evidencia_ids': [ref]}
                    if caso == 'porcentaje':
                        paso['descripcion'] = 'El informe confirma un avance del 90 %'
                    opciones = [{'tarea_id': ref, 'accion': 'Organizar un taller', 'cuando_elegir': 'Si todas las áreas coinciden en horario'},
                                {'tarea_id': ref, 'accion': 'Entrevistar por separado', 'cuando_elegir': 'Si los turnos son distintos'}]
                    if revision:
                        revisiones.append(revision)
                    if caso == 'duplicadas':
                        opciones[1]['accion'] = 'ORGANIZAR UN TALLER.'
                    if caso == 'sin criterio':
                        opciones[1]['cuando_elegir'] = ''
                    if caso == 'ajena':
                        opciones[1].update(tarea_id='otra', accion='Referencia ajena')
                    if caso == 'tres':
                        opciones.append(dict(tarea_id=ref, accion='Distribuir una encuesta', cuando_elegir='Si se necesita anonimato'))
                    if (not revision and caso == 'omite') or (revision and caso == 'conservar'):
                        opciones = []
                    return {'pasos': [paso], 'opciones': opciones}

                pedido = 'Plan revisado para ' + objetivo + ' con el informe'
                if caso == 'sin opciones':
                    pedido += ' sin alternativas'
                if caso == 'pregunta natural':
                    pedido = '¿Cómo podemos refinar las metas de ' + objetivo + ' según el informe?'
                if caso == 'tres':
                    pedido += ' y tres opciones'
                tareas = self.aura.listar_tareas(None, None)
                with patch.object(self.aura, 'consulta_ia_json', side_effect=modelo):
                    r = self.chat.post('/chat', headers=self.headers, json={'texto': pedido})
                texto = r.json()['respuesta']
                self.assertEqual(len(revisiones), 1)
                self.assertEqual(tareas, self.aura.listar_tareas(None, None))
                self.assertNotIn('Referencia ajena', texto)
                if caso == 'porcentaje':
                    self.assertNotIn('90', texto)
                    self.assertIn('fuente', texto)
                    continue
                self.assertIn('fragmento', texto)
                self.assertEqual(texto.count('Cuándo elegirla'), {'tres': 3, 'sin opciones': 0}.get(caso, 2))
                if caso in ('duplicadas', 'sin criterio', 'ajena'):
                    self.assertIn('Faltan alternativas', texto)
                elif caso != 'sin opciones':
                    self.assertIn('Entrevistar por separado', texto)
                if caso == 'omite':
                    self.assertTrue(revisiones[0]['omisiones_chat'])

    def test_foto_con_trabajador_y_sdk(self):
        imagen = io.BytesIO()
        Image.new('RGB', (120, 100), 'navy').save(imagen, 'JPEG')
        self.servicio.foto = base64.b64encode(imagen.getvalue()).decode()
        headers = dict(self.headers, **{'Content-Type': 'image/jpeg', 'X-Aura-Trabajo': str(uuid.uuid4()),
                       'X-Aura-Instruccion': base64.b64encode(b'Aclara la imagen').decode()})
        r = self.chat.post('/chat/adjunto', headers=headers, content=imagen.getvalue())
        self.assertEqual(r.status_code, 200, r.content[:150])
        self.assertEqual(r.headers['content-type'], 'image/jpeg')
        with Image.open(io.BytesIO(r.content)) as foto:
            self.assertEqual(foto.size, (120, 100))
        self.assertEqual(len(self.servicio.fotos), 1)
        for dato in (b'foto.png', b'image/png', b'Aclara la imagen', b'gpt-image-2.6-flare'):
            self.assertIn(dato, self.servicio.fotos[0])


if __name__ == '__main__':
    unittest.main()
