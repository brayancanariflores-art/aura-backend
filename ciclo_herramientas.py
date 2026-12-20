"""Ciclo local y acotado de propuesta, comprobación y revisión de herramientas.

No invoca modelos ni herramientas externas por su cuenta. La ruta del chat
suministra, como máximo, una nueva propuesta con el mismo contrato autorizado.
"""
import json
from types import SimpleNamespace
from evidencia_literal import objeto_sin_duplicados


def revisar_citas_calculo(opciones, crear, obtener_mensaje):
    """Nueva fórmula sin historial ni propuesta previa. La fuente solo puede ser el turno."""
    from calculo_chat import FORMATO_CIFRAS, operandos_literales, proponer_con_operandos
    mensajes = opciones.get("messages", [])
    if (opciones.get("tool_choice") != {"type": "function", "function": {"name": "resolver_calculo"}}
            or not mensajes or mensajes[-1].get("role") != "user"):
        return None
    citas = operandos_literales(mensajes[-1].get("content"))
    if not citas:
        return None
    instruccion = (
        "Formula un cálculo autosuficiente. Entrega un objeto JSON con tres campos exactos. "
        "formula es una expresión matemática sin resolver, supuestos una lista de textos y unidad "
        "una cadena corta. El servidor cita los números del enunciado. No agregues datos ni otros "
        "campos. Escribe los operandos originales y las operaciones, nunca el resultado precalculado. "
        "Se admiten +, -, *, /, **, pi, raiz(x), comb(n,k), perm(n,k), media(...), varianza(...), "
        "varianza_muestral(...), desviacion(...) y desviacion_muestral(...). "
        + FORMATO_CIFRAS + " Si falta información entrega una fórmula vacía. Cifras del enunciado: " + json.dumps(citas))
    propuesta = obtener_mensaje(crear(
        model=opciones["model"], response_format={"type": "json_object"},
        messages=[{"role": "system", "content": instruccion}, mensajes[-1]]))
    try:
        argumentos = proponer_con_operandos(propuesta.content, citas)
    except ValueError:
        return SimpleNamespace(tool_calls=None, content=None)
    funcion = SimpleNamespace(name="resolver_calculo", arguments=argumentos)
    return SimpleNamespace(tool_calls=[SimpleNamespace(function=funcion)], content=None)


def pedir_argumentos_locales(opciones, crear, obtener_mensaje):
    """Recupera una propuesta ausente en modo JSON, sin habilitar herramientas.

    El nombre y el esquema provienen del servidor. La nueva propuesta pasa
    intacta por el mismo validador de citas, gramática, duplicados y límites.
    Nunca se interpreta la prosa original como fórmula o como instrucción.
    """
    nombre = opciones["tool_choice"]["function"]["name"]
    herramientas = opciones.get("tools", [])
    mensajes = opciones.get("messages", [])
    if (nombre not in ("resolver_logica", "resolver_calculo") or len(herramientas) != 1
            or herramientas[0]["function"]["name"] != nombre
            or not mensajes or mensajes[-1].get("role") != "user"):
        return SimpleNamespace(tool_calls=None, content=None)
    funcion = herramientas[0]["function"]
    instruccion = (
        "Devuelve solo un objeto JSON con los argumentos del cálculo local. "
        "No incluyas el nombre de la función, envoltorios, respuestas ni Markdown. "
        "Las citas deben ser copias literales del mensaje. "
        + funcion["description"] + " "
        + ("Si no procede un objetivo, omite esa clave. Para abstenerte usa premisas vacías. "
           if nombre == "resolver_logica" else "")
        + "Esquema JSON: " + json.dumps(funcion["parameters"], ensure_ascii=False))
    propuesta = obtener_mensaje(crear(
        model=opciones["model"], response_format={"type": "json_object"},
        messages=[{"role": "system", "content": instruccion}, mensajes[-1]]))
    llamada = SimpleNamespace(function=SimpleNamespace(name=nombre, arguments=propuesta.content))
    return SimpleNamespace(tool_calls=[llamada], content=None, recuperacion_json=True)


def _abstencion(argumentos, campo):
    """Una propuesta vacía explícita no es una instrucción para inventar datos."""
    if not isinstance(argumentos, str) or len(argumentos) > 10000:
        return False
    try:
        datos = json.loads(argumentos, object_pairs_hook=objeto_sin_duplicados)
    except (ValueError, TypeError, RecursionError):
        return False
    valor = datos.get(campo) if isinstance(datos, dict) else None
    return ((isinstance(valor, str) and not valor.strip())
            or (isinstance(valor, list) and not valor))


def ejecutar_herramienta_local(mensaje, pregunta, *, nombre, ejecutar, evidencia,
                               campo_abstencion, aviso, revisar=None):
    """Comprueba la propuesta; reintenta solo un rechazo del verificador.

    Un nombre inesperado, una llamada ausente o múltiple, una abstención
    explícita y un fallo de estructura no activan otra herramienta. La
    revisión jamás recibe el borrador del modelo ni modifica el alcance.
    """
    def intento(candidato):
        try:
            llamadas = getattr(candidato, 'tool_calls', None) or []
            if not llamadas:
                return None, 'no se recibió una propuesta completa para el verificador', False
            if len(llamadas) != 1:
                return None, 'se recibieron varias llamadas en lugar de una', False
            if llamadas[0].function.name != nombre:
                return None, 'la llamada no corresponde al verificador seleccionado', False
            argumentos = llamadas[0].function.arguments
        except (TypeError, AttributeError, KeyError, IndexError):
            return None, 'estructura de llamada inválida', False
        try:
            return ejecutar(argumentos, pregunta), None, False
        except ValueError as error:
            diagnostico = str(error)[:250] or 'propuesta no válida'
            return None, diagnostico, not _abstencion(argumentos, campo_abstencion)
        except (TypeError, AttributeError, RecursionError):
            return None, 'estructura de propuesta inválida', False

    resultado, diagnostico, corregible = intento(mensaje)
    if resultado is not None:
        if getattr(mensaje, 'recuperacion_json', False) is True:
            resultado[evidencia]['recuperacion_formato'] = 'json_validado'
        return resultado
    revision = None
    if corregible and revisar is not None:
        inicial = diagnostico
        candidata = revisar(inicial)
        resultado, diagnostico, _ = intento(candidata)
        revision = {'estado': 'corregida' if resultado is not None else 'sin_verificar',
                    'diagnostico_inicial': inicial}
        if resultado is not None:
            resultado[evidencia]['revision_herramienta'] = revision
            resultado['respuesta'] += ('\n\nLa primera propuesta fue rechazada por el verificador: '
                                       + inicial + '. Se comprobó una segunda propuesta.')
            return resultado
        revision['diagnostico_final'] = diagnostico
    comprobacion = {'estado': 'sin_verificar', 'diagnostico': diagnostico}
    respuesta = aviso + ' Diagnóstico: ' + diagnostico + '.'
    if revision is not None:
        comprobacion['revision_herramienta'] = revision
        respuesta += ' La revisión no produjo una comprobación válida.'
    return {'respuesta': respuesta, evidencia: comprobacion}
