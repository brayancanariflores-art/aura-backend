import unittest
from calendario_chat import calendario_hipotetico

class CalendarioHipotetico(unittest.TestCase):
    def test_variantes(self):
        for tipo, inicio, dia, fin, esperado in [
            ("no bisiesto", "1 de enero", "miercoles", "15 de marzo", "sábado"),
            ("bisiesto", "1 de enero", "miercoles", "15 de marzo", "domingo"),
            ("no bisiesto", "28 de febrero", "lunes", "1 de marzo", "martes"),
            ("bisiesto", "28 de febrero", "lunes", "1 de marzo", "miércoles"),
            ("no bisiesto", "10 de junio", "viernes", "10 de junio", "viernes"),
        ]:
            with self.subTest(tipo=tipo, inicio=inicio, fin=fin):
                q = f"si el {inicio} de un ano {tipo} cae en {dia} en que dia de la semana caera el {fin} de ese mismo ano"
                self.assertIn("cae en " + esperado, calendario_hipotetico(q))
    def test_fecha_invalida(self):
        self.assertIn("no existe", calendario_hipotetico("si el 1 de enero de un ano no bisiesto cae en lunes en que dia caera el 29 de febrero"))


    def test_ordenes_y_no_interceptar_compuestas(self):
        for q in (
            "En un año no bisiesto, si el 1 de enero es miércoles, ¿qué día será el 15 de marzo?",
            "Si el 1 de enero es miércoles en un año común, ¿qué día cae el 15 de marzo?",
        ):
            self.assertIn("sábado", calendario_hipotetico(q))
            self.assertIsNone(calendario_hipotetico(q + " y calcula otra cosa"))
