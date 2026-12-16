"""Resultados aritméticos que el espacio de trabajo puede acreditar localmente."""
import unittest

from espacio_chat import resolver_espacio


class IgualdadEnEspacio(unittest.TestCase):
    def resultado(self, formula):
        respuesta = resolver_espacio(f'Espacio de trabajo\n```latex\n{formula}\n```')
        return respuesta['espacio'][0]

    def test_veredicto_y_valores_exactos(self):
        for formula, estado, valores in (
            (r'\frac{1 + 2}{4} = 0.5 + 0.25', 'igualdad_comprobada', ('3/4', '3/4')),
            (r'-(1 + 2) \times 4 + 1 = -10', 'requiere_revision', ('-11', '-10')),
            ('0.1 + 0.2 = 0.3', 'igualdad_comprobada', ('3/10', '3/10')),
        ):
            with self.subTest(formula=formula):
                r = self.resultado(formula)
                self.assertEqual(r['estado'], estado)
                self.assertEqual((r['izquierda'], r['derecha']), valores)
                self.assertIn(valores[0], r['detalle'])
                self.assertIn(valores[1], r['detalle'])

    def test_division_por_cero_en_igualdades_completas(self):
        for formula in ('1/0=1', r'1=\frac{2}{3-3}', '0*(1/0)=0', '-(1/0)+1=2', '1/0=2/0'):
            with self.subTest(formula=formula):
                r = self.resultado(formula)
                self.assertEqual(r['estado'], 'requiere_revision')
                self.assertEqual(r['motivo'], 'division_por_cero')
                self.assertIn('división por cero', r['detalle'])
                self.assertNotIn('izquierda', r)
                self.assertNotIn('derecha', r)

    def test_no_acredita_igualdades_fuera_de_alcance(self):
        for formula in ('x=x', '1/0=x', '1=1/0 trailing', '1=1=1', '2(3)=6', '1 2=12', '2**64=1',
                        r'\frac{1}{2=0.5', '1+' * 60 + '1=61', '9'*100 + '=1'):
            with self.subTest(formula=formula):
                self.assertEqual(self.resultado(formula)['estado'], 'presentada')
