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
