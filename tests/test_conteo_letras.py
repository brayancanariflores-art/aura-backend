import unittest
from conteo_letras import responder_conteo_letras


class ConteoLetras(unittest.TestCase):
    def test_palabras_y_posiciones(self):
        for pregunta, secuencia, posiciones, total in [
            ("¿Cuántas r hay en strawberry?", "s – t – r – a – w – b – e – r – r – y", "3, 8, 9", 3),
            ("¿Cuántas letras a tiene la palabra banana?", "b – a – n – a – n – a", "2, 4, 6", 3),
            ("Cuántas letras R hay en ferrocarril", "f – e – r – r – o – c – a – r – r – i – l", "3, 4, 8, 9", 4),
            ("¿Cuántas ñ hay en cañón?", "c – a – ñ – ó – n", "3", 1),
            ("cuántas a hay en árbol", "á – r – b – o – l", "ninguna", 0),
            ("how many r's are in strawberry?", "s – t – r – a – w – b – e – r – r – y", "3, 8, 9", 3),
        ]:
            with self.subTest(pregunta=pregunta):
                r = responder_conteo_letras(pregunta)
                self.assertIsNotNone(r)
                self.assertIn(secuencia, r)
                self.assertIn(": " + posiciones + ".", r)
                self.assertTrue(r.endswith(f"Total: {total}."))
    def test_nombre_de_letra_con_evidencia(self):
        pregunta = "¿Cuántas veces aparece la letra erre en la palabra ferrocarrilería?"
        respuesta = responder_conteo_letras(pregunta + " Separa la palabra letra por letra y cuéntalas.")
        self.assertIn("Posiciones de r: 3, 4, 8, 9, 13.", respuesta)
        self.assertTrue(respuesta.endswith("Total: 5."))
        self.assertIsNone(responder_conteo_letras(pregunta + " Después escribe otra frase."))

    def test_frase_literal(self):
        respuesta = responder_conteo_letras('¿Cuántas r hay en la frase "Río rojo"?')
        self.assertIn("Posiciones de r: 1, 4.", respuesta)
        self.assertTrue(respuesta.endswith("Total: 2."))
        self.assertIn("solo letras", respuesta)
        self.assertEqual(responder_conteo_letras('¿Cuántas veces aparece la letra erre en la frase "Río rojo"?'), respuesta)
        self.assertIsNone(responder_conteo_letras('¿Cuántas r hay en la frase "Río rojo"? Después tradúcela.'))

    def test_nombres_de_letras_en_preguntas_directas(self):
        for nombre, letra, palabra in (
            ('erres', 'r', 'ferrocarrilería'), ('letras erre', 'r', 'carrera'),
            ('eses', 's', 'Mississippi'), ('eñes', 'ñ', 'niño'),
            ('enes', 'n', 'niño'), ('haches', 'h', 'Hacha'), ('efes', 'f', 'sol'),
            ('letras eme', 'm', 'Mamá'), ('íes', 'i', 'indicio'),
            ('equis', 'x', 'xilófono'), ('dobles uves', 'w', 'web'),
        ):
            with self.subTest(nombre=nombre, palabra=palabra):
                pregunta = f'¿Cuántas {nombre} hay en {palabra}?'
                esperado = responder_conteo_letras(f'¿Cuántas {letra} hay en {palabra}?')
                self.assertIsNotNone(esperado)
                self.assertEqual(responder_conteo_letras(pregunta), esperado)
        frase = '¿Cuántas erres contiene la frase «Río rojo»?'
        self.assertIn('Posiciones de r: 1, 4.', responder_conteo_letras(frase))
        for consulta in ('¿Cuántas palabras hay en casa?', '¿Cuántas redes tiene Ana?',
                         '¿Cuántas erres hay en río y en perro?', '¿Cuántas "erres" hay en perro?'):
            self.assertIsNone(responder_conteo_letras(consulta))

    def test_no_intercepta_otras_consultas(self):
        for pregunta in ["Cuántas tareas hay en proyecto", "Cuántas r hay en strawberry y en raspberry", "Cuántas 3 hay en 333", "Cuenta las letras de esta frase"]:
            self.assertIsNone(responder_conteo_letras(pregunta))
