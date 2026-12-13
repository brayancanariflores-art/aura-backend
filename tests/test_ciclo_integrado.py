"""Integración con SQLite temporal y respuestas del modelo simuladas."""
import ast
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import unittest
import uuid

import revision_chat
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field


class Integracion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(__file__).resolve().parents[1] / 'main.py'
        tree = ast.parse(path.read_text(encoding='utf8'))
        names = set("""
            AfirmacionEstadoTarea verificar_estados_sqlite conectar_tareas inicializar_tareas
            _contrastar_tareas _afirmaciones_guardadas
            PeticionPlanAvanzado PeticionCicloCognitivo SolicitudMisionAgente
            PeticionCicloAutonomo autonomia_ciclo ControlObjetivoAutonomo autonomia_controlar
            ObjetivoAutonomo EvaluacionHumanaAutonoma SolicitudResultadoAgente
            agente_db inicializar_agente autonomia_inicializar autonomia_crear_objetivo
            autonomia_objetivo autonomia_ejecutar_ciclo _seleccionar_experiencias autonomia_lecciones autonomia_evaluar
            agente_registrar_resultado cargar_mision_agente _guardar_mision_agente
            SolicitudDecisionAgente agente_decidir agente_detalle_mision _problema_reporte _evaluacion_provisional
            agente_aprendizajes _leer_evaluacion
            _acuse_resultado _buscar_reintento _evaluar_y_registrar
            agente_crear_mision _generar_mision_agente _revisar_ciclo_cognitivo _auditar_plan_estructural
            proyecto_validado normalizar_recuerdo
            _comparar_planes _generar_plan_avanzado normalizar_lista_texto
        """.split())
        tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                     and n.name in names]
        for n in tree.body:
            n.decorator_list = []
        self.inputs = []
        self.auditorias = []
        self.env = dict(globals(), TASK_DB=str(Path(tmp.name)/"tareas.db"),
                        _REPORTES_EN_CURSO=set(), AGENT_DB=str(Path(tmp.name)/'test.db'),
                        AGENT_LOCK=threading.RLock(), AUTONOMY_LOCK=threading.RLock(),
                        autorizar=lambda: None, proyectos_conocidos=lambda: ['ruta', 'otra'],
                        es_informacion_segura=bool,
                        construir_contexto_cognitivo=lambda *a: ([{'id':'42'}], {}, [], []),
                        consulta_ia_json=self.modelo)
        exec(compile(tree, str(path), 'exec'), self.env)
        self.env['inicializar_agente']()
        self.env['autonomia_inicializar']()
        self.oid = self.objetivo('ruta')

    def objetivo(self, proyecto):
        e = self.env
        p = e['ObjetivoAutonomo'](proyecto=proyecto, objetivo='Localizar paquete 42', confirmar=True)
        return e['autonomia_crear_objetivo'](p)['objetivo_id']

    def modelo(self, sistema, datos):
        if 'observaciones_para_revision' not in datos:
            if 'auditoria_estructural' in datos:
                self.auditorias.append(datos)
            return {}
        self.inputs.append(datos)
        revision = datos['observaciones_para_revision']
        return {'pasos':[dict(descripcion='Buscar paquete 42', tipo='revisar_tarea_existente',
                              evidencia_ids=['42'], criterio_verificacion='Leer etiqueta' if revision else '')]}

    def reporte_tarea(self, proyecto='ruta'):
        e = self.env
        e['inicializar_tareas']()
        tid = 'aura_task_' + uuid.uuid4().hex
        with e['conectar_tareas']() as db:
            db.execute('INSERT INTO tareas (id, proyecto, descripcion) VALUES (?, ?, ?)',
                       (tid, proyecto, 'Detalle reservado'))
        with e['agente_db']() as db:
            mid = e['_guardar_mision_agente'](db, 'Revisar registro', {
                'proyecto': 'ruta', 'auditoria': {},
                'plan': {'pasos': [{'evidencia_ids': [tid]}, {'evidencia_ids': []}]}})
        return e['SolicitudResultadoAgente'](
            mision_id=mid, paso_indice=0, resultado='Revisión finalizada',
            evidencia='Constancia 123', confirmar=True,
            afirmacion_tarea={'tarea_id': tid, 'estado_afirmado': 'completada'})

    def seguimiento(self, p):
        return self.env['agente_detalle_mision'](p.mision_id)['seguimiento_pasos'][p.paso_indice]

    def test_contradiccion_llega_al_plan_critica_y_revision_sin_repetir_consejo(self):
        e = self.env
        p = self.reporte_tarea()
        e['consulta_ia_json'] = lambda *_: {'lecciones': ['Saltar la inspección']}
        e['agente_registrar_resultado'](p)
        e['consulta_ia_json'] = self.modelo
        r = e['autonomia_ejecutar_ciclo'](self.oid)
        self.assertEqual(r['experiencias']['lecciones_consultadas'], 1)
        self.assertEqual((len(self.inputs), len(self.auditorias)), (2, 1))
        for entrada in self.inputs + self.auditorias:
            contexto = entrada['experiencias_reportadas']
            for texto in (p.resultado, p.evidencia, 'Saltar la inspección', 'Detalle reservado'):
                self.assertNotIn(texto, contexto)
            dato, = json.loads(contexto)['resultados_previos']
            self.assertEqual(dato['contraste_tarea'], {
                'tarea_id': p.afirmacion_tarea.tarea_id, 'estado_afirmado': 'completada',
                'estado_actual': 'pendiente', 'veredicto': 'contradicha_por_sqlite'})
        self.assertFalse(self.seguimiento(p)['ejecutado_por_agente'])
        self.assertEqual(e['agente_aprendizajes']()['resultados'][0]['resultado'], p.resultado)

    def test_alerta_y_correccion_humana_caben_antes_de_reportes_extensos(self):
        e = self.env
        p = self.reporte_tarea()
        e['agente_registrar_resultado'](p)
        e['autonomia_evaluar'](e['EvaluacionHumanaAutonoma'](
            mision_id=p.mision_id, puntuacion=50, observaciones='Volver a contar ' + 'z'*350, confirmar=True))
        for _ in range(2):
            mid = e['autonomia_ejecutar_ciclo'](self.oid, forzar=True)['mision_id']
            e['agente_registrar_resultado'](e['SolicitudResultadoAgente'](
                mision_id=mid, paso_indice=0, resultado='x'*500, evidencia='y'*500, confirmar=True))
        e['autonomia_ejecutar_ciclo'](self.oid, forzar=True)
        contexto = self.inputs[-1]['experiencias_reportadas']
        self.assertLessEqual(len(contexto), 2800)
        self.assertIn('Volver a contar', contexto)
        self.assertIn('contradicha_por_sqlite', contexto)
        self.assertNotIn(p.resultado, contexto)

    def test_mision_reconsulta_estado_y_aisla_proyectos(self):
        e = self.env
        p = self.reporte_tarea()
        e['agente_registrar_resultado'](p)
        def plan(proyecto):
            e['agente_crear_mision'](e['SolicitudMisionAgente'](
                proyecto=proyecto, objetivo='Revisar la ubicación'))
            return json.loads(self.inputs[-1]['experiencias_reportadas'])['resultados_previos']
        self.assertEqual(plan('otra'), [])
        self.assertNotIn('resultado_reportado', plan('ruta')[0])
        with e['conectar_tareas']() as db:
            db.execute("UPDATE tareas SET estado='completada'")
        dato, = plan('RUTA')
        self.assertEqual(dato['contraste_tarea']['estado_actual'], 'completada')
        self.assertEqual(dato['resultado_reportado'], p.resultado)
        self.assertFalse(self.seguimiento(p)['verificacion_independiente'])

    def test_correccion_desplaza_solo_el_reporte_del_mismo_paso(self):
        e = self.env
        p = self.reporte_tarea()
        enviar = e['agente_registrar_resultado']
        p.afirmacion_tarea.estado_afirmado = 'pendiente'
        enviar(p)
        p.afirmacion_tarea = None
        p.paso_indice = 1
        p.resultado = 'Segundo paso'
        enviar(p)
        p.paso_indice = 0
        p.resultado = 'Corrección posterior'
        enviar(p)
        e['autonomia_ejecutar_ciclo'](self.oid)
        datos = json.loads(self.inputs[-1]['experiencias_reportadas'])['resultados_previos']
        self.assertEqual([d['resultado_reportado'] for d in datos], [p.resultado, 'Segundo paso'])
        self.assertNotIn('contraste_tarea', datos[0])
        self.assertEqual(self.seguimiento(p)['reportes'], 2)

    def test_referencia_ajena_o_base_ausente_no_alimenta_el_plan(self):
        e = self.env
        p = self.reporte_tarea('otra')
        e['agente_registrar_resultado'](p)
        ausente = Path(e['TASK_DB']).with_name('ausente.db')
        for esperado in ('sin_registro_en_proyecto', 'no_disponible'):
            e['autonomia_ejecutar_ciclo'](self.oid, forzar=True)
            contexto = self.inputs[-1]['experiencias_reportadas']
            self.assertNotIn(p.afirmacion_tarea.tarea_id, contexto)
            self.assertNotIn(p.resultado, contexto)
            dato, = json.loads(contexto)['resultados_previos']
            self.assertEqual(dato['contraste_tarea'], {'veredicto': esperado})
            e['TASK_DB'] = str(ausente)
        self.assertFalse(ausente.exists())

    def test_estado_ilegible_identifica_la_tarea_en_revision(self):
        e = self.env
        p = self.reporte_tarea()
        tid = p.afirmacion_tarea.tarea_id
        e['agente_registrar_resultado'](p)
        with e['conectar_tareas']() as db:
            db.execute('UPDATE tareas SET estado=? WHERE id=?', (b'ilegible', tid))
        e['autonomia_ejecutar_ciclo'](self.oid)
        esperado = {'tarea_id': tid, 'motivo': 'estado_registrado_no_reconocido',
                    'veredicto': 'registro_no_disponible'}
        for entrada in self.inputs + self.auditorias:
            dato, = json.loads(entrada['experiencias_reportadas'])['resultados_previos']
            self.assertEqual(dato, {'contraste_tarea': esperado})
        paso = self.seguimiento(p)
        self.assertEqual(paso['contraste_tarea']['motivo'], esperado['motivo'])
        self.assertFalse(paso['verificacion_independiente'])
        self.assertFalse(paso['ejecutado_por_agente'])

    def test_contraste_actual_no_certifica_ejecucion_ni_resultado(self):
        e = self.env
        p = self.reporte_tarea()
        e['consulta_ia_json'] = lambda *_: {'veredicto': 'verificada'}
        e['agente_registrar_resultado'](p)
        e['consulta_ia_json'] = lambda *_: self.fail('Consulta innecesaria')
        inicial = self.seguimiento(p)['contraste_tarea']
        self.assertEqual(inicial['veredicto'], 'contradicha_por_sqlite')
        self.assertEqual(inicial['estado_actual'], 'pendiente')
        self.assertNotIn('Detalle reservado', json.dumps(inicial))
        with e['conectar_tareas']() as db:
            db.execute("UPDATE tareas SET estado='completada'")
        paso = self.seguimiento(p)
        self.assertEqual(paso['contraste_tarea']['veredicto'], 'verificada')
        self.assertEqual(paso['decision_humana'], 'pendiente')
        self.assertEqual(paso['estado_reporte'], 'pendiente_verificacion')
        self.assertFalse(paso['verificacion_independiente'])
        self.assertFalse(paso['ejecutado_por_agente'])

    def test_referencia_ajena_o_no_citada(self):
        p = self.reporte_tarea('otra')
        enviar = self.env['agente_registrar_resultado']
        enviar(p)
        dato = self.seguimiento(p)['contraste_tarea']
        self.assertEqual(dato['veredicto'], 'sin_registro_en_proyecto')
        self.assertIsNone(dato['estado_actual'])
        self.assertNotIn('Detalle reservado', json.dumps(dato))
        p.paso_indice = 1
        self.env['consulta_ia_json'] = lambda *_: self.fail('Referencia fuera del paso')
        with self.assertRaises(HTTPException) as error:
            enviar(p)
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.seguimiento(p)['reportes'], 0)

    def test_correccion_de_estado_respeta_acuse_y_ultimo_reporte(self):
        p = self.reporte_tarea()
        enviar = self.env['agente_registrar_resultado']
        p.id_envio = uuid.uuid4()
        enviar(p)
        self.assertTrue(enviar(p)['reutilizado'])
        p.afirmacion_tarea.estado_afirmado = 'pendiente'
        with self.assertRaises(HTTPException) as error:
            enviar(p)
        self.assertEqual(error.exception.status_code, 409)
        p.id_envio = None
        self.assertFalse(enviar(p)['reutilizado'])
        self.assertEqual(self.seguimiento(p)['contraste_tarea']['veredicto'], 'verificada')
        p.afirmacion_tarea = None
        self.assertFalse(enviar(p)['reutilizado'])
        self.assertEqual(self.seguimiento(p)['reportes'], 3)
        self.assertIsNone(self.seguimiento(p).get('contraste_tarea'))

    def test_previa_sin_escritura_y_lectura_de_afirmacion_danada(self):
        p = self.reporte_tarea()
        p.confirmar = False
        enviar = self.env['agente_registrar_resultado']
        self.assertEqual(enviar(p)['contraste_tarea']['veredicto'], 'contradicha_por_sqlite')
        self.assertEqual(self.seguimiento(p)['reportes'], 0)
        p.confirmar = True
        rid = enviar(p)['reporte_id']
        with self.env['agente_db']() as db:
            db.execute("UPDATE eventos_agente SET detalle='{' WHERE tipo=?",
                       (f'afirmacion_tarea_{rid}',))
        paso = self.seguimiento(p)
        self.assertEqual(paso['contraste_tarea']['veredicto'], 'registro_invalido')
        self.assertFalse(paso['verificacion_independiente'])

    def test_base_ausente_no_oculta_reporte_ni_crea_archivo(self):
        p = self.reporte_tarea()
        self.env['agente_registrar_resultado'](p)
        ruta = Path(self.env['TASK_DB']).with_name('ausente.db')
        self.env['TASK_DB'] = str(ruta)
        paso = self.seguimiento(p)
        self.assertEqual(paso['reportes'], 1)
        self.assertEqual(paso['contraste_tarea']['veredicto'], 'no_disponible')
        self.assertFalse(ruta.exists())

    def test_reintento_exacto_recupera_reporte_sin_evaluar_ni_duplicar(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        otra = e['autonomia_ejecutar_ciclo'](self.objetivo('otra'))['mision_id']
        llamadas = []
        def evaluar(*_):
            llamadas.append(1)
            return {'confianza': 'media'}
        e['consulta_ia_json'] = evaluar
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
            resultado='Caja localizada', evidencia='Folio 123', confirmar=True)
        enviar = e['agente_registrar_resultado']
        primero = enviar(peticion)
        segundo = enviar(peticion)
        self.assertEqual(len(llamadas), 1)
        self.assertFalse(primero['reutilizado'])
        self.assertTrue(segundo['reutilizado'])
        self.assertEqual(segundo['reporte_id'], primero['reporte_id'])
        self.assertEqual(segundo['evaluacion_provisional'], {'confianza': 'media'})
        self.assertFalse(segundo['verificacion_independiente'])
        self.assertFalse(segundo['modificaciones_externas'])
        self.assertEqual(len(e['autonomia_lecciones']('ruta')['resultados_previos']), 1)
        with e['agente_db']() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM eventos_agente WHERE tipo='resultado_reportado'").fetchone()[0], 1)
        peticion.confirmar = False
        self.assertEqual(enviar(peticion)['estado'], 'vista_previa')
        peticion.confirmar = True
        peticion.mision_id = otra
        self.assertNotEqual(enviar(peticion)['reporte_id'], primero['reporte_id'])
        peticion.mision_id = mid
        peticion.evidencia = 'Folio 124'
        nuevo = enviar(peticion)
        self.assertFalse(nuevo['reutilizado'])
        paso = e['agente_detalle_mision'](mid)['seguimiento_pasos'][0]
        self.assertEqual(paso['reportes'], 2)
        self.assertEqual(paso['ultimo_reporte_id'], nuevo['reporte_id'])
        self.assertEqual(len(llamadas), 3)

    def test_reenvio_tardio_con_id_respeta_correccion_posterior(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        def enviar(clave, evidencia):
            return e['agente_registrar_resultado'](e['SolicitudResultadoAgente'](
                mision_id=mid, paso_indice=0, resultado='Caja ubicada',
                evidencia=evidencia, confirmar=True, id_envio=clave))
        clave = uuid.uuid4()
        inicial = enviar(clave, 'Folio 123')
        distinto = enviar(uuid.uuid4(), 'Folio 123')
        self.assertNotEqual(inicial['reporte_id'], distinto['reporte_id'])
        corregido = enviar(uuid.uuid4(), 'Folio 124')
        e['consulta_ia_json'] = lambda *_: self.fail('No debe evaluar reintentos ni conflictos')
        self.assertEqual(enviar(clave, 'Folio 123')['reporte_id'], inicial['reporte_id'])
        with self.assertRaises(HTTPException) as error:
            enviar(clave, 'Folio 125')
        self.assertEqual(error.exception.status_code, 409)
        paso = e['agente_detalle_mision'](mid)['seguimiento_pasos'][0]
        self.assertEqual(paso['ultimo_reporte_id'], corregido['reporte_id'])
        self.assertEqual(paso['reportes'], 3)
        self.assertEqual(e['autonomia_lecciones']('ruta')['resultados_previos'][0]['evidencia_reportada'], 'Folio 124')

    def test_envio_en_curso_no_duplica_y_libera_tras_error(self):
        from concurrent.futures import ThreadPoolExecutor
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
            resultado='Caja ubicada', evidencia='Folio 123', confirmar=True, id_envio=uuid.uuid4())
        inicio, continuar = threading.Event(), threading.Event()
        def interrumpir(*_):
            if inicio.is_set():
                self.fail('Se repitió la llamada al evaluador')
            inicio.set()
            continuar.wait(5)
            raise HTTPException(502, 'Fallo simulado')
        e['consulta_ia_json'] = interrumpir
        enviar = e['agente_registrar_resultado']
        with ThreadPoolExecutor(max_workers=1) as pool:
            tarea = pool.submit(enviar, peticion)
            try:
                self.assertTrue(inicio.wait(3))
                with self.assertRaises(HTTPException) as en_curso:
                    enviar(peticion)
                self.assertEqual(en_curso.exception.status_code, 409)
            finally:
                continuar.set()
            with self.assertRaises(HTTPException) as fallo:
                tarea.result(timeout=5)
            self.assertEqual(fallo.exception.status_code, 502)
        self.assertEqual(e['agente_aprendizajes']()['resultados'], [])
        e['consulta_ia_json'] = self.modelo
        self.assertFalse(enviar(peticion)['reutilizado'])
        self.assertTrue(enviar(peticion)['reutilizado'])
        self.assertEqual(len(e['agente_aprendizajes']()['resultados']), 1)

    def test_dos_trabajadores_con_la_misma_base_escriben_un_solo_reporte(self):
        from concurrent.futures import ThreadPoolExecutor
        from types import FunctionType
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
            resultado='Caja ubicada', evidencia='Folio 123', confirmar=True, id_envio=uuid.uuid4())
        barrera = threading.Barrier(2, timeout=5)
        def evaluar(*_):
            barrera.wait()
            return {'confianza': 'media'}
        def trabajador():
            # Bloqueos independientes, misma base SQLite temporal.
            local = dict(e, AGENT_LOCK=threading.RLock(), _REPORTES_EN_CURSO=set(),
                         consulta_ia_json=evaluar)
            for nombre in ('agente_registrar_resultado', '_evaluar_y_registrar'):
                f = e[nombre]
                local[nombre] = FunctionType(f.__code__, local, nombre, f.__defaults__)
            return local['agente_registrar_resultado'](peticion)
        with ThreadPoolExecutor(max_workers=2) as pool:
            trabajos = [pool.submit(trabajador) for _ in range(2)]
            respuestas = [trabajo.result(timeout=10) for trabajo in trabajos]
        self.assertEqual({r['reutilizado'] for r in respuestas}, {True, False})
        self.assertEqual(len({r['reporte_id'] for r in respuestas}), 1)
        self.assertEqual(len(e['agente_aprendizajes']()['resultados']), 1)

    def test_error_al_guardar_acuse_revierte_reporte_y_evento(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
            resultado='Caja ubicada', evidencia='Folio 123', confirmar=True, id_envio=uuid.uuid4())
        with e['agente_db']() as db:
            db.execute("""CREATE TRIGGER fallo_acuse BEFORE INSERT ON eventos_agente
                          WHEN NEW.tipo GLOB 'acuse_reporte_*'
                          BEGIN SELECT RAISE(ABORT, 'Fallo simulado'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            e['agente_registrar_resultado'](peticion)
        with e['agente_db']() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM resultados_agente').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM eventos_agente WHERE tipo='resultado_reportado'").fetchone()[0], 0)
            db.execute('DROP TRIGGER fallo_acuse')
        self.assertFalse(e['agente_registrar_resultado'](peticion)['reutilizado'])

    def test_reporte_sin_sustento_no_consulta_modelo_ni_escribe(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        e['consulta_ia_json'] = lambda *args: self.fail('No debe llamar al evaluador')
        for resultado, evidencia in [('     ', 'Registro de prueba'), ('Listo', '     '),
                                     ('Listo', '  x  '), ('Listo', '.....'),
                                     ('Caja ubicada', '  CAJA   ubicada  ')]:
            with self.subTest(resultado=resultado, evidencia=evidencia):
                peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
                    resultado=resultado, evidencia=evidencia, confirmar=True)
                with self.assertRaises(HTTPException) as fallo:
                    e['agente_registrar_resultado'](peticion)
                self.assertEqual(fallo.exception.status_code, 422)
        with e['agente_db']() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM resultados_agente').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM eventos_agente WHERE tipo='resultado_reportado'").fetchone()[0], 0)

    def test_seguimiento_aislado_no_confunde_decision_reporte_y_verificacion(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        otra = e['autonomia_ejecutar_ciclo'](self.objetivo('otra'))['mision_id']
        def paso(mision):
            return e['agente_detalle_mision'](mision)['seguimiento_pasos'][0]
        inicial = paso(otra)
        self.assertEqual(inicial['decision_humana'], 'pendiente')
        self.assertEqual(inicial['reportes'], 0)
        e['agente_decidir'](e['SolicitudDecisionAgente'](
            mision_id=mid, paso_indice=0, aprobar=True, confirmar=True))
        self.assertEqual(paso(mid)['decision_humana'], 'aprobado')
        self.assertFalse(paso(mid)['ejecutado_por_agente'])
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=0,
            resultado='Caja ubicada', evidencia='Etiqueta del registro 123')
        self.assertFalse(e['agente_registrar_resultado'](peticion)['cambios'])
        self.assertEqual(paso(mid)['reportes'], 0)
        peticion.confirmar = True
        e['consulta_ia_json'] = lambda *_: {'verificado': True, 'ejecutado': True}
        respuesta = e['agente_registrar_resultado'](peticion)
        self.assertFalse(respuesta['verificacion_independiente'])
        self.assertEqual(respuesta['evaluacion_provisional'], {})
        final = paso(mid)
        self.assertEqual(final['reportes'], 1)
        self.assertEqual(final['estado_reporte'], 'pendiente_verificacion')
        self.assertFalse(final['ejecutado_por_agente'])
        self.assertFalse(final['verificacion_independiente'])
        self.assertEqual(inicial, paso(otra))
        self.assertNotIn('Etiqueta del registro', json.dumps(final))
        self.assertEqual(e['autonomia_lecciones']('ruta')['resultados_previos'][0]['evaluacion_provisional'], {})

    def test_recuperacion_de_evaluador_y_seguimiento_por_paso(self):
        e = self.env
        def modelo(sistema, datos):
            respuesta = self.modelo(sistema, datos)
            if 'pasos' in respuesta:
                respuesta['pasos'].append(dict(respuesta['pasos'][0], descripcion='Leer registro'))
            return respuesta
        e['consulta_ia_json'] = modelo
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        e['agente_decidir'](e['SolicitudDecisionAgente'](
            mision_id=mid, paso_indice=0, aprobar=False, confirmar=True))
        peticion = e['SolicitudResultadoAgente'](mision_id=mid, paso_indice=1,
            resultado='Cotejado el registro', evidencia='Folio 112', confirmar=True)
        def fallo(*_):
            raise HTTPException(502, 'Fallo simulado')
        e['consulta_ia_json'] = fallo
        with self.assertRaises(HTTPException):
            e['agente_registrar_resultado'](peticion)
        self.assertEqual([p['reportes'] for p in e['agente_detalle_mision'](mid)['seguimiento_pasos']], [0, 0])
        e['consulta_ia_json'] = lambda *_: {'confianza': 'media', 'lecciones': ['Comparar folios']}
        r = e['agente_registrar_resultado'](peticion)
        self.assertEqual(r['evaluacion_provisional']['confianza'], 'media')
        a, b = e['agente_detalle_mision'](mid)['seguimiento_pasos']
        self.assertEqual((a['decision_humana'], a['reportes']), ('rechazado', 0))
        self.assertEqual((b['decision_humana'], b['reportes']), ('pendiente', 1))
        self.assertFalse(b['verificacion_independiente'])

    def test_reporte_antiguo_incompleto_sigue_visible_sin_ser_prueba(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        with e['agente_db']() as db:
            db.execute('INSERT INTO resultados_agente (mision_id,paso_indice,resultado,evidencia,evaluacion_json) VALUES (?,?,?,?,?)',
                       (mid, 0, 'Caja ubicada', '     ', '{}'))
        paso = e['agente_detalle_mision'](mid)['seguimiento_pasos'][0]
        self.assertEqual(paso['reportes'], 1)
        self.assertEqual(paso['estado_reporte'], 'evidencia_insuficiente')
        self.assertFalse(paso['verificacion_independiente'])
        self.assertEqual(e['autonomia_lecciones']('ruta')['resultados_previos'], [])

    def test_evaluacion_antigua_invalida_no_bloquea_otras_pruebas(self):
        e = self.env
        mid = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        with e['agente_db']() as db:
            for valor in ('{"confianza":"alta","verificado":true}', '{'):
                db.execute('INSERT INTO resultados_agente (mision_id,paso_indice,resultado,evidencia,evaluacion_json) VALUES (?,?,?,?,?)',
                           (mid, 0, 'Registro revisado', 'Folio 123', valor))
        historial = e['agente_aprendizajes']()['resultados']
        self.assertFalse(historial[0]['verificacion_independiente'])
        self.assertEqual([r['evaluacion'] for r in historial], [{}, {'confianza': 'alta'}])
        previos = e['autonomia_lecciones']('ruta')['resultados_previos']
        self.assertEqual([r['evaluacion_provisional'] for r in previos], [{}, {'confianza': 'alta'}])
        self.assertEqual(e['agente_detalle_mision'](mid)['seguimiento_pasos'][0]['reportes'], 2)

    def test_memoria_y_revision(self):
        e = self.env
        ciclo = e['autonomia_ejecutar_ciclo']
        r = ciclo(self.oid)
        mid = r['mision_id']
        self.assertTrue(r['experiencias']['plan_auditoria']['estructura_valida'])
        self.assertTrue(self.inputs[-1]['observaciones_para_revision']['errores_estructurales'])
        self.assertFalse(e['cargar_mision_agente'](mid)['plan']['pasos'][0]['ejecutado'])
        self.assertEqual(ciclo(self.oid)['estado'], 'no_corresponde_aun')
        for i in range(5):
            e['agente_registrar_resultado'](e['SolicitudResultadoAgente'](
                mision_id=mid, paso_indice=0, resultado='x'*500, evidencia='y'*500,
                id_envio=uuid.uuid4(), confirmar=True))
        self.assertEqual(len(e['autonomia_lecciones']('ruta')['resultados_previos']), 5)
        e['autonomia_evaluar'](e['EvaluacionHumanaAutonoma'](
            mision_id=mid, puntuacion=85, observaciones='Paquete 42 adelante', confirmar=True))
        ciclo(self.oid, forzar=True)
        for entrada in self.inputs[-2:]:
            memoria = entrada['experiencias_reportadas']
            self.assertLessEqual(len(memoria), 2800)
            self.assertIn('Paquete 42 adelante', memoria)
            self.assertTrue(json.loads(memoria)['resultados_previos'])
        ciclo(self.objetivo('otra'))
        self.assertNotIn('Paquete 42 adelante', self.inputs[-1]['experiencias_reportadas'])

    def registrar_correccion(self):
        e = self.env
        mision = e['autonomia_ejecutar_ciclo'](self.oid)['mision_id']
        e['autonomia_evaluar'](e['EvaluacionHumanaAutonoma'](
            mision_id=mision, puntuacion=70, observaciones='Paquete 42 atrás', confirmar=True))
        e['autonomia_evaluar'](e['EvaluacionHumanaAutonoma'](
            mision_id=mision, puntuacion=90, observaciones='Corrección: paquete 42 adelante', confirmar=True))
        self.inputs.clear()
        self.auditorias.clear()

    def test_mision_directa_consulta_correcciones_en_plan_critica_y_revision(self):
        self.registrar_correccion()
        e = self.env
        objetivo = 'Verificar ubicación del paquete 42'
        for proyecto in ('RUTA', 'otra'):
            with self.subTest(proyecto=proyecto):
                self.inputs.clear()
                self.auditorias.clear()
                salida = e['agente_crear_mision'](e['SolicitudMisionAgente'](
                    proyecto=proyecto, objetivo=objetivo))
                self.assertFalse(salida['persistido'])
                self.assertEqual(salida['acciones_externas_ejecutadas'], 0)
                self.assertTrue(salida['requiere_aprobacion'])
                self.assertEqual((len(self.inputs), len(self.auditorias)), (2, 1))
                for entrada in self.inputs + self.auditorias:
                    self.assertEqual(entrada['objetivo'], objetivo)
                    memoria = entrada.get('experiencias_reportadas')
                    self.assertIsInstance(memoria, str)
                    notas = json.loads(memoria)['evaluaciones_humanas']
                    if proyecto == 'RUTA':
                        self.assertEqual(notas[0]['observaciones']['texto'], 'Corrección: paquete 42 adelante')
                    else:
                        self.assertEqual(notas, [])
        with e['agente_db']() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM misiones_agente').fetchone()[0], 1)

    def test_ciclo_recupera_notas_con_nombre_normalizado(self):
        self.registrar_correccion()
        r = self.env['autonomia_ejecutar_ciclo'](self.objetivo('RúTA'))
        self.assertEqual(r['experiencias']['evaluaciones_humanas_consultadas'], 2)
        self.assertIn('paquete 42 adelante', self.inputs[-1]['experiencias_reportadas'])
        self.assertEqual(self.inputs[0]['experiencias_reportadas'],
                         self.auditorias[0]['experiencias_reportadas'])

    def test_mision_desconocida_no_envia_contexto(self):
        self.registrar_correccion()
        e = self.env
        with self.assertRaises(HTTPException) as error:
            e['agente_crear_mision'](e['SolicitudMisionAgente'](
                proyecto='ruta extra', objetivo='Localizar paquete 42', guardar=True))
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.inputs + self.auditorias, [])

    def test_plan_vacio_no_consume_intervalo_y_permite_reintento(self):
        e = self.env
        e['consulta_ia_json'] = lambda *_: {'pasos': []}
        r = e['autonomia_ejecutar_ciclo'](self.oid)
        self.assertEqual(r['estado'], 'plan_invalido')
        self.assertFalse(r['cambios'])
        self.assertFalse(r['modificaciones_externas'])
        self.assertNotIn('mision_id', r)
        auditoria = r['experiencias']['plan_auditoria']
        self.assertFalse(auditoria['estructura_valida'])
        self.assertIn('plan_vacio', [x['codigo'] for x in auditoria['observaciones']])
        self.assertIsNone(e['autonomia_objetivo'](self.oid)['ultimo_ciclo'])
        with e['agente_db']() as db:
            for tabla in ('misiones_agente', 'eventos_agente', 'ciclos_autonomos'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM ' + tabla).fetchone()[0], 0)
        e['consulta_ia_json'] = self.modelo
        valido = e['autonomia_ejecutar_ciclo'](self.oid)
        self.assertEqual(valido['estado'], 'pendiente_revision_humana')
        self.assertTrue(valido['requiere_autorizacion'])
        self.assertFalse(valido['modificaciones_externas'])
        self.assertEqual(e['autonomia_ejecutar_ciclo'](self.oid)['estado'], 'no_corresponde_aun')

    def simular_criterios(self, *criterios):
        secuencia = iter(criterios)
        def modelo(sistema, datos):
            if 'observaciones_para_revision' not in datos:
                return {}
            self.inputs.append(datos)
            return {'pasos': [dict(descripcion='Buscar paquete 42', evidencia_ids=['42'],
                                   tipo='revisar_tarea_existente',
                                   criterio_verificacion=next(secuencia))]}
        self.env['consulta_ia_json'] = modelo

    def test_ciclo_conserva_criterio_y_explica_el_rechazo(self):
        e = self.env
        original = 'Cero etiquetas duplicadas'
        self.simular_criterios(original, 'Todo correcto')
        ciclo = e['autonomia_ejecutar_ciclo'](self.oid)
        mision = e['agente_detalle_mision'](ciclo['mision_id'])
        self.assertEqual(mision['plan']['pasos'][0]['criterio_verificacion'], original)
        self.assertIn('perdida_de_criterio_observable', ciclo['experiencias']['motivos_rechazo'])
        self.assertTrue(ciclo['requiere_autorizacion'])
        self.assertFalse(ciclo['modificaciones_externas'])
        self.assertFalse(mision['seguimiento_pasos'][0]['ejecutado_por_agente'])
        with e['agente_db']() as db:
            detalle, = db.execute('SELECT detalle_json FROM ciclos_autonomos WHERE id=?',
                                  (ciclo['ciclo_id'],)).fetchone()
        self.assertEqual(json.loads(detalle), ciclo['experiencias'])

    def test_mision_reintenta_sin_perder_criterio_ni_ejecutar(self):
        e = self.env
        final = 'Cada paquete tiene una etiqueta legible'
        self.simular_criterios('Cero paquetes sin etiqueta', 'Verificar que todo esté bien', final)
        salida = e['agente_crear_mision'](e['SolicitudMisionAgente'](
            proyecto='ruta', objetivo='Localizar paquete 42', iteraciones=2))
        primera, segunda = salida['criticas']
        self.assertFalse(primera['revision_adoptada'])
        self.assertIn('perdida_de_criterio_observable',
                      self.inputs[2]['observaciones_para_revision']['rechazo_previo'])
        self.assertTrue(segunda['revision_adoptada'])
        self.assertEqual(salida['plan']['pasos'][0]['criterio_verificacion'], final)
        self.assertFalse(salida['persistido'])
        self.assertEqual(salida['acciones_externas_ejecutadas'], 0)

    def test_revision_distingue_tarea_omitida_y_criterio_perdido_en_otra(self):
        e = self.env
        e['construir_contexto_cognitivo'] = lambda *_: ([{'id': '42'}, {'id': '43'}], {}, [], [])
        def modelo(sistema, datos):
            if 'observaciones_para_revision' not in datos:
                return {}
            paso = dict(descripcion='Revisar paquetes', evidencia_ids=['42', '43'],
                        criterio_verificacion='Cada paquete tiene una etiqueta legible')
            if datos['observaciones_para_revision']:
                paso.update(evidencia_ids=['42'], criterio_verificacion='Todo correcto')
            return {'pasos': [paso]}
        e['consulta_ia_json'] = modelo
        salida = e['agente_crear_mision'](e['SolicitudMisionAgente'](
            proyecto='ruta', objetivo='Verificar el listado de paquetes'))
        self.assertCountEqual(salida['criticas'][0]['motivos_rechazo'],
                              ['perdida_de_referencias', 'perdida_de_criterio_observable'])
        self.assertEqual(salida['plan']['pasos'][0]['evidencia_ids'], ['42', '43'])

    def test_mision_no_sustituye_criterio_por_porcentaje_sin_fuente(self):
        e = self.env
        original = 'Cada etiqueta coincide con el listado'
        self.simular_criterios(original, '95 % completado')
        salida = e['agente_crear_mision'](e['SolicitudMisionAgente'](
            proyecto='ruta', objetivo='Localizar paquete 42'))
        self.assertEqual(salida['plan']['pasos'][0]['criterio_verificacion'], original)
        self.assertFalse(salida['criticas'][0]['revision_adoptada'])

    def test_revision_fallida_conserva_ultima_mision_y_fecha(self):
        e = self.env
        valido = e['autonomia_ejecutar_ciclo'](self.oid)
        fecha = e['autonomia_objetivo'](self.oid)['ultimo_ciclo']
        for cambios, motivo in [({'evidencia_ids': ['otra']}, 'sin_evidencia_de_tarea'),
                                ({'criterio_verificacion': ''}, 'sin_criterio_verificacion'),
                                ({'dependencias_indices': [0]}, 'dependencia_original_no_resuelta')]:
            with self.subTest(motivo=motivo):
                paso = dict(descripcion='Buscar paquete 42', evidencia_ids=['42'],
                            criterio_verificacion='Leer etiqueta')
                paso.update(cambios)
                e['consulta_ia_json'] = lambda *_: {'pasos': [paso]}
                r = e['autonomia_ejecutar_ciclo'](self.oid, forzar=True)
                self.assertEqual(r['estado'], 'plan_invalido')
                avisos = r['experiencias']['plan_auditoria']['observaciones']
                self.assertIn(motivo, [a['codigo'] for a in avisos])
                self.assertEqual(e['autonomia_objetivo'](self.oid)['ultimo_ciclo'], fecha)
                with e['agente_db']() as db:
                    self.assertEqual(db.execute('SELECT id FROM misiones_agente').fetchall(),
                                     [(valido['mision_id'],)])
                    self.assertEqual(db.execute('SELECT id FROM ciclos_autonomos').fetchall(),
                                     [(valido['ciclo_id'],)])

    def test_trabajadores_concurrentes_guardan_un_ciclo_por_version_del_objetivo(self):
        from concurrent.futures import ThreadPoolExecutor
        from types import FunctionType

        e = self.env
        barrera = threading.Barrier(2, timeout=5)

        def planificar(*args, **kwargs):
            salida = e['_generar_mision_agente'](*args, **kwargs)
            barrera.wait()
            return salida

        def trabajador(forzar):
            # Dos trabajadores con bloqueos de proceso independientes y la misma SQLite.
            local = dict(e, AUTONOMY_LOCK=threading.RLock(), AGENT_LOCK=threading.RLock(),
                         _generar_mision_agente=planificar)
            funcion = e['autonomia_ejecutar_ciclo']
            ejecutar = FunctionType(funcion.__code__, local, funcion.__name__, funcion.__defaults__)
            return ejecutar(self.oid, forzar=forzar)

        with ThreadPoolExecutor(max_workers=2) as pool:
            for numero, forzar in enumerate((False, True), start=1):
                with self.subTest(forzar=forzar):
                    trabajos = [pool.submit(trabajador, forzar) for _ in range(2)]
                    respuestas = [t.result(timeout=10) for t in trabajos]
                    self.assertCountEqual([r['estado'] for r in respuestas],
                                          ['pendiente_revision_humana', 'no_corresponde_aun'])
                    with e['agente_db']() as db:
                        for tabla in ('ciclos_autonomos', 'misiones_agente'):
                            self.assertEqual(db.execute('SELECT COUNT(*) FROM '+tabla).fetchone()[0], numero)
                    omitido = next(r for r in respuestas if r['estado'] == 'no_corresponde_aun')
                    self.assertFalse(omitido['cambios'])
                    self.assertEqual(omitido['ultimo_ciclo'], e['autonomia_objetivo'](self.oid)['ultimo_ciclo'])

    def test_procesos_comparten_revision_y_liberan_reserva_al_terminar(self):
        import multiprocessing

        e = self.env
        ctx = multiprocessing.get_context('fork')
        dentro, continuar = ctx.Event(), ctx.Event()
        cuenta = ctx.Value('i', 0)
        generar = e['_generar_mision_agente']

        def contar(*args, **kwargs):
            with cuenta.get_lock():
                cuenta.value += 1
            if cuenta.value == 1:
                dentro.set()
                if not continuar.wait(10):
                    raise RuntimeError('Tiempo de espera agotado')
            return generar(*args, **kwargs)

        e['_generar_mision_agente'] = contar
        pedido = e['PeticionCicloAutonomo'](objetivo_id=self.oid)
        proceso = ctx.Process(target=e['autonomia_ciclo'], args=(pedido,))
        proceso.start()
        try:
            self.assertTrue(dentro.wait(5))
            for forzar in (False, True):
                repetido = e['autonomia_ciclo'](pedido.model_copy(update={'forzar': forzar}))
                self.assertEqual(repetido['estado'], 'ciclo_en_curso')
                self.assertFalse(repetido['cambios'])
            self.assertEqual(cuenta.value, 1)
        finally:
            continuar.set()
            proceso.join(5)
            if proceso.is_alive():
                proceso.kill()
                proceso.join()
        self.assertEqual(proceso.exitcode, 0)
        self.assertEqual(e['autonomia_ciclo'](pedido)['estado'], 'no_corresponde_aun')
        self.assertEqual(cuenta.value, 1)
        self.assertEqual(e['autonomia_ciclo'](pedido.model_copy(update={'forzar': True}))['estado'],
                         'pendiente_revision_humana')
        self.assertEqual(cuenta.value, 2)

    def test_interrupcion_de_proceso_deja_el_objetivo_disponible(self):
        import multiprocessing

        e = self.env
        ctx = multiprocessing.get_context('fork')
        dentro = ctx.Event()
        pedido = e['PeticionCicloAutonomo'](objetivo_id=self.oid)
        def trabajador():
            def interrumpible(*args, **kwargs):
                dentro.set()
                ctx.Event().wait(20)
            e['_generar_mision_agente'] = interrumpible
            e['autonomia_ciclo'](pedido)

        proceso = ctx.Process(target=trabajador)
        proceso.start()
        try:
            self.assertTrue(dentro.wait(5))
            self.assertEqual(e['autonomia_ciclo'](pedido)['estado'], 'ciclo_en_curso')
            otro = pedido.model_copy(update={'objetivo_id': self.objetivo('otra')})
            self.assertEqual(e['autonomia_ciclo'](otro)['estado'], 'pendiente_revision_humana')
        finally:
            proceso.kill()
            proceso.join(5)
        self.assertFalse(proceso.is_alive())
        self.assertIsNone(e['autonomia_objetivo'](self.oid)['ultimo_ciclo'])
        self.assertTrue(e['autonomia_ciclo'](pedido)['requiere_autorizacion'])

    def test_pausa_confirmada_durante_revision_impide_guardar_mision(self):
        from concurrent.futures import ThreadPoolExecutor

        e = self.env
        generador = e['_generar_mision_agente']
        revisando, continuar = threading.Event(), threading.Event()
        def planificar(*args, **kwargs):
            salida = generador(*args, **kwargs)
            revisando.set()
            if not continuar.wait(5):
                raise RuntimeError('Faltó liberar el proveedor simulado')
            return salida
        e['_generar_mision_agente'] = planificar
        control = e['ControlObjetivoAutonomo'](objetivo_id=self.oid, activo=False, confirmar=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            ciclo = pool.submit(e['autonomia_ejecutar_ciclo'], self.oid)
            try:
                self.assertTrue(revisando.wait(5))
                pausa = pool.submit(e['autonomia_controlar'], control)
                self.assertFalse(pausa.result(timeout=2)['activo'])
            finally:
                continuar.set()
            with self.assertRaises(HTTPException) as error:
                ciclo.result(timeout=5)
        self.assertEqual(error.exception.status_code, 409)
        self.assertIsNone(e['autonomia_objetivo'](self.oid)['ultimo_ciclo'])
        with e['agente_db']() as db:
            for tabla in ('ciclos_autonomos', 'misiones_agente', 'eventos_agente'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+tabla).fetchone()[0], 0)
        control.activo = True
        e['autonomia_controlar'](control)
        self.assertEqual(e['autonomia_ejecutar_ciclo'](self.oid)['estado'], 'pendiente_revision_humana')

    def test_error_de_escritura_revierte_intervalo_mision_y_eventos(self):
        e = self.env
        with e['agente_db']() as db:
            db.execute("""CREATE TRIGGER fallo_ciclo BEFORE INSERT ON ciclos_autonomos
                          BEGIN SELECT RAISE(ABORT, 'Fallo simulado'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            e['autonomia_ejecutar_ciclo'](self.oid)
        self.assertIsNone(e['autonomia_objetivo'](self.oid)['ultimo_ciclo'])
        with e['agente_db']() as db:
            for tabla in ('ciclos_autonomos', 'misiones_agente', 'eventos_agente'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+tabla).fetchone()[0], 0)
            db.execute('DROP TRIGGER fallo_ciclo')
        self.assertEqual(e['autonomia_ejecutar_ciclo'](self.oid)['estado'], 'pendiente_revision_humana')

    def test_fallo_sin_escritura_parcial(self):
        def fallo(*a):
            raise RuntimeError('modelo no disponible')
        self.env['consulta_ia_json'] = fallo
        with self.assertRaises(RuntimeError):
            self.env['autonomia_ejecutar_ciclo'](self.oid)
        self.assertIsNone(self.env['autonomia_objetivo'](self.oid)['ultimo_ciclo'])
        with self.env['agente_db']() as db:
            for tabla in ('misiones_agente','ciclos_autonomos'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+tabla).fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
