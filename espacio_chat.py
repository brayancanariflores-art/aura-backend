"""Plan y revisión de bloques aportados al chat, con herramientas locales de solo lectura."""
import csv
import io
import json
import logging
import re
import sqlite3
import uuid
from contextlib import closing
from graphlib import CycleError, TopologicalSorter

from igualdad_numerica import evaluar_aritmetica, miembros_exactos
from verificacion_codigo import (ETIQUETAS_PYTHON, comprobar_compilacion, leer_bloque_delimitado,
                                 normalizar_diagnostico, respuesta_compilacion)


ESTADOS_CORREGIBLES = frozenset({'criterios_incumplidos', 'requiere_revision', 'error_sintaxis'})

ESTADOS_EDITABLES = ESTADOS_CORREGIBLES | {'sin_verificar'}

_SUSTITUTO_UNICODE = re.compile(r'[\ud800-\udfff]')


def validar_textos(valores, ubicacion):
    for columna, valor in enumerate(valores, 1):
        if _SUSTITUTO_UNICODE.search(valor):
            raise ValueError(f'{ubicacion}, columna {columna}: hay un carácter Unicode incompleto.')


def tabla(cabeceras, filas):
    if not filas or not 1 <= len(cabeceras) <= 20 or len(filas) > 100:
        raise ValueError('Se admiten de 1 a 100 filas de datos y hasta 20 columnas.')
    validar_textos(cabeceras, 'Cabecera')
    for numero, fila in enumerate(filas, 1):
        if len(fila) != len(cabeceras):
            raise ValueError(f'Fila de datos {numero}: se esperaban {len(cabeceras)} columnas y se leyeron {len(fila)}.')
        validar_textos(fila, f'Fila de datos {numero}')
    return dict(tipo='tabla', estado='estructura_comprobada', cabeceras=cabeceras, filas=filas,
                detalle=f'{len(filas)} filas de datos y {len(cabeceras)} columnas.')


def objeto_sin_duplicados(pares):
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError('El objeto JSON contiene una clave repetida.')
    return objeto


class NumeroJSON(str):
    """Token numérico validado por el lector JSON; conserva su escritura original."""


def entero_tabla(token):
    # Los demás enteros ya tienen escritura canónica y conservan el límite del lector.
    return NumeroJSON(token) if token == '-0' else int(token)


def constante_invalida(token):
    raise ValueError(f'{token} no es un número JSON válido.')


def cargar_datos_json(texto):
    return json.loads(texto, parse_float=NumeroJSON, parse_int=entero_tabla,
                      parse_constant=constante_invalida, object_pairs_hook=objeto_sin_duplicados)


def texto_json(valor):
    if isinstance(valor, NumeroJSON):
        return str(valor)
    if isinstance(valor, list):
        return '[' + ', '.join(map(texto_json, valor)) + ']'
    if isinstance(valor, dict):
        return '{' + ', '.join(f'{texto_json(k)}: {texto_json(v)}' for k, v in valor.items()) + '}'
    return json.dumps(valor, ensure_ascii=False)


def tabla_de_objetos(registros):
    if not isinstance(registros, list) or not registros or not all(isinstance(r, dict) for r in registros):
        raise ValueError('Se necesita un objeto JSON o una lista de objetos.')
    claves = list(registros[0])
    if any(r.keys() != registros[0].keys() for r in registros):
        raise ValueError('Los objetos tienen campos distintos.')
    return tabla(claves, [[str(v) if isinstance(v, str) else texto_json(v)
                          for v in (r[k] for k in claves)] for r in registros])


def leer_json(texto):
    datos = cargar_datos_json(texto)
    return tabla_de_objetos([datos] if isinstance(datos, dict) else datos)


def leer_jsonl(texto):
    registros = []
    for numero, linea in enumerate(io.StringIO(texto), 1):
        if not linea.strip():
            continue
        if len(registros) == 100:
            raise ValueError('Se admiten hasta 100 registros por bloque.')
        try:
            objeto = cargar_datos_json(linea)
            if not isinstance(objeto, dict):
                raise ValueError('Se esperaba un objeto.')
        except ValueError as error:
            raise ValueError(f'Revisa el registro de la línea {numero}. {error}') from None
        registros.append(objeto)
    return tabla_de_objetos(registros)


def celdas_markdown(linea):
    # Una barra vertical escapada pertenece a la celda, también entre acentos graves.
    celdas = ['']
    linea = linea.strip()
    caracteres = iter(linea)
    for c in caracteres:
        if c == '\\':
            siguiente = next(caracteres, '')
            celdas[-1] += siguiente if siguiente in ('|', '\\') else c + siguiente
        elif c == '|':
            celdas.append('')
        else:
            celdas[-1] += c
    if len(celdas) == 1:
        raise ValueError('La fila Markdown debe contener separadores verticales.')
    if linea.startswith('|'):
        celdas.pop(0)
    if celdas and celdas[-1] == '':
        celdas.pop()
    return [valor.strip() for valor in celdas]


def leer_markdown(texto):
    lineas = texto.strip().splitlines()
    if not 3 <= len(lineas) <= 102:
        raise ValueError('Incluye una cabecera, una línea de separación y entre 1 y 100 filas.')
    cabeceras = celdas_markdown(lineas[0])
    separadores = celdas_markdown(lineas[1])
    if len(cabeceras) != len(separadores) or not all(re.fullmatch(r':?-+:?', s) for s in separadores):
        raise ValueError('La línea de separación Markdown debe corresponder a las columnas.')
    return tabla(cabeceras, [celdas_markdown(linea) for linea in lineas[2:]])


def separador_de_cabecera(texto):
    candidatos = []
    for separador in ',;\t':
        lector = csv.reader(io.StringIO(texto, newline=''), delimiter=separador, strict=True)
        try:
            cabecera = next(lector, [])
        except csv.Error:
            continue
        if len(cabecera) > 1:
            candidatos.append(separador)
    if len(candidatos) != 1:
        raise ValueError('No se encontró un separador uniforme entre columnas.')
    return candidatos[0]


def leer_delimitado(texto, dialecto=None):
    if dialecto is not None:
        return tabla_csv(texto, dialecto)
    try:
        detectado = csv.Sniffer().sniff(texto, delimiters=',;\t')
    except csv.Error:
        # Una fila irregular puede impedir la detección aunque la cabecera sea inequívoca.
        return tabla_csv(texto, 'excel', delimiter=separador_de_cabecera(texto))
    try:
        # El separador varía. Los espacios iniciales y apóstrofos pueden ser datos.
        return tabla_csv(texto, 'excel', delimiter=detectado.delimiter)
    except ValueError:
        if detectado.quotechar == '"' and not detectado.skipinitialspace:
            raise
    # Algunos exportadores usan otra convención de comillas para incluir el separador.
    return tabla_csv(texto, detectado)


