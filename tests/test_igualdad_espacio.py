"""Resultados aritméticos que el espacio de trabajo puede acreditar localmente."""
import json
import unittest

from espacio_chat import ConflictoDeEnvio, leer_resultados_guardados, resolver_espacio


class IgualdadEnEspacio(unittest.TestCase):
    def resultado(self, formula):
        respuesta = resolver_espacio(f'Espacio de trabajo\n```latex\n{formula}\n```')
        return respuesta['espacio'][0]

    def test_veredicto_y_valores_exactos(self):
        for formula, estado, valores in (
            (r'\frac{1 + 2}{4} = 0.5 + 0.25', 'igualdad_comprobada', ('3/4', '3/4')),
            (r'-(1 + 2) \times 4 + 1 = -10', 'requiere_revision', ('-11', '-10')),
            ('0.1 + 0.2 = 0.3', 'igualdad_comprobada', ('3/10', '3/10')),
            ('−2 × 3 = −6', 'igualdad_comprobada', ('-6', '-6')),
            ('.5 + .25 = .75', 'igualdad_comprobada', ('3/4', '3/4')),
            ('2.40E−3 × 5e+2 = 1.2', 'igualdad_comprobada', ('6/5', '6/5')),
            ('.5e-2 = 1/20', 'requiere_revision', ('1/200', '1/20')),
            ('8÷4·3=6', 'igualdad_comprobada', ('6', '6')),
        ):
            with self.subTest(formula=formula):
                r = self.resultado(formula)
                self.assertEqual(r['estado'], estado)
                self.assertEqual((r['izquierda'], r['derecha']), valores)
                self.assertIn(valores[0], r['detalle'])
                self.assertIn(valores[1], r['detalle'])

    def test_division_por_cero_en_igualdades_completas(self):
        for formula in ('1/0=1', '1÷0=2', r'1=\frac{2}{3-3}', '0*(1/0)=0', '-(1/0)+1=2', '1/0=2/0'):
            with self.subTest(formula=formula):
                r = self.resultado(formula)
                self.assertEqual(r['estado'], 'requiere_revision')
                self.assertEqual(r['motivo'], 'division_por_cero')
                self.assertIn('división por cero', r['detalle'])
                self.assertNotIn('izquierda', r)
                self.assertNotIn('derecha', r)

    def test_no_acredita_igualdades_fuera_de_alcance(self):
        for formula in ('x=x', '1/0=x', '1=1/0 trailing', '1=1=1', '2(3)=6', '1 2=12', '2**64=1',
                        '1e999999999=1', '1e200*1e200=1', '1e+=1', '1 e 2=100',
                        r'\frac{1}{2=0.5', '1+' * 60 + '1=61', '9'*100 + '=1'):
            with self.subTest(formula=formula):
                self.assertEqual(self.resultado(formula)['estado'], 'presentada')

    def test_evidencia_recuperada_corresponde_al_bloque(self):
        resultado = self.resultado('1/4 + 1/4 = 0.5')
        formula = resultado['fuente']
        for formato in ('tex', 'latex'):
            self.assertEqual(leer_resultados_guardados(json.dumps([resultado]), [[formato, formula]]),
                             [resultado])
        for formato, fuente, cambios in (
            ('csv', formula, {}),
            ('tex', '1/2 = 0.5', {}),
            ('latex', '1/2 = 1', {'fuente': '1/2 = 1'}),
            ('latex', formula, {'derecha': '1'}),
            ('latex', formula, {'tipo': 'tabla'}),
        ):
            with self.subTest(formato=formato, fuente=fuente, cambios=cambios):
                with self.assertRaises(ConflictoDeEnvio):
                    leer_resultados_guardados(json.dumps([{**resultado, **cambios}]), [[formato, fuente]])

    def test_recuperar_recalcula_el_detalle_y_contrasta_los_fallos(self):
        for fuente in ('3/2=1.5', '3/2=1', '3/0=1'):
            with self.subTest(fuente=fuente):
                original = self.resultado(fuente)
                guardado = dict(original, detalle='Valor antiguo: 82')
                plan = [['latex', original['fuente']]]
                recuperado, = leer_resultados_guardados(json.dumps([guardado]), plan)
                self.assertEqual(recuperado['detalle'], original['detalle'])
                for cambio in ({'derecha': '82'}, {'motivo': 'otro'}, {'fuente': '1=1'}):
                    with self.assertRaises(ConflictoDeEnvio):
                        leer_resultados_guardados(json.dumps([{**guardado, **cambio}]), plan)

    def test_recuperar_dependencias_distingue_orden_de_ejecucion(self):
        fuente = 'Preparar -> Revisar'
        bloque, = resolver_espacio('Espacio de trabajo\n```dependencias\n' + fuente + '\n```')['espacio']
        datos = json.dumps([dict(bloque, detalle='Se ejecutaron las tareas.')])
        recuperado, = leer_resultados_guardados(datos, [['dependencias', fuente]])
        self.assertEqual(recuperado['detalle'], bloque['detalle'])
