"""Seguimiento explícito de tareas, con historial persistente y sin proveedor."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from ejecucion_proyecto import Ejecuciones


class EsperaFinalizacion(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(tmp) / 'agente.db'
        self.estados = {'a': 'pendiente', 'b': 'completada'}
        self.lecturas = []
        self.alcance = [{'tarea_id': t, 'estado_afirmado': 'completada'} for t in self.estados]
        self.motor = self.conectar()

    def conectar(self):
        return Ejecuciones(lambda: sqlite3.connect(self.db), self.verificar)

    def verificar(self, proyecto, pasos):
        resultados = []
        for paso in pasos:
            tarea = paso['tarea_id']
            self.lecturas.append((proyecto, tarea))
            estado = self.estados.get(tarea)
            if estado is None:
                resultados.append({**paso, 'veredicto': 'sin_registro_en_proyecto',
                                   'evidencia_sqlite': None})
            else:
                coincide = estado == paso['estado_afirmado']
                resultados.append({**paso, 'veredicto': 'verificada' if coincide else 'contradicha_por_sqlite',
                                   'evidencia_sqlite': {'id': tarea, 'estado': estado}})
        return resultados

    def esperar(self):
        inicial = self.motor.crear('uno', 'Ruta', 'hasta_completar', self.alcance)
        self.assertEqual(inicial['modo'], 'continuo')
        self.assertIs(inicial['esperar_finalizacion'], True)
        self.motor.continuar('uno')
        espera = self.motor.obtener('uno')
        self.assertEqual((espera['estado'], espera['siguiente']), ('espera_requisitos', 0))
        self.assertEqual(espera['historial'][-1]['evento'], 'esperando_finalizacion')
        self.assertEqual(espera['evidencias'][-1]['motivo'], 'tarea_pendiente')
        self.assertEqual(espera['evidencias'][-1]['veredicto'], 'contradicha_por_sqlite')
        return espera

    def test_reinicio_sin_duplicados_y_cierre_cuando_se_completa(self):
        espera = self.esperar()
        nuevo = self.conectar()
        nuevo.recuperar()
        nuevo.recuperar()
        self.assertEqual(nuevo.obtener('uno'), espera)
        self.assertEqual(self.estados['a'], 'pendiente')
        self.estados['a'] = 'completada'
        nuevo.recuperar()
        fin = nuevo.obtener('uno')
        self.assertEqual((fin['estado'], fin['siguiente'], fin['pendientes']), ('finalizada', 2, []))
        self.assertEqual([e['tarea_id'] for e in fin['evidencias'] if e['veredicto'] == 'verificada'],
                         ['a', 'b'])
        lecturas = self.lecturas.copy()
        nuevo.recuperar()
        self.assertEqual(self.lecturas, lecturas)
        self.assertEqual(nuevo.obtener('uno'), fin)

    def test_una_nueva_espera_pertenece_al_paso_siguiente(self):
        self.estados['b'] = 'pendiente'
        self.esperar()
        self.estados['a'] = 'completada'
        self.motor.recuperar()
        actual = self.motor.obtener('uno')
        self.assertEqual((actual['estado'], actual['siguiente']), ('espera_requisitos', 1))
        self.assertEqual(actual['evidencias'][-1]['tarea_id'], 'b')
        self.assertEqual(actual['pendientes'], self.alcance[1:])
        self.motor.recuperar()
        self.assertEqual(self.motor.obtener('uno'), actual)

    def test_no_cierra_si_reabren_la_primera_tarea_mientras_espera_la_segunda(self):
        self.estados.update(a='completada', b='pendiente')
        m = self.motor
        m.crear('uno', 'Ruta', 'hasta_completar', self.alcance)
        m.continuar('uno')
        self.assertEqual(m.obtener('uno')['siguiente'], 1)
        self.estados.update(a='pendiente', b='completada')
        nuevo = self.conectar()
        nuevo.recuperar()
        espera = nuevo.obtener('uno')
        self.assertEqual(espera['estado'], 'espera_requisitos')
        self.assertEqual(espera['pendientes'][0]['tarea_id'], 'a')
        self.assertEqual(espera['evidencias'][-1]['motivo'], 'tarea_pendiente')
        self.estados['a'] = 'completada'
        nuevo.recuperar()
        self.assertEqual(nuevo.obtener('uno')['estado'], 'finalizada')

    def test_reenvio_no_concede_ni_quita_la_espera(self):
        m = self.motor
        espera = self.esperar()
        self.assertEqual(m.crear('uno', 'Ruta', 'hasta_completar', self.alcance), espera)
        m.crear('dos', 'Otro', 'continuo', self.alcance)
        for eid, proyecto, modo in [('uno', 'Ruta', 'continuo'), ('dos', 'Otro', 'hasta_completar')]:
            with self.subTest(modo=modo):
                with self.assertRaises(HTTPException) as rechazo:
                    m.crear(eid, proyecto, modo, self.alcance)
                self.assertEqual(rechazo.exception.status_code, 409)
        m.recuperar()
        self.assertEqual(m.obtener('uno'), espera)
        self.assertEqual(m.obtener('dos')['estado'], 'bloqueada')

    def test_pausa_y_cancelacion_detienen_lecturas_tras_reinicio(self):
        espera = self.esperar()
        pausa = self.motor.control('uno', 'pausar', espera['revision'])
        self.estados['a'] = 'completada'
        nuevo = self.conectar()
        lecturas = self.lecturas.copy()
        nuevo.recuperar()
        self.assertEqual(nuevo.obtener('uno')['estado'], 'pausada')
        nuevo.control('uno', 'cancelar', pausa['revision'])
        nuevo.recuperar()
        self.assertEqual(nuevo.obtener('uno')['estado'], 'cancelada')
        self.assertEqual(self.lecturas, lecturas)

    def test_pasar_a_supervisado_interrumpe_la_espera_automatica(self):
        espera = self.esperar()
        control = self.motor.control('uno', 'pasar_a_supervisado', espera['revision'])
        self.assertEqual(control['estado'], 'espera_decision')
        lecturas = self.lecturas.copy()
        nuevo = self.conectar()
        nuevo.recuperar()
        self.assertEqual(self.lecturas, lecturas)
        resultado = nuevo.control('uno', 'aprobar', control['revision'])
        self.assertEqual(resultado['estado'], 'bloqueada')

    def test_tarea_ausente_bloquea_sin_seguir_esperando(self):
        self.esperar()
        del self.estados['a']
        self.motor.recuperar()
        r = self.motor.obtener('uno')
        self.assertEqual((r['estado'], r['siguiente']), ('bloqueada', 0))
        self.assertEqual(r['evidencias'][-1]['veredicto'], 'sin_registro_en_proyecto')

    def test_evidencia_de_otra_tarea_no_autoriza_espera_ni_avance(self):
        m = self.motor
        m.crear('uno', 'Ruta', 'hasta_completar', self.alcance)
        m.verificar = lambda p, a: [{**a[0], 'veredicto': 'contradicha_por_sqlite',
                                    'evidencia_sqlite': {'id': 'otra', 'estado': 'pendiente'}}]
        m.recuperar()
        r = m.obtener('uno')
        self.assertEqual((r['estado'], r['siguiente']), ('bloqueada', 0))
        self.assertEqual(r['evidencias'][-1]['motivo'], 'evidencia_invalida')

    def test_alcance_mixto_se_rechaza_sin_crear_ejecucion(self):
        self.alcance[1]['estado_afirmado'] = 'pendiente'
        with self.assertRaises(HTTPException) as rechazo:
            self.motor.crear('uno', 'Ruta', 'hasta_completar', self.alcance)
        self.assertEqual(rechazo.exception.status_code, 422)
        self.assertIsNone(self.motor.ultima_del_proyecto('Ruta'))
        self.assertEqual(self.lecturas, [])

    def test_correccion_no_puede_acreditar_una_tarea_pendiente(self):
        espera = self.esperar()
        pausa = self.motor.control('uno', 'pausar', espera['revision'])
        with self.assertRaises(HTTPException) as rechazo:
            self.motor.corregir('uno', 1, 'pendiente', pausa['revision'], True)
        self.assertEqual(rechazo.exception.status_code, 409)
        self.assertEqual(self.motor.obtener('uno'), pausa)

    def test_una_tarea_duplicada_no_suma_dos_pasos(self):
        with self.assertRaises(HTTPException) as rechazo:
            self.motor.crear('uno', 'Ruta', 'hasta_completar', [self.alcance[0]] * 2)
        self.assertEqual(rechazo.exception.status_code, 422)
        self.assertIsNone(self.motor.ultima_del_proyecto('Ruta'))
