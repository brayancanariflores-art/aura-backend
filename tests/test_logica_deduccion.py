import json
import unittest

from logica_chat import resolver_logica
from logica_deduccion import formalizar_deduccion


class DeduccionLocal(unittest.TestCase):
    def verificar(self, texto):
        datos = formalizar_deduccion(texto)
        self.assertIsNotNone(datos)
        for item in [*datos["premisas"], datos["objetivo"]]:
            self.assertIn(item["cita"], texto)
        return resolver_logica(json.dumps(datos), texto)["verificacion_logica"]

    def test_deduccion_directa(self):
        resultado = self.verificar(
            "Determina en lógica proposicional si de estas dos premisas se deduce Q. "
            "Premisa 1: si P entonces Q. Premisa 2: P es verdadera. Verifica la conclusión.")
        self.assertEqual(resultado["valores_fijos"], {"P": True, "Q": True})
        self.assertEqual(resultado["objetivo"]["estado"], "se_deduce")

    def test_afirmacion_del_consecuente(self):
        resultado = self.verificar(
            "Determina en lógica proposicional si se deduce P de las premisas "
            "«si P entonces Q» y «Q es verdadera». Explica si hay más de una posibilidad.")
        self.assertEqual(resultado["compatibles"], 2)
        self.assertEqual(resultado["objetivo"]["estado"], "indeterminado")

    def test_encadenamiento_y_negacion(self):
        base = ("Comprueba en lógica proposicional si de estas tres premisas se deduce {}. "
                "Premisa 1: Si X2, entonces Y. Premisa 2: si Y entonces no Z. Premisa 3: Z.")
        for meta, esperado in [("X2", "se_refuta"), ("¬X2", "se_deduce"),
                               ("Y es falsa", "se_deduce"), ("J", "indeterminado")]:
            with self.subTest(meta=meta):
                self.assertEqual(self.verificar(base.format(meta))["objetivo"]["estado"], esperado)

    def test_rechazo_sin_interpretacion_completa(self):
        inicio = "Determina en lógica proposicional si de estas dos premisas se deduce X. "
        for resto in ("Premisa 1: X.", "Premisa 1: X. Premisa 1: Y.",
                      "Premisa 1: X. Premisa 2: Y. Además Z es falsa.",
                      "Premisa 1: X. Premisa 2: Y salvo que Z.",
                      "Premisa 1: X. Premisa 2: si U entonces no.",
                      "Premisa 1: X. Premisa 2: si A o B entonces C.",
                      "Premisa 1: X. Premisa 2: Y. Premisa 3: Z."):
            with self.subTest(resto=resto):
                self.assertIsNone(formalizar_deduccion(inicio + resto))
