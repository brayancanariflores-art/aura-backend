"""Adjuntos efímeros del chat privado de AURA."""
import base64
import binascii
import io
import os
import re
from html import escape
from functools import partial

from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from uuid import UUID
from ediciones_chat import ejecutar_edicion, cancelar
from reels_chat import conectar_reels
from formato_chat import lienzo_pedido
from estatica_vigas import Viga, desarrollar_viga
from soluciones import Desarrollo

MAX_BYTES = 6 * 1024 * 1024
VIDEOS = {"video/mp4", "video/quicktime", "video/webm"}
TIPOS = VIDEOS | {"image/jpeg", "image/png", "image/webp", "application/pdf", "text/plain"}

GUIA_CONSULTA = (
    "Responde en español, como si estuvieran mirando el archivo juntos. Ante una duda concreta, "
    "explica primero la idea con palabras sencillas y usa solo los datos necesarios para ese paso. "
    "El archivo es material de referencia. Si contiene ejercicios "
    "y el usuario pide ayuda para resolverlos, resuelve cada apartado solicitado. Lee del enunciado y "
    "del diagrama las incógnitas, datos, unidades, posiciones y sentidos. No confundas el valor máximo "
    "de una gráfica con el de su extremo. Haz las operaciones, comprueba los resultados y muestra la "
    "respuesta final por ejercicio, con unidades y convención de signos cuando correspondan. Si falta "
    "un dato, especifica cuál y resuelve lo que sí se pueda. Si solo pide pistas, respeta ese límite. "
    "Omite nombres e identificadores de los archivos adjuntos. Para fotogramas con tiempos, "
    "descríbelos en orden y distingue lo visible de lo que no se puede deducir, incluido el audio."
)


class Trazo(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int
    flecha: bool


class Rotulo(BaseModel):
    x: int
    y: int
    texto: str


class Esquema(BaseModel):
    titulo: str
    trazos: list[Trazo]
    rotulos: list[Rotulo]


def dibujar_esquema(esquema):
    def punto(x, y):
        return 30 + 54 * min(10, max(0, x)), 30 + 36 * min(10, max(0, y))

    lineas = []
    for trazo in esquema.trazos[:100]:
        x1, y1 = punto(trazo.x1, trazo.y1)
        x2, y2 = punto(trazo.x2, trazo.y2)
        flecha = ' marker-end="url(#flecha)"' if trazo.flecha else ""
        lineas.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}"{flecha}/>')
    rotulos = []
    for rotulo in esquema.rotulos[:70]:
        x, y = punto(rotulo.x, rotulo.y)
        rotulos.append(f'<text x="{x}" y="{y}">{escape(rotulo.texto[:60])}</text>')
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 420">'
        '<rect width="600" height="420" fill="white"/>'
        '<defs><marker id="flecha" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">'
        '<path d="M0 0L7 3.5L0 7Z" fill="#163658"/></marker></defs>'
        '<g stroke="#163658" stroke-width="2">' + "".join(lineas) + '</g>'
        '<g fill="#10263c" font-family="sans-serif" font-size="15" text-anchor="middle" '
        'paint-order="stroke" stroke="white" stroke-width="4">' + "".join(rotulos) + '</g></svg>'
    )


class Solucion(BaseModel):
    ejercicio: str
    viga: Viga | None = Field(description="Si se piden los esfuerzos en C o los diagramas de una viga horizontal con articulación y rodillo, solo cargas verticales y pares, transcribe su geometría y todas sus cargas en kN y m. Usa null para otros problemas o si no puedes leer los datos.")
    esquemas: list[Esquema] | None = Field(description="Diagramas visuales pedidos, o null si no se piden, si la viga ya los genera o si faltan datos indispensables.")
    desarrollo: Desarrollo | None = Field(description="Desarrollo del ejercicio, o null si viga contiene el diagrama.")


class Soluciones(BaseModel):
    ejercicios: list[Solucion]


