"""Plan y revisión de bloques aportados al chat, con herramientas locales de solo lectura."""
import csv
import io
import json
import re

from verificacion_codigo import comprobar_compilacion


def tabla(cabeceras, filas):
    if not filas or not 1 <= len(cabeceras) <= 20 or len(filas) > 100:
        raise ValueError('Se admiten de 1 a 100 filas de datos y hasta 20 columnas.')
    if any(len(fila) != len(cabeceras) for fila in filas):
        raise ValueError('Las filas deben tener el mismo número de columnas.')
    return dict(tipo='tabla', estado='estructura_comprobada', cabeceras=cabeceras, filas=filas,
                detalle=f'{len(filas)} filas de datos y {len(cabeceras)} columnas.')


def leer_json(texto):
    registros = json.loads(texto)
    if not isinstance(registros, list) or not registros or not all(isinstance(r, dict) for r in registros):
        raise ValueError('Se necesita una lista de objetos JSON.')
    claves = list(registros[0])
    if any(r.keys() != registros[0].keys() for r in registros):
        raise ValueError('Los objetos tienen campos distintos.')
    return tabla(claves, [[v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                          for v in (r[k] for k in claves)] for r in registros])


def leer_delimitado(texto):
    try:
        dialecto = csv.Sniffer().sniff(texto, delimiters=',;\t')
    except csv.Error:
        raise ValueError('No se encontró un separador uniforme entre columnas.') from None
    cabeceras, *filas = csv.reader(io.StringIO(texto), dialecto, strict=True)
    return tabla(cabeceras, filas)


def revisar_python(texto):
    resultado = comprobar_compilacion(texto)
    return dict(tipo='codigo', fuente=texto, estado=resultado['verificacion_codigo']['estado'],
                detalle=resultado['respuesta'])


def presentar_formula(texto):
    return dict(tipo='formula', fuente=texto, estado='presentada', detalle='Fórmula para visualizar.')


HERRAMIENTAS = {'json': leer_json, 'csv': leer_delimitado, 'python': revisar_python, 'latex': presentar_formula}
ALIAS = {'tsv': 'csv', 'py': 'python', 'tex': 'latex'}


def revisar_bloque(formato, texto):
    formato = ALIAS.get(formato, formato)
    # Con formato explícito se respeta el significado indicado. Solo en automático
    # se revisa el plan tras un diagnóstico, probando otro lector de datos.
    if formato:
        plan = [formato]
    elif texto.lstrip().startswith(('[', '{')):
        plan = ['json']
    else:
        plan = ['json', 'csv']
    intentos = []
    for nombre in plan:
        herramienta = HERRAMIENTAS.get(nombre)
        if herramienta is None:
            break
        try:
            resultado = herramienta(texto)
        except (ValueError, csv.Error, RecursionError) as error:
            intentos.append({'herramienta': nombre, 'detalle': str(error)[:180]})
            continue
        return {**resultado, 'herramienta': nombre, 'intentos_previos': intentos}
    return dict(tipo='diagnostico', estado='requiere_revision', intentos_previos=intentos,
                detalle=intentos[-1]['detalle'] if intentos else 'Formato sin herramienta local.')


def resolver_espacio(pregunta):
    cabecera, _, cuerpo = pregunta.partition('\n')
    orden = cabecera.strip().casefold().rstrip(':')
    peticion_bloques = re.fullmatch(
        r'(?:revisa|comprueba|analiza|valida|visualiza) (?:estos|los|estos dos|estos tres) '
        r'(?:bloques|datos|fragmentos)', orden)
    if orden != 'espacio de trabajo' and not (peticion_bloques and cuerpo.lstrip().startswith('```')):
        return None
    cuerpo = cuerpo.strip()
    bloques = []
    if cuerpo.startswith('```'):
        patron = re.compile(r'```([\w-]*)[ \t]*\r?\n(.*?)^\x60{3}[ \t]*(?=\r?$)', re.M | re.S)
        while cuerpo:
            bloque = patron.match(cuerpo)
            if not bloque or len(bloques) == 4:
                return {'respuesta': 'Usa hasta cuatro bloques delimitados con tres acentos graves.'}
            bloques.append((bloque[1].lower(), bloque[2]))
            cuerpo = cuerpo[bloque.end():].strip()
    elif cuerpo:
        bloques.append(('', cuerpo))
    if not bloques or any(not texto.strip() for _, texto in bloques):
        return {'respuesta': 'Añade datos o un bloque de código o fórmula para revisar.'}
    resultados = [revisar_bloque(formato, texto) for formato, texto in bloques]
    return {'respuesta': '\n'.join(f"Bloque {i}: {r['detalle']}" for i, r in enumerate(resultados, 1)),
            'espacio': resultados}