def tabla_csv(texto, dialecto, **opciones):
    lector = csv.reader(io.StringIO(texto, newline=''), dialecto, strict=True, **opciones)
    try:
        cabeceras = next(lector, [])
        filas = list(lector)
    except csv.Error:
        raise ValueError(f'Revisa las comillas y los campos del registro que termina en la línea {lector.line_num}.') from None
    return tabla(cabeceras, filas)


def revisar_python(texto):
    resultado = comprobar_compilacion(texto)
    evidencia = resultado['verificacion_codigo']
    return dict(tipo='codigo', fuente=texto, estado=evidencia['estado'],
                detalle=resultado['respuesta'], verificacion_codigo=evidencia)


def presentar_formula(texto):
    miembros = miembros_exactos(texto)
    if miembros is None:
        return dict(tipo='formula', fuente=texto, estado='presentada',
                    detalle='Fórmula presentada. Su validez matemática queda por comprobar.')
    izquierda, derecha = miembros
    if izquierda is None or derecha is None:
        return dict(tipo='formula', fuente=texto, estado='requiere_revision', motivo='division_por_cero',
                    detalle='Hay una división por cero. Revisa el denominador y vuelve a comprobar la igualdad.')
    coincide = izquierda == derecha
    veredicto = 'Igualdad numérica comprobada.' if coincide else 'Los miembros de la igualdad difieren.'
    return dict(tipo='formula', fuente=texto, estado='igualdad_comprobada' if coincide else 'requiere_revision',
                izquierda=str(izquierda), derecha=str(derecha),
                detalle=f'{veredicto} Izquierda: {izquierda}. Derecha: {derecha}.')


def revisar_dependencias(texto):
    """Cada línea es un paso o una relación requisito -> paso."""
    requisitos = {}
    origen_relacion = {}
    lineas = [(numero, linea.strip()) for numero, linea in enumerate(texto.splitlines(), 1) if linea.strip()]
    if not 1 <= len(lineas) <= 64:
        raise ValueError('Incluye entre 1 y 64 líneas de dependencias.')
    for numero, linea in lineas:
        pasos = [nombre.strip() for nombre in linea.split('->')]
        if len(pasos) > 2 or any(not nombre or len(nombre) > 80 for nombre in pasos):
            raise ValueError(f'Línea {numero}: indica un paso o una relación A -> B, con hasta 80 caracteres por nombre.')
        for paso in pasos:
            requisitos.setdefault(paso, [])
        if len(requisitos) > 32:
            raise ValueError('El diagrama admite hasta 32 pasos.')
        if len(pasos) == 2 and pasos[0] not in requisitos[pasos[1]]:
            requisitos[pasos[1]].append(pasos[0])
            origen_relacion[tuple(pasos)] = numero

    orden = TopologicalSorter(requisitos)
    try:
        orden.prepare()
    except CycleError as error:
        ciclo = error.args[1]
        numeros = sorted(origen_relacion[arista] for arista in zip(ciclo, ciclo[1:]))
        lineas_ciclo = ', '.join(map(str, numeros))
        mensaje = f'Líneas del ciclo: {lineas_ciclo}.'
        if len(mensaje) > 180:
            mensaje = 'Líneas del ciclo: ' + ','.join(map(str, numeros)) + '.'
        raise ValueError(mensaje) from error

    etapas = []
    while orden.is_active():
        listos = set(orden.get_ready())
        etapas.append([paso for paso in requisitos if paso in listos])
        orden.done(*listos)
    detalle = (f'Dependencias comprobadas: {len(requisitos)} pasos en {len(etapas)} etapas. '
               'El orden propuesto no acredita ejecución.')
    return dict(tipo='dependencias', estado='orden_comprobado', dependencias=requisitos, etapas=etapas,
                detalle=detalle)


HERRAMIENTAS = {'json': leer_json, 'csv': leer_delimitado, 'tsv': lambda texto: leer_delimitado(texto, 'excel-tab'),
                'python': revisar_python, 'latex': presentar_formula,
                'jsonl': leer_jsonl, 'markdown': leer_markdown, 'dependencias': revisar_dependencias}
LECTORES_TABLA = {'json', 'jsonl', 'csv', 'tsv', 'markdown'}
ALIAS = {**dict.fromkeys(ETIQUETAS_PYTHON, 'python'), 'tex': 'latex', 'ndjson': 'jsonl', 'md': 'markdown'}


def admite_criterios(formato):
    return not formato or ALIAS.get(formato, formato) in LECTORES_TABLA


def leer_criterios(texto):
    try:
        reglas = json.loads(texto, object_pairs_hook=objeto_sin_duplicados)
    except (ValueError, RecursionError):
        raise ValueError('Los criterios de tabla deben ser un objeto JSON válido.') from None
    return validar_criterios(reglas)


def validar_criterios(reglas):
    if not isinstance(reglas, dict) or not reglas or reglas.keys() - {'columnas', 'filas'}:
        raise ValueError('Indica columnas obligatorias, un número de filas o ambos en criterios-tabla.')
    if 'columnas' in reglas:
        nombres = reglas['columnas']
        if (not isinstance(nombres, list) or not 1 <= len(nombres) <= 20
                or any(not isinstance(n, str) or not n.strip() for n in nombres)
                or len(set(nombres)) != len(nombres)):
            raise ValueError('Indica entre 1 y 20 nombres de columna distintos y no vacíos.')
        validar_textos(nombres, 'Criterios de tabla')
    if 'filas' in reglas and (type(reglas['filas']) is not int or not 1 <= reglas['filas'] <= 100):
        raise ValueError('El número esperado de filas debe ser un entero entre 1 y 100.')
    return reglas


def diferencias_columnas(cabeceras, obligatorias):
    return ([n for n in obligatorias if n not in cabeceras],
            [n for n in obligatorias if cabeceras.count(n) > 1])


def siguiente_comprobacion_tabla(resultado, reglas):
    indicaciones = []
    if resultado['comprobaciones'].get('columnas') is False:
        ausentes, repetidas = diferencias_columnas(resultado['cabeceras'], reglas['columnas'])
        indicaciones.append(f"Revisa las cabeceras obligatorias. Ausentes: {len(ausentes)}. Repetidas: {len(repetidas)}.")
    if resultado['comprobaciones'].get('filas') is False:
        observadas = len(resultado['filas'])
        esperadas = reglas['filas']
        diferencia = esperadas - observadas
        accion = 'faltantes' if diferencia > 0 else 'adicionales'
        indicaciones.append(f"Filas observadas: {observadas} de {esperadas}. "
                            f"Contrasta con la fuente las filas {accion} ({abs(diferencia)}).")
    return ' '.join(indicaciones)


