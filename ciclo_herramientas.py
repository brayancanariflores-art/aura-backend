"""Ciclo local y acotado de propuesta, comprobación y revisión de herramientas.

No invoca modelos ni herramientas externas por su cuenta. La ruta del chat
suministra, como máximo, una nueva propuesta con el mismo contrato autorizado.
"""
import json
from evidencia_literal import objeto_sin_duplicados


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
            if len(llamadas) != 1 or llamadas[0].function.name != nombre:
                return None, 'no se recibió una única llamada a la herramienta seleccionada', False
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
