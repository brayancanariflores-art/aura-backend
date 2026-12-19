import unittest
from types import SimpleNamespace
from fuentes_chat import pedido_fuentes
from texto_chat import responder_conteo_texto, restriccion_creativa, requiere_busqueda_directa, ejercicio_textual, generar_texto_verificado

class TextoChat(unittest.TestCase):
    def test_prefijos_y_posiciones(self):
        for prefijo in ("p", "m", "z"):
            regla = restriccion_creativa(f"Escribe una frase de 4 palabras donde la segunda palabra sea 'luz' y ninguna palabra empiece con '{prefijo}'")
            self.assertEqual(regla.prefijos_prohibidos, (prefijo,))
            self.assertFalse(regla.errores("La luz brilla aquí"))
            self.assertTrue(regla.errores(f"La luz brilla {prefijo}ato"))
            self.assertTrue(regla.errores("Brilla la luz aquí"))
        regla = restriccion_creativa("Describe un aparato en una frase de entre 12 y 18 palabras, sin usar la letra 'o'")
        self.assertFalse(regla.errores("Sirve para llamar, mandar mensajes, sacar imágenes y acceder a internet mediante pantalla táctil"))
        self.assertTrue(regla.errores("Sirve para llamar por teléfono"))

    def test_prefijo_explicito_y_enie(self):
        regla = restriccion_creativa("Escribe una frase de 4 palabras y ninguna palabra empieza con la letra p")
        self.assertEqual(regla.prefijos_prohibidos, ("p",))
        self.assertTrue(regla.errores("La nube parece blanca"))
        self.assertFalse(regla.errores("La nube luce blanca"))
        regla = restriccion_creativa("Escribe una frase de 2 palabras y ninguna palabra comience con la letra ñ")
        self.assertFalse(regla.errores("Nube clara"))
        self.assertTrue(regla.errores("Ñandú veloz"))

    def test_ruta_cronologia_con_fuentes(self):
        self.assertTrue(requiere_busqueda_directa("Premisa falsa: ¿por qué usó esa tecnología durante su segundo viaje?"))
        self.assertTrue(requiere_busqueda_directa("¿En qué siglo se inventó el sextante?"))
        self.assertFalse(requiere_busqueda_directa("Imagina un cuento de ficción sobre un viaje con una tecnología moderna."))
        self.assertFalse(requiere_busqueda_directa("¿En qué siglo se inventó el sextante? Sin internet."))
        self.assertTrue(requiere_busqueda_directa("Contrasta la cronología del siglo XVI y esa tecnología."))
        self.assertFalse(requiere_busqueda_directa("Imagina una historia sobre un invento en el siglo XVI"))
        self.assertFalse(requiere_busqueda_directa("¿Qué significa «noticias de hoy»?"))
        self.assertTrue(requiere_busqueda_directa("Analiza en internet las noticias de hoy sobre Proyecto Ejemplo."))
        self.assertFalse(requiere_busqueda_directa("Analiza cómo funciona internet."))
        self.assertFalse(requiere_busqueda_directa("Sin internet, analiza las noticias de hoy como texto."))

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
                r = responder_conteo_texto(q)
                self.assertTrue(r.endswith(f'Total: {n} {tipo}.'))
                if tipo == "letras":
                    self.assertIn("Secuencia:", r)
                    self.assertIn("Posiciones: " + ", ".join(map(str,range(1,n+1))) + ".", r)
        self.assertIsNone(responder_conteo_texto('¿Cuántas palabras hay en mi proyecto?'))
        self.assertIsNone(responder_conteo_texto('Cuántas r hay en strawberry'))
        self.assertIsNone(responder_conteo_texto('¿Cuántas letras hay en "hola»?'))
        self.assertIsNone(responder_conteo_texto('¿Cuántas letras hay en "hola" y traduce "mundo"?'))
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

    def test_restricciones_compuestas_y_revision(self):
        regla = restriccion_creativa(
            "Redacta una frase de seis palabras, que la cuarta palabra sea café y sin repetir ninguna palabra")
        self.assertFalse(regla.conflicto())
        self.assertTrue(regla.errores("Hoy compro un té para Ana"))
        self.assertTrue(regla.errores("Hoy compro hoy café para Ana"))
        intentos = []
        respuestas = iter(["Hoy compro hoy té para Ana", "Hoy compro un café para Ana"])
        def generar(anterior, errores):
            intentos.append((anterior, errores))
            return SimpleNamespace(content=next(respuestas))
        candidato, errores = generar_texto_verificado(regla, generar)
        self.assertEqual(candidato.content, "Hoy compro un café para Ana")
        self.assertFalse(errores)
        self.assertEqual(len(intentos), 2)
        self.assertEqual(len(intentos[1][1]), 2)
        self.assertEqual(len(intentos[0][1]), 0)
        intentos.clear()
        def invalido(anterior, errores):
            intentos.append(errores)
            return SimpleNamespace(content="Nunca")
        self.assertIsNone(generar_texto_verificado(regla, invalido)[0])
        self.assertEqual(len(intentos), 3)

    def test_limites_y_conflicto(self):
        regla = restriccion_creativa("Escribe una frase de menos de cinco palabras")
        self.assertFalse(regla.errores("Un cielo azul"))
        self.assertTrue(regla.errores("Hoy luce un cielo azul"))
        regla = restriccion_creativa("Escribe un texto de entre tres y cinco palabras")
        self.assertFalse(regla.errores("Un cielo azul"))
        self.assertTrue(regla.errores("Cielo azul"))
        for consulta in (
            "Escribe una frase con dos palabras y que la cuarta palabra sea café",
            "Escribe una frase de seis palabras y que la cuarta palabra sea café sin la letra a",
            "Escribe una frase de 6 palabras de 5 palabras",
            "Escribe un texto de 1000 palabras",
        ):
            r = restriccion_creativa(consulta)
            self.assertTrue(r.conflicto(), consulta)
            self.assertIsNone(generar_texto_verificado(r, lambda *_: self.fail("llamada innecesaria"))[0])

    def test_inversion_explicita_y_duracion(self):
        self.assertEqual(responder_conteo_texto('Invierte la frase «café  del sur» palabra por palabra'), 'sur  del café')
        self.assertEqual(responder_conteo_texto('Invierte la frase "café del sur" carácter por carácter'), 'rus led éfac')
        self.assertEqual(responder_conteo_texto('Invierte la frase «café azul»'), 'luza éfac')
        self.assertIsNone(responder_conteo_texto('Invierte la frase "café del sur" palabra por palabra y tradúcela'))
        self.assertFalse(requiere_busqueda_directa("Dime el tiempo que tarda una pelota en caer"))
        self.assertTrue(requiere_busqueda_directa("Dime el tiempo de hoy en Newark"))

    def test_web(self):
        for q in ['Dame las noticias de hoy', 'Busca en internet la última versión', 'Clima de hoy en Newark']:
            self.assertTrue(requiere_busqueda_directa(q), q)
        for q in ['Escribe una historia sobre las noticias de hoy', 'Cuenta las palabras de esta frase: hoy hay noticias', '¿Qué significa la palabra noticias?', 'Hoy estudié matemáticas', 'Traduce esta frase: latest news']:
            self.assertFalse(requiere_busqueda_directa(q), q)
        self.assertTrue(ejercicio_textual('Escribe una historia sobre las noticias de hoy'))
        self.assertFalse(ejercicio_textual('Dame las noticias de hoy'))

if __name__ == '__main__':
    unittest.main()