def contrastar_tabla(resultado, reglas):
    comprobaciones = {}
    if 'columnas' in reglas:
        cabeceras = resultado['cabeceras']
        ausentes, repetidas = diferencias_columnas(cabeceras, reglas['columnas'])
        comprobaciones['columnas'] = not (ausentes or repetidas)
        if ausentes:
            resultado['detalle'] += ' Columnas ausentes: ' + ', '.join(ausentes) + '.'
        if repetidas:
            resultado['detalle'] += ' Cabeceras repetidas: ' + ', '.join(repetidas) + '.'
        if comprobaciones['columnas']:
            resultado['detalle'] += ' Están todas las columnas obligatorias.'
    if 'filas' in reglas:
        comprobaciones['filas'] = len(resultado['filas']) == reglas['filas']
        resultado['detalle'] += f" Se esperaban {reglas['filas']} filas de datos."
    resultado['comprobaciones'] = comprobaciones
    cumple = all(comprobaciones.values())
    resultado['estado'] = 'criterios_cumplidos' if cumple else 'criterios_incumplidos'
    veredicto = 'Cumple los criterios.' if cumple else 'Hay criterios sin cumplir.'
    resultado['detalle'] = veredicto + ' ' + resultado['detalle']


def parece_tabla_markdown(lineas):
    return (len(lineas) >= 2 and '|' in lineas[1]
            and re.fullmatch(r'[ |:\t-]+', lineas[1]) and '-' in lineas[1])


def lector_alternativo(formato, texto):
    formato = ALIAS.get(formato, formato)
    if formato not in LECTORES_TABLA:
        return None
    lineas = texto.removeprefix('\ufeff').strip().splitlines()
    if not lineas:
        return None
    if formato != 'json' and lineas[0].startswith('{'):
        try:
            leer_json(texto.removeprefix('\ufeff'))
        except (ValueError, RecursionError):
            pass
        else:
            return 'json'
    if parece_tabla_markdown(lineas):
        candidato = 'markdown'
    elif lineas[0].startswith('['):
        candidato = 'json'
    elif len(lineas) > 1 and all(linea.lstrip().startswith('{') for linea in lineas if linea.strip()):
        candidato = 'jsonl'
    elif len(lineas) > 1 and any(sep in lineas[0] and sep in lineas[1] for sep in (',', ';', '\t')):
        if formato == 'tsv' and '\t' in lineas[0]:
            return None
        candidato = 'csv'
    else:
        return None
    return candidato if candidato != formato else None


def revisar_bloque(formato, texto, criterios=None):
    formato = ALIAS.get(formato, formato)
    if not formato or formato in LECTORES_TABLA:
        texto = texto.removeprefix('\ufeff')
    lineas = texto.strip().splitlines()
    nombre = formato or ('markdown' if parece_tabla_markdown(lineas) else 'json')
    intentos = []
    # El diagnóstico puede cambiar el lector una vez; un formato explícito es vinculante.
    for intento in range(2):
        herramienta = HERRAMIENTAS.get(nombre)
        if herramienta is None:
            break
        try:
            resultado = herramienta(texto)
        except (ValueError, csv.Error, RecursionError) as error:
            intentos.append({'herramienta': nombre, 'detalle': str(error)[:180]})
            if formato or nombre != 'json' or not isinstance(error, json.JSONDecodeError):
                break
            if texto.lstrip().startswith('{') and error.msg == 'Extra data' and error.lineno > 1:
                intentos[-1]['detalle'] = f'Hay otro registro a partir de la línea {error.lineno}.'
                nombre = 'jsonl'
            elif not texto.lstrip().startswith(('[', '{')):
                nombre = 'csv'
            else:
                break
            continue
        if intento == 0 and resultado['estado'] == 'sin_verificar':
            intentos.append({'herramienta': nombre, 'motivo': 'sin_verificar', 'detalle': resultado['detalle']})
            continue
        if criterios and resultado['tipo'] == 'tabla':
            contrastar_tabla(resultado, criterios)
        return {**resultado, 'herramienta': nombre, 'intentos_previos': intentos}
    resultado = dict(tipo='diagnostico', estado='requiere_revision', intentos_previos=intentos,
                     detalle=intentos[-1]['detalle'] if intentos else 'Formato sin herramienta local.')
    sugerido = lector_alternativo(formato, texto)
    if sugerido:
        resultado['lector_sugerido'] = sugerido
        resultado['detalle'] += f' Puedes volver a comprobar el contenido con el lector {sugerido}.'
    return resultado


def plan_espacio(pregunta):
    cabecera, _, cuerpo = pregunta.partition('\n')
    orden = cabecera.strip().casefold().rstrip(':')
    peticion_bloques = re.fullmatch(
        r'(?:revisa|comprueba|analiza|valida|visualiza) (?:estos|los|estos dos|estos tres) '
        r'(?:bloques|datos|fragmentos)', orden)
    if orden != 'espacio de trabajo' and not (peticion_bloques and cuerpo.lstrip().startswith(('```', '~~~'))):
        return None
    bloques = []
    if cuerpo.lstrip().startswith(('```', '~~~')):
        cuerpo = cuerpo.strip()
        while cuerpo:
            bloque = leer_bloque_delimitado(cuerpo)
            if not bloque:
                return {'respuesta': 'Usa hasta cuatro bloques con una línea de cierre del mismo tipo y longitud igual o mayor.'}
            formato, contenido, cuerpo = bloque
            if formato == 'criterios-tabla':
                if not bloques or len(bloques[-1]) != 2 or not admite_criterios(bloques[-1][0]):
                    return {'respuesta': 'Coloca un solo bloque criterios-tabla después de la tabla que quieras verificar.'}
                try:
                    reglas = leer_criterios(contenido)
                except ValueError as error:
                    return {'respuesta': str(error)}
                bloques[-1] = (*bloques[-1], reglas)
            elif len(bloques) == 4:
                return {'respuesta': 'Usa hasta cuatro bloques de datos.'}
            else:
                bloques.append((formato, contenido))
    elif cuerpo:
        bloques.append(('', cuerpo.strip('\r\n')))
    if not bloques or any(not bloque[1].strip() for bloque in bloques):
        return {'respuesta': 'Añade datos o un bloque de código o fórmula para revisar.'}
    return bloques


def respuesta_bloques(resultados):
    return {'respuesta': '\n'.join(f"Bloque {i}: {r['detalle']}" for i, r in enumerate(resultados, 1)),
            'espacio': resultados}


def calculo_del_chat(pregunta):
    texto = pregunta.strip().removeprefix('¿').removesuffix('?').strip()
    pedido = re.match(r'(?:(?P<calcular>cu[aá]nto (?:es|da)|calcular?)\b|'
                      r'(?:verifica|comprueba|valida)(?: (?:esta|la) igualdad)?\b|'
                      r'es (?:cierto|correcto) que\b)\s*:?\s*', texto, re.I)
    fuente = texto[pedido.end():] if pedido else texto
    if '=' in fuente:
        resultado = presentar_formula(fuente)
        if resultado['estado'] == 'presentada':
            return None
    elif pedido and pedido.group('calcular'):
        valores = evaluar_aritmetica(fuente, igualdad=False)
        if valores is None:
            return None
        valor, = valores
        if valor is None:
            resultado = dict(tipo='formula', fuente=fuente, estado='requiere_revision',
                             motivo='division_por_cero', detalle='La expresión contiene una división por cero.')
        else:
            resultado = dict(tipo='formula', fuente=fuente, estado='calculada', valor=str(valor),
                             detalle=f'{fuente} = {valor}')
    else:
        return None
    return {'respuesta': resultado['detalle'], 'espacio': [resultado]}


