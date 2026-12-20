import unittest
from fractions import Fraction
from decimal import Decimal
from calculo_chat import calcular, pide_calculo
from ciclo_herramientas import ejecutar_herramienta_local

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
        # Context and an offline preference do not invalidate literal inputs.
        for q in (
            "Hoy hay 12 pedidos, 3 entregados. ¿Qué porcentaje representan?",
            "Calcula el porcentaje de entregas de hoy: 3 de 12",
            "Si el precio actual es 120 y era 100, ¿qué porcentaje aumentó?",
            "Calcula la media ponderada de 25 y 35 con pesos 2 y 3 sin internet.",
            "Calcula la probabilidad de dos caras, sin consultar la web.",
        ):
            with self.subTest(q=q):
                self.assertTrue(pide_calculo(q))
        for q in (
            "¿Cuál es la probabilidad de lluvia hoy?",
            "¿Cuál es la probabilidad de lluvia hoy entre las 3 y 5?",
            "¿Cuál es el porcentaje de inflación actual en 2026?",
            "¿Cuál es el porcentaje de hogares sin internet?",
            "Busca en internet y calcula el porcentaje de inflación actual",
            "Calcula y dibuja el área de un terreno de 5 por 7 sin internet",
        ):
            with self.subTest(q=q):
                self.assertFalse(pide_calculo(q))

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

    def test_los_operandos_no_pueden_provenir_de_citas_recortadas(self):
        import json
        from calculo_chat import resolver_calculo
        q = "Calcula la media de 142.5 y 17; el sexto valor no está disponible."
        for cita, formula in (("42", "42+17"), ("142", "142+17"),
                              ("5 y 17", "5+17"), ("142.", "142+17")):
            with self.subTest(cita=cita), self.assertRaises(ValueError):
                resolver_calculo(json.dumps({"formula":formula, "datos":[cita,"17"],
                    "supuestos":[], "unidad":""}), q)
        # No confundir una cifra ubicada en otro valor con el mismo número
        # realmente presente como dato completo en el enunciado.
        q += " Usa 42 como referencia."
        args = {"formula":"(142.5+17+42)/3", "datos":["142.5 y 17","42"],
                "supuestos":[], "unidad":""}
        resultado = resolver_calculo(json.dumps(args), q)["verificacion_calculo"]
        self.assertEqual(resultado["resultado_exacto"], "403/6")
        duplicado = json.dumps(args).replace('"formula":', '"formula":"999", "formula":', 1)
        with self.assertRaises(ValueError):
            resolver_calculo(duplicado, q)
        # Los millares/decimales agrupados no generan operandos de sus partes.
        for agrupado in ("1.234,56", "1,234.56"):
            q2 = f"Calcula el porcentaje con {agrupado} y 17."
            args = {"formula":"1234.56+17", "datos":[agrupado,"17"], "supuestos":[], "unidad":""}
            self.assertEqual(resolver_calculo(json.dumps(args), q2)["verificacion_calculo"]["resultado_exacto"], "31289/25")
            args["formula"] = "234+17"
            with self.assertRaises(ValueError):
                resolver_calculo(json.dumps(args), q2)
        q2 = "Calcula la media de 11,13,19."
        args = {"formula":"media(11,13,19)", "datos":["11,13,19"], "supuestos":[], "unidad":""}
        self.assertEqual(resolver_calculo(json.dumps(args),q2)["verificacion_calculo"]["resultado_exacto"],"43/3")

    def test_evidencia_numerica_respeta_cifras_completas_y_convencion(self):
        import json
        from calculo_chat import resolver_calculo
        def resolver(cifras, formula, supuestos=(), citas=None):
            pregunta = f"Calcula la suma usando {cifras} y 17."
            return resolver_calculo(json.dumps(dict(formula=formula, datos=citas or [cifras, "17"],
                supuestos=list(supuestos), unidad="")), pregunta)["verificacion_calculo"]
        for cifras, formula, total in (
            ("12,75", "12.75+17", "119/4"),
            ("83,42", "83.42+17", "5021/50"),
            ("37e-2", "0.37+17", "1737/100"),
            ("-23", "-23+17", "-6"),
            ("−29", "-29+17", "-12"),
            ("0.123", "0.123+17", "17123/1000"),
            ("[-19,13]", "media(-19,13)+17", "14"),
            ("[17,23]", "media(17,23)+17", "37"),
            ("1.234.567", "1234567+17", "1234584"),
        ):
            with self.subTest(cifras=cifras):
                evidencia = resolver(cifras, formula)
                self.assertEqual(evidencia["resultado_exacto"], total)
                self.assertFalse(evidencia["interpretacion_verificada"])
        for cifras, formula in (
            ("12,75", "75+17"), ("83,42", "83+42+17"),
            ("37e-29", "37+17"), ("37e-29", "29+17"),
            ("−29", "29+17"), ("A12,75", "75+17"),
        ):
            with self.subTest(cifras=cifras, formula=formula), self.assertRaises(ValueError):
                resolver(cifras, formula)
        for cifras, recorte in (("12,75", "75"), ("37e-29", "29"), ("-23", "23")):
            with self.subTest(cifras=cifras), self.assertRaisesRegex(ValueError, "citas"):
                resolver(cifras, recorte + "+17", citas=[recorte, "17"])
        for literal in ("1,234", "1.234"):
            with self.subTest(literal=literal):
                with self.assertRaisesRegex(ValueError, "ambigua"):
                    resolver(literal, "1234+17")
                self.assertEqual(resolver(literal, "1234+17",
                    [literal + ": separador de millares"])["resultado_exacto"], "1251")
                self.assertEqual(resolver(literal, "1.234+17",
                    [literal + ": separador decimal"])["resultado_exacto"], "9117/500")
                with self.assertRaisesRegex(ValueError, "ambigua"):
                    resolver(literal, "1234+17",
                        [literal + ": separador de millares", literal + ": separador decimal"])

    def test_recuperacion_usa_tramos_completos_sin_resolver_ambiguedades(self):
        from calculo_chat import operandos_literales
        for pregunta, esperado in (
            ("Calcula el porcentaje de 37e-2 sobre 1,48.", ["37e-2", "1,48"]),
            ("Calcula el porcentaje de -83,42 sobre 166,84.", ["-83,42", "166,84"]),
            ("Calcula 1,234 de 17.", None), ("Calcula [11,13] y 17.", None),
            ("Calcula la varianza de -7,12 y 13.", None),
            ("Calcula la mediana de los valores 37,2e-2 y 14.", None),
            ("Calcula la media de 7.12 y 13.", ["7.12", "13"]),
            ("Calcula 2026-12-20 y 17.", None), ("Calcula A12,75 y 17.", None),
            ("Calcula 37e99 y 17.", None),
        ):
            with self.subTest(pregunta=pregunta):
                self.assertEqual(operandos_literales(pregunta), esperado)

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
        from texto_chat import requiere_busqueda_directa, ejercicio_textual
        from fuentes_chat import pedido_fuentes
        from verificacion_codigo import pide_artefacto_codigo
        from texto_chat import clave
        def selector(nombre):
            asignacion=next(n for n in ast.walk(route) if isinstance(n,ast.Assign)
                            and any(isinstance(t,ast.Name) and t.id==nombre for t in n.targets))
            return compile(ast.Expression(asignacion.value),"<route-selector>","eval")
        for q, esperado in (
            ("Hoy hay 12 pedidos, 3 entregados. ¿Qué porcentaje representan?",True),
            ("Calcula la probabilidad de dos caras, sin consultar la web.",True),
            ("¿Cuál es la probabilidad de lluvia hoy?",False),
            ("Busca en internet y calcula el porcentaje de inflación actual",False),
            ("Calcula el porcentaje de 3 de 12 y dame fuentes",False),
            ("Escribe un script Python que calcula el porcentaje de inflación actual",False),
            ("Escribe un script JavaScript que calcula el porcentaje de inflación actual",False),
        ):
            env_selector=dict(proyecto_actual=None,proyecto_ambiguo=False,
                              ejercicio_local=ejercicio_textual(q),logica_local=False,
                              requiere_busqueda_directa=requiere_busqueda_directa,
                              pide_artefacto_codigo=pide_artefacto_codigo,
                              normal_pregunta=clave(q),mostrar_fuentes=pedido_fuentes(q)[0],
                              pide_calculo=pide_calculo,pregunta=q)
            with self.subTest(q=q):
                env_selector["codigo_solicitado"]=eval(selector("codigo_solicitado"),env_selector)
                env_selector["requiere_web"]=eval(selector("requiere_web"),env_selector)
                self.assertEqual(eval(selector("calculo_local"),env_selector),esperado)
        pregunta="Calcula el área de un rectángulo de 3 por 4"
        env=dict(logica_local=False,calculo_local=True,pregunta=pregunta,resolver_calculo=resolver_calculo,
                 ejecutar_herramienta_local=ejecutar_herramienta_local, guardar_en_historial=lambda *a: historial.append(a))
        exec(compile(ast.Module(body=[cierre],type_ignores=[]),"<route>","exec"),env)
        args=json.dumps({"formula":"3*4","datos":["3 por 4"],"supuestos":[],"unidad":"unidades cuadradas"})
        llamada=NS(function=NS(name="resolver_calculo",arguments=args))
        r=env["finalizar_turno"](NS(tool_calls=[llamada],content="BORRADOR INCORRECTO"))
        self.assertEqual(r["verificacion_calculo"]["resultado_exacto"],"12")
        self.assertNotIn("BORRADOR",historial[-1][1])
        r=env["finalizar_turno"](NS(tool_calls=None,content="CONCLUSIÓN INVENTADA"))
        self.assertEqual(r["verificacion_calculo"]["estado"],"sin_verificar")
        self.assertNotIn("CONCLUSIÓN INVENTADA",historial[-1][1])
        env["pregunta"] = "Calcula el área de un rectángulo de 13 por 4"
        llamada.function.arguments = args  # cita recortada "3 por 4"
        r = env["finalizar_turno"](NS(tool_calls=[llamada],content="RESULTADO NO VERIFICADO"))
        self.assertEqual(r["verificacion_calculo"]["estado"],"sin_verificar")
        self.assertNotIn("RESULTADO NO VERIFICADO",historial[-1][1])
