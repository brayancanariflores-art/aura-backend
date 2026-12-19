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

    def test_frases_y_variantes_generadas(self):
        import random
        rng = random.Random(1926)
        for _ in range(100):
            texto = ''.join(rng.choice('abñáAEz ,!') for _ in range(30))
            objetivo = rng.choice('abñáAEz')
            letras = [c for c in texto if c.isalpha()]
            posiciones = [str(i) for i, c in enumerate(letras, 1)
                          if c.casefold() == objetivo.casefold()]
            respuesta = responder_conteo_letras(f'¿Cuántas {objetivo} hay en la frase «{texto}»?')
            self.assertIn('Secuencia: ' + ' – '.join(letras), respuesta)
            self.assertIn('Posiciones de ' + objetivo + ': ' + (', '.join(posiciones) or 'ninguna') + '.', respuesta)
            self.assertTrue(respuesta.endswith(f'Total: {len(posiciones)}.'))

    def test_no_intercepta_otras_consultas(self):
        for pregunta in ["Cuántas tareas hay en proyecto", "Cuántas r hay en strawberry y en raspberry", "Cuántas 3 hay en 333", "Cuenta las letras de esta frase"]:
            self.assertIsNone(responder_conteo_letras(pregunta))
