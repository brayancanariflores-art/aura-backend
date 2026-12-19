import unittest

from conteo_letras import responder_conteo_letras as cuenta
from validacion_cognitiva import (es_autosuficiente, requiere_busqueda_directa,
                                  restricciones, errores_restricciones, necesita_revision)


class ValidacionCognitivaTest(unittest.TestCase):
    def test_conteo_natural(self):
        casos = [
            ("¿Cuántas veces aparece la letra erre en la palabra ferrocarrilería? Separa la palabra letra por letra y cuéntalas.", 5),
            ("¿Cuántas veces aparece la letra ese en la palabra Mississippi?", 4),
            ("¿Cuántas letras r hay en la palabra ferrocarrilería?", 5),
            ("How many r are in strawberry?", 3),
            ("¿Cuántas veces aparece la letra z en la palabra biblioteca?", 0),
        ]
        for pregunta, n in casos:
            with self.subTest(pregunta=pregunta):
                self.assertTrue(cuenta(pregunta).endswith(f"Total: {n}."))

    def test_enrutamiento(self):
        edad = "El padre de María tiene hoy exactamente el triple de edad que María tendrá dentro de dos años. Si hoy María tiene ocho, ¿cuántos años tiene su padre?"
        self.assertTrue(es_autosuficiente(edad))
        self.assertFalse(requiere_busqueda_directa(edad))
        for pregunta in ("¿Qué pasó hoy?", "Busca en internet las noticias de hoy",
                         "¿Cuál es el pronóstico de hoy?"):
            self.assertTrue(requiere_busqueda_directa(pregunta))

    def test_restricciones(self):
        r = restricciones("Describe qué es una playa en menos de quince palabras sin usar letra a en ninguna palabra")
        self.assertEqual((r.letra, r.limite_palabras), ("a", 14))
        self.assertFalse(errores_restricciones("Borde costero de suelo fino, con sol y viento.", r))
        for texto in ("Un sitio donde se des|c|ns|.", " ".join(["sol"]*15), "Árbol y sol"):
            self.assertTrue(errores_restricciones(texto, r))
        otro = restricciones("Escribe exactamente tres palabras sin usar la letra eñe")
        self.assertEqual(otro.letra, "ñ")
        self.assertTrue(errores_restricciones("Un niño feliz", otro))
        self.assertFalse(errores_restricciones("Un cielo gris", otro))

    def test_revision_premisas(self):
        self.assertTrue(necesita_revision("¿Por qué Colón usó un teléfono satelital en su segundo viaje?"))
        self.assertTrue(necesita_revision("En una carrera normal adelantas al corredor último. ¿En qué posición estás?"))


if __name__ == "__main__":
    unittest.main()
