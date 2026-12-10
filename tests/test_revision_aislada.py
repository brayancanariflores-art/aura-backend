"""Pruebas aisladas sin importar el servidor ni abrir la base de datos."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest


def paso(i, ref):
    return dict(indice=i, tipo='revisar_tarea_existente', evidencia_ids=[ref],
                criterio_verificacion='comprobar registro', dependencias_indices=[])


class Ciclo(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / 'main.py'
        tree = ast.parse(source.read_text(encoding='utf8'))
        names = {'_auditar_plan_estructural', '_comparar_planes', '_revisar_ciclo_cognitivo'}
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in names]
        self.env = dict(proyecto_validado=str, PeticionPlanAvanzado=SimpleNamespace,
                        consulta_ia_json=lambda *a: {}, normalizar_lista_texto=lambda x: [])
        exec(compile(tree, str(source), 'exec'), self.env)
        self.base = [paso(0, 'a'), paso(1, 'b')]

    def ciclo(self, *planes):
        it = iter(planes)
        self.contextos = []
        def generar(*args, **kwargs):
            self.contextos.append(kwargs.get('contexto_revision'))
            return {'pasos': next(it)}
        self.env['_generar_plan_avanzado'] = generar
        req = SimpleNamespace(proyecto='test', objetivo='test', max_pasos=4, iteraciones=len(planes)-1)
        return self.env['_revisar_ciclo_cognitivo'](req)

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

    def test_ambiguo(self):
        p = [paso(0,'a'), paso(1,'a')]
        r = self.ciclo(p, p)
        self.assertEqual(r['comparacion']['pasos_nuevos'], 2)
        self.assertEqual(r['comparacion']['cambios_prioridad'], [])
        self.assertFalse(r['cambios_sobre_memoria'])
        self.assertEqual(r['acciones_ejecutadas'], 0)


if __name__ == '__main__':
    unittest.main()
