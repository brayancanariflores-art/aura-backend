import json
import unittest

from logica_chat import resolver_logica
from logica_hablantes import formalizar_hablantes


ISLA = ('Determina la solución lógica de esta isla. Solo hay dos habitantes, A y B. '
        'Cada uno o siempre dice la verdad o siempre miente. A afirma «Todos somos mentirosos». '
        'B afirma «Exactamente uno de nosotros dice la verdad». ¿Quién dice la verdad? '
        'Justifica si hay una solución única.')


class TestHablantes(unittest.TestCase):
    def verificar(self, pregunta):
        propuesta = formalizar_hablantes(pregunta)
        self.assertIsNotNone(propuesta)
        for premisa in propuesta['premisas']:
            self.assertIn(premisa['cita'], pregunta)
        return resolver_logica(json.dumps(propuesta), pregunta)['verificacion_logica']

    def test_cuantificadores(self):
        e = self.verificar(ISLA)
        self.assertEqual(e['asignaciones'], 4)
        self.assertEqual(self.verificar(ISLA.replace('Todos somos', 'Todos  \nsomos')), e)
        self.assertEqual(e['valores_fijos'], {'A': False, 'B': True})
        for cantidad, estado in [('Al menos uno', 'solucion_unica'), ('Ninguno', 'sin_solucion')]:
            self.assertEqual(self.verificar(ISLA.replace('Exactamente uno', cantidad))['estado'], estado)

    def test_orden_comillas_y_negacion(self):
        q = ('En una isla hay exactamente dos personas: X y Y. Cada persona siempre miente '
             'o siempre dice la verdad. Y dice: “X no miente.” X declara: "Y dice la verdad". '
             '¿Quién miente?')
        self.assertEqual(self.verificar(q)['compatibles'], 2)
        self.assertEqual(self.verificar(q.replace('no miente', 'miente'))['compatibles'], 0)
        otra = q.replace('“X no miente.”', 'Ambos mentimos.').replace('"Y dice la verdad"', 'Y miente')
        self.assertEqual(self.verificar(otra)['valores_fijos'], {'X': True, 'Y': False})

    def test_cuantificador_sobre_los_dos_habitantes(self):
        # El dominio ya está cerrado por el enunciado. La cita se mantiene literal.
        for cantidad in ('Exactamente uno', 'Solo uno', 'Al menos uno', 'Ninguno'):
            for accion in ('dice la verdad', 'miente'):
                original = ISLA.replace('Exactamente uno de nosotros dice la verdad',
                                        f'{cantidad} de nosotros {accion}')
                esperado = self.verificar(original)
                for alcance in ('', ' de los dos', ' de nosotros dos'):
                    with self.subTest(cantidad=cantidad, accion=accion, alcance=alcance):
                        variante = original.replace(' de nosotros', alcance)
                        self.assertEqual(self.verificar(variante), esperado)

        for alcance in (' de ellos tres', ' de los visitantes', ' de nosotros y C'):
            self.assertIsNone(formalizar_hablantes(ISLA.replace(' de nosotros', alcance)))

    def test_rechaza_ambiguedad_y_condiciones_extra(self):
        for q in (None, ISLA + ' A es veraz.', ISLA.replace('Solo hay', 'No hay'),
                  ISLA.replace('dos habitantes, A y B', 'tres habitantes, A, B y C'),
                  ISLA.replace('B afirma', 'A afirma'), ISLA.replace('A y B', 'A y A'),
                  ISLA.replace('A afirma', 'A no afirma'), ISLA.replace('B afirma', 'C afirma'),
                  ISLA.replace('Todos somos', 'No todos somos'), ISLA.replace('«Todos', '“Todos'),
                  ISLA.replace('Todos somos mentirosos', 'C miente'),
                  ISLA.replace('siempre miente', 'a veces miente'),
                  ISLA.replace('Todos somos mentirosos', 'Todos somos mentirosos si llueve')):
            with self.subTest(pregunta=q):
                self.assertIsNone(formalizar_hablantes(q))
