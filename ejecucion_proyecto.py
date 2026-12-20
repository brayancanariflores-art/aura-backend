"""Ejecuciones durables de comprobaciones locales previamente autorizadas."""
import asyncio
import json
import logging
import sqlite3
from fastapi import HTTPException


logger = logging.getLogger(__name__)


BLOQUES_VERIFICADOS = frozenset({
    ('tabla', 'criterios_cumplidos'), ('tabla', 'estructura_comprobada'),
    ('codigo', 'compila'), ('dependencias', 'orden_comprobado'), ('formula', 'igualdad_comprobada'),
})
ESTADOS_BLOQUE_VERIFICADO = frozenset(estado for _, estado in BLOQUES_VERIFICADOS)
# Hasta 20 pasos autorizados, con una comprobación y un reintento por paso.
# Si cambia el estado durante la revisión, el resto queda durable para la
# siguiente ronda periódica, sin ocupar indefinidamente un trabajador.
MAX_COMPROBACIONES_POR_RONDA = 40


def _evidencias_de_detalle(detalle):
    # Las lecturas de pasos anteriores forman parte del mismo comprobante
    # durable que la lectura del paso actual; no son decisiones adicionales.
    yield from detalle.get('revalidaciones_recuperadas', ())
    if 'veredicto' in detalle:
        yield detalle


class AlcanceInvalido(ValueError):
    """La ejecución guardada no identifica un conjunto válido de pasos o su posición."""


