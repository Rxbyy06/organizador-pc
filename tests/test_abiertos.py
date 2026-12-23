"""Archivos abiertos en otro programa (el visor de PDF, Word…).  python -m unittest tests.test_abiertos

Casos reales: el 1-12-2026 y el 4-12-2026 se organizó un PDF que seguía abierto en el visor. Windows no dejó
moverlo; shutil.move lo copió a OneDrive, no pudo borrar el de Descargas y quedó en los dos sitios. Y el
29-10 y el 16-11 no se pudo mandar a la Papelera un archivo abierto. Aquí, «abierto» es un open() de Python:
como el visor, no deja borrarlo ni moverlo mientras está abierto. Lo que va a la Papelera se recupera al final.
"""
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from organizador import acciones, origen, sistema
from organizador import app as A
from organizador.acciones import EnUso, Ejecutor
from test_limpieza_revision import crear, entorno


def descarga(ruta):
    return types.SimpleNamespace(archivo=ruta, carpeta=os.path.dirname(ruta), nombre='x', ext='.pdf', es_zip=False,
                                 hash=None, origen=origen.Origen(), zip=None)


def ejecutor(d):
    cfg, h, ej = entorno(d)
    ej.aprendido = types.SimpleNamespace(aprender=lambda reglas, olvidar=(): None, regla=lambda t, v: None)
    ej.ESPERA_ABIERTO = 0.6
    return cfg, h, ej


