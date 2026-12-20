import json
import unittest

from calculo_chat import operandos_literales, proponer_con_operandos, resolver_calculo


class CitasCalculo(unittest.TestCase):
    def test_respeta_orden_decimales_repetidos_y_limites(self):
        self.assertEqual(operandos_literales("Calcula la media de 16, 12.50 y 16."), ["16", "12.50", "16"])
        self.assertEqual(operandos_literales("Calcula la media de 8 y 12.50."), ["8", "12.50"])
        numeros = [str(i) for i in range(11, 23)]
        q = "Calcula la media de " + ", ".join(numeros)
        self.assertEqual(operandos_literales(q), numeros)
        self.assertIsNone(operandos_literales(q + ", 23"))
        self.assertIsNone(operandos_literales(q + " y " + "x" * 250))

    def test_omite_datos_ambiguos(self):
        for dato in ("sin cifras", "12,75 y 8", "11,13,19", "87A y 16", "X87 y 16",
                     "12/03/24", "12.03.24", "1.234,56", "1900 y 8", "2026 y 8", "2099 y 8"):
            with self.subTest(dato=dato):
                self.assertIsNone(operandos_literales("Calcula la media de " + dato))

    def test_solo_el_servidor_aporta_las_citas(self):
        q = "Calcula el área de un rectángulo de 13 por 7"
        citas = operandos_literales(q)
        original = {"formula": "13*7", "unidad": "cm²", "supuestos": []}
        args = proponer_con_operandos(json.dumps(original), citas)
        self.assertEqual(json.loads(args), dict(original, datos=["13", "7"]))
        self.assertEqual(resolver_calculo(args, q)["verificacion_calculo"]["resultado_exacto"], "91")
        adulterada = json.dumps(dict(original, formula="999*7"))
        with self.assertRaisesRegex(ValueError, "operando"):
            resolver_calculo(proponer_con_operandos(adulterada, citas), q)

    def test_rechaza_formato_ambiguo_y_claves_ajenas(self):
        d = {"formula": "13*7", "unidad": "", "supuestos": []}
        duplicado = '{"formula":"999",' + json.dumps(d)[1:]
        for contenido in (d, "{", "[]", "null", duplicado, json.dumps(dict(d, datos=["13", "7"])),
                          json.dumps(dict(d, extra=1)), json.dumps({"formula": "13*7", "unidad": ""})):
            with self.subTest(contenido=contenido), self.assertRaises(ValueError):
                proponer_con_operandos(contenido, ["13", "7"])
