"""Pruebas de la ruta autenticada con datos temporales y proveedor local."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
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
                criterio = 'Cotejar la etiqueta' if consulta['observaciones_para_revision'] else ''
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
        cls.chat = cls.enterClassContext(TestClient(cls.aura.app))
        cls.headers = {'Authorization': 'Bearer solo-pruebas'}
        cls.aura.guardar_tarea('Proyecto Centinela', 'Localizar una caja')
        cls.aura.guardar_tarea('Estrella Azul', 'Separar una referencia ajena')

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
