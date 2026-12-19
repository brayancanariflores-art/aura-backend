import unittest

from conteo_letras import responder_conteo_letras as cuenta
from validacion_cognitiva import (es_autosuficiente, requiere_busqueda_directa,
                                  restricciones, errores_restricciones, necesita_revision, seleccionar_revision)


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

    def test_limites_combinados_y_acentos_descompuestos(self):
        for pedido in ("al menos dos palabras y como máximo cuatro palabras",
                       "entre dos y cuatro palabras"):
            r = restricciones("Escribe " + pedido)
            self.assertTrue(errores_restricciones("Luz", r))
            self.assertFalse(errores_restricciones("Luz azul", r))
            self.assertFalse(errores_restricciones("Luz azul del cielo", r))
            self.assertTrue(errores_restricciones("Luz azul del cielo nocturno", r))
        r = restricciones("Escribe exactamente dos palabras, la segunda palabra sea café")
        self.assertFalse(errores_restricciones("Mi cafe\u0301", r))

    def test_revision_conserva_borrador_que_cumple(self):
        reglas = restricciones("Escribe exactamente tres palabras sin usar la letra a")
        bueno, malo = "Un cielo gris", "La casa blanca"
        fallos = errores_restricciones(malo, reglas)
        self.assertEqual(seleccionar_revision(bueno, malo, reglas, []), (bueno, []))
        self.assertEqual(seleccionar_revision(malo, bueno, reglas, fallos), (bueno, []))
        self.assertEqual(seleccionar_revision(malo, malo, reglas, fallos), (malo, fallos))

    def test_inversion_unicode(self):
        for palabra, esperada in (("murciélago","ogaléicrum"),("pingüino","oniügnip"),("cañón","nóñac"),("Árbol","lobrÁ")):
            self.assertEqual(cuenta(f"Escribe la palabra {palabra} completamente al revés, dejando la tilde exactamente en la misma letra"), esperada)
        self.assertEqual(cuenta("Invierte la palabra café"),"éfac")
        self.assertIsNone(cuenta("Escribe una oración al revés"))

    def test_posiciones_y_unicidad(self):
        r = restricciones("Escribe una oración sobre un perro que tenga exactamente siete palabras, donde la cuarta palabra sea azul y ninguna palabra se repita")
        self.assertEqual(r.posiciones, ((4,"azul"),))
        self.assertTrue(r.sin_repeticiones)
        self.assertFalse(errores_restricciones("El perro luce azul bajo aquella luz.",r))
        self.assertTrue(errores_restricciones("El perro corre feliz llevando su collar azul",r))
        self.assertTrue(errores_restricciones("El perro luce azul bajo luz luz",r))
        self.assertTrue(errores_restricciones("El perro luce rojo bajo aquella luz",r))
        r2 = restricciones("Escribe exactamente cinco palabras, la segunda palabra debe ser verde, sin repetir palabras")
        self.assertFalse(errores_restricciones("Un verde bosque inspira calma",r2))
        self.assertTrue(errores_restricciones("Un verde bosque inspira bosque",r2))
        r3 = restricciones("Escribe exactamente tres palabras, la segunda palabra sea café")
        self.assertFalse(errores_restricciones("Mi café favorito",r3))
        self.assertTrue(errores_restricciones("Mi cafe favorito",r3))
        self.assertTrue(necesita_revision("Ana dice tanto Bruno como yo mentimos"))
        self.assertTrue(necesita_revision("Explica las causas de la guerra imaginaria"))

    def test_revision_premisas(self):
        self.assertTrue(necesita_revision("¿Por qué Colón usó un teléfono satelital en su segundo viaje?"))
        self.assertTrue(necesita_revision("En una carrera normal adelantas al corredor último. ¿En qué posición estás?"))


if __name__ == "__main__":
    unittest.main()