class Ejecutor_(unittest.TestCase):
    def test_detecta_el_archivo_abierto(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            a = crear(os.path.join(d, 'a.pdf'))
            self.assertFalse(sistema.abierto_por_otro(a))
            with open(a, 'rb'):
                self.assertTrue(sistema.abierto_por_otro(a))
            self.assertFalse(sistema.abierto_por_otro(os.path.join(d, 'no existe.pdf')))
            self.assertFalse(sistema.abierto_por_otro(d))

    def test_mover_un_archivo_abierto_no_deja_nada_a_medias(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            cfg, h, ej = ejecutor(d)
            pdf = crear(os.path.join(cfg.descargas, 'Resumen.pdf'), 'resumen')
            teoria = os.path.join(cfg.onedrive, 'U', 'A', '1 - Teoría')
            destino = os.path.join(teoria, 'Resumen A.pdf')
            with open(pdf, 'rb'):
                with self.assertRaises(EnUso) as cm:
                    ej.aceptar(descarga(pdf), teoria, 'Resumen A', descomprimir=False, quitar=[], ext='.pdf')
                self.assertIn('está abierto en otro programa', str(cm.exception))
                self.assertFalse(os.path.exists(destino))               # ni copia en OneDrive…
                self.assertFalse(os.path.exists(teoria))                # …ni carpetas creadas a medias
                self.assertTrue(os.path.exists(pdf))
                self.assertEqual(h.lista(), [])                         # no es un error: no va al historial
            ej.aceptar(descarga(pdf), teoria, 'Resumen A', descomprimir=False, quitar=[], ext='.pdf')
            self.assertTrue(os.path.exists(destino))
            self.assertFalse(os.path.exists(pdf))

    def test_version_antigua_abierta_no_se_toca_nada(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            cfg, h, ej = ejecutor(d)
            pdf = crear(os.path.join(cfg.descargas, 'Informe.pdf'), 'nuevo')
            seminarios = os.path.join(cfg.onedrive, 'U', 'A', '3 - Seminarios')
            os.makedirs(seminarios)
            viejo = crear(os.path.join(seminarios, 'Seminario 5 - Informe.pdf'), 'viejo')
            with open(viejo, 'rb'):
                with self.assertRaises(EnUso):
                    ej.aceptar(descarga(pdf), seminarios, 'Seminario 5 - Informe', descomprimir=False,
                               quitar=[viejo], ext='.pdf')
            with open(viejo, encoding='utf-8') as f:
                self.assertEqual(f.read(), 'viejo')                     # ni a la Papelera y vuelta
            self.assertTrue(os.path.exists(pdf))

    def test_entre_unidades_si_no_se_puede_borrar_el_original_se_quita_la_copia(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            de, a = crear(os.path.join(d, 'de.pdf')), os.path.join(d, 'a.pdf')
            otra_unidad = OSError(18, 'otra unidad')
            otra_unidad.winerror = 17
            with mock.patch.object(acciones.os, 'rename', side_effect=otra_unidad), open(de, 'rb'):
                with self.assertRaises(EnUso):
                    acciones.mover(de, a)
            self.assertTrue(os.path.exists(de))
            self.assertFalse(os.path.exists(a))
            with mock.patch.object(acciones.os, 'rename', side_effect=otra_unidad):
                acciones.mover(de, a)
            self.assertEqual((os.path.exists(de), os.path.exists(a)), (False, True))

    def test_limpieza_deja_el_abierto_para_la_proxima_vez(self):
        """Antes, uno abierto hacía fallar la limpieza entera (y lo demás volvía de la Papelera)."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            cfg, h, ej = ejecutor(d)
            abierto = crear(os.path.join(cfg.descargas, 'abierto.docx'))
            suelto = crear(os.path.join(cfg.descargas, 'suelto.pdf'))
            with open(abierto, 'rb'):
                self.assertEqual(ej.limpiar_descargas([abierto, suelto]), [suelto])
            self.assertTrue(os.path.exists(abierto))
            self.assertFalse(os.path.exists(suelto))
            ej.deshacer(h.lista()[0][0])                                 # devolver de la Papelera
            self.assertTrue(os.path.exists(suelto))

    def test_deshacer_con_el_archivo_abierto_no_deshace_a_medias(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            cfg, h, ej = ejecutor(d)
            pdf = crear(os.path.join(cfg.descargas, 'T1.pdf'))
            teoria = os.path.join(cfg.onedrive, 'U', 'A', '1 - Teoría')
            ej.aceptar(descarga(pdf), teoria, 'Tema 1', descomprimir=False, quitar=[], ext='.pdf')
            destino = os.path.join(teoria, 'Tema 1.pdf')
            id_ = h.lista()[0][0]
            with open(destino, 'rb'):
                with self.assertRaises(EnUso):
                    ej.deshacer(id_)
            self.assertTrue(os.path.exists(destino))
            ej.deshacer(id_)
            self.assertTrue(os.path.exists(pdf))


class App_(unittest.TestCase):
    """Lo que hace el programa cuando un archivo está abierto: avisa y lo hace en cuanto se cierra."""

    def app(self):
        avisos = []
        yo = types.SimpleNamespace(_parar=threading.Event(),
                                   bandeja=types.SimpleNamespace(notificar=lambda t, x: avisos.append(x)))
        return yo, avisos

    def test_lo_hace_en_cuanto_se_cierra(self):
        yo, avisos = self.app()
        intentos = iter([EnUso('a.pdf'), EnUso('a.pdf'), None])

        def trabajo():
            if e := next(intentos):
                raise e
            return 'Movido «a.pdf» → U\\A\\a.pdf'
        with mock.patch.object(A, 'REINTENTO_CERRADO', 0.01):
            r = A.App._cuando_se_cierre(yo, trabajo, EnUso('a.pdf'), 'mover «a.pdf»', lambda: True)
        self.assertEqual(r, 'Movido «a.pdf» → U\\A\\a.pdf')
        self.assertEqual(avisos, ['«a.pdf» está abierto en otro programa: lo haré en cuanto lo cierres.',
                                  'Ya está: Movido «a.pdf» → U\\A\\a.pdf'])

    def test_si_no_se_cierra_se_queda_en_pendientes(self):
        yo, avisos = self.app()

        def trabajo():
            raise EnUso('a.pdf')
        with mock.patch.object(A, 'REINTENTO_CERRADO', 0.01), mock.patch.object(A, 'ESPERA_CERRADO', 0.05):
            self.assertIsNone(A.App._cuando_se_cierre(yo, trabajo, EnUso('a.pdf'), 'mover «a.pdf»', lambda: True))
        self.assertIn('Pendientes', avisos[-1])

    def test_si_ya_no_hace_falta_lo_deja_sin_avisar(self):
        yo, avisos = self.app()
        llamado = []
        with mock.patch.object(A, 'REINTENTO_CERRADO', 0.01):
            A.App._cuando_se_cierre(yo, lambda: llamado.append(1), EnUso('a.pdf'), 'mover «a.pdf»', lambda: False)
        self.assertEqual((llamado, len(avisos)), ([], 1))                  # solo el primer aviso


if __name__ == '__main__':
    unittest.main()
