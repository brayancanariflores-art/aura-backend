"""Controles de presentación para planes de proyecto de solo lectura."""
import re
from collections import Counter
from difflib import SequenceMatcher

_PORCENTAJE = re.compile(r"%|％|\bpor\s*(?:ciento|cien)\b", re.I)


def cantidad_opciones(texto):
    if re.search(r"\b(?:sin|no (?:quiero|incluyas|propongas)) (?:alternativas|opciones)\b", texto):
        return 0
    m = re.search(r"\b(una|dos|tres|cuatro|cinco|\d{1,3}) (?:sola )?(?:alternativas?|opciones?|soluciones?)\b", texto)
    if not m:
        return 2
    valor = m[1]
    return int(valor) if valor.isdigit() else 'cero una dos tres cuatro cinco'.split().index(valor)


def opciones_validas(plan, normalizar, seguro):
    opciones = []
    claves = []
    refs = {ref for paso in plan['pasos'] for ref in paso['evidencia_ids']}
    candidatas = plan.get('opciones')
    if not isinstance(candidatas, list):
        return []
    for item in candidatas[:10]:
        if not isinstance(item, dict) or str(item.get('tarea_id')) not in refs:
            continue
        accion, criterio = item.get('accion'), item.get('cuando_elegir')
        if not all(seguro(x) and not _PORCENTAJE.search(x) for x in (accion, criterio)):
            continue
        clave = re.sub(r'^(?:alternativa|opcion) \w+ ', '', normalizar(accion))
        if not clave or any(SequenceMatcher(None, clave, otra).ratio() >= .88 for otra in claves):
            continue
        claves.append(clave)
        opciones.append((accion.strip(), criterio.strip()))
    return opciones


def porcentaje_sin_fuente(plan):
    # El planificador recibe descripciones de tareas, no el documento original.
    return any(_PORCENTAJE.search(p.get(k) or '') for p in plan['pasos']
               for k in ('descripcion', 'criterio_verificacion'))


# Solo se marca por vocabulario si no queda ningún término específico.
_TERMINOS_GENERICOS = frozenset("""
el la los las del de que se en con y un una todo todos bien correcto correcta
correctos correctas correctamente satisfactorio satisfactoria completo completa
completado completada completados cumplido cumplida realizado realizada funciona
funcione funcionando cumpla cumplan cumple cumplen este esta sea es estan esten
ha haya hay hayan tarea tareas resultado resultados objetivo objetivos meta metas
avance progreso exito cumplimiento plan informe datos mejora mejoras calidad
funcionamiento cambios evidencia proceso criterio criterios
""".split())


def pasos_sin_resultado(plan, normalizar):
    """Señala casos claros de vaguedad. No certifica la verdad del resto."""
    pendientes = []
    for numero, paso in enumerate(plan['pasos'], 1):
        criterio = normalizar(paso.get('criterio_verificacion') or '')
        accion = normalizar(paso.get('descripcion') or '')
        detalle = re.sub(
            r'^(?:verificar|validar|revisar|confirmar|comprobar|asegurar|asegurarse|'
            r'evaluar|medir|localizar|cotejar|documentar|registrar)(?: de)?(?: que)?\b *',
            '', criterio)
        palabras = set(detalle.split())
        if (criterio == accion or not palabras or palabras <= _TERMINOS_GENERICOS or detalle in {
                accion, 'ok', 'listo', 'pendiente', 'por definir', 'sin definir', 'falta definir',
                'se logre el objetivo', 'se complete la tarea', 'se completo la tarea'}):
            pendientes.append(str(paso.get('indice', numero - 1) + 1))
    return pendientes


def cobertura_observable(plan, normalizar):
    """Cuenta pasos concretos por referencia, sin depender de su orden."""
    vagos = set(pasos_sin_resultado(plan, normalizar))
    cobertura = Counter()
    for paso in plan['pasos']:
        if str(paso['indice'] + 1) in vagos or porcentaje_sin_fuente({'pasos': [paso]}):
            continue
        cobertura.update(set(paso['evidencia_ids']))
    return cobertura