class Ejecuciones:
    def __init__(self, conectar, verificar):
        self.conectar = conectar
        self.verificar = verificar
        with conectar() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS ejecuciones_proyecto (
                    id TEXT PRIMARY KEY, proyecto TEXT NOT NULL, modo TEXT NOT NULL,
                    alcance TEXT NOT NULL, estado TEXT NOT NULL, siguiente INTEGER DEFAULT 0,
                    revision INTEGER NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS ejecucion_abierta_proyecto
                    ON ejecuciones_proyecto(proyecto COLLATE NOCASE)
                    WHERE estado NOT IN ('finalizada','cancelada');
                CREATE TABLE IF NOT EXISTS historial_ejecucion (
                    ejecucion TEXT NOT NULL, revision INTEGER NOT NULL, evento TEXT NOT NULL,
                    detalle TEXT NOT NULL, creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(ejecucion, revision));
            """)

    def _fila(self, db, eid):
        db.row_factory = sqlite3.Row
        fila = db.execute('SELECT * FROM ejecuciones_proyecto WHERE id=?', (eid,)).fetchone()
        if fila is None:
            raise HTTPException(404, 'Ejecución desconocida')
        return fila

    @staticmethod
    def validar_seguimiento(modo, alcance):
        if modo == 'hasta_completar' and (
                not 1 <= len(alcance) <= 20
                or any(p.get('estado_afirmado') != 'completada' for p in alcance)
                or len({p['tarea_id'] for p in alcance}) != len(alcance)):
            raise HTTPException(422, 'Selecciona tareas distintas y espera su finalización.')

    @staticmethod
    def _esperar_finalizacion(db, eid):
        # Solo una autorización inicial explícita habilita la espera. Las
        # ejecuciones anteriores y los cambios de modo no conceden ese permiso.
        dato = db.execute("""SELECT detalle FROM historial_ejecucion WHERE ejecucion=?
                            AND revision=0 AND evento='autorizada'""", (eid,)).fetchone()
        permiso = json.loads(dato[0]) if dato else {}
        return isinstance(permiso, dict) and permiso.get('esperar_finalizacion') is True

    def crear(self, eid, proyecto, modo, alcance):
        self.validar_seguimiento(modo, alcance)
        esperar = modo == 'hasta_completar'
        if esperar:
            modo = 'continuo'
        datos = json.dumps(alcance, sort_keys=True)
        with self.conectar() as db:
            db.execute('BEGIN IMMEDIATE')
            # Un reenvío se compara con la autorización inicial, aun si cambió el modo.
            anterior = db.execute("""
                SELECT proyecto, COALESCE((
                    SELECT json_extract(h.detalle, '$.anterior') FROM historial_ejecucion h
                    WHERE h.ejecucion=e.id AND h.evento='cambio_modo'
                    ORDER BY h.revision LIMIT 1), modo), alcance
                FROM ejecuciones_proyecto e WHERE id=?""", (eid,)).fetchone()
            if anterior is None:
                try:
                    db.execute('INSERT INTO ejecuciones_proyecto(id,proyecto,modo,alcance,estado) VALUES (?,?,?,?,?)',
                               (eid, proyecto, modo, datos, 'activa' if modo == 'continuo' else 'espera_decision'))
                except sqlite3.IntegrityError:
                    raise HTTPException(409, 'El proyecto ya tiene una ejecución abierta')
                permiso = {'esperar_finalizacion': True} if esperar else {}
                db.execute("INSERT INTO historial_ejecucion(ejecucion,revision,evento,detalle) VALUES (?,0,'autorizada',?)",
                           (eid, json.dumps(permiso)))
            elif anterior != (proyecto, modo, datos) or esperar != self._esperar_finalizacion(db, eid):
                raise HTTPException(409, 'El identificador ya tiene otro alcance autorizado')
        return self.obtener(eid)

    def obtener(self, eid):
        with self.conectar() as db:
            db.execute('BEGIN')
            return self._detalle(db, self._fila(db, eid))

    def ultima_del_proyecto(self, proyecto, *, revisar_bloqueo=False, revisar_cierre=False):
        with self.conectar() as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            fila = db.execute('SELECT * FROM ejecuciones_proyecto WHERE proyecto=? COLLATE NOCASE '
                              'ORDER BY rowid DESC LIMIT 1', (proyecto,)).fetchone()
            if fila is None:
                return None
            detalle = self._detalle(db, fila)
            if revisar_bloqueo and fila['estado'] in ('bloqueada', 'espera_requisitos'):
                detalle['comprobacion_actual'] = self._comprobacion_actual(
                    fila, detalle['pendientes'][0], detalle['pendientes'], esperar=detalle['esperar_finalizacion'])
            if revisar_cierre and fila['estado'] == 'finalizada':
                detalle['comprobacion_cierre'] = self._comprobacion_cierre(fila, detalle['alcance'])
            return detalle

    def comprobacion_para_plan(self, proyecto, mision=''):
        """Contrasta de nuevo la expectativa vigente sin reactivar el paso."""
        with self.conectar() as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            fila = db.execute("""SELECT * FROM ejecuciones_proyecto
                WHERE proyecto=? COLLATE NOCASE AND estado IN ('bloqueada','espera_requisitos')""", (proyecto,)).fetchone()
            if fila is None:
                return None
            anticipados = self._anticipados(db, fila)
            pendientes = [p for n, p in enumerate(self._alcance_vigente(db, fila), 1)
                          if n > fila['siguiente'] and n not in anticipados]
            paso = pendientes[0]
            if paso.get('diagrama', {}).get('mision', '') != mision:
                return None
            actual = self._comprobacion_actual(fila, paso, pendientes, esperar=self._esperar_finalizacion(db, fila['id']))
            campos = ('paso', 'tarea_id', 'estado_afirmado', 'estado_observado', 'veredicto', 'motivo', 'orientacion', 'vinculos_pendientes', 'borrador_diagrama')
            return {'estado_ejecucion': fila['estado'], 'pasos_anticipados': sorted(anticipados), **{k: actual[k] for k in campos if k in actual}}

    def _comprobacion_actual(self, fila, paso, pendientes=(), *, esperar=False):
        ids = [p['tarea_id'] for p in pendientes if paso.get('diagrama') and p.get('diagrama') == paso['diagrama']]
        dato = self._leer_evidencia(fila['proyecto'], paso, consultar=ids)
        actual = self._evidencia_paso(fila, paso, dato=dato)
        if esperar and fila['estado'] == 'espera_requisitos' and self._tarea_pendiente(actual):
            actual.update(motivo='tarea_pendiente', orientacion=(
                'AURA seguirá comprobando esta tarea en segundo plano hasta que figure como completada.'))
        for campo in ('vinculos_pendientes', 'borrador_diagrama'):
            if campo in dato:
                actual[campo] = dato[campo]
        candidata = actual.pop('revision_candidata', None)
        if candidata and fila['estado'] == 'bloqueada':
            propuesta = {**paso, 'diagrama': {**paso['diagrama'], 'revision': candidata}}
            nueva = self._evidencia_paso(fila, propuesta)
            if nueva['veredicto'] == 'verificada':
                actual.update(revision_propuesta=candidata, resultado_propuesto=nueva['resultado_bloque'],
                              orientacion='El bloque corregido permite verificar el paso. Autoriza la nueva revisión desde el seguimiento.')
                return actual
        if actual.get('cambios_alcance'):
            siguiente = ('Para usar la revisión actual, cancela la ejecución anterior y elige las tareas de un nuevo alcance.'
                         if actual.get('diagrama_para_preparar') else
                         'Revisa el diagrama en el espacio de trabajo antes de preparar otro alcance.')
            actual['orientacion'] = ' '.join([*actual['cambios_alcance'], siguiente])
        elif actual['veredicto'] == 'sin_registro_en_proyecto':
            actual['orientacion'] = 'Comprueba el identificador de la tarea en el listado de este proyecto.'
        elif actual['veredicto'] == 'registro_no_disponible':
            actual['orientacion'] = {
                'registro_ocupado': 'Espera a que el registro quede disponible y vuelve a comprobar el paso.',
                'error_de_lectura': 'Vuelve a comprobar la lectura del registro antes de reanudar.',
                'estado_registrado_no_reconocido': 'Revisa el estado registrado de la tarea antes de reanudar.',
                'bloque_sin_evidencia': f"Revisa el bloque {paso.get('bloque_evidencia')} del espacio de trabajo. "
                                       "Si corriges su contenido, autoriza la nueva revisión.",
                'diagrama_no_vigente': 'Revisa la versión actual del diagrama antes de autorizar otra comprobación.',
                'tarea_sin_vinculo': {
                    'ausente': 'Añade el ID de la tarea al diagrama si sigue en el plan.',
                    'nombre_ambiguo': 'Sustituye el nombre compartido por el ID de la tarea elegida.',
                    'varios_nodos': 'Unifica los nodos que representan la misma tarea.',
                    'sin_registro': 'Comprueba el ID en el registro del proyecto.'
                }.get(actual.get('causa_vinculo'), 'Comprueba el vínculo entre la tarea y el diagrama autorizado.'),
                'requisitos_pendientes': 'Consulta los requisitos pendientes del paso en el seguimiento del proyecto.'
            }.get(actual.get('motivo'), 'Revisa la fuente del registro y vuelve a comprobar el paso.')
        return actual

    def _detalle(self, db, fila):
        alcance = self._alcance_vigente(db, fila)
        eventos = db.execute('SELECT revision,evento,detalle,creado FROM historial_ejecucion WHERE ejecucion=? ORDER BY revision',
                             (fila['id'],)).fetchall()
        historial = [{**dict(e), 'detalle': json.loads(e['detalle'])} for e in eventos]
        anticipados = self._anticipados_vigentes((e['evento'], e['detalle']) for e in historial)
        return {**dict(fila), 'alcance': alcance, 'historial': historial,
                'esperar_finalizacion': self._esperar_finalizacion(db, fila['id']),
                'evidencias': [dato for e in historial for dato in _evidencias_de_detalle(e['detalle'])],
                'pendientes': [p for n, p in enumerate(alcance, 1) if n > fila['siguiente']
                               and (fila['modo'] == 'supervisado' or n == fila['siguiente'] + 1 or n not in anticipados)],
                'pendientes_revalidacion': sorted(n for n in anticipados if n > fila['siguiente']),
                'propuesta': ('Revisa las evidencias. ¿Autorizas otro proyecto o alcance?'
                              if fila['estado'] == 'finalizada' else None),
                'requiere_autorizacion_otro_proyecto': True}

    def _registrar(self, db, fila, estado, siguiente, evento, detalle):
        revision = fila['revision'] + 1
        db.execute('UPDATE ejecuciones_proyecto SET estado=?,siguiente=?,revision=? WHERE id=?',
                   (estado, siguiente, revision, fila['id']))
        db.execute('INSERT INTO historial_ejecucion(ejecucion,revision,evento,detalle) VALUES (?,?,?,?)',
                   (fila['id'], revision, evento, json.dumps(detalle)))

    def _alcance_vigente(self, db, fila):
        # El alcance original sigue identificando los reenvíos de la autorización.
        alcance = json.loads(fila['alcance'])
        for evento in db.execute("""
                SELECT evento, detalle FROM historial_ejecucion WHERE ejecucion=? AND evento IN ('paso_corregido','revision_aceptada')
                ORDER BY revision""", (fila['id'],)):
            cambio = json.loads(evento[1])
            if evento[0] == 'revision_aceptada':
                for numero in cambio['pasos']:
                    alcance[numero - 1]['diagrama']['revision'] = cambio['destino']
            else:
                alcance[cambio['paso'] - 1]['estado_afirmado'] = cambio['nuevo']
        return alcance

    def renovar_revision(self, eid, revision, destino, confirmar):
        with self.conectar() as db:
            db.execute('BEGIN IMMEDIATE' if confirmar else 'BEGIN')
            fila = self._fila(db, eid)
            if revision != fila['revision'] or fila['estado'] != 'bloqueada':
                raise HTTPException(409, 'Consulta el bloqueo vigente antes de decidir.')
            alcance = self._alcance_vigente(db, fila)
            indice = fila['siguiente']
            paso = alcance[indice]
            if self._comprobacion_actual(fila, paso).get('revision_propuesta') != destino:
                raise HTTPException(409, 'La revisión propuesta ya no permite verificar este paso.')
            # También se van a releer los pasos anticipados aún no recorridos.
            # Inclúyelos en la vista previa y en la misma decisión explícita;
            # no se cambia la revisión que acredita su evidencia histórica.
            pasos = [n for n, p in enumerate(alcance[indice:], indice + 1)
                     if p.get('diagrama') == paso['diagrama']]
            detalle = {'pasos': pasos, 'origen': paso['diagrama']['revision'], 'destino': destino}
            if not confirmar:
                return {'estado': 'vista_previa', 'revision': revision, **detalle}
            self._registrar(db, fila, 'bloqueada', indice, 'revision_aceptada', detalle)
        return self.obtener(eid)

    def corregir(self, eid, paso, nuevo, revision, confirmar):
        with self.conectar() as db:
            db.execute('BEGIN IMMEDIATE' if confirmar else 'BEGIN')
            fila = self._fila(db, eid)
            if (revision != fila['revision'] or paso != fila['siguiente'] + 1
                    or fila['estado'] not in ('espera_decision', 'pausada', 'bloqueada')):
                raise HTTPException(409, 'La corrección requiere el paso pendiente y la revisión vigente')
            if self._esperar_finalizacion(db, eid):
                raise HTTPException(409, 'Para cambiar la meta de finalización, cancela y autoriza otro alcance.')
            actual = self._alcance_vigente(db, fila)[paso - 1]
            if nuevo not in ('completada', 'pendiente') or nuevo == actual['estado_afirmado']:
                raise HTTPException(422, 'Elige un estado esperado distinto para esta tarea')
            detalle = {'paso': paso, 'tarea_id': actual['tarea_id'],
                       'anterior': actual['estado_afirmado'], 'nuevo': nuevo}
            if not confirmar:
                return {'estado': 'vista_previa', 'revision': revision, **detalle}
            self._registrar(db, fila, fila['estado'], fila['siguiente'], 'paso_corregido', detalle)
        return self.obtener(eid)

    def _comprobacion_cierre(self, fila, alcance):
        """Contrasta las últimas expectativas autorizadas, no los estados intermedios."""
        ultimas = {p['tarea_id']: (n, p) for n, p in enumerate(alcance, 1)}
        pasos = sorted(ultimas.values(), key=lambda par: par[0])
        datos = self._leer_evidencias(fila['proyecto'], [p for _, p in pasos])
        evidencias = [self._evidencia_paso(fila, p, numero=n, dato=dato)
                      for (n, p), dato in zip(pasos, datos)]
        verificadas = sum(e['veredicto'] == 'verificada' for e in evidencias)
        revision = sum(e['veredicto'] in ('contradicha_por_sqlite', 'sin_registro_en_proyecto')
                       for e in evidencias)
        return {'estado': ('requiere_revision' if revision else
                           'coincide' if pasos and verificadas == len(pasos) else 'sin_verificar'),
                'total': len(pasos), 'verificadas': verificadas, 'requieren_revision': revision,
                'sin_verificar': len(pasos) - verificadas - revision,
                'criterio': 'ultima_afirmacion_por_tarea', 'verificaciones': evidencias}

    def _leer_evidencia(self, proyecto, afirmacion, *, consultar=()):
        return self._leer_evidencias(proyecto, [afirmacion], consultar=consultar)[0]

    def _leer_evidencias(self, proyecto, afirmaciones, *, consultar=()):
        def fallo(motivo):
            return [{'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                     'motivo': motivo} for _ in afirmaciones]

        try:
            consultas = [{**a, 'consultar_vinculos': consultar} if consultar else a for a in afirmaciones]
            resultados = self.verificar(proyecto, consultas)
        except sqlite3.Error as error:
            codigo = getattr(error, 'sqlite_errorcode', 0) or 0
            ocupado = (codigo & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            return fallo('registro_ocupado' if ocupado else 'error_de_lectura')
        except Exception as error:
            # Un lector defectuoso no debe interrumpir los demás proyectos ni acreditar este paso.
            logger.warning('Fallo del lector de evidencias (%s)', type(error).__name__)
            return fallo('error_de_lectura')
        if not isinstance(resultados, list) or len(resultados) != len(afirmaciones):
            return fallo('evidencia_invalida')
        return [self._validar_evidencia(a, dato) for a, dato in zip(afirmaciones, resultados)]

    @staticmethod
    def _validar_evidencia(afirmacion, dato):
        invalida = {'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None, 'motivo': 'evidencia_invalida'}
        if not isinstance(dato, dict):
            return invalida
        if any(dato.get(k) != v for k, v in afirmacion.items()) or 'evidencia_sqlite' not in dato:
            return invalida
        veredicto = dato.get('veredicto')
        registro = dato.get('evidencia_sqlite')
        if veredicto in ('registro_no_disponible', 'sin_registro_en_proyecto') and registro is None:
            return dato
        if not isinstance(registro, dict) or registro.get('id') != afirmacion['tarea_id']:
            return invalida
        observado = registro.get('estado')
        if observado not in ('pendiente', 'completada'):
            return invalida
        esperado = 'verificada' if observado == afirmacion['estado_afirmado'] else 'contradicha_por_sqlite'
        if veredicto == 'verificada' and 'bloque_evidencia' in afirmacion:
            estado_bloque = dato.get('resultado_bloque')
            if not isinstance(estado_bloque, str) or estado_bloque not in ESTADOS_BLOQUE_VERIFICADO:
                return invalida
        return dato if veredicto == esperado else invalida

    @staticmethod
    def _dependencias_validas(previas):
        return (isinstance(previas, list)
                and all(isinstance(t, str) and t.strip() for t in previas))

    def _evidencia_paso(self, fila, afirmacion, numero=None, pendientes=None, *, dato=None):
        if dato is None:
            dato = self._leer_evidencia(fila['proyecto'], afirmacion)
        if pendientes and dato['veredicto'] == 'verificada':
            # Para adelantar un paso, el lector debe acreditar sus dependencias.
            previas = dato.get('tareas_previas')
            if not self._dependencias_validas(previas):
                return None
            if pendientes.intersection(previas):
                return None
        evidencia = {**afirmacion, 'paso': numero or fila['siguiente'] + 1, 'veredicto': dato['veredicto'],
                     'estado_observado': (dato['evidencia_sqlite'] or {}).get('estado')}
        for campo in ('revision_candidata', 'cambios_alcance', 'diagrama_para_preparar', 'causa_vinculo'):
            if campo in dato:
                evidencia[campo] = dato[campo]
        if 'resultado_bloque' in dato:
            evidencia['resultado_bloque'] = dato['resultado_bloque']
        if dato.get('motivo'):
            evidencia['motivo'] = dato['motivo']
        if dato.get('motivo') == 'requisitos_pendientes' and dato.get('requisitos_faltantes'):
            evidencia['requisitos_faltantes'] = dato['requisitos_faltantes']
        return evidencia

    @staticmethod
    def _anticipados_vigentes(eventos):
        # Conserva el historial: la anticipación puede dejar de estar vigente
        # cuando su evidencia cambia o se requiere una nueva decisión humana.
        vigentes = set()
        for evento, detalle in eventos:
            if evento not in ('verificado_durante_espera', 'anticipacion_invalidada', 'anticipacion_revalidada'):
                continue
            if (not isinstance(detalle, dict) or type(detalle.get('paso')) is not int
                    or not 1 <= detalle['paso'] <= 20):
                raise AlcanceInvalido('Anticipación guardada ilegible')
            if evento == 'verificado_durante_espera':
                vigentes.add(detalle['paso'])
            else:
                vigentes.discard(detalle['paso'])
        return vigentes

    def _anticipados(self, db, fila):
        filas = db.execute("""SELECT evento,detalle FROM historial_ejecucion WHERE ejecucion=?
            AND evento IN ('verificado_durante_espera','anticipacion_invalidada','anticipacion_revalidada')
            ORDER BY revision""", (fila['id'],))
        return self._anticipados_vigentes((evento, json.loads(detalle)) for evento, detalle in filas)

    def _revalidar_anticipados_en_espera(self, db, fila, alcance, anticipados):
        """Una evidencia anticipada no es un permiso para acreditar dependientes.

        Contrasta cada anticipación pendiente una vez en esta ronda, sin
        aumentar el progreso secuencial ni reescribir la evidencia histórica.
        Si pierde vigencia, también retira las anticipaciones que dependían
        de ese paso autorizado. La lectura sigue siendo local y acotada.
        """
        indice = fila['siguiente']
        vigentes = {n for n in anticipados if n > indice}
        retirados = set()
        comprobaciones = {}

        def invalidar(numero, evidencia):
            nonlocal fila
            self._registrar(db, fila, fila['estado'], indice, 'anticipacion_invalidada',
                            {'paso': numero, 'evidencia_actual': evidencia})
            fila = self._fila(db, fila['id'])
            vigentes.remove(numero)
            retirados.add(numero)

        for numero in sorted(vigentes):
            paso = alcance[numero - 1]
            dato = self._leer_evidencia(fila['proyecto'], paso)
            evidencia = self._evidencia_paso(fila, paso, numero, dato=dato)
            previas = dato.get('tareas_previas')
            if evidencia['veredicto'] != 'verificada':
                invalidar(numero, evidencia)
            elif not self._dependencias_validas(previas):
                invalidar(numero, {**evidencia, 'veredicto': 'registro_no_disponible',
                                   'motivo': 'dependencias_no_verificadas'})
            else:
                comprobaciones[numero] = (evidencia, set(previas))

        # Un requisito autorizado puede dejar de ser válido aun cuando su
        # estado físico permita ejecutar el dependiente. No confundir ambos.
        while vigentes:
            pendientes = {p['tarea_id'] for n, p in enumerate(alcance, 1)
                          if n > indice and n not in vigentes}
            invalidadas = [(n, comprobaciones[n][1].intersection(pendientes))
                           for n in sorted(vigentes)]
            invalidadas = [(n, faltantes) for n, faltantes in invalidadas if faltantes]
            if not invalidadas:
                break
            for numero, faltantes in invalidadas:
                evidencia = comprobaciones[numero][0]
                invalidar(numero, {**evidencia, 'veredicto': 'registro_no_disponible',
                                   'motivo': 'requisito_autorizado_sin_verificar',
                                   'tareas_previas_sin_validar': sorted(faltantes)})
        return fila, vigentes, retirados

    def _revisar_independientes(self, db, fila, alcance):
        indice = fila['siguiente']
        diagrama = alcance[indice].get('diagrama')
        if not diagrama:
            return
        anticipados = self._anticipados(db, fila)
        fila, anticipados, retirados = self._revalidar_anticipados_en_espera(db, fila, alcance, anticipados)
        # El alcance conserva el orden solicitado, que puede diferir del orden de dependencias.
        pendientes = {n: paso['tarea_id'] for n, paso in enumerate(alcance, 1)
                      if n > indice and n not in anticipados}
        for numero, paso in enumerate(alcance[indice + 1:], indice + 2):
            if numero not in pendientes or numero in retirados or paso.get('diagrama') != diagrama:
                continue
            if any(n < numero and tarea == paso['tarea_id'] for n, tarea in pendientes.items()):
                continue
            evidencia = self._evidencia_paso(fila, paso, numero, set(pendientes.values()))
            if evidencia is None:
                continue
            if evidencia['veredicto'] == 'verificada':
                evidencia['durante_espera_del_paso'] = indice + 1
                self._registrar(db, fila, fila['estado'], indice, 'verificado_durante_espera', evidencia)
                del pendientes[numero]
                fila = self._fila(db, fila['id'])
            elif evidencia.get('motivo') in ('registro_ocupado', 'error_de_lectura', 'diagrama_no_vigente'):
                break

    @staticmethod
    def _tarea_pendiente(evidencia):
        return (evidencia['veredicto'] == 'contradicha_por_sqlite'
                and evidencia['estado_afirmado'] == 'completada'
                and evidencia['estado_observado'] == 'pendiente')

    def _revalidaciones_recuperadas(self, db, fila, alcance, datos, indice):
        # Una lectura anterior que falló por contención debe volver a
        # acreditarse en el historial si el lote actual la verificó. Sin
        # este recibo, la interfaz mantendría como último dato el fallo.
        if indice == 0:
            return []
        inicio, = db.execute("SELECT MIN(revision) FROM historial_ejecucion "
                              "WHERE ejecucion=? AND evento='reintento_pendiente'",
                              (fila['id'],)).fetchone()
        if inicio is None:
            return []
        ultimas = {}
        for detalle, in db.execute('SELECT detalle FROM historial_ejecucion WHERE ejecucion=? '
                                  'AND revision>=? ORDER BY revision', (fila['id'], inicio)):
            for dato in _evidencias_de_detalle(json.loads(detalle)):
                ultimas[dato.get('paso')] = dato
        return [self._evidencia_paso(fila, alcance[i], i + 1, dato=datos[i])
                for i in range(indice)
                if ultimas.get(i + 1, {}).get('motivo') == 'registro_ocupado'
                and datos[i]['veredicto'] == 'verificada']

    def _comprobar(self, db, fila):
        try:
            alcance = self._alcance_vigente(db, fila)
        except (IndexError, KeyError, TypeError) as error:
            raise AlcanceInvalido('Cambio guardado incompatible con el alcance') from error
        if not isinstance(alcance, list) or not 1 <= len(alcance) <= 20:
            raise AlcanceInvalido('Lista de pasos inválida')
        for paso in alcance:
            if (not isinstance(paso, dict) or not isinstance(paso.get('tarea_id'), str)
                    or not paso['tarea_id'].strip() or paso.get('estado_afirmado') not in ('completada', 'pendiente')):
                raise AlcanceInvalido('Paso guardado incompleto')
        indice = fila['siguiente']
        if type(indice) is not int or not 0 <= indice < len(alcance):
            raise AlcanceInvalido('Posición fuera del alcance guardado')
        indice_original = indice
        # Lee las anticipaciones antes de hacer cualquier comprobación.
        # Un historial ilegible no puede acreditar resultados ni detener otros proyectos.
        anticipados = self._anticipados(db, fila)
        if any(n > len(alcance) for n in anticipados):
            raise AlcanceInvalido('Anticipación fuera del alcance guardado')
        seguimiento = self._esperar_finalizacion(db, fila['id'])
        if seguimiento and any(p['estado_afirmado'] != 'completada' for p in alcance):
            raise AlcanceInvalido('La espera requiere tareas con meta de finalización')
        if seguimiento and indice:
            # En una misma lectura del registro comprueba los pasos ya acreditados
            # y el actual. Si una tarea se reabrió, el cierre queda pendiente.
            datos = self._leer_evidencias(fila['proyecto'], alcance[:indice + 1])
            indice = next((i for i, d in enumerate(datos) if d['veredicto'] != 'verificada'), indice)
            evidencia = self._evidencia_paso(fila, alcance[indice], indice + 1, dato=datos[indice])
            recuperadas = self._revalidaciones_recuperadas(db, fila, alcance, datos, indice)
            if recuperadas:
                evidencia['revalidaciones_recuperadas'] = recuperadas
        else:
            evidencia = self._evidencia_paso(fila, alcance[indice])
        era_anticipado = indice + 1 in anticipados
        if era_anticipado and evidencia['veredicto'] != 'verificada':
            # No borra el registro original: conserva el contraste que lo invalidó.
            self._registrar(db, fila, fila['estado'], indice, 'anticipacion_invalidada',
                            {'paso': indice + 1, 'evidencia_actual': evidencia})
            fila = self._fila(db, fila['id'])
        if evidencia.get('motivo') == 'registro_ocupado' and fila['modo'] == 'continuo':
            ultimo, = db.execute('SELECT evento FROM historial_ejecucion WHERE ejecucion=? AND revision=?',
                                 (fila['id'], fila['revision'])).fetchone()
            if ultimo != 'reintento_pendiente':
                # Si falló la lectura conjunta de pasos acreditados, repetir
                # todo el lote. Retroceder ahora convertiría la revisión en
                # una lectura individual y reiniciaría el contador de reintentos.
                self._registrar(db, fila, 'activa', indice_original, 'reintento_pendiente', evidencia)
                return
            evidencia['motivo'] = 'registro_ocupado_tras_reintento'
        faltantes = evidencia.get('requisitos_faltantes', [])
        espera_tarea = seguimiento and self._tarea_pendiente(evidencia)
        espera_requisitos = (evidencia['veredicto'] == 'registro_no_disponible'
                and evidencia.get('motivo') == 'requisitos_pendientes' and faltantes
                and all(isinstance(r, dict) and r.get('estado') == 'pendiente' and r.get('tarea_id')
                        for r in faltantes))
        if fila['modo'] == 'continuo' and (espera_tarea or espera_requisitos):
            evento = 'esperando_finalizacion' if espera_tarea else 'esperando_requisitos'
            if espera_tarea:
                evidencia['motivo'] = 'tarea_pendiente'
            anterior = db.execute("""SELECT evento,detalle FROM historial_ejecucion WHERE ejecucion=?
                AND evento IN ('esperando_requisitos','esperando_finalizacion')
                ORDER BY revision DESC LIMIT 1""", (fila['id'],)).fetchone()
            if (fila['estado'] != 'espera_requisitos' or not anterior or anterior[0] != evento
                    or json.loads(anterior[1]) != evidencia):
                self._registrar(db, fila, 'espera_requisitos', indice, evento, evidencia)
                fila = self._fila(db, fila['id'])
            self._revisar_independientes(db, fila, alcance)
            return
        if evidencia['veredicto'] != 'verificada':
            self._registrar(db, fila, 'bloqueada', indice, 'requiere_revision', evidencia)
            if fila['modo'] == 'continuo' and evidencia.get('motivo') == 'bloque_sin_evidencia':
                self._revisar_independientes(db, self._fila(db, fila['id']), alcance)
            return
        siguiente = indice + 1
        estado = 'activa' if fila['modo'] == 'continuo' else 'espera_decision'
        # Al avanzar en orden se comprueba un paso por turno. Una anticipación
        # es evidencia histórica, no permiso para saltar la lectura vigente.
        # Así se respetan pausas, reinicios y aprobaciones supervisadas.
        evento = 'anticipacion_revalidada' if era_anticipado else 'estado_comprobado'
        self._registrar(db, fila, 'finalizada' if siguiente == len(alcance) else estado,
                        siguiente, evento, evidencia)

    @staticmethod
    def _comenzar_escritura(db):
        # Reintentar solo la adquisición de la transacción, antes del lector.
        # El primer BEGIN consume el timeout habitual. El segundo no añade
        # otro periodo de espera ni altera el timeout de la comprobación.
        try:
            db.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError as error:
            codigo = getattr(error, 'sqlite_errorcode', 0) or 0
            if (codigo & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            timeout, = db.execute('PRAGMA busy_timeout').fetchone()
            db.execute('PRAGMA busy_timeout=0')
            try:
                db.execute('BEGIN IMMEDIATE')
            finally:
                db.execute(f'PRAGMA busy_timeout={int(timeout)}')

    def paso(self, eid):
        with self.conectar() as db:
            self._comenzar_escritura(db)
            fila = self._fila(db, eid)
            if fila['modo'] != 'continuo' or fila['estado'] != 'activa':
                return False
            self._comprobar(db, fila)
            return True

    def continuar(self, eid):
        for _ in range(MAX_COMPROBACIONES_POR_RONDA):
            if not self.paso(eid):
                break

    def _comprobar_espera(self, proyecto):
        with self.conectar() as db:
            db.row_factory = sqlite3.Row
            self._comenzar_escritura(db)
            fila = db.execute("""SELECT * FROM ejecuciones_proyecto WHERE proyecto=? COLLATE NOCASE
                                 AND modo='continuo' AND estado='espera_requisitos'""", (proyecto,)).fetchone()
            if fila is None:
                return
            self._comprobar(db, fila)
        return fila['id']

    def revisar_espera(self, proyecto):
        eid = self._comprobar_espera(proyecto)
        if eid is not None:
            self.continuar(eid)

    def recuperar(self):
        def recuperar_una(operacion, clave):
            try:
                return operacion(clave)
            except sqlite3.OperationalError as error:
                codigo = getattr(error, 'sqlite_errorcode', 0) or 0
                if (codigo & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                logger.warning('La recuperación de una ejecución quedó pendiente por contención en SQLite.')
                return None
            except (json.JSONDecodeError, AlcanceInvalido):
                # La transacción de este proyecto ya se revirtió. Los demás siguen su turno.
                logger.warning('Se omitió una ejecución con datos guardados ilegibles durante la recuperación.')
                return None

        with self.conectar() as db:
            esperas = db.execute("SELECT proyecto FROM ejecuciones_proyecto WHERE modo='continuo' AND estado='espera_requisitos'").fetchall()
        for proyecto, in esperas:
            recuperar_una(self._comprobar_espera, proyecto)
        with self.conectar() as db:
            ids = db.execute("SELECT id FROM ejecuciones_proyecto WHERE modo='continuo' AND estado='activa'").fetchall()
        pendientes = [eid for eid, in ids]
        for _ in range(MAX_COMPROBACIONES_POR_RONDA):
            if not pendientes:
                break
            # Una ronda por proyecto deja avanzar a los demás antes de un reintento.
            pendientes = [eid for eid in pendientes if recuperar_una(self.paso, eid)]

    async def recuperar_en_servicio(self, detener, *, intervalo=60):
        """Recuperación local serializada durante la vida del servidor.

        No inicia proyectos ni usa el modelo. La base decide qué sigue autorizado
        en cada paso, incluso si llegaron decisiones mientras se esperaba.
        """
        if intervalo <= 0:
            raise ValueError('Intervalo de recuperación inválido')
        while not detener.is_set():
            try:
                await asyncio.to_thread(self.recuperar)
            except Exception as error:
                # Por ejemplo, un bloqueo al enumerar las ejecuciones. El fallo
                # no acredita ningún avance; vuelve a consultar en la siguiente ronda.
                logger.warning('Recuperación de ejecuciones pendiente (%s). Se reintentará.',
                               type(error).__name__)
            try:
                await asyncio.wait_for(detener.wait(), timeout=intervalo)
            except TimeoutError:
                continue

    def control(self, eid, accion, revision):
        with self.conectar() as db:
            db.execute('BEGIN IMMEDIATE')
            fila = self._fila(db, eid)
            estado = fila['estado']
            if revision != fila['revision'] or estado in ('finalizada', 'cancelada'):
                raise HTTPException(409, 'Consulta el estado vigente antes de decidir')
            if accion == 'aprobar' and estado == 'espera_decision':
                self._comprobar(db, fila)
            elif accion in ('pasar_a_supervisado', 'pasar_a_continuo'):
                modo = accion.removeprefix('pasar_a_')
                if modo == fila['modo']:
                    raise HTTPException(409, 'La ejecución ya está en el modo solicitado')
                db.execute('UPDATE ejecuciones_proyecto SET modo=? WHERE id=?', (modo, eid))
                if estado in ('activa', 'espera_decision', 'espera_requisitos'):
                    estado = 'activa' if modo == 'continuo' else 'espera_decision'
                self._registrar(db, fila, estado, fila['siguiente'], 'cambio_modo',
                                {'anterior': fila['modo'], 'nuevo': modo})
            else:
                if accion in ('cancelar', 'rechazar'):
                    nuevo = 'cancelada'
                elif accion == 'pausar' and estado in ('activa', 'espera_decision', 'espera_requisitos'):
                    nuevo = 'pausada'
                elif accion == 'reanudar' and estado in ('pausada', 'bloqueada'):
                    nuevo = 'activa' if fila['modo'] == 'continuo' else 'espera_decision'
                else:
                    raise HTTPException(409, 'Decisión incompatible con el estado actual')
                self._registrar(db, fila, nuevo, fila['siguiente'], accion, {})
        return self.obtener(eid)