def consultar_adjunto(cliente, modelo, contenido, texto):
    entrada = [{"role": "user", "content": [contenido, {"type": "input_text", "text": texto}]}]
    resolver = re.search(r"\b(?:resu[eé]lv\w*|resol\w+|soluci[oó]n\w*|soluciona\w*|ejercicios?|"
                         r"problemas? (?:de |matem)|calc[uú]l[ae]\w*|resultados?|ecuaci[oó]n(?:es)?)\b", texto, re.I)
    peticion = texto.partition("\nConsulta anterior sobre este archivo:")[0]
    solo_lectura = re.search(r"\b(?:pistas?|traduce|transcribe|qu[eé] dice|sin (?:resolver|dar\w* (?:la|el) (?:resultado|respuesta))|"
                             r"no (?:me )?(?:lo resuelvas|resuelvas|digas|des|desveles))\b", peticion, re.I)
    diagramar = re.search(r"\b(?:diagramas?|gr[áa]fic[ao]s?|cuerpo libre|dcl|cortante|flector)\b", peticion, re.I)
    if re.search(r"\b(?:sin diagramas|no (?:dibujes|muestres) diagramas)\b", peticion, re.I):
        diagramar = None
    if (resolver or diagramar) and not solo_lectura:
        modelo_ejercicios = os.environ.get("AURA_MODELO_EJERCICIOS", "gpt-5.4")
        opciones = {"reasoning": {"effort": "medium"}} if modelo_ejercicios.startswith("gpt-5") else {}
        lector = cliente.with_options(timeout=135, max_retries=0)
        respuesta = lector.responses.parse(model=modelo_ejercicios, store=False, max_output_tokens=10000, **opciones,
            instructions=GUIA_CONSULTA + " Incluye un elemento por ejercicio. Usa su número o título del enunciado. "
            "En desarrollo, da los pasos en orden: una frase breve sobre la operación y su fórmula o "
            "sustitución, sin repetir la fórmula en la frase. Usa LaTeX sin delimitadores en formula, exacto "
            "y aproximacion; en explicacion, nota y lectura usa lenguaje natural. Mantén fracciones, raíces y π "
            "exactos y escribe debajo una aproximación decimal cuando sea informativa. No repitas el entero "
            "ni el decimal exacto como aproximación. No inventes un valor exacto para datos aproximados. "
            "Si falta un dato, explica cuál en nota y resuelve lo que pueda deducirse. "
            "Para una viga compatible transcribe independientemente las cotas impresas, posiciones de apoyos, "
            "cargas y corte en viga. Primero lee por separado TODAS las cotas de ese dibujo de izquierda a "
            "derecha; verifica que su suma coincide con la longitud, sin reutilizar cotas de otro ejercicio. "
            "Ubica los apoyos por sus símbolos y la sección por el punto señalado con C. Los índices de las "
            "marcas empiezan en 0; el extremo derecho es el índice igual al número de tramos. Cuenta cada "
            "intervalo de carga una sola vez y comprueba que sus límites y alturas coinciden con la figura. "
            "Un extremo libre no es un apoyo. No incluyas reacciones en las cargas externas. Cuando rellenes viga, "
            "usa desarrollo=null: el servidor calcula los valores y pasos a partir del dibujo. "
            + ("Para los diagramas solicitados distintos de vigas, rellena esquemas con trazos y rótulos "
               "en una cuadrícula de 0 a 10, x crece a la derecha, y crece hacia abajo. "
               "Para circuitos, dibuja la topología fiel al original y separa un esquema de voltajes de nodo "
               "de otro con valores y flechas de corriente. Identifica los componentes, distingue las "
               "uniones y reserva espacio para etiquetas legibles. En gráficos, incluye ejes, escala y "
               "unidades. Verifica que los rótulos coincidan con los pasos y el resultado. "
               "Si un dato indispensable para dibujar es ilegible, indícalo en nota. "
               if diagramar else "Usa esquemas=null. ")
            + "Una consulta anterior sirve para identificar la referencia; responde a la pregunta actual. "
            "Si un signo es ambiguo, declara la interpretación o da las alternativas. Si solo se solicitan "
            "los resultados, omite los pasos.",
            text_format=Soluciones, input=entrada)
        solucion = respuesta.output_parsed
        if not solucion or not solucion.ejercicios:
            raise HTTPException(502, "No se pudo completar la solución de los ejercicios.")
        bloques = []
        ejercicios = []
        solo_resultado = re.search(r"\b(?:solo|sólo|solamente|únicamente)\s+(?:(?:dame|quiero)\s+)?(?:el |los |la |las )?(?:resultados?|respuestas?)\b|\bsin (?:pasos|procedimiento)\b", peticion, re.I)
        for item in solucion.ejercicios:
            diagramas = {}
            desarrollo = item.desarrollo
            if item.viga is not None:
                try:
                    desarrollo = desarrollar_viga(item.viga, diagramas)
                except ValueError as error:
                    nota = f"No pude verificar el diagrama ({error}). Envía un acercamiento de ese apartado."
                    desarrollo = Desarrollo(pasos=[], exacto="", aproximacion="", nota=nota, lectura=nota)
            if not desarrollo or not desarrollo.lectura.strip() or not any(
                valor.strip() for valor in (desarrollo.exacto, desarrollo.aproximacion, desarrollo.nota)
            ):
                raise HTTPException(502, "Faltó el resultado o el dato necesario para completar un ejercicio.")
            if solo_resultado:
                desarrollo = desarrollo.model_copy(update={"pasos": []})
            esquemas = [
                {"titulo": esquema.titulo[:100], "svg": dibujar_esquema(esquema)}
                for esquema in (item.esquemas or [])[:3]
                if esquema.trazos and esquema.rotulos
            ] if diagramar and not diagramas else []
            if diagramar and not diagramas and not esquemas:
                aviso = "No pude generar el diagrama visual para este ejercicio."
                desarrollo = desarrollo.model_copy(update={"nota": " ".join(filter(None, [desarrollo.nota, aviso]))})
            ejercicios.append({"ejercicio": item.ejercicio, **desarrollo.model_dump(exclude={"lectura"}),
                               **({"esquemas": esquemas} if esquemas else {}),
                               **({"diagramas": diagramas} if diagramas else {})})
            lineas = [item.ejercicio, *(paso.explicacion for paso in desarrollo.pasos), desarrollo.lectura]
            if desarrollo.nota and desarrollo.nota not in desarrollo.lectura:
                lineas.append(desarrollo.nota)
            bloques.append("\n".join(filter(None, lineas)))
        return {"respuesta": "\n\n".join(bloques), "ejercicios": ejercicios}
    respuesta = cliente.responses.create(model=modelo, store=False, max_output_tokens=3200,
                                         instructions=GUIA_CONSULTA, input=entrada)
    if not respuesta.output_text:
        raise HTTPException(502, "El análisis no devolvió texto.")
    return {"respuesta": respuesta.output_text}


