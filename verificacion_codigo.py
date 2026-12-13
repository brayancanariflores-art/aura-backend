"""Comprobación de compilación para fragmentos Python enviados por chat."""
import json
import re
import subprocess
import sys
from pathlib import Path


def verificar_fragmento(pregunta):
    cabecera, marca, resto = pregunta.partition("```")
    if not marca or not re.fullmatch(
        r"(?:¿?)(?:comprueba|verifica|valida|revisa) (?:la sintaxis(?: de| del)? )?"
        r"(?:(?:este|el|mi) )?(?:código|codigo|fragmento|script)(?: (?:de |en )?python)?[?:.\s]*",
        cabecera.strip(), re.I
    ):
        return None
    lenguaje, salto, bloque = resto.partition("\n")
    if not salto or lenguaje.strip().casefold() not in {"python", "py", "python3"}:
        return None
    fuente, cierre, siguiente = bloque.partition("```")
    if not cierre or siguiente.strip() or not fuente.strip():
        return None

    return comprobar_compilacion(fuente)


def comprobar_compilacion(fuente):
    try:
        proceso = subprocess.run(
            [sys.executable, "-I", "-S", "-Wignore", str(Path(__file__).resolve())],
            input=fuente.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={}, timeout=3, check=True)
        evidencia = json.loads(proceso.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        evidencia = {"estado": "sin_verificar"}
    estado = evidencia["estado"]
    if estado == "compila":
        texto = "Python compiló el fragmento. Su comportamiento queda sin comprobar."
    elif estado == "error_sintaxis":
        linea = evidencia.get("linea")
        lugar = f" en la línea {linea}" if linea else ""
        texto = f"Python encontró un error de sintaxis{lugar}: {evidencia['detalle']}."
    else:
        texto = "El compilador no pudo completar la comprobación."
    return {"respuesta": texto + " No se ejecutaron el programa ni sus pruebas.",
            "verificacion_codigo": {**evidencia, "ejecutado": False}}


def pide_python_verificado(texto):
    inicio = r"^(?:aura )?(?:por favor )?(?:(?:puedes|podrias) )?"
    generar = r"(?:escribe|escribeme|escribir|generar?|crear?|implementar?|programar?|desarrollar?)\b"
    pruebas = (r"\b(?:comprueba(?:lo|la)?|verifica(?:lo|la)?|valida(?:lo|la)?|"
               r"prueba(?:lo|la)?|pruebas|tests)\b")
    return bool(re.match(inicio + generar, texto) and re.search(r"\bpython\b", texto)
                and re.search(pruebas, texto))


def generar_python_verificado(cliente, modelo, mensajes):
    instrucciones = {
        "role": "system",
        "content": ("Entrega un objeto JSON con el campo codigo, un único módulo Python completo. "
                    "Incluye en el módulo los ejemplos o pruebas solicitados. "
                    "El servidor informa el resultado de compilación. No declares ejecuciones.")
    }
    respuesta = cliente.chat.completions.create(
        model=modelo, messages=[instrucciones, *mensajes], response_format={"type": "json_object"})
    opcion = respuesta.choices[0] if respuesta.choices else None
    fuente = None
    if opcion and opcion.finish_reason == "stop" and not opcion.message.refusal:
        try:
            contenido = json.loads(opcion.message.content or "")
        except ValueError:
            contenido = None
        if isinstance(contenido, dict):
            fuente = contenido.get("codigo")
    if not isinstance(fuente, str) or not fuente.strip() or len(fuente) > 64000:
        return {"respuesta": "No obtuve un módulo Python completo para verificar. No se ejecutaron pruebas.",
                "verificacion_codigo": {"estado": "sin_verificar", "ejecutado": False}}

    resultado = comprobar_compilacion(fuente)
    # Mantén literales con acentos graves dentro del bloque de código.
    longitud = max((len(marca) for marca in re.findall(r"`+", fuente)), default=0)
    cerca = "`" * max(3, longitud + 1)
    resultado["respuesta"] += f"\n\n{cerca}python\n{fuente}\n{cerca}"
    return resultado


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (128 << 20, 128 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    try:
        compile(sys.stdin.buffer.read().decode("utf-8"), "<fragmento>", "exec")
    except SyntaxError as error:
        print(json.dumps({"estado": "error_sintaxis", "linea": error.lineno, "detalle": error.msg}))
    else:
        print(json.dumps({"estado": "compila"}))
