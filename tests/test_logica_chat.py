"""Cálculo proposicional y cableado real del chat, sin proveedor ni datos reales."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from logica_chat import pide_logica_proposicional, resolver_logica, HERRAMIENTA_LOGICA
from texto_chat import restriccion_creativa, ejercicio_textual
from ciclo_herramientas import ejecutar_herramienta_local


class LogicaChat(unittest.TestCase):
    def argumentos(self, premisas, objetivo=None):
        a = {
            "variables": [{"id": "P", "significado": "La puerta está abierta"},
                          {"id": "Q", "significado": "La luz está encendida"}],
            "premisas": [{"cita": cita, "formula": formula} for cita, formula in premisas],
        }
        if objetivo:
            a["objetivo"] = dict(cita=objetivo[0], formula=objetivo[1])
        return json.dumps(a)

    def test_deduccion_y_contraste(self):
        pregunta = "Si la puerta está abierta, la luz está encendida. La puerta está abierta. ¿La luz está encendida?"
        a = self.argumentos([
            ("Si la puerta está abierta, la luz está encendida", "implica(P,Q)"),
            ("La puerta está abierta", "P")], ("¿La luz está encendida?", "Q"))
        r = resolver_logica(a, pregunta)
        e = r["verificacion_logica"]
        self.assertEqual(e["valores_fijos"], {"P": True, "Q": True})
        self.assertEqual(e["objetivo"], {"estado": "se_deduce", "verdaderas": 1, "falsas": 0})
        self.assertIn("| V | V | Cumple |", r["respuesta"])
        # No deducir Q de una implicación por sí sola.
        a = self.argumentos([("Si la puerta está abierta, la luz está encendida", "implica(P,Q)")],
                            ("¿La luz está encendida?", "Q"))
        e = resolver_logica(a, pregunta)["verificacion_logica"]
        self.assertEqual(e["compatibles"], 3)
        self.assertEqual(e["objetivo"]["estado"], "indeterminado")
        # No emitir un veredicto por vacuidad si las premisas son inconsistentes.
        a = self.argumentos([("La puerta está abierta", "P"), ("No está abierta", "no(P)")],
                            ("¿La luz está encendida?", "Q"))
        e = resolver_logica(a, pregunta + " No está abierta")["verificacion_logica"]
        self.assertEqual(e["estado"], "sin_solucion")
        self.assertEqual(e["objetivo"]["estado"], "indeterminado")

    def test_isla_tres_hablantes(self):
        q="A dice: Todos nosotros somos mentirosos. B dice: Exactamente uno de nosotros dice la verdad. ¿Quién dice la verdad y quién miente entre A, B y C?"
        a={"variables":[{"id":i,"significado":i+" dice la verdad"} for i in ("A","B","C")],
           "premisas":[{"cita":"Todos nosotros somos mentirosos","formula":"equivale(A,y(no(A),no(B),no(C)))"},
                       {"cita":"Exactamente uno de nosotros dice la verdad","formula":"equivale(B,o(y(A,no(B),no(C)),y(no(A),B,no(C)),y(no(A),no(B),C)))"}]}
        e=resolver_logica(json.dumps(a),q)["verificacion_logica"]
        self.assertEqual(e["valores_fijos"],{"A":False,"B":True,"C":False})

    def test_limites_y_citas(self):
        for formula in ("__import__('os')", "P.__class__", "lambda: P", "X", "y(P)", "no(" * 20 + "P" + ")" * 20):
            with self.subTest(formula=formula), self.assertRaises(ValueError):
                resolver_logica(self.argumentos([("La puerta", formula)]), "La puerta")
        with self.assertRaises(ValueError):
            resolver_logica(self.argumentos([("dato inventado", "P")]), "La puerta")
        with self.assertRaises(ValueError):
            resolver_logica(" " * 10001, "La puerta")

    def test_no_confunde_fragmentos_de_palabra_con_premisas(self):
        pregunta = "La compuerta está abierta. La luz está encendida."
        for cita in ("puerta está abierta", "luz está encendid"):
            with self.subTest(cita=cita), self.assertRaises(ValueError):
                resolver_logica(self.argumentos([(cita, "P")]), pregunta)
        resultado = resolver_logica(self.argumentos([("compuerta está abierta", "P")]), pregunta)
        self.assertEqual(resultado["verificacion_logica"]["compatibles"], 2)

    def test_ruta_real_y_flujo_sin_borrador(self):
        # Extrae las funciones reales como hacen los otros controles aislados.
        tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
        route = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name == "procesar_chat")
        cierre = next(n for n in ast.walk(route) if isinstance(n, ast.FunctionDef)
                      and n.name == "finalizar_turno")
        selector = next(n for n in ast.walk(route) if isinstance(n, ast.If)
                        and ast.unparse(n.test) == "logica_local"
                        and "opciones.update" in ast.unparse(n))
        configuracion = {"logica_local": True, "opciones": {}, "HERRAMIENTA_LOGICA": HERRAMIENTA_LOGICA}
        exec(compile(ast.Module(body=[selector], type_ignores=[]), "<selector>", "exec"), configuracion)
        self.assertEqual(configuracion["opciones"]["tools"], [HERRAMIENTA_LOGICA])
        self.assertEqual(configuracion["opciones"]["tool_choice"]["function"]["name"], "resolver_logica")
        main = [n for n in tree.body if getattr(n, "name", "") in {
            "generar_flujo_chat", "mensaje_de_chat_completo", "RespuestaModeloIncompleta", "recuperar_modelo_incompleto",
            "finalizar_memoria_chat"}]
        pregunta = "Resuelve la lógica proposicional. La puerta está abierta."
        args = self.argumentos([("La puerta está abierta", "P")])
        llamada = NS(function=NS(name="resolver_logica", arguments=args))
        mensaje = NS(tool_calls=[llamada], content="BORRADOR INCORRECTO")
        completado = NS(choices=[NS(finish_reason="tool_calls", message=mensaje)])
        flujo = Mock()
        flujo.__enter__ = Mock(return_value=flujo)
        flujo.__exit__ = Mock(return_value=False)
        flujo.__iter__ = Mock(return_value=iter([NS(type="content.delta", delta="BORRADOR INCORRECTO")]))
        flujo.get_final_completion.return_value = completado
        create = Mock(side_effect=AssertionError("El cálculo local no debe pedir otra respuesta"))
        web = Mock(side_effect=AssertionError("No buscar en internet"))
        historial = []
        env = dict(logica_local=True, pregunta=pregunta, resolver_logica=resolver_logica,
                   ejecutar_herramienta_local=ejecutar_herramienta_local,
                   guardar_en_historial=lambda *a: historial.append(a),
                   guardar_memorias_automaticas=Mock(), registrar_latencia_chat=Mock(),
                   monotonic=lambda: 0, json=json, web_search=web, SimpleNamespace=NS,
                   ai_client=NS(chat=NS(completions=NS(create=create, stream=Mock(return_value=flujo)))))
        exec(compile(ast.Module(body=[cierre, *main], type_ignores=[]), "<chat>", "exec"), env)
        r = env["finalizar_turno"](mensaje)
        self.assertEqual(r["verificacion_logica"]["compatibles"], 2)
        self.assertNotIn("BORRADOR", r["respuesta"])
        eventos = list(env["generar_flujo_chat"]({"tools": [HERRAMIENTA_LOGICA]}, env["finalizar_turno"],
                                                 pregunta, retener_borrador=True))
        union = "".join(eventos)
        self.assertNotIn("BORRADOR", union)
        self.assertIn('verificacion_logica', union)
        # Si el proveedor omite la llamada obligatoria, su texto no verificado
        # tampoco debe llegar al historial ni al cliente (con o sin streaming).
        sin_llamada = NS(tool_calls=None, content="CONCLUSIÓN INVENTADA")
        r = env["finalizar_turno"](sin_llamada)
        self.assertEqual(r["verificacion_logica"]["estado"], "sin_verificar")
        self.assertNotIn("CONCLUSIÓN INVENTADA", r["respuesta"])
        self.assertNotIn("CONCLUSIÓN INVENTADA", historial[-1][1])
        flujo.get_final_completion.return_value = NS(choices=[
            NS(finish_reason="stop", message=sin_llamada)])
        flujo.__iter__ = Mock(return_value=iter([
            NS(type="content.delta", delta="CONCLUSIÓN INVENTADA")]))
        eventos = list(env["generar_flujo_chat"]({"tools": [HERRAMIENTA_LOGICA]},
                                                 env["finalizar_turno"], pregunta,
                                                 retener_borrador=True))
        union = "".join(eventos)
        self.assertNotIn("CONCLUSIÓN INVENTADA", union)
        self.assertIn("sin_verificar", union)
        llamada.function.name = "web_search"
        self.assertEqual(env["finalizar_turno"](mensaje)["verificacion_logica"]["estado"], "sin_verificar")
        web.assert_not_called()
        create.assert_not_called()
        llamada.function.name = "resolver_logica"
        incompleto = NS(choices=[NS(finish_reason="length", message=mensaje)])
        flujo.get_final_completion.return_value = incompleto
        create.side_effect = None
        create.return_value = completado
        opciones = {"tools": [HERRAMIENTA_LOGICA], "messages": []}
        eventos = list(env["generar_flujo_chat"](opciones, env["finalizar_turno"], pregunta, retener_borrador=True))
        self.assertIn("compatibles", "".join(eventos))
        self.assertNotIn("BORRADOR", "".join(eventos))
        create.assert_called_once()
        self.assertEqual(opciones["messages"], [])
        create.reset_mock()
        create.return_value = incompleto
        eventos = list(env["generar_flujo_chat"](opciones, env["finalizar_turno"], pregunta, retener_borrador=True))
        self.assertIn("sin_verificar", "".join(eventos))
        self.assertNotIn('"error"', "".join(eventos))
        create.assert_called_once()
        # Una formalización rechazada por el verificador puede ser corregida
        # con el mismo presupuesto de un único reintento por turno.
        create.reset_mock()
        llamada_mala = NS(function=NS(name="resolver_logica",
            arguments=self.argumentos([("premisa no escrita", "P")])))
        flujo.get_final_completion.return_value = NS(choices=[NS(finish_reason="tool_calls",
            message=NS(tool_calls=[llamada_mala], content="BORRADOR SIN EVIDENCIA"))])
        create.return_value = completado
        eventos = list(env["generar_flujo_chat"](opciones, env["finalizar_turno"], pregunta,
                                                 retener_borrador=True))
        datos = json.loads(eventos[0])
        self.assertEqual(datos["verificacion_logica"]["estado"], "multiples_soluciones")
        self.assertEqual(datos["verificacion_logica"]["revision_herramienta"]["estado"], "corregida")
        self.assertIn("cita", create.call_args.kwargs["messages"][-1]["content"])
        self.assertNotIn("BORRADOR", "".join(eventos))
        create.assert_called_once()
        self.assertEqual(opciones["messages"], [])

        self.assertTrue(pide_logica_proposicional(pregunta))
        self.assertFalse(pide_logica_proposicional("Busca en internet una tabla de verdad"))
        self.assertFalse(pide_logica_proposicional("¿Qué es la lógica proposicional?"))
        self.assertTrue(pide_logica_proposicional("Una persona miente siempre y otra dice siempre la verdad. ¿Quién afirma lo correcto?"))

    def test_restricciones_en_explicaciones(self):
        q = "Describe qué es un bosque en menos de 15 palabras sin usar la letra a"
        r = restriccion_creativa(q)
        self.assertTrue(ejercicio_textual(q))
        self.assertFalse(r.errores("Sitio con muchos pinos, robles y fresnos."))
        for texto in ("Un bosque con ramas.", "Un b4sque.", "Un bos|que.", "Un bоsque."):
            self.assertTrue(r.errores(texto), texto)
        self.assertEqual(restriccion_creativa("Explica el concepto de triángulo en cinco palabras").total, 5)
        self.assertIsNone(restriccion_creativa("Describe el clima de hoy en cinco palabras con fuentes"))


if __name__ == "__main__":
    unittest.main()

