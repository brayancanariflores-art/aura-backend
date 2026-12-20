"""Ejecución con SQLite persistente, sin proveedor ni dispositivo."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from ejecucion_proyecto import Ejecuciones


class EjecucionProyecto(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(tmp) / 'agente.db'
        self.llamadas = []
        self.alcance = [{'tarea_id': 'ejemplo-a', 'estado_afirmado': 'pendiente'},
                        {'tarea_id': 'ejemplo-b', 'estado_afirmado': 'completada'}]
        self.motor = self.conectar()

    def conectar(self):
        def verificar(proyecto, afirmaciones):
            self.llamadas.append((proyecto, afirmaciones[0]['tarea_id']))
            return [{**afirmaciones[0], 'veredicto': 'verificada', 'evidencia_sqlite': {
                'id': afirmaciones[0]['tarea_id'], 'estado': afirmaciones[0]['estado_afirmado']}}]
        return Ejecuciones(lambda: sqlite3.connect(self.db), verificar)

    def test_reinicio_retoma_el_siguiente_paso_y_cierra(self):
        m = self.motor
        m.crear('uno', 'Ruta', 'continuo', self.alcance)
        m.paso('uno')
        nuevo = self.conectar()
        nuevo.recuperar()
        nuevo.recuperar()
        self.assertEqual(self.llamadas, [('Ruta','ejemplo-a'), ('Ruta','ejemplo-b')])
        resultado = nuevo.obtener('uno')
        self.assertEqual(resultado['estado'], 'finalizada')
        self.assertEqual(len(resultado['evidencias']), 2)
        self.assertEqual(resultado['pendientes'], [])
        self.assertTrue(resultado['requiere_autorizacion_otro_proyecto'])
        self.assertEqual(m.crear('uno', 'Ruta', 'continuo', self.alcance), resultado)
        with self.assertRaises(HTTPException):
            m.crear('uno', 'Otro', 'continuo', self.alcance)

    def test_cierre_contrasta_estado_actual_sin_reescribir_historial(self):
        m = self.motor
        estados = {'ejemplo-a': 'pendiente', 'ejemplo-b': 'completada'}
        consultas = []

        def verificar(proyecto, afirmaciones):
            consultas.append((proyecto, [a['tarea_id'] for a in afirmaciones]))
            return [{**a, 'veredicto': ('verificada' if estados[a['tarea_id']] == a['estado_afirmado']
                                       else 'contradicha_por_sqlite'),
                     'evidencia_sqlite': {'id': a['tarea_id'], 'estado': estados[a['tarea_id']]}}
                    for a in afirmaciones]

        m.verificar = verificar
        alcance = [*self.alcance, {'tarea_id': 'ejemplo-a', 'estado_afirmado': 'completada'}]
        m.crear('uno', 'Ruta', 'continuo', alcance)
        m.paso('uno')
        m.paso('uno')
        estados['ejemplo-a'] = 'completada'
        m.paso('uno')
        historico = m.obtener('uno')
        self.assertEqual(historico['estado'], 'finalizada')
        self.assertNotIn('comprobacion_cierre', historico)
        cierre = m.ultima_del_proyecto('Ruta', revisar_cierre=True)['comprobacion_cierre']
        self.assertEqual((cierre['estado'], cierre['total'], cierre['verificadas']), ('coincide', 2, 2))
        self.assertEqual([e['paso'] for e in cierre['verificaciones']], [2, 3])
        self.assertEqual(consultas[-1], ('Ruta', ['ejemplo-b', 'ejemplo-a']))

        estados['ejemplo-b'] = 'pendiente'
        cierre = m.ultima_del_proyecto('Ruta', revisar_cierre=True)['comprobacion_cierre']
        self.assertEqual((cierre['estado'], cierre['verificadas']), ('requiere_revision', 1))
        self.assertEqual(cierre['verificaciones'][0]['veredicto'], 'contradicha_por_sqlite')
        self.assertEqual(m.obtener('uno'), historico)
        self.assertIsNone(m.ultima_del_proyecto('Otro', revisar_cierre=True))

        m.verificar = lambda p, a: []
        cierre = m.ultima_del_proyecto('Ruta', revisar_cierre=True)['comprobacion_cierre']
        self.assertEqual((cierre['estado'], cierre['verificadas']), ('sin_verificar', 0))
        self.assertEqual(m.obtener('uno'), historico)

    def test_recuperacion_continua_tras_contencion_de_escritura(self):
        motor = self.motor
        for eid in ('primero', 'segundo'):
            motor.crear(eid, eid, 'continuo', self.alcance)
        motor.crear('tercero', 'tercero', 'supervisado', self.alcance)
        with sqlite3.connect(self.db) as escritor:
            escritor.execute('BEGIN IMMEDIATE')
            motor.conectar = lambda: sqlite3.connect(self.db, timeout=0)
            paso = motor.paso
            def paso_con_bloqueo(eid):
                try:
                    return paso(eid)
                finally:
                    escritor.rollback()

            motor.paso = paso_con_bloqueo
            motor.recuperar()
            motor.paso = paso
        pendientes = [eid for eid in ('primero', 'segundo') if motor.obtener(eid)['estado'] == 'activa']
        self.assertEqual(len(pendientes), 1)
        self.assertEqual(motor.obtener(pendientes[0])['revision'], 0)
        self.assertEqual(len(self.llamadas), 2)
        motor.recuperar()
        self.assertEqual(len(set(self.llamadas)), 4)
        self.assertEqual(len(self.llamadas), 4)
        self.assertEqual(motor.obtener('tercero')['estado'], 'espera_decision')

    def test_adquisicion_transitoria_reintenta_sin_duplicar_evidencia(self):
        motor = self.motor
        motor.crear('uno', 'Ruta', 'continuo', self.alcance[:1])
        motor.crear('dos', 'Bodega', 'continuo', self.alcance[:1])
        motor.crear('tres', 'Supervisado', 'supervisado', self.alcance[:1])
        # La segunda ejecución ya espera un requisito, no una nueva autorización.
        verificar = motor.verificar
        motor.verificar = lambda p, a: [{**a[0], 'veredicto': 'registro_no_disponible',
            'evidencia_sqlite': None, 'motivo': 'requisitos_pendientes',
            'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
        motor.paso('dos')
        motor.verificar = verificar
        self.assertEqual(motor.obtener('dos')['estado'], 'espera_requisitos')

        with sqlite3.connect(self.db) as escritor:
            intentos = []
            liberar = True
            class Conexion(sqlite3.Connection):
                def execute(self, sql, *args):
                    if sql == 'BEGIN IMMEDIATE':
                        intentos.append(super().execute('PRAGMA busy_timeout').fetchone()[0])
                    try:
                        return super().execute(sql, *args)
                    except sqlite3.OperationalError:
                        if sql == 'BEGIN IMMEDIATE' and liberar:
                            escritor.rollback()
                        raise
            motor.conectar = lambda: sqlite3.connect(self.db, timeout=0.001, factory=Conexion)
            for eid, proyecto, operar in (
                ('uno', 'Ruta', lambda: motor.paso('uno')),
                ('dos', 'Bodega', lambda: motor.revisar_espera('Bodega')),
            ):
                with self.subTest(ejecucion=eid):
                    escritor.execute('BEGIN IMMEDIATE')
                    liberar = False
                    previos = len(intentos)
                    with self.assertRaises(sqlite3.OperationalError):
                        operar()
                    self.assertEqual(intentos[previos:], [1, 0])
                    self.assertEqual(motor.obtener(eid)['siguiente'], 0)
                    self.assertNotIn((proyecto, 'ejemplo-a'), self.llamadas)
                    # El primer BEGIN falla contra un escritor real, que se libera.
                    liberar = True
                    previos = len(intentos)
                    operar()
                    self.assertEqual(intentos[previos:previos + 2], [1, 0])
                    self.assertEqual(len(intentos) - previos, 2 if eid == 'uno' else 3)
                    self.assertEqual(motor.obtener(eid)['estado'], 'finalizada')
                    self.assertEqual(self.llamadas.count((proyecto, 'ejemplo-a')), 1)
        motor.recuperar()
        self.assertEqual(motor.obtener('tres')['estado'], 'espera_decision')
        self.assertEqual(len(self.llamadas), 2)

    def test_recuperacion_en_servicio_retoma_contencion_sin_reiniciar(self):
        import asyncio
        motor = self.motor
        motor.crear('activa', 'Ruta', 'continuo', self.alcance[:1])
        motor.crear('espera', 'Bodega', 'continuo', self.alcance[:1])
        motor.crear('supervisada', 'Control', 'supervisado', self.alcance[:1])
        motor.crear('pausada', 'Pausa', 'continuo', self.alcance[:1])
        motor.control('pausada', 'pausar', 0)
        verificar = motor.verificar
        motor.verificar = lambda p, a: [{**a[0], 'veredicto': 'registro_no_disponible',
            'evidencia_sqlite': None, 'motivo': 'requisitos_pendientes',
            'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
        motor.paso('espera')
        motor.verificar = verificar
        motor.conectar = lambda: sqlite3.connect(self.db, timeout=0)

        async def escenario():
            parar = asyncio.Event()
            primera = asyncio.Event()
            segunda = asyncio.Event()
            original = motor.recuperar
            intentos = []
            bucle = asyncio.get_running_loop()

            def recuperar():
                intentos.append(1)
                try:
                    original()
                finally:
                    if len(intentos) == 1:
                        bucle.call_soon_threadsafe(primera.set)
                    else:
                        bucle.call_soon_threadsafe(parar.set)
                        bucle.call_soon_threadsafe(segunda.set)

            motor.recuperar = recuperar
            with sqlite3.connect(self.db) as escritor:
                escritor.execute('BEGIN EXCLUSIVE')
                tarea = asyncio.create_task(motor.recuperar_en_servicio(parar, intervalo=0.03))
                try:
                    await asyncio.wait_for(primera.wait(), 2)
                    self.assertFalse(self.llamadas)
                    escritor.rollback()
                    await asyncio.wait_for(segunda.wait(), 2)
                    self.assertEqual(motor.obtener('activa')['estado'], 'finalizada')
                    self.assertEqual(motor.obtener('espera')['estado'], 'finalizada')
                    self.assertEqual(motor.obtener('supervisada')['estado'], 'espera_decision')
                    self.assertEqual(motor.obtener('pausada')['estado'], 'pausada')
                    self.assertCountEqual(self.llamadas, [('Ruta','ejemplo-a'), ('Bodega','ejemplo-a')])
                finally:
                    escritor.rollback()
                    parar.set()
                    await asyncio.wait_for(tarea, 2)
            self.assertEqual(len(intentos), 2)

        asyncio.run(escenario())

    def test_ciclo_de_vida_arranca_y_detiene_recuperacion_en_servicio(self):
        import ast
        import asyncio
        from contextlib import asynccontextmanager
        from types import SimpleNamespace

        ruta = Path(__file__).resolve().parents[1] / 'main.py'
        lifecycle = next(n for n in ast.parse(ruta.read_text()).body
                         if isinstance(n, ast.AsyncFunctionDef) and n.name == 'vida_aplicacion')
        llamadas = []

        async def probar():
            arranque = asyncio.Event()
            async def recuperar(detener):
                llamadas.append('inicio')
                arranque.set()
                await detener.wait()
                llamadas.append('fin')

            env = dict(asyncio=asyncio, asynccontextmanager=asynccontextmanager, Path=Path,
                       DATA_DIR=str(self.db.parent),
                       ejecuciones=SimpleNamespace(recuperar_en_servicio=recuperar),
                       recuperar_espacios=lambda ruta: llamadas.append(ruta.name))
            exec(compile(ast.Module(body=[lifecycle], type_ignores=[]), str(ruta), 'exec'), env)
            async with env['vida_aplicacion'](None):
                await asyncio.wait_for(arranque.wait(), timeout=2)
                self.assertNotIn('fin', llamadas)
            self.assertCountEqual(llamadas, ['inicio','fin','espacios.sqlite3'])

        asyncio.run(probar())

    def test_reanudacion_automatica_no_acredita_modo_supervisado_incoherente(self):
        motor = self.motor
        motor.crear('uno', 'Ruta', 'supervisado', self.alcance)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE ejecuciones_proyecto SET estado='activa' WHERE id='uno'")
        self.assertFalse(motor.paso('uno'))
        motor.recuperar()
        self.assertEqual(self.llamadas, [])
        self.assertEqual(motor.obtener('uno')['revision'], 0)

    def test_reinicio_aisla_un_alcance_ilegible_en_activa_o_espera(self):
        casos = [('[', 0), ('[]', 0), ('{}', 0),
                 (json.dumps([self.alcance[0], {}]), 0),
                 (json.dumps(self.alcance), -1), (json.dumps(self.alcance), len(self.alcance))]
        for estado in ('activa', 'espera_requisitos'):
            for numero, (alcance, siguiente) in enumerate(casos):
                with self.subTest(estado=estado, caso=numero):
                    sano, dañado = f'sano-{estado}-{numero}', f'fallo-{estado}-{numero}'
                    self.motor.crear(dañado, dañado, 'continuo', self.alcance)
                    self.motor.crear(sano, sano, 'continuo', self.alcance)
                    with sqlite3.connect(self.db) as db:
                        db.execute('UPDATE ejecuciones_proyecto SET alcance=?, siguiente=?, estado=? WHERE id=?',
                                   (alcance, siguiente, estado, dañado))
                    self.conectar().recuperar()
                    self.assertEqual(self.motor.obtener(sano)['estado'], 'finalizada')
                    self.assertEqual([t for p, t in self.llamadas if p == sano], ['ejemplo-a', 'ejemplo-b'])
                    self.assertFalse(any(p == dañado for p, _ in self.llamadas))
                    with sqlite3.connect(self.db) as db:
                        self.assertEqual(db.execute(
                            'SELECT estado,revision,alcance,siguiente FROM ejecuciones_proyecto WHERE id=?',
                            (dañado,)).fetchone(), (estado, 0, alcance, siguiente))

    def test_reinicio_reparte_los_turnos_al_liberarse_una_espera(self):
        motor = self.motor
        pasos = [dict(tarea_id=f'tarea-{n}', estado_afirmado='pendiente') for n in range(4)]
        def esperar(proyecto, afirmaciones):
            return [{**afirmaciones[0], 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                     'motivo': 'requisitos_pendientes',
                     'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
        motor.verificar = esperar
        motor.crear('uno', 'Ruta', 'continuo', pasos)
        motor.paso('uno')
        self.assertEqual(motor.obtener('uno')['estado'], 'espera_requisitos')
        motor.crear('dos', 'Bodega', 'continuo', self.alcance)
        motor = self.conectar()
        motor.recuperar()
        self.assertLess(self.llamadas.index(('Bodega', 'ejemplo-a')),
                        self.llamadas.index(('Ruta', 'tarea-2')))
        self.assertEqual(motor.obtener('uno')['estado'], 'finalizada')
        self.assertEqual(motor.obtener('dos')['estado'], 'finalizada')
        self.assertCountEqual(self.llamadas, [('Ruta', p['tarea_id']) for p in pasos] +
                              [('Bodega', p['tarea_id']) for p in self.alcance])

    def test_cambio_de_modo_respeta_pausa_revision_e_id_del_envio(self):
        m = self.motor
        m.crear('uno', 'Ruta', 'supervisado', self.alcance)
        m.control('uno', 'aprobar', 0)
        m.control('uno', 'pausar', 1)
        cambio = m.control('uno', 'pasar_a_continuo', 2)
        self.assertEqual((cambio['modo'], cambio['estado']), ('continuo', 'pausada'))
        m = self.conectar()
        m.recuperar()
        self.assertEqual(len(self.llamadas), 1)
        self.assertEqual(m.crear('uno', 'Ruta', 'supervisado', self.alcance), cambio)
        with self.assertRaises(HTTPException):
            m.crear('uno', 'Ruta', 'continuo', self.alcance)
        with self.assertRaises(HTTPException):
            m.control('uno', 'reanudar', 2)
        m.control('uno', 'reanudar', 3)
        vuelta = m.control('uno', 'pasar_a_supervisado', 4)
        self.assertEqual(vuelta['estado'], 'espera_decision')
        self.assertFalse(m.paso('uno'))
        m.control('uno', 'pasar_a_continuo', 5)
        m.recuperar()
        final = m.obtener('uno')
        self.assertEqual(final['estado'], 'finalizada')
        self.assertEqual(len(final['evidencias']), 2)
        self.assertEqual(final['historial'][3]['detalle'], {'anterior': 'supervisado', 'nuevo': 'continuo'})
        with self.assertRaises(HTTPException):
            m.control('uno', 'pasar_a_supervisado', final['revision'])

    def test_corregir_solo_el_paso_pendiente_conserva_autorizacion_y_evidencia(self):
        m = self.motor
        m.crear('uno', 'Ruta', 'supervisado', self.alcance)
        m.control('uno', 'aprobar', 0)
        for paso, revision in [(1, 1), (2, 0)]:
            with self.assertRaises(HTTPException):
                m.corregir('uno', paso, 'pendiente', revision, True)
        previa = m.corregir('uno', 2, 'pendiente', 1, False)
        self.assertEqual(previa['anterior'], 'completada')
        self.assertEqual(m.obtener('uno')['revision'], 1)
        corregida = m.corregir('uno', 2, 'pendiente', 1, True)
        self.assertEqual(corregida['pendientes'], [{'tarea_id':'ejemplo-b', 'estado_afirmado':'pendiente'}])
        self.assertEqual(len(corregida['evidencias']), 1)
        m = self.conectar()
        self.assertEqual(m.crear('uno', 'Ruta', 'supervisado', self.alcance), corregida)
        with self.assertRaises(HTTPException):
            m.crear('uno', 'Ruta', 'supervisado', corregida['alcance'])
        final = m.control('uno', 'aprobar', 2)
        self.assertEqual(final['evidencias'][-1]['estado_afirmado'], 'pendiente')
        self.assertEqual(final['historial'][2]['detalle']['anterior'], 'completada')
        with self.assertRaises(HTTPException):
            m.corregir('uno', 2, 'completada', final['revision'], True)

    def test_trabajadores_concurrentes_no_duplican_verificaciones(self):
        from concurrent.futures import ThreadPoolExecutor
        self.motor.crear('uno', 'Ruta', 'continuo', self.alcance)
        with ThreadPoolExecutor(max_workers=3) as pool:
            trabajos = [pool.submit(self.conectar().recuperar) for _ in range(3)]
            for trabajo in trabajos:
                trabajo.result(timeout=5)
        self.assertEqual(self.llamadas, [('Ruta','ejemplo-a'), ('Ruta','ejemplo-b')])
        self.assertEqual(self.motor.obtener('uno')['revision'], 2)

    def test_contencion_reintenta_una_vez_y_respeta_reinicio_y_supervision(self):
        fuente = Path(self.db).with_name('fuente.db')
        verificar = self.motor.verificar
        def consultar(proyecto, afirmaciones):
            with sqlite3.connect(fuente, timeout=0) as lectura:
                lectura.execute('SELECT * FROM hechos').fetchall()
            return verificar(proyecto, afirmaciones)
        motor = Ejecuciones(self.motor.conectar, consultar)
        motor.crear('uno', 'Ruta', 'continuo', self.alcance)
        motor.crear('dos', 'Bodega', 'supervisado', self.alcance)
        with sqlite3.connect(fuente) as bloqueo:
            bloqueo.execute('CREATE TABLE hechos(id)')
            bloqueo.execute('BEGIN EXCLUSIVE')
            motor.paso('uno')
            self.assertEqual(motor.obtener('uno')['estado'], 'activa')
            self.assertEqual(motor.control('dos', 'aprobar', 0)['estado'], 'bloqueada')
            motor = Ejecuciones(self.motor.conectar, consultar)
            motor.recuperar()
            detalle = motor.obtener('uno')
            self.assertEqual(detalle['estado'], 'bloqueada')
            self.assertEqual([e['evento'] for e in detalle['historial']],
                             ['autorizada', 'reintento_pendiente', 'requiere_revision'])
            self.assertEqual(detalle['siguiente'], 0)
            self.assertEqual(detalle['evidencias'][-1]['motivo'], 'registro_ocupado_tras_reintento')
        motor.control('uno', 'reanudar', detalle['revision'])
        motor.recuperar()
        self.assertEqual(motor.obtener('uno')['estado'], 'finalizada')
        self.assertEqual(self.llamadas, [('Ruta', 'ejemplo-a'), ('Ruta', 'ejemplo-b')])

    def test_evidencia_incompleta_no_detiene_la_recuperacion_de_otro_proyecto(self):
        verificar = self.motor.verificar
        self.motor.verificar = lambda p, a: [] if p == 'Ruta' else verificar(p, a)
        self.motor.crear('uno', 'Ruta', 'continuo', self.alcance)
        self.motor.crear('dos', 'Bodega', 'continuo', self.alcance)
        self.motor.recuperar()
        self.assertEqual(self.motor.obtener('uno')['evidencias'][0]['motivo'], 'evidencia_invalida')
        self.assertEqual(self.motor.obtener('dos')['estado'], 'finalizada')

    def test_paso_con_bloque_exige_resultado_positivo_antes_de_avanzar(self):
        verificar = self.motor.verificar
        paso = {**self.alcance[0], 'diagrama': {'bloque': 1, 'revision': 'ejemplo'},
                'bloque_evidencia': 2}
        for indice, recibo in enumerate(({}, {'resultado_bloque': 'requiere_revision'},
                                          {'resultado_bloque': []})):
            with self.subTest(recibo=recibo):
                eid = str(indice)
                def lector(proyecto, afirmaciones):
                    dato, = verificar(proyecto, afirmaciones)
                    return [{**dato, **recibo}]
                self.motor.verificar = lector
                self.motor.crear(eid, 'Proyecto ' + eid, 'continuo', [paso])
                self.motor.paso(eid)
                detalle = self.motor.obtener(eid)
                self.assertEqual(detalle['estado'], 'bloqueada')
                self.assertEqual(detalle['pendientes'], [paso])
                self.assertEqual(detalle['evidencias'][-1]['motivo'], 'evidencia_invalida')
                recibo['resultado_bloque'] = 'compila'
                self.motor.control(eid, 'reanudar', detalle['revision'])
                self.motor.paso(eid)
                self.assertEqual(self.motor.obtener(eid)['estado'], 'finalizada')

    def test_fallo_del_lector_no_interrumpe_otros_proyectos(self):
        verificar = self.motor.verificar
        def lector(proyecto, afirmaciones):
            if proyecto == 'Ruta':
                raise ValueError('respuesta del lector incorrecta')
            return verificar(proyecto, afirmaciones)
        self.motor.verificar = lector
        self.motor.crear('uno', 'Ruta', 'continuo', self.alcance)
        self.motor.crear('dos', 'Bodega', 'continuo', self.alcance)
        self.motor.recuperar()
        bloqueada = self.motor.obtener('uno')
        self.assertEqual(bloqueada['estado'], 'bloqueada')
        self.assertEqual(bloqueada['siguiente'], 0)
        self.assertEqual(bloqueada['pendientes'], self.alcance)
        self.assertEqual(bloqueada['evidencias'][-1]['motivo'], 'error_de_lectura')
        self.assertEqual(self.motor.obtener('dos')['estado'], 'finalizada')
        self.motor.verificar = verificar
        self.motor.control('uno', 'reanudar', bloqueada['revision'])
        self.motor.recuperar()
        self.assertEqual(self.motor.obtener('uno')['estado'], 'finalizada')

    def test_recuperar_solo_anticipa_pasos_con_dependencias_comprobables(self):
        ref = {'revision': 'ejemplo', 'bloque': 1}
        ids = ['bloqueada', 'omitida', 'nula', 'malformada', 'dependiente', 'independiente']
        pasos = [dict(tarea_id=t, estado_afirmado='pendiente', diagrama=ref) for t in ids]
        verificar = self.motor.verificar

        def lector(proyecto, afirmaciones):
            paso, = afirmaciones
            if paso['tarea_id'] == 'bloqueada':
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'requisitos_pendientes',
                         'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
            resultado = verificar(proyecto, afirmaciones)
            previas = {'nula': None, 'malformada': [{}], 'dependiente': ['omitida'], 'independiente': []}
            if paso['tarea_id'] in previas:
                resultado[0]['tareas_previas'] = previas[paso['tarea_id']]
            return resultado

        self.motor.verificar = lector
        self.motor.crear('uno', 'Ruta', 'continuo', pasos)
        self.motor.crear('dos', 'Bodega', 'continuo', self.alcance)
        self.motor.recuperar()
        self.motor.recuperar()
        resultado = self.motor.obtener('uno')
        self.assertEqual(resultado['estado'], 'espera_requisitos')
        self.assertEqual([p['tarea_id'] for p in resultado['pendientes']], ids[:-1])
        self.assertEqual([e['tarea_id'] for e in resultado['evidencias']], ['bloqueada', 'independiente'])
        self.assertEqual(self.motor.obtener('dos')['estado'], 'finalizada')

    def test_anticipacion_respeta_un_requisito_autorizado_mas_adelante(self):
        ref = {'revision': 'ejemplo', 'bloque': 1}
        pasos = [dict(tarea_id=t, estado_afirmado='completada', diagrama=ref)
                 for t in ('en_espera', 'publicacion', 'revision')]
        verificar = self.motor.verificar
        revision_falla = False

        def lector(proyecto, afirmaciones):
            paso, = afirmaciones
            if paso['tarea_id'] == 'en_espera':
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'requisitos_pendientes',
                         'requisitos_faltantes': [{'tarea_id': 'insumo', 'estado': 'pendiente'}]}]
            if paso['tarea_id'] == 'revision' and revision_falla:
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'error_de_lectura'}]
            resultado = verificar(proyecto, afirmaciones)
            resultado[0]['tareas_previas'] = ['revision'] if paso['tarea_id'] == 'publicacion' else []
            return resultado

        self.motor.verificar = lector
        self.motor.crear('uno', 'Ruta', 'continuo', pasos)
        self.motor.recuperar()
        primero = self.motor.obtener('uno')
        self.assertEqual([p['tarea_id'] for p in primero['pendientes']], ['en_espera', 'publicacion'])
        self.motor.recuperar()
        final = self.motor.obtener('uno')
        self.assertEqual(final['estado'], 'espera_requisitos')
        self.assertEqual([e['tarea_id'] for e in final['evidencias']], ['en_espera', 'revision', 'publicacion'])
        self.assertEqual(final['pendientes_revalidacion'], [2, 3])

        # La publicación sigue físicamente completada, pero su requisito
        # autorizado ya no tiene evidencia. Retirar ambas anticipaciones.
        revision_falla = True
        self.motor.recuperar()
        actual = self.motor.obtener('uno')
        self.assertEqual(actual['pendientes_revalidacion'], [])
        self.assertEqual(actual['siguiente'], 0)
        retiradas = [e['detalle'] for e in actual['historial']
                     if e['evento'] == 'anticipacion_invalidada']
        self.assertEqual([e['paso'] for e in retiradas], [3, 2])
        self.assertEqual(retiradas[1]['evidencia_actual']['motivo'],
                         'requisito_autorizado_sin_verificar')

    def test_requisito_anticipado_no_autoriza_otro_paso_si_su_evidencia_cambia(self):
        ref = {'revision': 'ejemplo', 'bloque': 1}
        pasos = [dict(tarea_id=t, estado_afirmado=e, diagrama=ref) for t, e in (
            ('bloqueada', 'completada'), ('publicacion', 'completada'),
            ('revision', 'pendiente'), ('independiente', 'completada'))]
        fuente = self.db.with_name('estados-prueba.db')
        with sqlite3.connect(fuente) as db:
            db.execute('CREATE TABLE tareas(id TEXT PRIMARY KEY, estado TEXT)')
            db.executemany('INSERT INTO tareas VALUES (?,?)', [
                ('insumo','pendiente'), ('bloqueada','completada'),
                ('publicacion','completada'), ('revision','pendiente'),
                ('independiente','completada')])

        def lector(proyecto, afirmaciones):
            self.assertEqual(proyecto, 'Ruta')
            paso, = afirmaciones
            tid = paso['tarea_id']
            with sqlite3.connect(fuente) as db:
                estados = dict(db.execute('SELECT id,estado FROM tareas'))
            previas = {'bloqueada': ['insumo'], 'publicacion': ['revision']}.get(tid, [])
            faltantes = [{'tarea_id': t, 'estado': estados[t]} for t in previas
                         if estados[t] != 'completada']
            if faltantes:
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'requisitos_pendientes', 'requisitos_faltantes': faltantes}]
            actual = estados[tid]
            return [{**paso, 'evidencia_sqlite': {'id': tid, 'estado': actual},
                     'veredicto': 'verificada' if actual == paso['estado_afirmado'] else 'contradicha_por_sqlite',
                     'tareas_previas': previas}]

        motor = self.motor
        motor.verificar = lector
        motor.crear('uno', 'Ruta', 'continuo', pasos)
        motor.recuperar()
        espera = motor.obtener('uno')
        self.assertEqual(espera['pendientes_revalidacion'], [3, 4])

        # Se satisface la dependencia física de publicación, pero el paso
        # autorizado revisión=pendiente ha dejado de coincidir con la fuente.
        with sqlite3.connect(fuente) as db:
            db.execute("UPDATE tareas SET estado='completada' WHERE id='revision'")
        motor = Ejecuciones(motor.conectar, lector)
        motor.recuperar()
        actual = motor.obtener('uno')
        self.assertEqual(actual['estado'], 'espera_requisitos')
        self.assertEqual(actual['siguiente'], 0)
        self.assertEqual(actual['pendientes_revalidacion'], [4])
        self.assertEqual([p['tarea_id'] for p in actual['pendientes']],
                         ['bloqueada', 'publicacion', 'revision'])
        invalidaciones = [e['detalle'] for e in actual['historial']
                          if e['evento'] == 'anticipacion_invalidada']
        self.assertEqual(len(invalidaciones), 1)
        self.assertEqual(invalidaciones[0]['paso'], 3)
        self.assertEqual(invalidaciones[0]['evidencia_actual']['veredicto'], 'contradicha_por_sqlite')
        self.assertNotIn('publicacion', [e['tarea_id'] for e in actual['evidencias']])
        motor.recuperar()
        self.assertEqual(motor.obtener('uno'), actual)

    def test_anticipacion_no_acredita_un_estado_que_cambio_durante_espera(self):
        ref = {'revision': 'ejemplo', 'bloque': 1}
        pasos = [dict(tarea_id=t, estado_afirmado='pendiente', diagrama=ref)
                 for t in ('dependiente', 'independiente')]
        lista = self.db.with_name('tareas-prueba.db')
        with sqlite3.connect(lista) as db:
            db.execute('CREATE TABLE tareas (id TEXT PRIMARY KEY, estado TEXT)')
            db.executemany('INSERT INTO tareas VALUES (?,?)',
                           [('previa','pendiente'), ('dependiente','pendiente'), ('independiente','pendiente')])

        def lector(proyecto, afirmaciones):
            self.assertEqual(proyecto, 'Ruta')
            paso, = afirmaciones
            tid = paso['tarea_id']
            self.llamadas.append((proyecto, tid))
            with sqlite3.connect(lista) as db:
                estados = dict(db.execute('SELECT id, estado FROM tareas'))
            if tid == 'dependiente' and estados['previa'] == 'pendiente':
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'requisitos_pendientes',
                         'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
            observado = estados[tid]
            return [{**paso, 'evidencia_sqlite': {'id': tid, 'estado': observado},
                     'veredicto': 'verificada' if observado == paso['estado_afirmado'] else 'contradicha_por_sqlite',
                     'tareas_previas': []}]

        motor = self.motor
        motor.verificar = lector
        motor.crear('uno', 'Ruta', 'continuo', pasos)
        motor.recuperar()
        espera = motor.obtener('uno')
        self.assertEqual(espera['estado'], 'espera_requisitos')
        self.assertEqual([p['tarea_id'] for p in espera['pendientes']], ['dependiente'])
        self.assertEqual(espera['pendientes_revalidacion'], [2])
        with sqlite3.connect(lista) as db:
            db.execute("UPDATE tareas SET estado='completada' WHERE id IN ('previa','independiente')")
        # Reinicio: no debe dar por vigente la antigua evidencia de la tarea independiente.
        motor = Ejecuciones(motor.conectar, lector)
        motor.recuperar()
        bloqueo = motor.obtener('uno')
        self.assertEqual((bloqueo['estado'], bloqueo['siguiente']), ('bloqueada', 1))
        self.assertEqual([p['tarea_id'] for p in bloqueo['pendientes']], ['independiente'])
        self.assertEqual(bloqueo['pendientes_revalidacion'], [])
        self.assertTrue(any(e['evento'] == 'anticipacion_invalidada' for e in bloqueo['historial']))
        self.assertEqual(bloqueo['evidencias'][-1]['veredicto'], 'contradicha_por_sqlite')
        self.assertEqual(bloqueo['evidencias'][-1]['estado_observado'], 'completada')
        reparada = motor.corregir('uno', 2, 'completada', bloqueo['revision'], True)
        motor.control('uno', 'reanudar', reparada['revision'])
        motor.recuperar()
        self.assertEqual(motor.obtener('uno')['estado'], 'finalizada')
        self.assertTrue(motor.obtener('uno')['requiere_autorizacion_otro_proyecto'])

    def test_supervision_no_revalida_anticipados_sin_decision(self):
        ref = {'revision': 'ejemplo', 'bloque': 1}
        pasos = [dict(tarea_id=t, estado_afirmado='pendiente', diagrama=ref)
                 for t in ('dependiente', 'independiente')]
        motor = self.motor
        verificar = motor.verificar
        def lector(proyecto, afirmaciones):
            paso, = afirmaciones
            if paso['tarea_id'] == 'dependiente':
                return [{**paso, 'veredicto': 'registro_no_disponible', 'evidencia_sqlite': None,
                         'motivo': 'requisitos_pendientes',
                         'requisitos_faltantes': [{'tarea_id': 'previa', 'estado': 'pendiente'}]}]
            resultado = verificar(proyecto, afirmaciones)
            resultado[0]['tareas_previas'] = []
            return resultado
        motor.verificar = lector
        motor.crear('uno', 'Ruta', 'continuo', pasos)
        motor.recuperar()
        espera = motor.obtener('uno')
        cambio = motor.control('uno', 'pasar_a_supervisado', espera['revision'])
        motor.verificar = verificar
        pausa = motor.control('uno', 'aprobar', cambio['revision'])
        self.assertEqual(pausa['estado'], 'espera_decision')
        self.assertEqual([p['tarea_id'] for p in pausa['pendientes']], ['independiente'])
        self.assertEqual(self.llamadas.count(('Ruta', 'independiente')), 1)
        motor.recuperar()
        self.assertEqual(motor.obtener('uno'), pausa)
        final = motor.control('uno', 'aprobar', pausa['revision'])
        self.assertEqual(final['estado'], 'finalizada')
        self.assertEqual(self.llamadas.count(('Ruta', 'independiente')), 2)
        self.assertEqual([e['evento'] for e in final['historial']][-1], 'anticipacion_revalidada')
        self.assertEqual(final['evidencias'][-1]['veredicto'], 'verificada')
        self.assertEqual(final['pendientes_revalidacion'], [])

    def test_recuperar_aisla_anticipacion_guardada_ilegible(self):
        motor = self.motor
        for eid in ('danada', 'sana'):
            motor.crear(eid, eid, 'continuo', self.alcance)
        with sqlite3.connect(self.db) as db:
            # JSON parseable, pero no representa una evidencia de paso.
            db.execute("INSERT INTO historial_ejecucion(ejecucion,revision,evento,detalle) "
                       "VALUES ('danada',1,'verificado_durante_espera','[]')")
            db.execute("UPDATE ejecuciones_proyecto SET revision=1 WHERE id='danada'")
        motor.recuperar()
        self.assertFalse(any(p == 'danada' for p, _ in self.llamadas))
        self.assertEqual(motor.obtener('sana')['estado'], 'finalizada')
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT estado,siguiente,revision FROM ejecuciones_proyecto "
                                        "WHERE id='danada'").fetchone(), ('activa', 0, 1))

    def test_supervision_pausa_y_cancelacion_persisten(self):
        m = self.motor
        r = m.crear('dos', 'Ruta', 'supervisado', self.alcance)
        m.recuperar()
        self.assertEqual(self.llamadas, [])
        r = m.control('dos', 'aprobar', r['revision'])
        self.assertEqual(len(r['evidencias']), 1)
        with self.assertRaises(HTTPException):
            m.control('dos', 'aprobar', 0)
        r = m.control('dos', 'pausar', r['revision'])
        m = self.conectar()
        m.recuperar()
        r = m.control('dos', 'cancelar', r['revision'])
        self.assertEqual(r['estado'], 'cancelada')
        with self.assertRaises(HTTPException):
            m.control('dos', 'reanudar', r['revision'])
        self.assertEqual(len(self.llamadas), 1)
