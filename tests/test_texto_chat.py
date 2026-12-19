import unittest
from fuentes_chat import pedido_fuentes
from texto_chat import responder_conteo_texto, restriccion_creativa, requiere_busqueda_directa, ejercicio_textual

class TextoChat(unittest.TestCase):
    def test_invertir_literal_con_acentos(self):
        from texto_chat import responder_conteo_texto
        self.assertEqual(responder_conteo_texto("Escribe la palabra pingu\u0308ino al revés"), "oniügnip")
        self.assertIsNone(responder_conteo_texto("Escribe la palabra café al revés y tradúcela"))

    def test_lipograma_rechaza_sustituciones(self):
        regla = restriccion_creativa("Escribe un texto sin usar la letra a")
        for texto in ("Un c4mino corto.", "Un c|mino corto.", "Un cａmino corto.", "123 !!!"):
            with self.subTest(texto=texto):
                self.assertTrue(regla.errores(texto))
        self.assertFalse(regla.errores("Llovió 12 minutos."))
        self.assertFalse(restriccion_creativa("Escribe un texto sin la letra ñ").errores("Nubes grises."))

    def test_counts(self):
        for q, n, tipo in [
            ('¿Cuántas palabras hay en "Hoy llueve en casa"?', 4, 'palabras'),
            ('Cuenta las palabras de este texto: uno dos tres', 3, 'palabras'),
            ('¿Cuántas letras tiene la palabra ferrocarril?', 11, 'letras'),
            ('Cuenta las letras de esta frase: ¡hola, mundo!', 9, 'letras'),
            ('Cuenta las palabras de esta frase: "hola, mundo"', 2, 'palabras'),
            ('¿Cuántas letras hay en "cañón"?', 5, 'letras'),
        ]:
            with self.subTest(q=q):
                self.assertEqual(responder_conteo_texto(q), f'Total: {n} {tipo}.')
        self.assertIsNone(responder_conteo_texto('¿Cuántas palabras hay en mi proyecto?'))
        self.assertIsNone(responder_conteo_texto('Cuántas r hay en strawberry'))
    def test_reverse(self):
        self.assertEqual(responder_conteo_texto('Invierte la palabra ferrocarril'), 'lirracorref')
        self.assertEqual(responder_conteo_texto('Escribe al revés "cañón"'), 'nóñac')
        self.assertIsNone(responder_conteo_texto('Invierte esta frase completa'))
        self.assertIsNone(responder_conteo_texto('Invierte dinero'))
    def test_restriccion(self):
        r = restriccion_creativa('Escribe una frase sin la letra e con 4 palabras exactas')
        self.assertFalse(r.errores('Hoy cantan dos gatos'))
        self.assertTrue(r.errores('Hoy cantan dos bebés'))
        self.assertTrue(r.errores('Hoy cantan gatos'))
        self.assertIsNone(restriccion_creativa('¿Qué es un lipograma?'))
        self.assertEqual(restriccion_creativa('Escribe un texto de 7 palabras').total, 7)
        self.assertFalse(restriccion_creativa('Escribe una frase sin la letra n').errores('El caño'))
    def test_fuentes_sobre_un_tema_con_vocabulario_creativo(self):
        for consulta in ("Dame las fuentes sobre la historia de la navegación",
                         "Por favor, dame referencias académicas acerca de un poema"):
            self.assertFalse(ejercicio_textual(consulta))
            self.assertEqual(pedido_fuentes(consulta), (True, False))
        creativo = "Dame un cuento que empiece con «dame las fuentes sobre la historia»"
        self.assertTrue(ejercicio_textual(creativo))
        self.assertFalse(requiere_busqueda_directa(creativo))

    def test_web(self):
        for q in ['Dame las noticias de hoy', 'Busca en internet la última versión', 'Clima de hoy en Newark']:
            self.assertTrue(requiere_busqueda_directa(q), q)
        for q in ['Escribe una historia sobre las noticias de hoy', 'Cuenta las palabras de esta frase: hoy hay noticias', '¿Qué significa la palabra noticias?', 'Hoy estudié matemáticas', 'Traduce esta frase: latest news']:
            self.assertFalse(requiere_busqueda_directa(q), q)
        self.assertTrue(ejercicio_textual('Escribe una historia sobre las noticias de hoy'))
        self.assertFalse(ejercicio_textual('Dame las noticias de hoy'))

if __name__ == '__main__':
    unittest.main()
