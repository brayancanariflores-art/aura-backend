import unittest
from texto_chat import responder_conteo_texto, restriccion_creativa, requiere_busqueda_directa, ejercicio_textual

class TextoChat(unittest.TestCase):
    def test_invertir_literal_con_acentos(self):
        from texto_chat import responder_conteo_texto
        self.assertEqual(responder_conteo_texto("Escribe la palabra pingu\u0308ino al revés"), "oniügnip")
        self.assertIsNone(responder_conteo_texto("Escribe la palabra café al revés y tradúcela"))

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
    def test_web(self):
        for q in ['Dame las noticias de hoy', 'Busca en internet la última versión', 'Clima de hoy en Newark']:
            self.assertTrue(requiere_busqueda_directa(q), q)
        for q in ['Escribe una historia sobre las noticias de hoy', 'Cuenta las palabras de esta frase: hoy hay noticias', '¿Qué significa la palabra noticias?', 'Hoy estudié matemáticas', 'Traduce esta frase: latest news']:
            self.assertFalse(requiere_busqueda_directa(q), q)
        self.assertTrue(ejercicio_textual('Escribe una historia sobre las noticias de hoy'))
        self.assertFalse(ejercicio_textual('Dame las noticias de hoy'))

if __name__ == '__main__':
    unittest.main()
