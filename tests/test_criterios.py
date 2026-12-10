"""Controles deterministas de planes sin servicios externos."""
from copy import deepcopy
import re
import unicodedata
import unittest

import revision_chat as revision


def normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto.casefold())
    return ' '.join(re.findall(r'\w+', ''.join(c for c in texto if not unicodedata.combining(c))))


def plan(*criterios):
    return {'pasos': [
        dict(indice=i, descripcion='Revisar las etiquetas', criterio_verificacion=c,
             evidencia_ids=['t1']) for i, c in enumerate(criterios)]}


def cierre(datos, informe=False):
    return ' '.join(revision.cierre(datos, datos, 0, informe, normalizar, bool))


class Criterios(unittest.TestCase):
    def test_vagos(self):
        for c in ('', 'Verificar que todo esté bien.', 'Confirmar que se cumpla la meta',
                  'Medir el avance', 'Revisar las etiquetas.', 'Por definir', 'OK'):
            with self.subTest(c=c):
                avisos = revision.omisiones(plan(c), 0, normalizar, bool)
                self.assertIn('verificación en 1.', avisos[0])

    def test_observables(self):
        datos = plan('Cada caja tiene una etiqueta legible', 'El conteo coincide con el manifiesto',
                     'Cero duplicados', 'Las 4 pruebas pasan')
        self.assertEqual(revision.omisiones(datos, 0, normalizar, bool), [])
        self.assertEqual(cierre(datos), '')

    def test_pregunta_unica_y_sin_mutaciones(self):
        datos = plan('0 errores', 'Verificar', 'Todo correcto')
        datos['preguntas_pendientes'] = ['¿Qué más?']
        copia = deepcopy(datos)
        salida = cierre(datos)
        self.assertIn('pasos 2, 3', salida)
        self.assertIn('paso 2?', salida)
        self.assertEqual(salida.count('?'), 1)
        self.assertEqual(datos, copia)

    def test_informe_tiene_prioridad(self):
        salida = cierre(plan('Validar resultados'), True)
        self.assertIn('fragmento', salida)
        self.assertEqual(salida.count('?'), 1)

    def test_conserva_controles(self):
        avisos = revision.omisiones(plan('Todo bien', 'Avance 90%'), 2, normalizar, bool)
        self.assertEqual(len(avisos), 3)

    def test_revision_corregida(self):
        salida = revision.cierre(plan('Sin cajas duplicadas'), plan('Validar'), 0,
                                 False, normalizar, bool)
        self.assertEqual(salida, [])
