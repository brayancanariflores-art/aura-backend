import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from adjuntos import Solucion, Soluciones, consultar_adjunto
from soluciones import Desarrollo


class LecturaMatematica(unittest.TestCase):
    def consulta(self, item):
        cliente = Mock()
        cliente.with_options.return_value.responses.parse.return_value = SimpleNamespace(
            status="completed", output_parsed=Soluciones(ejercicios=[item]))
        return consultar_adjunto(cliente, "modelo", {"type": "input_image", "image_url": "data:image/png;base64,"},
                                  "Resuelve el ejercicio de la foto.")

    def test_ecuacion_transcrita_reemplaza_calculo_incorrecto(self):
        error_modelo = Desarrollo(pasos=[], exacto="x=7", aproximacion="", nota="", lectura="x=7")
        item = Solucion(ejercicio="1", viga=None, fuerzas=None, esquemas=None,
                        desarrollo=error_modelo, ecuacion_lineal="3x+1=2")
        salida = self.consulta(item)
        ejercicio = salida["ejercicios"][0]
        self.assertEqual(ejercicio["exacto"], r"x=\frac{1}{3}")
        self.assertIn("3x+1=2", ejercicio["nota"])
        self.assertNotIn("x=7", salida["respuesta"])

    def test_ilegibilidad_bloquea_resultado(self):
        dato_inventado = Desarrollo(pasos=[], exacto="x=7", aproximacion="", nota="", lectura="x=7")
        item = Solucion(ejercicio="2", viga=None, fuerzas=None, esquemas=None,
                        desarrollo=dato_inventado, ecuacion_lineal="x=7",
                        datos_ilegibles=["signo del término a la derecha"])
        salida = self.consulta(item)
        self.assertEqual(salida["ejercicios"][0]["exacto"], "")
        self.assertIn("signo del término", salida["respuesta"])
        self.assertNotIn("x=7", salida["respuesta"])
