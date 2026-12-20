import json
import unittest

from calculo_chat import resolver_calculo
from calculo_extraccion import formalizar_extraccion


class ExtraccionUniforme(unittest.TestCase):
    def test_probabilidad_exacta_con_datos_literales(self):
        for pregunta, resultado in (
            ("Determina la probabilidad de extraer una ficha azul al azar de una bolsa "
             "con 7 fichas azules y 9 fichas rojas.", "7/16"),
            ("¿Cuál es la probabilidad de sacar al azar una bola negra de una urna "
             "que contiene 10 bolas blancas, 1 bola negra y 4 verdes?", "1/15"),
            ("En una caja hay 6 cubos grises y 4 cubos marrones. "
             "Calcula la probabilidad de elegir un cubo marrón al azar.", "2/5"),
            ("Una bolsa contiene 1 canica verde y 2 rojas. "
             "¿Cuál es la probabilidad de sacar al azar una canica roja?", "2/3")):
            with self.subTest(pregunta=pregunta):
                datos = formalizar_extraccion(pregunta)
                self.assertIsNotNone(datos)
                for cita in datos["datos"]:
                    self.assertIn(cita, pregunta)
                verificado = resolver_calculo(json.dumps(datos), pregunta)["verificacion_calculo"]
                self.assertEqual(verificado["resultado_exacto"], resultado)

    def test_rechaza_condiciones_ambiguas_o_adicionales(self):
        inicio = "Calcula la probabilidad de sacar al azar una bola azul de una urna con "
        for inventario in ("3 bolas azules y 4 azules", "3 bolas verdes y 1 roja",
                           "3 bolas azules y 4 fichas rojas", "2 bolas azules o 4 rojas",
                           "3 bolas azules y 1 rojas", "2 bola azul y 4 rojas",
                           "3 bolas azules y 4 rojos", "3 bolas azules y 4 no verdes",
                           "0 bolas azules y 1 roja", "1,5 bolas azules y 3 rojas",
                           "2 bolas azules y 3 rojas si se quita una", "1 bola azul y 4 rojas. Luego otra.",
                           "2 bolas azules y 3 rojas y 4 verdes", "2 bolas azules", "9" * 3000):
            with self.subTest(inventario=inventario):
                self.assertIsNone(formalizar_extraccion(inicio + inventario))
        for cambio in ("dos bolas azules", "una bola no azul", "un bola azul"):
            self.assertIsNone(formalizar_extraccion(inicio.replace("una bola azul", cambio)
                                                     + "2 bolas azules y 3 rojas"))
        self.assertIsNone(formalizar_extraccion(inicio.replace("al azar ", "") + "1 bola azul y 2 rojas"))