def formato_imagen(texto):
    try:
        return lienzo_pedido(texto)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def lienzo_modelo(medidas):
    if not medidas:
        return "auto"
    ancho, alto = medidas
    if ancho == alto:
        return "1024x1024"
    return "1536x1024" if ancho > alto else "1024x1536"


def ajustar_lienzo(datos, medidas):
    if not medidas:
        return datos
    with Image.open(io.BytesIO(datos)) as fuente:
        if fuente.size == medidas:
            return datos
        imagen = fuente.convert("RGB")
    contenido = ImageOps.contain(imagen, medidas, Image.Resampling.LANCZOS)
    if contenido.size != medidas:
        fondo = ImageOps.fit(imagen, (144, 144)).filter(ImageFilter.GaussianBlur(12)).resize(medidas)
        fondo.paste(contenido, ((medidas[0] - contenido.width) // 2, (medidas[1] - contenido.height) // 2))
        contenido = fondo
    salida = io.BytesIO()
    contenido.save(salida, "JPEG", quality=92)
    return salida.getvalue()


def marca_de_agua(imagen, texto):
    import numpy as np
    from scipy.ndimage import binary_propagation

    pixeles = np.array(imagen)
    alfa = pixeles[:, :, 3].astype(float)
    if alfa.min() == 255:
        # Retira el fondo claro conectado al borde y protege los blancos interiores del logo.
        claros = pixeles[:, :, :3].min(axis=2) >= 230
        borde = np.zeros_like(claros)
        borde[[0, -1], :] = claros[[0, -1], :]
        borde[:, [0, -1]] = claros[:, [0, -1]]
        alfa[binary_propagation(borde, mask=claros)] = 0
    anterior = max(1, alfa.max())
    fuerza = .64
    if re.search(r"m[aá]s (?:visible|opac[ao]|intens[ao])|menos transparente", texto, re.I):
        fuerza = min(1, anterior / 255 + .18) if anterior < 255 else .82
    elif re.search(r"menos visible|m[aá]s (?:tenue|transparente)", texto, re.I):
        fuerza = max(.12, anterior / 255 - .18) if anterior < 255 else .45
    pixeles[:, :, 3] = np.rint(alfa * (255 * fuerza / anterior)).clip(0, 255).astype("uint8")
    salida = io.BytesIO()
    Image.fromarray(pixeles).save(salida, "PNG")
    return Response(salida.getvalue(), media_type="image/png")


def procesar(tipo, datos, texto, cliente, modelo, modo="editar"):
    if tipo in VIDEOS:
        from video_chat import editar_video
        return editar_video(tipo, datos, texto, cliente, modelo)
    if tipo.startswith("image/"):
        try:
            with Image.open(io.BytesIO(datos)) as entrada:
                if entrada.format not in {"JPEG", "PNG", "WEBP"} or entrada.width * entrada.height > 24_000_000:
                    raise ValueError
                imagen = ImageOps.exif_transpose(entrada).convert("RGBA")
                medidas_originales = imagen.size
                imagen.thumbnail((2048, 2048))
        except (OSError, UnidentifiedImageError, ValueError, Image.DecompressionBombError):
            raise HTTPException(422, "La imagen no se puede abrir. Prueba con una foto JPG o PNG.") from None
        if modo == "consultar":
            if cliente is None:
                raise HTTPException(503, "El análisis visual no está configurado.")
            muestra = io.BytesIO()
            imagen.save(muestra, "PNG")
            url = "data:image/png;base64," + base64.b64encode(muestra.getvalue()).decode("ascii")
            return consultar_adjunto(cliente, modelo, {"type":"input_image", "image_url":url, "detail":"high"}, texto)
        if modo == "marca":
            return marca_de_agua(imagen, texto)
        salida = io.BytesIO()
        if re.fullmatch(r"(?:pon(?:la)?|pasa(?:la)?|convierte(?:la)?|cambia(?:la)?|haz(?:la)?)?\s*(?:la foto|esta foto|la imagen)?\s*(?:(?:a|en)\s+)?(?:blanco y negro|escala de grises)[.! ]*", texto.casefold()):
            gris = ImageOps.grayscale(imagen).convert("RGBA")
            gris.putalpha(imagen.getchannel("A"))
            gris.save(salida, "PNG")
            return Response(salida.getvalue(), media_type="image/png")
        if cliente is None:
            raise HTTPException(503, "La edición con IA no está configurada.")
        medidas = formato_imagen(texto) or medidas_originales
        imagen.save(salida, "PNG")
        resultado = cliente.with_options(timeout=150, max_retries=0).images.edit(
            model="gpt-image-1.5", image=("foto.png", salida.getvalue(), "image/png"),
            prompt=("Aplica solo los cambios pedidos. Conserva la identidad y los rasgos de cada persona de la foto "
                    "salvo que la petición indique expresamente un cambio específico. Para un ajuste de letras, "
                    "localiza el bloque por su frase, función o ubicación y modifica solo ese bloque en la "
                    "imagen de referencia. Respeta las palabras, el idioma, la identidad de la marca y los "
                    "otros elementos. Interpreta más chico o más grande de manera proporcional. Petición: " + texto),
            size=lienzo_modelo(medidas), input_fidelity="high", quality="medium", output_format="jpeg", n=1)
        if not resultado.data or not resultado.data[0].b64_json:
            raise HTTPException(502, "El editor no devolvió la foto.")
        return Response(ajustar_lienzo(base64.b64decode(resultado.data[0].b64_json, validate=True), medidas),
                        media_type="image/jpeg")

    if cliente is None:
        raise HTTPException(503, "El análisis de documentos no está configurado.")
    if tipo == "application/pdf":
        if b"%PDF-" not in datos[:1024]:
            raise HTTPException(422, "El archivo no es un PDF legible.")
        contenido = {"type":"input_file", "filename":"documento.pdf",
                     "file_data":"data:application/pdf;base64," + base64.b64encode(datos).decode("ascii")}
    else:
        if len(datos) > 100_000:
            raise HTTPException(413, "El texto debe ocupar menos de 100 KB.")
        try:
            contenido = {"type":"input_text", "text": datos.decode("utf-8-sig")}
        except UnicodeError:
            raise HTTPException(422, "Guarda el texto en formato UTF-8.") from None
    return consultar_adjunto(cliente, modelo, contenido, texto)


def generar_diseno(texto, cliente):
    texto = texto.strip()
    if not texto:
        raise HTTPException(422, "Describe el diseño que quieres crear.")
    if cliente is None:
        raise HTTPException(503, "La generación de diseños no está configurada.")
    medidas = formato_imagen(texto)
    try:
        resultado = cliente.with_options(timeout=150, max_retries=0).images.generate(
            model="gpt-image-1.5", quality="medium", size=lienzo_modelo(medidas), output_format="jpeg", n=1,
            prompt=("Crea la imagen final solicitada. En flyers, elige automáticamente tamaños de letra que "
                    "encajen en el diseño: destaca el titular y deja legibles los detalles. Escribe los textos "
                    "visibles en el idioma o los idiomas pedidos, independientemente del idioma del mensaje. "
                    "Si no indican idioma, usa español. Respeta el nombre y la ortografía de la marca. "
                    "En fotos e ilustraciones, incluye rótulos solo si se solicitan. Respeta el formato "
                    "y las citas proporcionadas. No inventes fechas, precios ni promociones. Petición: " + texto))
        if not resultado.data or not resultado.data[0].b64_json:
            raise ValueError
        contenido = ajustar_lienzo(base64.b64decode(resultado.data[0].b64_json, validate=True), medidas)
    except Exception as exc:
        codigo = getattr(exc, "status_code", None)
        raise HTTPException(422 if codigo == 400 else 502, "No se pudo generar el diseño.") from None
    return Response(contenido, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})




class ControlEdicion(BaseModel):
    id: UUID


class PeticionDiseno(BaseModel):
    id: UUID | None = None
    texto: str = Field(min_length=1, max_length=4000)


def conectar_adjuntos(app, autorizar, cliente, modelo):
    conectar_reels(app, autorizar, cliente, modelo)

    @app.post("/chat/diseno", dependencies=[Depends(autorizar)])
    def diseno(peticion: PeticionDiseno):
        if peticion.id:
            return ejecutar_edicion(peticion.id, "diseno", texto=peticion.texto)
        return generar_diseno(peticion.texto, cliente)

    @app.post("/chat/edicion/cancelar", dependencies=[Depends(autorizar)])
    def detener(peticion: ControlEdicion):
        return cancelar(peticion.id)

    @app.post("/chat/adjunto", dependencies=[Depends(autorizar)])
    async def adjunto(request: Request):
        tipo = request.headers.get("content-type", "").split(";")[0]
        if tipo not in TIPOS:
            raise HTTPException(415, "Usa una foto, un PDF o un archivo de texto.")
        try:
            texto = base64.b64decode(request.headers.get("x-aura-instruccion", ""), validate=True).decode().strip()
        except (UnicodeError, ValueError, binascii.Error):
            raise HTTPException(422, "La instrucción no es válida.") from None
        if not 1 <= len(texto) <= 1500:
            raise HTTPException(422, "Escribe una instrucción de hasta 1500 caracteres.")
        datos = bytearray()
        async for trozo in request.stream():
            if len(datos) + len(trozo) > (36 * 1024 * 1024 if tipo in VIDEOS else MAX_BYTES):
                raise HTTPException(413, "El archivo supera el tamaño admitido.")
            datos.extend(trozo)
        if not datos:
            raise HTTPException(422, "El archivo está vacío.")
        modo = request.headers.get("x-aura-modo", "editar")
        if modo not in {"consultar", "marca", "editar"}:
            raise HTTPException(422, "Modo de adjunto inválido.")
        trabajo = request.headers.get("x-aura-trabajo")
        try:
            if trabajo and (tipo in VIDEOS or tipo.startswith("image/")) and modo != "consultar":
                return await run_in_threadpool(partial(ejecutar_edicion, trabajo, "foto", bytes(datos),
                                                       tipo=tipo, texto=texto, modelo=modelo, modo=modo))
            return await run_in_threadpool(partial(procesar, tipo, bytes(datos), texto, cliente, modelo, modo))
        except HTTPException:
            raise
        except Exception as exc:
            codigo = getattr(exc, "status_code", None)
            if codigo in {400, 403, 429}:
                raise HTTPException(422 if codigo == 400 else 503,
                                    "El proveedor rechazó la solicitud. Revisa el archivo o la disponibilidad del modelo.") from None
            raise HTTPException(502, "El servicio no pudo completar la solicitud. Conserva el adjunto para reintentar.") from None