def resolver_espacio(pregunta):
    plan = plan_espacio(pregunta)
    if plan is None:
        return calculo_del_chat(pregunta)
    if not isinstance(plan, list):
        return plan
    return respuesta_bloques([revisar_bloque(*bloque) for bloque in plan])


def hay_recuperaciones(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recuperaciones'").fetchone()


def registro_ocupado(error):
    codigo = getattr(error, 'sqlite_errorcode', 0)
    return (codigo & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def reintentar_si_ocupado(operacion, *args, **kwargs):
    try:
        return operacion(*args, **kwargs)
    except sqlite3.OperationalError as error:
        if not registro_ocupado(error):
            raise
    # Cada conexión ya espera a SQLite. El segundo intento abre otra transacción.
    return operacion(*args, **kwargs)


def recuperaciones_pendientes(ruta):
    with closing(sqlite3.connect(ruta.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if not hay_recuperaciones(db):
            return []
        return db.execute('SELECT proyecto,mision,envio FROM recuperaciones').fetchall()


def recuperar_espacios(ruta):
    if not ruta.is_file():
        return
    try:
        pendientes = reintentar_si_ocupado(recuperaciones_pendientes, ruta)
    except sqlite3.OperationalError as error:
        if not registro_ocupado(error):
            raise
        logging.getLogger(__name__).warning('La cola de revisiones pendientes sigue ocupada tras el reintento.')
        return
    for proyecto, mision, envio in pendientes:
        try:
            reintentar_si_ocupado(espacio_persistente, ruta, proyecto, mision, None, None,
                                  origen=envio, automatica=True)
        except ConflictoDeEnvio:
            continue
        except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, OSError):
            logging.getLogger(__name__).warning('No se pudo recuperar una revisión local pendiente.')


def resolver_vinculos(diagrama, tareas, consultar=()):
    """Resuelve referencias únicas y diagnostica solo las tareas solicitadas."""
    por_id = {t['id']: t for t in tareas}
    por_nombre = {}
    for tarea in tareas:
        por_nombre.setdefault(tarea['descripcion'].strip().casefold(), []).append(tarea)

    motivos = {tid: 'ausente' if tid in por_id else 'sin_registro' for tid in consultar}
    vinculadas = {}
    for nombre in diagrama['dependencias']:
        if nombre in por_id:
            vinculadas[nombre] = por_id[nombre]
        else:
            candidatas = por_nombre.get(nombre.strip().casefold(), [])
            if len(candidatas) == 1:
                vinculadas[nombre] = candidatas[0]
            elif candidatas:
                for tarea in candidatas:
                    if tarea['id'] in motivos:
                        motivos[tarea['id']] = 'nombre_ambiguo'
    # Un mismo registro no puede representar dos pasos diferentes.
    ids = [t['id'] for t in vinculadas.values()]
    unicas = {}
    for nombre, tarea in vinculadas.items():
        tid = tarea['id']
        if ids.count(tid) == 1:
            unicas[nombre] = tarea
            motivos.pop(tid, None)
        elif tid in motivos:
            motivos[tid] = 'varios_nodos'
    return unicas, motivos


def vincular_pasos(diagrama, tareas):
    return resolver_vinculos(diagrama, tareas)[0]


def borrador_para_vinculo(diagrama, anterior, tareas, motivos):
    """Propone una corrección por revisión, sin modificar el espacio ni ejecutar pasos."""
    nombres = {t['id']: t['descripcion'].strip().casefold() for t in tareas}
    grafo = diagrama['dependencias']
    relaciones = [(previo, paso) for paso, previos in grafo.items() for previo in previos]
    anteriores = vincular_pasos(anterior, tareas)
    actuales = {t['id']: nodo for nodo, t in vincular_pasos(diagrama, tareas).items()}
    mejor = None
    for tid, motivo in motivos.items():
        if tid not in nombres:
            continue
        renombrar = {}
        aristas = relaciones.copy()
        if motivo == 'ausente':
            origen = next((n for n, t in anteriores.items() if t['id'] == tid), None)
            if origen is None:
                continue
            # Recuperar los dos extremos de cada relación anterior de la tarea.
            enlaces = [(a, b) for b, requisitos in anterior['dependencias'].items()
                       for a in requisitos if origen in (a, b)]
            vecinos = {n for enlace in enlaces for n in enlace if n != origen}
            equivalencias = {origen: tid}
            for n in vecinos:
                if n in anteriores and anteriores[n]['id'] in actuales:
                    equivalencias[n] = actuales[anteriores[n]['id']]
            if not vecinos.issubset(equivalencias):
                continue
            aristas.extend((equivalencias[a], equivalencias[b]) for a, b in enlaces)
        else:
            # Sustituir nodos completos, nunca fragmentos de otros nombres o IDs.
            renombrar = {n: tid for n in grafo if n not in nombres and n.strip().casefold() == nombres[tid]}
            if not renombrar:
                continue
        nodos = dict.fromkeys([*(renombrar.get(n, n) for n in grafo), tid])
        pares = dict.fromkeys((renombrar.get(a, a), renombrar.get(b, b)) for a, b in aristas)
        unidos = {n for par in pares for n in par}
        lineas = [a + ' -> ' + b for a, b in pares] + [n for n in nodos if n not in unidos]
        fuente = '\n'.join(lineas)
        try:
            revisado = revisar_dependencias(fuente)
        except ValueError:
            continue
        vinculadas = vincular_pasos(revisado, tareas)
        if vinculadas.get(tid, {}).get('id') != tid:
            continue
        faltan = next(requisitos for tarea, requisitos in evaluar_requisitos(revisado, vinculadas)
                      if tarea['id'] == tid)
        propuesta = {'tarea_id': tid, 'fuente': fuente, 'requisitos_pendientes': faltan}
        # En igualdad de condiciones se conserva el orden del alcance autorizado.
        if not faltan:
            return propuesta
        if mejor is None or len(faltan) < len(mejor['requisitos_pendientes']):
            mejor = propuesta
    return mejor


def evaluar_requisitos(diagrama, vinculadas):
    # Propaga los primeros requisitos que requieren atención. Un ancestro
    # común sigue siendo un solo bloqueo aunque llegue por dos ramas.
    bloqueos = {}
    for etapa, pasos in enumerate(diagrama['etapas'], 1):
        for posicion, nombre in enumerate(pasos, 1):
            faltan = {}
            for previo in diagrama['dependencias'][nombre]:
                faltan.update(bloqueos[previo])
            tarea = vinculadas.get(nombre)
            if tarea is not None:
                yield tarea, list(faltan.values())
            if not faltan:
                if tarea is None:
                    faltan[nombre] = {'etapa': etapa, 'posicion': posicion, 'estado': 'sin_vinculo'}
                elif tarea['estado'] != 'completada':
                    faltan[nombre] = {'tarea_id': tarea['id'], 'nombre': tarea['descripcion'],
                                      'estado': 'pendiente' if tarea['estado'] == 'pendiente' else 'sin_verificar'}
            bloqueos[nombre] = faltan


def contrastar_dependencias(diagrama, tareas, *, mostrar_nombres=False):
    vinculadas = vincular_pasos(diagrama, tareas)
    disponibles, esperan, inconsistentes = [], [], []
    for tarea, faltan in evaluar_requisitos(diagrama, vinculadas):
        if tarea['estado'] == 'completada' and faltan:
            inconsistentes.append(tarea['id'])
        elif tarea['estado'] == 'pendiente':
            referencia = tarea['id']
            if mostrar_nombres:
                referencia += ' (' + tarea['descripcion'] + ')'
            (esperan if faltan else disponibles).append(referencia)
    lineas = ['Disponibles según el registro: ' + (', '.join(disponibles) or 'ninguna') + '.']
    if esperan:
        lineas.append('Esperan requisitos: ' + ', '.join(esperan) + '.')
    if inconsistentes:
        lineas.append('Figuran completadas con requisitos sin acreditar: ' + ', '.join(inconsistentes) + '.')
    faltan = len(diagrama['dependencias']) - len(vinculadas)
    if faltan:
        lineas.append(f'Pasos sin vínculo único: {faltan}. Usa el ID o la descripción única de la tarea del proyecto.')
    return ' '.join(lineas)


class ConflictoDeEnvio(ValueError):
    pass


def leer_plan_guardado(datos):
    mensaje = 'El plan guardado está incompleto o no se puede leer.'
    try:
        plan = json.loads(datos, object_pairs_hook=objeto_sin_duplicados)
        if not isinstance(plan, list) or not 1 <= len(plan) <= 4:
            raise ValueError
        for bloque in plan:
            if not isinstance(bloque, list) or len(bloque) not in (2, 3):
                raise ValueError
            formato, fuente = bloque[:2]
            if not isinstance(formato, str) or not isinstance(fuente, str) or not fuente.strip():
                raise ValueError
            if len(bloque) == 3:
                if not admite_criterios(formato):
                    raise ValueError
                validar_criterios(bloque[2])
    except (ValueError, TypeError, RecursionError) as error:
        raise ConflictoDeEnvio(mensaje) from error
    return plan


def validar_tabla_guardada(bloque, resultado):
    formato, fuente = bloque[:2]
    lector = resultado.get('herramienta')
    if lector is None and len(bloque) == 2 and admite_criterios(formato):
        # Las revisiones antiguas pueden carecer del nombre del lector.
        original = revisar_bloque(formato, fuente)
        if original['tipo'] != 'tabla':
            raise ValueError('La fuente no produjo una tabla.')
    else:
        if (not isinstance(lector, str) or lector not in LECTORES_TABLA
                or (formato and ALIAS.get(formato, formato) != lector)):
            raise ValueError('Lector de tabla incompatible.')
        original = HERRAMIENTAS[lector](fuente.removeprefix('\ufeff'))
    if len(bloque) == 3:
        reglas = bloque[2]
        contrastar_tabla(original, reglas)
        comprobaciones = resultado.get('comprobaciones')
        if (not isinstance(comprobaciones, dict) or any(type(v) is not bool for v in comprobaciones.values())
                or comprobaciones != original['comprobaciones']):
            raise ValueError('Los criterios guardados no corresponden a la tabla.')
    elif 'comprobaciones' in resultado:
        raise ValueError('No se solicitaron criterios para esta tabla.')
    if any(resultado.get(campo) != original[campo] for campo in ('tipo', 'estado', 'cabeceras', 'filas')):
        raise ValueError('La tabla guardada no corresponde a la fuente.')
    resultado['detalle'] = original['detalle']


def leer_resultados_guardados(datos, plan):
    mensaje = 'La evidencia guardada está incompleta o no se puede leer. No se pudo confirmar esta revisión.'
    try:
        resultados = json.loads(datos)
    except (ValueError, TypeError, RecursionError) as error:
        raise ConflictoDeEnvio(mensaje) from error
    if not isinstance(resultados, list) or not 1 <= len(plan) <= 4 or len(resultados) > len(plan):
        raise ConflictoDeEnvio(mensaje)
    for bloque, resultado in zip(plan, resultados):
        if not isinstance(resultado, dict) or not all(
            isinstance(resultado.get(campo), str) and resultado[campo].strip()
            for campo in ('tipo', 'estado', 'detalle')
        ):
            raise ConflictoDeEnvio(mensaje)
        requiere_tabla = len(bloque) == 3 and (resultado['tipo'], resultado['estado']) != ('diagnostico', 'requiere_revision')
        if requiere_tabla or resultado['tipo'] == 'tabla' or resultado['estado'] == 'estructura_comprobada':
            try:
                validar_tabla_guardada(bloque, resultado)
            except (ValueError, csv.Error, RecursionError) as error:
                raise ConflictoDeEnvio(mensaje) from error
        elif resultado['estado'] in ('criterios_cumplidos', 'criterios_incumplidos'):
            raise ConflictoDeEnvio(mensaje)
        es_python = bloque[0] in ETIQUETAS_PYTHON
        if resultado['estado'] in ('compila', 'error_sintaxis'):
            evidencia = resultado.get('verificacion_codigo')
            diagnostico = normalizar_diagnostico(evidencia)
            if (not es_python or resultado['tipo'] != 'codigo' or resultado.get('fuente') != bloque[1]
                    or diagnostico['estado'] != resultado['estado']
                    or evidencia.get('ejecutado') is not False):
                raise ConflictoDeEnvio(mensaje)
            comprobacion = respuesta_compilacion(diagnostico)
            resultado['detalle'] = comprobacion['respuesta']
            resultado['verificacion_codigo'] = comprobacion['verificacion_codigo']
        elif es_python and resultado['estado'] not in ('sin_verificar', 'requiere_revision'):
            raise ConflictoDeEnvio(mensaje)
        if resultado['estado'] == 'igualdad_comprobada' or (
            resultado['tipo'] == 'formula' and resultado['estado'] == 'requiere_revision'
        ):
            formato, fuente = bloque[:2]
            if ALIAS.get(formato, formato) != 'latex' or resultado.get('fuente') != fuente:
                raise ConflictoDeEnvio(mensaje)
            esperado = presentar_formula(fuente)
            if any(resultado.get(campo) != esperado.get(campo)
                   for campo in ('tipo', 'estado', 'izquierda', 'derecha', 'motivo')):
                raise ConflictoDeEnvio(mensaje)
            resultado['detalle'] = esperado['detalle']
        if resultado['estado'] == 'orden_comprobado':
            if bloque[0] != 'dependencias' or resultado['tipo'] != 'dependencias':
                raise ConflictoDeEnvio(mensaje)
            try:
                esperado = revisar_dependencias(bloque[1])
            except ValueError as error:
                raise ConflictoDeEnvio(mensaje) from error
            if any(resultado.get(campo) != esperado[campo] for campo in ('etapas', 'dependencias')):
                raise ConflictoDeEnvio(mensaje)
            resultado['detalle'] = esperado['detalle']
    return resultados


def estado_del_espacio(ruta, proyecto, mision='', *, leer_tareas=None, mostrar_nombres=False):
    """Instantánea de la última revisión del ámbito, sin reanudar ni transmitir contenido."""
    if not ruta.is_file():
        return {}
    try:
        with closing(sqlite3.connect(ruta.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.execute("BEGIN")
            fila = db.execute("""SELECT plan, resultados, envio FROM revisiones
                WHERE proyecto=? AND mision=? ORDER BY rowid DESC LIMIT 1""",
                (proyecto, mision)).fetchone()
            autorizada = fila and hay_recuperaciones(db) and db.execute(
                'SELECT 1 FROM recuperaciones WHERE proyecto=? AND mision=? AND envio=?',
                (proyecto, mision, fila[2])).fetchone()
        if fila is None:
            return {}
        plan, datos, envio = fila
        plan = leer_plan_guardado(plan)
        total = len(plan)
        resultados = leer_resultados_guardados(datos, plan)
        descripciones = {
            ('tabla', 'estructura_comprobada'): 'Se comprobó la estructura de la tabla.',
            ('codigo', 'compila'): 'Python compiló el código. Falta comprobar su comportamiento.',
            ('codigo', 'error_sintaxis'): 'Hay un error de sintaxis. Revisa y vuelve a presentar el código.',
            ('formula', 'igualdad_comprobada'): 'Los valores exactos de ambos miembros coinciden.',
            ('formula', 'requiere_revision'): 'Los valores exactos de ambos miembros difieren.',
            ('formula', 'presentada'): 'Fórmula presentada. Su validez matemática queda por comprobar.',
        }
        pasos = []
        corregir = []
        criterios_pendientes = {}
        sin_verificar = []
        tareas = None
        for indice in range(total):
            if indice >= len(resultados):
                detalle = 'Comprobación pendiente. Retoma la revisión para continuar.'
            else:
                r = resultados[indice]
                if r['estado'] == 'sin_verificar':
                    sin_verificar.append(indice + 1)
                if r['estado'] in ESTADOS_CORREGIBLES:
                    corregir.append(indice + 1)
                detalle = descripciones.get((r['tipo'], r['estado']),
                    'Sin comprobación concluyente. Revisa el diagnóstico del bloque.')
                if r['tipo'] == 'formula' and r.get('motivo') == 'division_por_cero':
                    detalle = 'La igualdad contiene una división por cero.'
                if r['tipo'] == 'tabla' and r['estado'] in ('criterios_cumplidos', 'criterios_incumplidos'):
                    # Solo etiquetas fijas llegan al plan del proyecto, nunca nombres ni celdas.
                    etiquetas = {'columnas': 'Columnas obligatorias', 'filas': 'Cantidad de filas'}
                    detalle = ' '.join(f"{nombre}: {'cumple' if cumple else 'requiere corrección'}."
                                       for clave, nombre in etiquetas.items()
                                       if isinstance(cumple := r['comprobaciones'].get(clave), bool))
                    if r['estado'] == 'criterios_incumplidos' and len(plan[indice]) == 3:
                        criterios_pendientes[indice + 1] = siguiente_comprobacion_tabla(r, plan[indice][2])
                if r['tipo'] == 'dependencias' and r['estado'] == 'orden_comprobado':
                    etapas = r['etapas']
                    detalle = (f'Orden comprobado: {len(etapas)} etapas, {len(etapas[0])} pasos iniciales '
                               'sin requisitos previos. Falta verificar la ejecución de cada paso.')
                    if leer_tareas is not None:
                        if tareas is None:
                            tareas = leer_tareas(proyecto, None)
                        detalle += ' ' + contrastar_dependencias(r, tareas, mostrar_nombres=mostrar_nombres)
                if r.get('intentos_previos') and r.get('herramienta') in HERRAMIENTAS:
                    if r['intentos_previos'][-1].get('motivo') == 'sin_verificar':
                        if r['estado'] == 'sin_verificar':
                            detalle = 'La herramienta local siguió sin emitir un resultado tras el reintento.'
                        else:
                            detalle += ' La herramienta local emitió este resultado tras un reintento.'
                    else:
                        detalle += f" La herramienta {r['herramienta']} obtuvo el resultado tras cambiar de lector."
            pasos.append(f'Bloque {indice + 1}: {detalle}')
        decision = {}
        if len(resultados) < total:
            bloque = len(resultados) + 1
            decision = {'accion': 'retomar', 'bloque': bloque}
            if autorizada:
                decision['recuperacion_automatica'] = True
                pasos.append('Recuperación de esta revisión autorizada al reiniciar el servidor.')
            pasos.append(f'Siguiente paso: continuar desde el bloque {bloque} con las herramientas locales.')
        elif relectura := propuesta_relectura(resultados):
            decision = relectura
            numeros = ', '.join(map(str, decision['bloques_relectura']))
            pasos.append(f'Siguiente paso: verificar los bloques {numeros} con los lectores propuestos sobre el contenido guardado.')
        elif corregir:
            bloque = corregir[0]
            decision = {'accion': 'corregir', 'bloque': bloque}
            if bloque in criterios_pendientes:
                decision['revision_de_tabla'] = True
                pasos.append(f"Para corregir el bloque {bloque}: {criterios_pendientes[bloque]}")
            pasos.append(f'Siguiente paso: aportar contenido corregido para el bloque {bloque} y comprobarlo de nuevo.')
        elif sin_verificar:
            bloque = sin_verificar[0]
            decision = {'accion': 'corregir', 'bloque': bloque}
            pasos.append(f'Siguiente paso: vuelve a comprobar el bloque {bloque} cuando la herramienta esté disponible. Usa «Reintentar bloque {bloque} de {envio}».')
        else:
            pasos.append('La revisión local terminó. El alcance de cada comprobación figura arriba.')
        if sin_verificar:
            decision['bloques_sin_verificar'] = sin_verificar
        return {'respuesta': '\n'.join(pasos), 'revision_espacio': {'id': envio, 'mision': mision, **decision}}
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
        return {'respuesta': 'La evidencia guardada no está disponible para esta revisión.'}


def evidencia_del_espacio(ruta, proyecto, mision=''):
    return estado_del_espacio(ruta, proyecto, mision).get('respuesta')


def propuesta_relectura(resultados):
    bloques = [n for n, r in enumerate(resultados, 1)
               if r.get('estado') == 'requiere_revision' and r.get('lector_sugerido') in ('csv', 'json', 'jsonl', 'markdown')]
    return {'accion': 'releer', 'bloques_relectura': bloques} if len(bloques) >= 2 else {}


def respuesta_revision(resultados, envio, mision, plan):
    # El editor recibe la fuente exacta, incluso al retomar revisiones anteriores.
    resultados = [{**r, 'fuente': bloque[1]} if r['estado'] in ESTADOS_EDITABLES else r
                  for r, bloque in zip(resultados, plan, strict=True)]
    return {**respuesta_bloques(resultados), 'revision_espacio': {'id': envio, 'mision': mision, **propuesta_relectura(resultados)}}


class DiagramaInvalido(ValueError):
    pass


def ancestros_del_paso(grafo, nombre):
    pendientes = list(grafo[nombre])
    ancestros = set()
    while pendientes:
        previo = pendientes.pop()
        if previo not in ancestros:
            ancestros.add(previo)
            pendientes.extend(grafo[previo])
    return ancestros


def requisitos_por_tarea(grafo, tareas, ids):
    nodos, motivos = resolver_vinculos({'dependencias': grafo}, tareas, ids)
    resultado = {tid: (motivo, set()) for tid, motivo in motivos.items()}
    for nombre, tarea in nodos.items():
        if tarea['id'] in ids:
            requisitos = {nodos[n]['id'] if n in nodos else n for n in ancestros_del_paso(grafo, nombre)}
            resultado[tarea['id']] = ('vinculada', requisitos)
    return resultado


def previsualizar_diagrama(actual, fuente, revision, bloque, mision, tareas, ids):
    if actual.get('estado') != 'orden_comprobado':
        raise DiagramaInvalido('La revisión de origen necesita un diagrama comprobado para comparar.')
    antes = actual['dependencias']
    try:
        despues = revisar_dependencias(fuente)['dependencias']
    except ValueError as exc:
        raise DiagramaInvalido(str(exc)) from exc

    def relaciones(grafo):
        return {(previo, paso) for paso, previos in grafo.items() for previo in previos}

    anteriores, nuevas = relaciones(antes), relaciones(despues)
    cambios = dict(pasos_agregados=sorted(despues.keys() - antes.keys()),
                   pasos_retirados=sorted(antes.keys() - despues.keys()),
                   relaciones_agregadas=sorted(nuevas - anteriores),
                   relaciones_retiradas=sorted(anteriores - nuevas))
    lineas = []
    for clave, titulo in [('pasos_agregados', 'Pasos agregados'), ('pasos_retirados', 'Pasos retirados'),
                          ('relaciones_agregadas', 'Relaciones agregadas'), ('relaciones_retiradas', 'Relaciones retiradas')]:
        if cambios[clave]:
            lineas.append(titulo)
            lineas.extend('• ' + (' → '.join(v) if isinstance(v, tuple) else v) for v in cambios[clave])
    if not lineas:
        lineas.append('Los pasos y las relaciones coinciden.')
    if tareas is None:
        lineas.append('Impacto en tareas pendientes sin comprobar: registro no disponible.')
    elif ids:
        antes_tareas = requisitos_por_tarea(antes, tareas, ids)
        despues_tareas = requisitos_por_tarea(despues, tareas, ids)
        nombres = {t['id']: t['descripcion'] for t in tareas}
        impactos = []
        for tid in ids:
            anterior, previos = antes_tareas[tid]
            propuesto, nuevos = despues_tareas[tid]
            if anterior == propuesto and previos == nuevos:
                continue
            agregados, retirados = sorted(nuevos - previos), sorted(previos - nuevos)
            impactos.append(dict(tarea_id=tid, vinculo_anterior=anterior, vinculo_propuesto=propuesto,
                                 requisitos_agregados=agregados, requisitos_retirados=retirados))
            lineas.append('Tarea pendiente: ' + nombres.get(tid, tid))
            if anterior != propuesto:
                lineas.append('Vínculo: ' + anterior.replace('_', ' ') + ' → ' + propuesto.replace('_', ' '))
            for titulo, elementos in [('Requisitos agregados', agregados), ('Requisitos retirados', retirados)]:
                if elementos:
                    lineas.append(titulo + ': ' + ', '.join(nombres.get(n, n) for n in elementos))
        cambios['impacto_pendiente'] = impactos
        if not impactos:
            lineas.append('Las tareas pendientes conservan sus vínculos y requisitos.')
    return {'respuesta': '\n'.join(lineas),
            'vista_diagrama': dict(revision=revision, bloque=bloque, mision=mision, **cambios)}


def corregir_bloque(db, proyecto, mision, origen, numero, fuente, operacion=None, tareas=(), ids=()):
    fila = db.execute("""SELECT envio, plan, resultados FROM revisiones
        WHERE proyecto=? AND mision=? ORDER BY rowid DESC LIMIT 1""", (proyecto, mision)).fetchone()
    # Una misma corrección tiene un destino estable incluso si se pierde la respuesta.
    identidad = [origen, numero, fuente]
    editar_diagrama = operacion == 'guardar diagrama'
    previa = operacion == 'previsualizar diagrama'
    reintentar = operacion == 'reintentar bloque'
    if reintentar:
        identidad.append('reintentar')
    if editar_diagrama:
        identidad.append('guardar_diagrama')
    destino = 'r-' + str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(identidad, ensure_ascii=False)))
    if not fila or (fila[0] != origen and (previa or fila[0] != destino)):
        raise ConflictoDeEnvio('La revisión cambió. Retoma el espacio antes de corregir.')
    plan = leer_plan_guardado(fila[1])
    resultados = leer_resultados_guardados(fila[2], plan)
    if fila[0] == destino:
        return respuesta_revision(resultados, destino, mision, plan)
    if len(resultados) != len(plan) or (numero is not None and not 1 <= numero <= len(plan)):
        raise ConflictoDeEnvio('Retoma la revisión y selecciona un bloque disponible.')
    numeros = [numero] if numero is not None else propuesta_relectura(resultados).get('bloques_relectura', [])
    if not numeros:
        raise ConflictoDeEnvio('Esta revisión no tiene una propuesta de relectura conjunta.')
    for numero_bloque in numeros:
        indice = numero_bloque - 1
        if editar_diagrama or previa:
            if plan[indice][0] != 'dependencias':
                raise DiagramaInvalido('El bloque elegido debe ser un diagrama de dependencias.')
            if previa:
                return previsualizar_diagrama(resultados[indice], fuente, origen, numero, mision, tareas, ids)
            if fuente == plan[indice][1] and resultados[indice]['estado'] == 'orden_comprobado':
                return respuesta_revision(resultados, origen, mision, plan)
        elif resultados[indice]['estado'] not in ESTADOS_EDITABLES:
            raise ConflictoDeEnvio('El bloque elegido ya tiene un resultado sin errores pendientes.')
        if reintentar:
            if resultados[indice]['estado'] != 'sin_verificar':
                raise ConflictoDeEnvio('Solo puedes reintentar un bloque sin verificar.')
        elif fuente is None:
            sugerido = lector_alternativo(*plan[indice][:2])
            if resultados[indice]['estado'] != 'requiere_revision' or not sugerido:
                raise ConflictoDeEnvio('No hay otro lector de tabla aplicable a este bloque.')
            if numero is None and sugerido != resultados[indice].get('lector_sugerido'):
                raise ConflictoDeEnvio('La propuesta de lectura cambió. Revisa el bloque individualmente.')
            plan[indice][0] = sugerido
        else:
            plan[indice][1] = fuente
        resultados[indice] = revisar_bloque(*plan[indice])
        if editar_diagrama and resultados[indice]['estado'] != 'orden_comprobado':
            raise DiagramaInvalido(resultados[indice]['detalle'])
    db.execute("""INSERT INTO revisiones(proyecto,mision,envio,plan,resultados) VALUES(?,?,?,?,?)""",
               (proyecto, mision, destino, json.dumps(plan, ensure_ascii=False),
                json.dumps(resultados, ensure_ascii=False)))
    return respuesta_revision(resultados, destino, mision, plan)


def espacio_persistente(ruta, proyecto, mision, envio, plan, correccion=None, origen=None, automatica=False, retirar=False, desde_bloque=None):
    bloques_al_retomar = 0
    # Un registro inmutable identifica el plan. Cada resultado se confirma por separado.
    with closing(sqlite3.connect(ruta, timeout=20)) as db:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS revisiones (
                proyecto TEXT NOT NULL, mision TEXT NOT NULL, envio TEXT NOT NULL,
                plan TEXT NOT NULL, resultados TEXT NOT NULL DEFAULT '[]',
                UNIQUE(proyecto, mision, envio))""")
            db.execute('''CREATE TABLE IF NOT EXISTS recuperaciones (
                proyecto TEXT NOT NULL, mision TEXT NOT NULL, envio TEXT NOT NULL, PRIMARY KEY(proyecto,mision))''')
            db.execute('BEGIN IMMEDIATE')
            if correccion:
                return corregir_bloque(db, proyecto, mision, *correccion)
            if plan is None:
                fila = db.execute("""SELECT rowid, plan, envio, resultados FROM revisiones
                    WHERE proyecto=? AND mision=? ORDER BY rowid DESC LIMIT 1""",
                    (proyecto, mision)).fetchone()
                if origen and (fila is None or fila[2] != origen):
                    raise ConflictoDeEnvio('La revisión cambió. Consulta el estado actual.')
                if fila is None:
                    return {'respuesta': 'Todavía no hay una revisión guardada en este espacio.'}
                revision, guardado, envio, datos_previos = fila
                if retirar:
                    db.execute('DELETE FROM recuperaciones WHERE proyecto=? AND mision=? AND envio=?',
                               (proyecto, mision, envio))
                    return {'respuesta': 'Recuperación automática desactivada para esta revisión.'}
                plan = leer_plan_guardado(guardado)
                if not automatica:
                    # La decisión expresa cubre los resultados que ya existían al retomar.
                    bloques_al_retomar = len(leer_resultados_guardados(datos_previos, plan))
                    if desde_bloque is not None and desde_bloque != bloques_al_retomar + 1:
                        raise ConflictoDeEnvio('El progreso de la revisión cambió. Consulta el estado actual.')
            else:
                datos = json.dumps(plan, ensure_ascii=False)
                if not envio:
                    anterior = db.execute("""SELECT envio, plan FROM revisiones
                        WHERE proyecto=? AND mision=? ORDER BY rowid DESC LIMIT 1""",
                        (proyecto, mision)).fetchone()
                    envio = anterior[0] if anterior and anterior[1] == datos else str(uuid.uuid4())
                insertada = db.execute("""INSERT INTO revisiones(proyecto,mision,envio,plan) VALUES(?,?,?,?)
                           ON CONFLICT(proyecto,mision,envio) DO NOTHING""", (proyecto,mision,envio,datos)).rowcount
                if insertada:
                    db.execute('DELETE FROM recuperaciones WHERE proyecto=? AND mision=?', (proyecto, mision))
                    if automatica:
                        db.execute('INSERT INTO recuperaciones VALUES(?,?,?)', (proyecto, mision, envio))
                revision, guardado = db.execute("""SELECT rowid,plan FROM revisiones
                    WHERE proyecto=? AND mision=? AND envio=?""", (proyecto,mision,envio)).fetchone()
                if guardado != datos:
                    raise ConflictoDeEnvio('Este envío ya identifica otro contenido.')
        while True:
            with db:
                # Los lectores concurrentes pueden consultar, pero solo un trabajador
                # verifica el siguiente bloque. Las herramientas aquí son locales y acotadas.
                db.execute('BEGIN IMMEDIATE')
                datos, = db.execute('SELECT resultados FROM revisiones WHERE rowid=?', (revision,)).fetchone()
                resultados = leer_resultados_guardados(datos, plan)
                terminada = len(resultados) == len(plan)
                # Un reenvío puede consultar su recibo histórico. Solo la revisión vigente
                # puede continuar trabajando o responder a una orden de reanudación.
                if origen or not terminada:
                    vigente = db.execute('SELECT max(rowid) FROM revisiones WHERE proyecto=? AND mision=?',
                                         (proyecto, mision)).fetchone()[0]
                    if revision != vigente:
                        raise ConflictoDeEnvio('La revisión cambió. Consulta el estado actual.')
                if terminada:
                    return respuesta_revision(resultados, str(envio), mision, plan)
                if len(resultados) > bloques_al_retomar and resultados[-1]['estado'] == 'sin_verificar':
                    db.execute('DELETE FROM recuperaciones WHERE proyecto=? AND mision=? AND envio=?',
                               (proyecto, mision, envio))
                    siguiente = len(resultados) + 1
                    parcial = respuesta_bloques(resultados)
                    return {**parcial, 'respuesta': parcial['respuesta'] + f'\nEl bloque {siguiente - 1} sigue sin verificar. '
                            f'Puedes continuar desde el bloque {siguiente} por decisión expresa.',
                            'revision_espacio': {'id': envio, 'mision': mision, 'accion': 'retomar',
                                                 'bloque': siguiente}}
                if automatica and not db.execute('SELECT 1 FROM recuperaciones WHERE proyecto=? AND mision=? AND envio=?',
                                                 (proyecto, mision, envio)).fetchone():
                    raise ConflictoDeEnvio('La recuperación automática de esta revisión ya no está autorizada.')
                resultados.append(revisar_bloque(*plan[len(resultados)]))
                db.execute('UPDATE revisiones SET resultados=? WHERE rowid=?',
                           (json.dumps(resultados, ensure_ascii=False), revision))
                if len(resultados) == len(plan) or resultados[-1]['estado'] == 'sin_verificar':
                    db.execute('DELETE FROM recuperaciones WHERE proyecto=? AND mision=? AND envio=?',
                               (proyecto, mision, envio))
