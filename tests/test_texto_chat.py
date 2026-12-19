import unittest
from fuentes_chat import pedido_fuentes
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
                result = responder_conteo_texto(q)
                self.assertTrue(result.endswith(f'Total: {n} {tipo}.'))
                if tipo == 'letras':
                    self.assertIn('Secuencia:', result)
                    self.assertIn('Posiciones: ' + ', '.join(map(str, range(1, n+1))) + '.', result)
        self.assertIsNone(responder_conteo_texto('¿Cuántas palabras hay en mi proyecto?'))
        self.assertIsNone(responder_conteo_texto('Cuántas r hay en strawberry'))
    def test_reverse(self):
        self.assertEqual(responder_conteo_texto('Invierte la palabra ferrocarril'), 'lirracorref')
        self.assertEqual(responder_conteo_texto('Escribe al revés "cañón"'), 'nóñac')
        self.assertIsNone(responder_conteo_texto('Invierte esta frase completa'))
        self.assertIsNone(responder_conteo_texto('Invierte dinero'))
    def test_inversion_literal_de_frases(self):
        self.assertEqual(responder_conteo_texto('Invierte la frase «café azul»'), 'luza éfac')
        self.assertEqual(responder_conteo_texto('Invierte la frase «café azul» palabra por palabra'), 'azul café')
        self.assertIsNone(responder_conteo_texto('Invierte la frase «café azul» y tradúcela'))

    def test_consultas_no_actuales(self):
        for q in ['Tiempo que tarda la luz en llegar a la Tierra',
                  'Clima de la época medieval', 'Noticias en el siglo XVII',
                  '¿Qué significa «noticias de hoy»?']:
            self.assertFalse(requiere_busqueda_directa(q), q)
        for q in ['Clima de hoy en Newark', 'Dame las noticias de hoy', 'Tráfico en Newark']:
            self.assertTrue(requiere_busqueda_directa(q), q)

    def test_restriccion_sin_repeticiones(self):
        r = restriccion_creativa('Escribe una frase de 4 palabras sin repetir palabras')
        self.assertFalse(r.errores('Hoy cantan dos gatos'))
        self.assertTrue(r.errores('Hoy cantan dos hoy'))
        self.assertTrue(r.errores('Hoy cantan gatos'))
        self.assertTrue(restriccion_creativa('Redacta un texto sin palabras repetidas').errores('sol Sol'))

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
