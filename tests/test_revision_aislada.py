"""Pruebas aisladas sin importar el servidor ni abrir la base de datos."""
import ast
import re
import revision_chat
from pathlib import Path
from types import SimpleNamespace
import unittest
from fastapi import HTTPException


def paso(i, ref):
    return dict(indice=i, tipo='revisar_tarea_existente', evidencia_ids=[ref],
                criterio_verificacion='comprobar registro', dependencias_indices=[])


class Ciclo(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / 'main.py'
        tree = ast.parse(source.read_text(encoding='utf8'))
        names = {'normalizar_recuerdo', '_auditar_plan_estructural', '_comparar_planes', '_revisar_ciclo_cognitivo'}
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in names]
        self.env = dict(re=re, revision_chat=revision_chat, es_informacion_segura=bool,
                        proyecto_validado=str, PeticionPlanAvanzado=SimpleNamespace, HTTPException=HTTPException,
                        consulta_ia_json=lambda *a: {}, normalizar_lista_texto=lambda x: [])
        exec(compile(tree, str(source), 'exec'), self.env)
        self.base = [paso(0, 'a'), paso(1, 'b')]

    def ciclo(self, *planes, opciones_chat=None):
        it = iter(planes)
        self.contextos = []
        def generar(*args, **kwargs):
            self.contextos.append(kwargs.get('contexto_revision'))
            return {'pasos': next(it)}
        self.env['_generar_plan_avanzado'] = generar
        req = SimpleNamespace(proyecto='test', objetivo='test', max_pasos=4, iteraciones=len(planes)-1)
        return self.env['_revisar_ciclo_cognitivo'](req, opciones_chat=opciones_chat)

    def test_invalido(self):
        r = self.ciclo([None], self.base)
        self.assertFalse(r['auditoria_inicial']['estructura_valida'])
        self.assertTrue(r['auditoria_final']['estructura_valida'])
        self.assertTrue(self.contextos[1]['errores_estructurales'])

    def test_menos_pasos(self):
        r = self.ciclo(self.base, [dict(paso(0,'a'), evidencia_ids=['a','b'])])
        self.assertEqual(r['plan_revisado']['pasos'], self.base)

    def test_referencia_perdida(self):
        r = self.ciclo(self.base, [paso(0,'a'), paso(1,'c')], self.base)
        self.assertEqual(self.contextos[2]['rechazo_previo'], ['perdida_de_referencias'])
        self.assertTrue(r['revisiones'][1]['revision_adoptada'])

    def test_dependencia(self):
        r = self.ciclo(self.base, [paso(0,'a'), dict(paso(1,'b'), dependencias_indices=[1])])
        self.assertFalse(r['revisiones'][0]['revision_adoptada'])

    def test_vacio(self):
        self.assertFalse(self.ciclo(self.base, [])['revisiones'][0]['revision_adoptada'])

    def test_no_reemplaza_un_resultado_concreto_por_una_frase_vaga(self):
        claro = dict(paso(0, 'a'), descripcion='Comprobar el inventario',
                     criterio_verificacion='Cero etiquetas duplicadas')
        vago = dict(claro, criterio_verificacion='Verificar que todo esté bien')
        r = self.ciclo([claro], [vago], [claro], opciones_chat=0)
        self.assertFalse(r['revisiones'][0]['revision_adoptada'])
        self.assertIn('perdida_de_criterio_observable', self.contextos[2]['rechazo_previo'])
        self.assertTrue(r['revisiones'][1]['revision_adoptada'])
        self.assertEqual(r['plan_revisado']['pasos'], [claro])
        self.assertEqual(r['acciones_ejecutadas'], 0)

    def test_conserva_cobertura_por_referencia_si_se_reordenan_pasos(self):
        a = dict(paso(0, 'a'), descripcion='Revisar cajas', criterio_verificacion='Cero cajas sin etiqueta')
        b = dict(paso(1, 'b'), descripcion='Revisar bolsas', criterio_verificacion='Todo correcto')
        nuevo_b = dict(b, indice=0, criterio_verificacion='Cada bolsa tiene un número')
        nuevo_a = dict(a, indice=1, criterio_verificacion='Verificar')
        r = self.ciclo([a, b], [nuevo_b, nuevo_a], opciones_chat=0)
        self.assertFalse(r['revisiones'][0]['revision_adoptada'])
        self.assertEqual(r['plan_revisado']['pasos'], [a, b])
        mejor = self.ciclo([a, b], [nuevo_b, dict(a, indice=1)], opciones_chat=0)
        self.assertTrue(mejor['revisiones'][0]['revision_adoptada'])

    def test_no_considera_evidencia_un_porcentaje_sin_fuente(self):
        a = dict(paso(0, 'a'), descripcion='Cotejar listado', criterio_verificacion='90 % completado')
        b = dict(a, criterio_verificacion='Falta definir')
        r = self.ciclo([a], [b], opciones_chat=0)
        self.assertTrue(r['revisiones'][0]['revision_adoptada'])

    def test_recupera_ultimo_plan_auditado_sin_repetir_consulta(self):
        inicial = self.base
        revisado = [dict(paso(0, 'a'), prioridad_provisional='alta'), paso(1, 'b')]
        for etapa in ('critica', 'revision'):
            with self.subTest(etapa=etapa):
                llamadas = []
                def generar(*args, **kwargs):
                    llamadas.append('plan')
                    if llamadas.count('plan') == 1:
                        return {'pasos': inicial}
                    if llamadas.count('plan') == 2:
                        return {'pasos': revisado}
                    raise HTTPException(504, 'plazo ficticio')
                def criticar(*args):
                    llamadas.append('critica')
                    if etapa == 'critica' and llamadas.count('critica') == 2:
                        raise HTTPException(502, 'respuesta vacia ficticia')
                    return {}
                self.env.update(_generar_plan_avanzado=generar, consulta_ia_json=criticar)
                req = SimpleNamespace(proyecto='test', objetivo='test', max_pasos=4, iteraciones=2)
                r = self.env['_revisar_ciclo_cognitivo'](req, permitir_parcial=True)
                self.assertEqual(r['estado'], 'revision_interrumpida')
                self.assertFalse(r['revision_completa'])
                self.assertEqual(r['interrupcion']['etapa'], etapa)
                self.assertEqual(r['interrupcion']['iteracion'], 2)
                self.assertEqual(r['plan_revisado']['pasos'], revisado)
                self.assertTrue(r['auditoria_final']['estructura_valida'])
                self.assertFalse(r['mejora_demostrada'])
                self.assertEqual(r['acciones_ejecutadas'], 0)
                self.assertFalse(r['cambios_sobre_memoria'])
                self.assertTrue(r['autorizacion_humana_obligatoria'])
                self.assertNotIn('ficticia', str(r))
                self.assertEqual(llamadas, ['plan','critica','plan','critica']
                                 + (['plan'] if etapa == 'revision' else []))
                self.assertTrue(r['revisiones'][0]['revision_adoptada'])
                if etapa == 'revision':
                    self.assertFalse(r['revisiones'][1]['revision_adoptada'])
                    self.assertEqual(r['revisiones'][1]['motivos_rechazo'], ['revision_interrumpida'])

    def test_parcial_no_permite_persistir_ni_eludir_rechazo(self):
        self.env['_generar_plan_avanzado'] = lambda *a, **k: {'pasos': self.base}
        req = SimpleNamespace(proyecto='test', objetivo='test', max_pasos=4, iteraciones=1)
        for permitir, codigo, detalle in (
                (False, 504, 'plazo ficticio'),
                (True, 422, 'proyecto inválido'),
                (True, 502, 'La solicitud de revisión fue rechazada por el proveedor.')):
            with self.subTest(permitir=permitir, codigo=codigo):
                def fallo(*a):
                    raise HTTPException(codigo, detalle)
                self.env['consulta_ia_json'] = fallo
                with self.assertRaises(HTTPException) as exc:
                    self.env['_revisar_ciclo_cognitivo'](req, permitir_parcial=permitir)
                self.assertEqual(exc.exception.status_code, codigo)

    def test_ambiguo(self):
        p = [paso(0,'a'), paso(1,'a')]
        r = self.ciclo(p, p)
        self.assertEqual(r['comparacion']['pasos_nuevos'], 2)
        self.assertEqual(r['comparacion']['cambios_prioridad'], [])
        self.assertFalse(r['cambios_sobre_memoria'])
        self.assertEqual(r['acciones_ejecutadas'], 0)


if __name__ == '__main__':
    unittest.main()
