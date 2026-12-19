import sqlite3
import tempfile
import unittest
from pathlib import Path
from ejecucion_proyecto import Ejecuciones

class RegistroEjecucion(unittest.TestCase):
    def test_reintenta_bloqueo_real_sin_duplicar_paso(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'agente.db'
            escritor = sqlite3.connect(ruta)
            liberar = [True]
            llamadas = []
            conexiones = []
            class Conexion(sqlite3.Connection):
                def execute(self, sql, *args):
                    try:
                        return super().execute(sql, *args)
                    except sqlite3.OperationalError:
                        if liberar[0]:
                            escritor.rollback()
                        raise
            def conectar():
                db = sqlite3.connect(ruta, timeout=0, factory=Conexion)
                conexiones.append(db)
                return db
            def verificar(proyecto, pasos):
                llamadas.append((proyecto, pasos))
                return [{**pasos[0], 'evidencia_sqlite': {'id':'t1', 'estado':'completada'}, 'veredicto':'verificada'}]
            try:
                motor = Ejecuciones(conectar, verificar)
                motor.crear('e1', 'Proyecto A', 'continuo', [{'tarea_id':'t1','estado_afirmado':'completada'}])
                escritor.execute('BEGIN IMMEDIATE')
                motor.continuar('e1')
                detalle = motor.obtener('e1')
                self.assertEqual(detalle['estado'], 'finalizada')
                self.assertEqual(len(llamadas), 1)
                self.assertEqual([e['evento'] for e in detalle['historial']], ['autorizada', 'estado_comprobado'])
                motor.crear('e2', 'Proyecto B', 'continuo', [{'tarea_id':'t1','estado_afirmado':'completada'}])
                liberar[0] = False
                escritor.execute('BEGIN IMMEDIATE')
                with self.assertRaises(sqlite3.OperationalError):
                    motor.continuar('e2')
                escritor.rollback()
                self.assertEqual(motor.obtener('e2')['estado'], 'activa')
                self.assertEqual(len(llamadas), 1)
                motor.recuperar()
                self.assertEqual(motor.obtener('e2')['estado'], 'finalizada')
                self.assertEqual(len(llamadas), 2)
                motor.crear('e3', 'Proyecto C', 'supervisado', [{'tarea_id':'t1','estado_afirmado':'completada'}])
                motor.recuperar()
                self.assertEqual(motor.obtener('e3')['estado'], 'espera_decision')
                self.assertEqual(len(llamadas), 2)
            finally:
                escritor.close()
                for db in conexiones:
                    db.close()
