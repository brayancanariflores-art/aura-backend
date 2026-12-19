import unittest
from ecuaciones_lineales import responder_ecuacion_lineal


class EcuacionesLineales(unittest.TestCase):
    def test_solucion_exacta(self):
        resultado = responder_ecuacion_lineal("Resuelve 3x+1=2")
        self.assertIn(r"x=\frac{1}{3}", resultado)
        self.assertIn("la igualdad se cumple", resultado.lower())

    def test_parentesis_y_ambos_miembros(self):
        self.assertIn("x=5", responder_ecuacion_lineal("2(x+1)=x+7"))

    def test_decimales_exactos(self):
        self.assertIn(r"x=\frac{1}{5}", responder_ecuacion_lineal("0.1x=0.02"))

    def test_identidad_y_contradiccion(self):
        self.assertIn("Todos los números reales", responder_ecuacion_lineal("x+1=x+1"))
        self.assertIn("No existe solución", responder_ecuacion_lineal("x+1=x+2"))

    def test_fuera_de_alcance(self):
        for pedido in ("x*x=1", "1/x=2", "1/2x=3", "x^2=4",
                       "resuelve el sistema x+y=2", "import os"):
            with self.subTest(pedido=pedido):
                self.assertIsNone(responder_ecuacion_lineal(pedido))

    def test_division_por_cero(self):
        self.assertIn("división entre cero", responder_ecuacion_lineal("x/0=1"))