def omisiones(plan, cantidad, normalizar, seguro):
    faltas = []
    pendientes = pasos_sin_resultado(plan, normalizar)
    if pendientes:
        faltas.append(f'Revisar criterio de verificación en {", ".join(pendientes)}. Sustituir el criterio vago o repetido por un resultado '
                      'observable y la evidencia para comprobarlo. Si falta la meta, pedirla '
                      'sin inventar valores ni afirmar que se cumplió.')
    if len(opciones_validas(plan, normalizar, seguro)) < cantidad:
        faltas.append(f'Incluir {cantidad} opciones distintas con tarea_id válido y cuándo elegir cada una.')
    if porcentaje_sin_fuente(plan):
        faltas.append('Quitar porcentajes sin documento verificable y pedir la fuente.')
    return faltas


def cierre(plan, inicial, cantidad, informe, normalizar, seguro):
    lineas = []
    pendientes = pasos_sin_resultado(plan, normalizar)
    if pendientes:
        referencia = ('el paso ' if len(pendientes) == 1 else 'los pasos ') + ', '.join(pendientes)
        lineas.append(f'Falta precisar cómo comprobar {referencia}. '
                      'Compara el resultado esperado con el observado '
                      'y registra la diferencia junto con su fuente.')
    if cantidad:
        opciones = opciones_validas(plan, normalizar, seguro)
        if plan is not inicial and len(opciones) < cantidad:
            previas = opciones_validas(inicial, normalizar, seguro)
            refs = {ref for p in plan['pasos'] for ref in p['evidencia_ids']}
            if len(previas) >= cantidad and all(ref in refs for p in inicial['pasos'] for ref in p['evidencia_ids']):
                opciones = previas
        if len(opciones) < cantidad:
            # Solo ofrecer métodos de verificación, sin atribuirlos al modelo ni al informe.
            lineas.append('Faltan alternativas verificables para resolver la tarea. Propongo estas vías para reunir evidencia.')
            opciones = [
                ('Contrastar la meta con el informe fechado.' if informe else 'Revisar el registro original de la tarea.',
                 'Si tienes la fuente, compara el resultado esperado con el observado y anota las diferencias.'),
                ('Hacer una prueba pequeña y registrar el resultado.',
                 'Si falta la fuente, define primero un resultado observable y compara una muestra con ese criterio.'),
                ('Pedir una revisión independiente.', 'Si las fuentes discrepan, compara los hallazgos de dos revisores.'),
                ('Reconstruir la secuencia de cambios.', 'Si hay versiones distintas, identifica la última con fecha comprobable.'),
                ('Repetir la medición en otro caso.', 'Si la muestra es dudosa, comprueba si el resultado se repite.')]
        for i, (accion, criterio) in enumerate(opciones[:cantidad], 1):
            lineas.append(f'Alternativa {i}. {accion}\nCuándo elegirla — {criterio}')
    if informe:
        lineas.append('No verifiqué el contenido del informe. ¿Puedes compartir el fragmento con la meta y el resultado observado?')
    elif pendientes:
        lineas.append('¿Qué resultado concreto darías por válido en el paso '
                      + pendientes[0] + '?')
    else:
        dudas = plan.get('preguntas_pendientes', [])
        if dudas and seguro(dudas[0]) and not _PORCENTAJE.search(dudas[0]):
            lineas.append(dudas[0])
    return lineas


def consulta_decision(texto):
    """Detecta solicitudes de consejo, sin interceptar comandos de escritura."""
    return bool(re.match(
        r'^(?:aura )?(?:que (?:alternativas|opciones|soluciones) (?:hay|tengo|tenemos|propones)|'
        r'como (?:puedo|podemos|podria|podriamos) (?:resolver|mejorar|priorizar|organizar|refinar)|'
        r'(?:dame|propone|proponme|sugiere|sugiereme|propon) (?:\d+ |dos |tres |cuatro |cinco )?'
        r'(?:alternativas|opciones|soluciones))\b', texto))
