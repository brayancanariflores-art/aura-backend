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

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field


class Integracion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(__file__).resolve().parents[1] / 'main.py'
        tree = ast.parse(path.read_text(encoding='utf8'))
        names = set("""
            PeticionPlanAvanzado PeticionCicloCognitivo SolicitudMisionAgente
            ObjetivoAutonomo EvaluacionHumanaAutonoma SolicitudResultadoAgente
            agente_db inicializar_agente autonomia_inicializar autonomia_crear_objetivo
            autonomia_objetivo autonomia_ejecutar_ciclo _seleccionar_experiencias autonomia_lecciones autonomia_evaluar
            agente_registrar_resultado cargar_mision_agente _guardar_mision_agente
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
        self.env = dict(globals(), AGENT_DB=str(Path(tmp.name)/'test.db'),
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
                mision_id=mid, paso_indice=0, resultado='x'*500, evidencia='y'*500, confirmar=True))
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
