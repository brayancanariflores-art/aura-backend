import unittest
from fractions import Fraction
from decimal import Decimal
from calculo_chat import calcular, pide_calculo

class CalculoChat(unittest.TestCase):
    def test_condicional_y_combinatoria(self):
        # Finite outcomes; the model must supply the actual numerator and denominator.
        self.assertEqual(calcular("(14-1)/(14+14-1)"), Fraction(13,27))
        self.assertEqual(calcular("comb(8,3)"),56)
        self.assertEqual(calcular("perm(5,2)"),20)
        self.assertEqual(calcular("3/4/2"),Fraction(3,8))
        self.assertEqual(calcular("2**(-3)"),Fraction(1,8))
    def test_estadistica_y_geometria(self):
        self.assertEqual(calcular("(59+84)/(110+110)"),Fraction(143,220))
        self.assertEqual(calcular("media(1,2,3)"),2)
        self.assertEqual(calcular("varianza(1,2,3)"),Fraction(2,3))
        self.assertEqual(calcular("varianza_muestral(1,2,3)"),1)
        self.assertEqual(calcular("raiz(3**2+4**2)"),5)
        self.assertAlmostEqual(float(calcular("raiz(2)")),2**0.5,places=12)
        self.assertIsInstance(calcular("pi*3**2"), Decimal)
        self.assertAlmostEqual(float(calcular("desviacion(1,2,3)")), (2/3)**0.5, places=12)
        self.assertEqual(calcular("1.1*0.9-1"),Fraction(-1,100))
        self.assertEqual(calcular("3*4/2"),6)
    def test_rechaza_entradas_invalidas(self):
        for f in ("__import__('os')","(1).__class__","1/0","2**999","comb(2000,5)","raiz(-2)","varianza_muestral(1)","[1]","1e999","0**0","0**(-2)"):
            with self.subTest(f=f),self.assertRaises(ValueError): calcular(f)
    def test_ruteo_conservador(self):
        self.assertTrue(pide_calculo("¿Cuál es la probabilidad de obtener dos caras?"))
        self.assertFalse(pide_calculo("¿Cuál es la inflación actual?"))
        self.assertFalse(pide_calculo("¿Cuál fue la inflación de 2020?"))
        self.assertFalse(pide_calculo("Dibuja y calcula el área del triángulo"))

    def test_modelo_y_citas(self):
        import json
        from calculo_chat import resolver_calculo
        q="¿Cuál es la media ponderada con 59 de 110 y 84 de 110?"
        d={"formula":"(59+84)/(110+110)", "datos":["59 de 110","84 de 110"],"supuestos":["ambos grupos pesan por su tamaño"],"unidad":"proporción"}
        r=resolver_calculo(json.dumps(d),q)
        self.assertEqual(r["verificacion_calculo"]["resultado_exacto"],"13/20")
        self.assertFalse(r["verificacion_calculo"]["interpretacion_verificada"])
        self.assertIn("Pasos calculados",r["respuesta"])
        self.assertIn("59+84",r["respuesta"])
        self.assertIn("143",r["respuesta"])
        d["formula"]="(59+999)/(110+110)"
        with self.assertRaisesRegex(ValueError, "operando"): resolver_calculo(json.dumps(d),q)
        d["formula"]="(59+84)/(110+110)"
        d["datos"]=["100 de 110"]
        with self.assertRaises(ValueError): resolver_calculo(json.dumps(d),q)

    def test_raiz_aproximada_no_se_presenta_como_exacta(self):
        import json
        from calculo_chat import resolver_calculo
        q="Calcula la hipotenusa con catetos de 3 y 5"
        args={"formula":"raiz(3**2+5**2)","datos":["3 y 5"],"supuestos":[],"unidad":"unidades"}
        r=resolver_calculo(json.dumps(args),q)
        self.assertNotIn("resultado_exacto",r["verificacion_calculo"])
        self.assertIn("resultado_aproximado",r["verificacion_calculo"])
        self.assertIn("Resultado aproximado",r["respuesta"])

    def test_ruta_terminal_real(self):
        import ast,json
        from pathlib import Path
        from types import SimpleNamespace as NS
        from calculo_chat import resolver_calculo
        tree=ast.parse((Path(__file__).resolve().parents[1]/"main.py").read_text())
        route=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="procesar_chat")
        cierre=next(n for n in ast.walk(route) if isinstance(n,ast.FunctionDef) and n.name=="finalizar_turno")
        historial=[]
        pregunta="Calcula el área de un rectángulo de 3 por 4"
        env=dict(logica_local=False,calculo_local=True,pregunta=pregunta,resolver_calculo=resolver_calculo,
                 guardar_en_historial=lambda *a: historial.append(a))
        exec(compile(ast.Module(body=[cierre],type_ignores=[]),"<route>","exec"),env)
        args=json.dumps({"formula":"3*4","datos":["3 por 4"],"supuestos":[],"unidad":"unidades cuadradas"})
        llamada=NS(function=NS(name="resolver_calculo",arguments=args))
        r=env["finalizar_turno"](NS(tool_calls=[llamada],content="BORRADOR INCORRECTO"))
        self.assertEqual(r["verificacion_calculo"]["resultado_exacto"],"12")
        self.assertNotIn("BORRADOR",historial[-1][1])
        r=env["finalizar_turno"](NS(tool_calls=None,content="CONCLUSIÓN INVENTADA"))
        self.assertEqual(r["verificacion_calculo"]["estado"],"sin_verificar")
        self.assertNotIn("CONCLUSIÓN INVENTADA",historial[-1][1])
