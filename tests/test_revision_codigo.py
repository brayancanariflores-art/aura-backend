"""Pruebas de generación y contraste de ejemplos, sin ejecutar código propuesto."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from verificacion_codigo import generar_python_verificado


class RevisionEjemplos(unittest.TestCase):
    def generar(self, fuente):
        cliente = Mock()
        crear = cliente.chat.completions.create
        respuesta = SimpleNamespace(content=json.dumps({"codigo": fuente}), refusal=None)
        crear.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=respuesta, finish_reason="stop")])
        resultado = generar_python_verificado(cliente, "prueba", [
            {"role": "user", "content": "Escribe una función Python con ejemplos de límites."}])
        crear.assert_called_once()
        self.assertNotIn("tools", crear.call_args.kwargs)
        self.assertFalse(resultado["verificacion_codigo"]["ejecutado"])
        self.assertIn(fuente, resultado["respuesta"])
        return resultado

    def test_igualdad_no_supera_el_limite(self):
        r = self.generar("raise RuntimeError('no ejecutar')\n# Cálculo: 20 + 25 > 45\n"
                         "# 45 - (20 + 25) = 0\nassert (3 * 7) - 2 <= 18")
        self.assertEqual(r["verificacion_codigo"]["estado"], "compila")
        self.assertEqual(r["verificacion_codigo"]["comparaciones_enteras"],
                         {"revisadas": 3, "lineas_falsas": [2, 4]})
        self.assertIn("45 = 45", r["respuesta"])
        self.assertIn("19 > 18", r["respuesta"])

    def test_comparaciones_en_comentarios_sin_inferir_contexto(self):
        r = self.generar("# 20 + 25 superaría 45 segundos.\n# 13 + 14 es igual a 27\n"
                         "# 18 - 2 es menor que 15\n# Si 3 supera 6, cortar.\n"
                         "# 5 no supera 7.\n# 2 horas supera 40 minutos.\n")
        self.assertEqual(r["verificacion_codigo"]["comparaciones_enteras"],
                         {"revisadas": 3, "lineas_falsas": [1, 3]})
        self.assertIn("45 = 45", r["respuesta"])
        self.assertIn("16 > 15", r["respuesta"])

    def test_aisla_literales_y_no_infiere_sobre_variables_ni_llamadas(self):
        r = self.generar('s = """\n# Cálculo: 9 > 12\nassert 1 > 2\n"""\n'
                         'assert f(2) == 9\nassert x <= 7\nassert 0.1 + 0.2 == 0.3\n'
                         '# Cálculo: 5 ** 12000 < 1\n# Cálculo: 6 + 4 <= 10\n'
                         '# -5 + 4 < 0\nassert 9 - 8 == 1')
        self.assertEqual(r["verificacion_codigo"]["comparaciones_enteras"],
                         {"revisadas": 3, "lineas_falsas": []})
        self.assertNotIn("comparaciones falsas", r["respuesta"])
        self.assertIn("comportamiento queda sin comprobar", r["respuesta"])

    def test_revision_acotada_y_respeta_diagnosticos(self):
        r = self.generar("# Cálculo: 5 * 6 = 30\n" * 22 + "x = 0")
        self.assertEqual(r["verificacion_codigo"]["comparaciones_enteras"]["revisadas"], 16)
        r = self.generar("x =\n# 8 > 20")
        self.assertEqual(r["verificacion_codigo"]["estado"], "error_sintaxis")
        self.assertNotIn("comparaciones_enteras", r["verificacion_codigo"])
