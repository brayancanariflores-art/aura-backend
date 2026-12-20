import unittest

from fuentes_chat import SECCION, pedido_fuentes, pide_omitir_busqueda, sin_citas

URL = "https://liquipedia.net/dota2/Game_Versions?utm_source=openai"


class FuentesChatTest(unittest.TestCase):
    def test_omite_la_cita_y_la_lista_sin_perder_texto(self):
        for cita in (f"([liquipedia.net]({URL}))", f"[liquipedia.net]({URL})",
                     f"[Liquipedia]({URL})", f"({URL})", URL):
            with self.subTest(cita=cita):
                texto = f"Primera frase. {cita} Segunda frase." + SECCION + "- Versiones: " + URL
                self.assertEqual(sin_citas(texto), "Primera frase. Segunda frase.")

    def test_conserva_texto_y_formato(self):
        self.assertEqual(sin_citas("Pasos:\n  1. Abre el juego.\n  2. Juega."), "Pasos:\n  1. Abre el juego.\n  2. Juega.")
        self.assertEqual(sin_citas(f"Lee las [notas del parche]({URL})."), "Lee las notas del parche.")
        self.assertEqual(sin_citas("Respuesta.\nFuente disponible."), "Respuesta.")

    def test_preserva_el_codigo_al_ocultar_las_fuentes(self):
        for cerca, cierre in (("```", "```"), ("~~~~", "~~~~~")):
            with self.subTest(cerca=cerca):
                codigo = (cerca + 'python\nurl = "https://example.test/api"\n'
                          'nota = """Ejemplo\n\nFuentes encontradas:\n  a  b"""\n' + cierre)
                texto = "Ejemplo.\n" + codigo + f"\nLee las [notas]({URL})." + SECCION + URL
                self.assertEqual(sin_citas(texto), "Ejemplo.\n" + codigo + "\nLee las notas.")

    def test_prohibicion_de_busqueda(self):
        for orden in (
                "Dame noticias de hoy sin recurrir a internet.",
                "No hagas búsquedas en internet. Explica esto.",
                "Evita consultar fuentes externas. Explica lo que sabes.",
                "Sin acceder a la web, ¿cómo está el clima en mi zona?",
                "No quiero que busques información actual en internet.",
                "No uses herramientas de búsqueda web. Explica el concepto."):
            with self.subTest(orden=orden):
                self.assertTrue(pide_omitir_busqueda(orden))
        for orden in (
                "Busca noticias sobre pueblos sin internet.",
                "¿Cuál es el porcentaje de hogares sin internet?",
                "Busca en internet un artículo sobre climatología."):
            with self.subTest(orden=orden):
                self.assertFalse(pide_omitir_busqueda(orden))

    def test_intencion(self):
        for orden in ("Pásame el enlace", "¿De dónde lo sacaste?", "¿Me puedes pasar la URL?", "Fuentes, por favor"):
            self.assertEqual(pedido_fuentes(orden), (True, True), orden)
        self.assertEqual(pedido_fuentes("Busca las novedades sin enlaces"), (False, False))
        self.assertEqual(pedido_fuentes("¿Qué son las fuentes renovables?"), (False, False))
        self.assertEqual(pedido_fuentes("Dame el enlace de la página oficial de Dota"), (True, False))
