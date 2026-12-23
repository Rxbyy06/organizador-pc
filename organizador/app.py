"""Arranque del Organizador: icono, vigilante de Descargas, índice en segundo plano y ventanas."""
import argparse
import faulthandler
import logging
import logging.handlers
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from collections import deque

import customtkinter as ctk

from . import aprendizaje, config, sistema, tk_hilos
from .acciones import Ejecutor, EnUso, Historial
from .docs_word import Words
from .bandeja import Bandeja
from .huellas import Indice
from .limpieza import Limpieza, en_descargas
from .perfil import Perfil
from .revision import Revision
from .sincro import Sincronizador, clave as clave_sincro
from .sugeridor import Sugeridor
from .vigilante import Vigilante
from .ventanas import VentanaDescarga, VentanaHistorial, VentanaPendientes
from .ventanas_revision import VentanaSemanal
from . import copia, espacio
from .resumen import Resumen
from .ventanas_sincro import VentanaBorrados, VentanaPDF, VentanaVaciados

log = logging.getLogger('organizador')
SEGUNDOS_CUELGUE = 30          # sin responder más que esto: se apunta en datos\cuelgues.log
SEGUNDOS_REINICIO = 120        # y si sigue así, el programa se reinicia solo
MAX_REINICIOS = 3              # reinicios solos seguidos; después solo se apunta (que no entre en bucle)
VIGIA_CADA = 5                 # cada cuánto mira el vigía
REPASO_DESCARGAS = 300         # cada cuánto se repasa Descargas por si se perdió el aviso de alguna
REINTENTO_CERRADO = 15         # un archivo abierto en otro programa: cada cuánto se mira si ya se ha cerrado
ESPERA_CERRADO = 1800          # y durante cuánto (después se deja en Descargas)
HILOS = ('indice', 'sincro', 'bandeja', 'bandeja-estado')     # y los del vigilante de Descargas


class App:
    def __init__(self, cfg, reinicios: int = 0):
        self.cfg = cfg
        self.reinicios = reinicios                      # cuántas veces seguidas se ha reiniciado solo
        self._inicio = time.monotonic()
        self.historial = Historial(cfg)
        self.indice = Indice(cfg)
        self.perfil = Perfil()
        self.aprendido = aprendizaje.Aprendido(cfg.aprendido, cfg.onedrive, cfg.simulacion)
        self.sugeridor = Sugeridor(cfg, self.aprendido, self.indice, self.perfil)
        self.ejecutor = Ejecutor(cfg, self.historial, self.indice, self.aprendido)
        self.vigilante = Vigilante(cfg, self._llega, self._se_va)
        self.limpieza = Limpieza(cfg, self.historial, self.ejecutor)
        self.revision = Revision(cfg, self.historial)
        self.resumen = Resumen(cfg, self.historial)
        self.espacio: list = []
        self.sincro = Sincronizador(cfg, self.historial, self.indice)
        self.words = Words(cfg, self.indice)
        self.sugeridor.words = self.words
        self._pdfs_vistos: set[str] = set()
        self.bandeja = Bandeja(self)

        tk_hilos.instalar()
        ctk.set_appearance_mode('system')
        self.root = ctk.CTk()
        self.root.withdraw()
        self.root.title('Organizador del PC')
        self.root.report_callback_exception = self._error_ui

        self._cola_ui: queue.Queue = queue.Queue()
        self.por_mostrar: deque[str] = deque()
        self.ventana: VentanaDescarga | None = None
        self.preparando: str | None = None              # la descarga cuya ventana se está preparando
        self.preparando_semana = False
        self.mostradas = 0
        self.pausa_hasta = 0.0
        self.ventanas_aux: dict[str, object] = {}
        self.semana_pedida = False                      # toca la revisión semanal (resumen y capturas)
        self.ultima_carpeta_captura: str | None = None
        self._sincro_ya = threading.Event()             # «Sincronizar ahora»
        self.sincronizando = False
        self.sincro_retenidos: list = []
        self._retenidos_vistos: tuple = ()
        self.sincro_vaciados: list = []                 # archivos que se han quedado vacíos: esperan tu confirmación
        self._vaciados_vistos: tuple = ()
        self._errores_sincro: set[str] = set()
        self._avisos_vistos: set[str] = set()
        self._parar = threading.Event()
        self._latido = time.monotonic()                 # última vuelta del bucle de la interfaz (para el vigía)

    # ── Hilos ───────────────────────────────────────────────────────────────
    def en_ui(self, f) -> None:
        """Ejecuta f en el hilo de las ventanas."""
        self._cola_ui.put(f)

    def _bucle_ui(self) -> None:
        """Cada 0,3 s, en el hilo de las ventanas: lo que piden los demás hilos y la siguiente descarga."""
        self._latido = time.monotonic()
        self.root.after(300, self._bucle_ui)            # lo primero: pase lo que pase abajo, el bucle sigue
        tk_hilos.vaciar()
        while True:
            try:
                f = self._cola_ui.get_nowait()
            except queue.Empty:
                break
            try:
                f()
            except Exception:
                log.exception('Error en la interfaz')
        try:
            self._quizas_mostrar()
        except Exception:
            log.exception('Error al preparar la siguiente descarga')

    def _hilo_vigia(self) -> None:
        """Vigila que el programa siga vivo.

        Si la interfaz deja de responder, apunta en datos\\cuelgues.log en qué estaba cada hilo; si sigue
        así (o se ha parado un hilo de fondo), reinicia el programa. Si ni siquiera este hilo puede correr
        (Python entero bloqueado), lo apunta faulthandler, que no necesita a Python: se rearma en cada
        vuelta y solo salta si nadie lo rearma en el doble de tiempo. De paso, repasa Descargas cada
        5 minutos por si el aviso de Windows de alguna descarga se perdió."""
        ruta = os.path.join(self.cfg.datos, 'cuelgues.log')
        try:
            f = open(ruta, 'a', encoding='utf-8')
        except OSError:
            log.exception('No puedo abrir %s', ruta)
            return
        apuntado, sin_reinicio = False, False
        antes, antes_mono, repaso = time.time(), time.monotonic(), time.monotonic()
        while not self._parar.wait(VIGIA_CADA):
            ahora, ahora_mono = time.time(), time.monotonic()
            # El PC estuvo en suspensión (o ni este hilo pudo correr): no es un cuelgue de la interfaz. Se mira
            # en los dos relojes porque, al despertar, Windows tarda un momento en poner en hora el de la pared
            # (el 29-11-2026, 46 min de suspensión parecieron un cuelgue); el monótono ya cuenta lo que durmió.
            if ahora_mono - antes_mono > VIGIA_CADA + 25 or ahora - antes > VIGIA_CADA + 25:
                self._latido = ahora_mono
            antes, antes_mono = ahora, ahora_mono
            faulthandler.dump_traceback_later(2 * SEGUNDOS_CUELGUE, file=f)
            parada = time.monotonic() - self._latido
            if parada > SEGUNDOS_CUELGUE and not apuntado:
                apuntado = True
                log.warning('La interfaz lleva %.0f s sin responder: detalles en cuelgues.log', parada)
                f.write(f'\n{time.strftime("%Y-%m-%d %H:%M:%S")}: la interfaz lleva {parada:.0f} s sin responder\n')
                f.flush()
                faulthandler.dump_traceback(file=f, all_threads=True)
            elif parada <= SEGUNDOS_CUELGUE:
                apuntado = False
            try:
                muertos = self._hilos_parados()
            except Exception:                           # el vigía no puede caerse por mirar
                log.exception('No pude mirar los hilos')
                muertos = []
            if (parada > SEGUNDOS_REINICIO or muertos) and not self._parar.is_set():
                motivo = (f'la interfaz lleva {parada:.0f} s sin responder' if parada > SEGUNDOS_REINICIO
                          else f'se ha parado el hilo «{", ".join(muertos)}»')
                if self._reinicios_seguidos() < MAX_REINICIOS:
                    f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}: reinicio automático: {motivo}\n')
                    f.flush()
                    self._reiniciar(motivo)
                elif not sin_reinicio:
                    sin_reinicio = True
                    log.error('%s, pero ya me he reiniciado %d veces seguidas: no lo vuelvo a hacer', motivo,
                              self.reinicios)
            if time.monotonic() - repaso > REPASO_DESCARGAS:
                repaso = time.monotonic()
                self.en_ui(self._revisar_descargas)
        faulthandler.cancel_dump_traceback_later()
        f.close()

    def _reinicios_seguidos(self) -> int:
        """Reinicios solos seguidos. Si esta vez ha ido bien más de una hora, se vuelve a contar desde cero (si no,
        tres reinicios repartidos en semanas lo dejarían sin reiniciarse nunca más)."""
        return self.reinicios if time.monotonic() - self._inicio < 3600 else 0

    def _hilos_parados(self) -> list[str]:
        vivos = {t.name for t in threading.enumerate()}
        return [n for n in HILOS if n not in vivos] + ([] if self.vigilante.vivo() else ['descargas'])

    def _reiniciar(self, motivo: str) -> None:
        """Último recurso, desde el vigía: abre otra vez el programa y cierra este, que no puede seguir.

        La copia nueva espera a que esta termine antes de arrancar. Lo que se sincronizaba no queda a medias:
        cada archivo se copia a un temporal y se pone en su sitio de una vez."""
        log.error('Reinicio automático: %s', motivo)
        orden = [sys.executable, os.path.join(config.RAIZ, 'organizador.pyw'), '--config', self.cfg.archivo,
                 '--esperar', str(os.getpid()), '--reinicios', str(self._reinicios_seguidos() + 1)]
        try:
            subprocess.Popen(orden, cwd=config.RAIZ, close_fds=True,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        except OSError:
            log.exception('No pude reiniciar el programa')
            return
        logging.shutdown()
        os._exit(3)

    def _error_ui(self, tipo, valor, tb):
        log.error('Error en la interfaz: %s', ''.join(traceback.format_exception(tipo, valor, tb)))

    def ejecutar(self, trabajo, al_terminar=None, que='', mientras=None) -> None:
        """Trabajo en segundo plano; al terminar, el resultado vuelve a la interfaz (y el error, en un aviso).

        Con «mientras» (una función que dice si sigue haciendo falta), si un archivo está abierto en otro
        programa se avisa y se vuelve a intentar solo en cuanto se cierre."""
        def hilo():
            try:
                r = trabajo()
            except EnUso as e:
                if mientras is None:
                    self.bandeja.notificar('Organizador del PC', f'No se pudo {que}: {e}. Ciérralo y vuelve a '
                                                                 'intentarlo.')
                    r = None
                else:
                    r = self._cuando_se_cierre(trabajo, e, que, mientras)
            except Exception as e:
                log.exception('Falló: %s', que)
                self.bandeja.notificar('Organizador del PC', f'No se pudo {que}: {e}')
                r = None
            if al_terminar:
                self.en_ui(lambda: al_terminar(r))
            self.bandeja.actualizar()
        threading.Thread(target=hilo, name='trabajo', daemon=True).start()

    def _cuando_se_cierre(self, trabajo, e: EnUso, que: str, mientras):
        """(hilo de trabajo) El archivo está abierto (el visor de PDF, Word…): se reintenta cada poco hasta que se
        cierre. Si no se cierra en media hora, se deja: sigue en Descargas y en «Pendientes»."""
        log.info('%s: %s; lo intento otra vez cuando se cierre', que, e)
        self.bandeja.notificar('Organizador del PC', f'{e}: lo haré en cuanto lo cierres.')
        fin = time.monotonic() + ESPERA_CERRADO
        while not self._parar.wait(REINTENTO_CERRADO):
            if not mientras():
                return None                                  # ya no hace falta (p. ej. lo has movido tú)
            try:
                r = trabajo()
            except EnUso as e2:
                if time.monotonic() < fin:
                    continue
                log.info('%s: %s; me rindo', que, e2)
                self.bandeja.notificar('Organizador del PC', f'{e2}, así que no he podido {que}. Lo tienes en '
                                                             '«Pendientes» para hacerlo cuando quieras.')
                return None
            except Exception as e2:
                if mientras():
                    log.exception('Falló: %s', que)
                    self.bandeja.notificar('Organizador del PC', f'No se pudo {que}: {e2}')
                return None
            self.bandeja.notificar('Organizador del PC', f'Ya está: {r}')
            return r
        return None

    # ── Descargas ───────────────────────────────────────────────────────────
    def _llega(self, ruta: str) -> None:
        """(hilo del vigilante) Una descarga ha terminado."""
        visto = self.historial.descarga_vista(os.path.basename(ruta))
        if visto and visto[1]:
            return                                      # ya se le enseñó: está en Pendientes
        if not visto:
            self.historial.descarga_nueva(os.path.basename(ruta))
        self.en_ui(lambda: self._encolar(ruta))

    def _se_va(self, ruta: str) -> None:
        self.historial.descarga_fuera(os.path.basename(ruta))
        self.en_ui(lambda: self._quitar_de_cola(ruta))

    def _encolar(self, ruta: str, primero: bool = False) -> None:
        if ruta in self.por_mostrar or ruta == self.preparando or (self.ventana and self.ventana.s.archivo == ruta):
            return
        (self.por_mostrar.appendleft if primero else self.por_mostrar.append)(ruta)
        self.bandeja.actualizar()

    def _quitar_de_cola(self, ruta: str) -> None:
        if ruta in self.por_mostrar:
            self.por_mostrar.remove(ruta)
        if self.ventana and self.ventana.s.archivo == ruta and self.ventana.winfo_exists():
            self.ventana.destroy()                      # lo ha movido él a mano
            self._cerrada()
        self.bandeja.actualizar()

    def _quizas_mostrar(self) -> None:
        if self.ventana is not None or self.preparando:
            return
        if not self.por_mostrar:
            if self.semana_pedida and not self.pausado() and not sistema.pantalla_completa():
                self.semana_pedida = False
                self.abrir_semana(auto=True)
            return
        if self.pausado() or sistema.pantalla_completa():
            return                                      # espera: aparecerá al salir del juego o la película
        ruta = self.por_mostrar.popleft()
        if not os.path.exists(ruta):
            return
        self.preparando = ruta

        def preparar():
            s = self.sugeridor.sugerir(ruta)
            s.duplicados = self.sugeridor.duplicados(s)
            self.sugeridor.junto_al_duplicado(s)
            return s

        def abrir(s):
            self.preparando = None
            if s is None or not os.path.exists(ruta):
                return
            self.mostradas += 1
            total = self.mostradas + len(self.por_mostrar)
            self.ventana = VentanaDescarga(self, s, self.mostradas, total)
        self.ejecutar(preparar, abrir, f'preparar «{os.path.basename(ruta)}»')

    def _cerrada(self) -> None:
        self.ventana = None
        if not self.por_mostrar:
            self.mostradas = 0

    def aceptar(self, s, carpeta, nombre, descomprimir, quitar, ext) -> None:
        self._cerrada()
        self.historial.descarga_nueva(os.path.basename(s.archivo), presentado=True)
        self.ejecutar(lambda: self.ejecutor.aceptar(s, carpeta, nombre, descomprimir=descomprimir,
                                                    quitar=quitar, ext=ext),
                      que=f'mover «{os.path.basename(s.archivo)}»', mientras=lambda: os.path.exists(s.archivo))

    def mas_tarde(self, s) -> None:
        self._cerrada()
        self.historial.descarga_nueva(os.path.basename(s.archivo), presentado=True)
        if self.cfg.simulacion:
            log.info('[simulación] «%s»: más tarde', os.path.basename(s.archivo))
        self.bandeja.actualizar()

    def descartar(self, s, ya_estaba: str | None = None) -> None:
        self._cerrada()
        self.historial.descarga_nueva(os.path.basename(s.archivo), presentado=True)
        self.ejecutar(lambda: self.ejecutor.descartar(s, ya_estaba), que=f'descartar «{os.path.basename(s.archivo)}»',
                      mientras=lambda: os.path.exists(s.archivo))

    def organizar(self, ruta: str) -> None:
        """Desde Pendientes: volver a abrir la ventanita de un archivo."""
        self._encolar(ruta, primero=True)

    def pendientes(self) -> list[tuple[str, float, float]]:
        """(ruta, cuándo llegó, segundos que le quedan antes de la Papelera) de todo lo de Descargas."""
        res = [(r, *self.limpieza.estado(r)) for r in en_descargas(self.cfg)]
        return sorted(res, key=lambda x: x[1])

    def n_pendientes(self) -> int:
        return len(en_descargas(self.cfg))

    def n_avisos(self) -> int:
        """Lo que se va a la Papelera en menos de un día de aviso."""
        return sum(1 for _, _, q in self.pendientes() if q <= self.cfg.dias_aviso * 86400)

    def _revisar_descargas(self) -> None:
        """Al arrancar: lo que no se le ha enseñado aún, a la cola; lo demás queda en Pendientes."""
        presentes = en_descargas(self.cfg)
        for ruta in presentes:
            visto = self.historial.descarga_vista(os.path.basename(ruta))
            if os.path.isfile(ruta) and not (visto and visto[1]):
                self.vigilante.vigilar(ruta)
        self.historial.descargas_sincronizar([os.path.basename(r) for r in presentes])

    # ── Limpieza y revisión semanal ─────────────────────────────────────────
    def _limpiar(self) -> None:
        """(hilo de fondo) Una vez por hora: avisos de Descargas, Papelera y ¿toca la revisión?"""
        avisados, tirados = self.limpieza.revisar()
        if avisados and self.cfg.notificar:
            n = len(avisados)
            self.bandeja.notificar('Descargas', f'Mañana va{"n" if n > 1 else ""} a la Papelera {n} '
                                                f'archivo{"s" if n > 1 else ""} de Descargas. '
                                                f'Míralo{"s" if n > 1 else ""} en Pendientes '
                                                '(icono junto al reloj).')
        if tirados:
            log.info('Limpieza: %d a la Papelera', len(tirados))
        self._mirar_espacio()
        if self.revision.turno_pendiente():
            self.semana_pedida = True
            if self.cfg.carpeta_copia and self.historial.leer_estado('ultima_copia') < self.revision.ultimo_turno():
                try:
                    zip_, quitadas = copia.hacer_copia(self.cfg)
                    self.historial.poner_estado('ultima_copia', time.time())
                    log.info('Copia semanal: %s (%d antiguas a la papelera)', zip_, len(quitadas))
                except Exception:
                    log.exception('Falló la copia semanal')
        self.en_ui(self._refrescar_aux)

    def _mirar_espacio(self) -> None:
        self.espacio = espacio.medir(self.cfg)
        hoy = time.strftime('%Y-%m-%d')
        for u in self.espacio:
            if u.aviso:
                self._avisar_una_vez(f'espacio {u.sitio} {hoy}', 'Espacio', f'{u.texto()}. Libera sitio para que '
                                     'se siga sincronizando sin problemas.')

    def _refrescar_aux(self) -> None:
        v = self.ventanas_aux.get('pendientes')
        if v is not None and v.winfo_exists():
            v.pintar()
        self.bandeja.actualizar()

    def n_revision(self) -> int:
        return len(self.revision.pendientes())

    def abrir_revision(self) -> None:
        self.abrir_semana(auto=False)

    def pendientes_resumen(self) -> list[str]:
        p = []
        if n := self.n_pendientes():
            p.append(f'{n} cosa(s) en Descargas (Pendientes)')
        if self.sincro_retenidos:
            p.append(f'{len(self.sincro_retenidos)} borrados de la sincronización esperan tu confirmación')
        return p

    def abrir_semana(self, auto: bool) -> None:
        """Los lunes (o cuando la pides): pestaña «Resumen» y, si hay capturas viejas, «Capturas».

        Los datos (que recorren OneDrive y el índice) se preparan en segundo plano."""
        v = self.ventanas_aux.get('revision')
        if v is not None and v.winfo_exists():
            v.deiconify()
            v.lift()
            return
        if self.preparando_semana:
            return
        self.preparando_semana = True

        def preparar():
            if not self.espacio:
                self.espacio = espacio.medir(self.cfg)
            capturas = self.revision.pendientes()
            return self.resumen.datos(self.pendientes_resumen(), len(capturas), self.espacio), capturas

        def abrir(r):
            self.preparando_semana = False
            if r is None:
                return
            d, capturas = r
            if auto and not d.notable:
                self.bandeja.notificar('Revisión semanal', 'Semana sin novedades: todo en orden.')
                self.resumen.hecho(d)
                self.revision.hecha()
                return
            self.ventanas_aux['revision'] = VentanaSemanal(self, d, capturas)
        self.ejecutar(preparar, abrir, 'preparar la revisión semanal')

    def aplicar_semana(self, datos, borrar, guardar, dejar) -> None:
        for r in dejar:
            self.revision.dejar(r)
        self.revision.hecha()
        self.resumen.hecho(datos)
        if borrar or guardar:
            self.ejecutar(lambda: self.ejecutor.revisar_capturas(borrar, guardar), que='aplicar la revisión')
        else:
            self.bandeja.actualizar()

    def tirar_duplicado(self, ruta: str) -> None:
        self.ejecutar(lambda: self.ejecutor.tirar(ruta, 'duplicado'), que='mandar el duplicado a la Papelera')

    def posponer_revision(self) -> None:
        self.revision.posponer()
        self.bandeja.actualizar()

    # ── Historial ───────────────────────────────────────────────────────────
    def deshacer(self, id_: int, al_terminar=None) -> None:
        self.ejecutar(lambda: self.ejecutor.deshacer(id_), lambda r: al_terminar and al_terminar(), 'deshacer')

    # ── Pausa y estado ──────────────────────────────────────────────────────
    def pausado(self) -> bool:
        return time.time() < self.pausa_hasta

    def pausar(self, segundos: float | None) -> None:
        self.pausa_hasta = float('inf') if segundos is None else time.time() + segundos
        log.info('En pausa %s', 'indefinida' if segundos is None else f'{segundos / 3600:.0f} h')
        self.bandeja.actualizar()

    def reanudar(self) -> None:
        self.pausa_hasta = 0
        self.bandeja.actualizar()

    def texto_estado(self) -> str:
        hechos, total = self.indice.progreso()
        partes = []
        if self.cfg.simulacion:
            partes.append('Simulación (no mueve nada)')
        partes.append(self.texto_sincro())
        partes += [u.texto() for u in self.espacio if u.aviso]
        if total and hechos < total:
            partes.append(f'Índice: {hechos:,} de {total:,}'.replace(',', '.'))
        else:
            partes.append(f'Índice al día ({total:,} archivos)'.replace(',', '.'))
        return ' · '.join(partes)

    def abrir_pendientes(self) -> None:
        self._abrir_aux('pendientes', VentanaPendientes)

    def abrir_historial(self) -> None:
        self._abrir_aux('historial', VentanaHistorial)

    def _abrir_aux(self, clave, clase):
        v = self.ventanas_aux.get(clave)
        if v is not None and v.winfo_exists():
            v.pintar()
            v.deiconify()
            v.lift()
            v.focus_force()
            return
        self.ventanas_aux[clave] = clase(self)

    def abrir_archivo(self, ruta: str) -> None:
        if not os.path.exists(ruta):
            open(ruta, 'a', encoding='utf-8').close()
        os.startfile(ruta)

    # ── Sincronización ──────────────────────────────────────────────────────
    def texto_sincro(self) -> str:
        if self.sincronizando:
            return 'Sincronizando…'
        if self.sincro_retenidos:
            return f'Sincronización en pausa: {len(self.sincro_retenidos)} borrados por confirmar'
        ultima = self.sincro.ultima()
        if not ultima:
            return 'Sin sincronizar todavía'
        minutos = int((time.time() - ultima) // 60)
        cuando = 'ahora mismo' if minutos < 1 else f'hace {minutos} min' if minutos < 120 else f'hace {minutos // 60} h'
        return ('Simulación de sincronización ' if self.cfg.sincro_simulacion else 'Sincronizado ') + cuando

    def sincronizar_ahora(self) -> None:
        self._sincro_ya.set()

    def abrir_borrados(self) -> None:
        v = self.ventanas_aux.get('borrados')
        if v is not None and v.winfo_exists():
            v.lift()
            return
        if self.sincro_retenidos:
            self.ventanas_aux['borrados'] = VentanaBorrados(self, self.sincro_retenidos)

    def decidir_borrados(self, retenidos: list, accion: str) -> None:
        """Desde la ventana de borrados. Se guarda en segundo plano, así que la interfaz nunca espera a una
        pasada en marcha; la decisión se aplica en la pasada siguiente, que se pide al guardarla."""
        claves = [clave_sincro(r) for r, _ in retenidos]
        self.sincro_retenidos = []                   # ya decidido: que la bandeja no los vuelva a ofrecer
        self.bandeja.actualizar()
        self.ejecutar(lambda: self.sincro.decidir(claves, accion), lambda _: self.sincronizar_ahora(),
                      'guardar tu decisión sobre los borrados')

    def abrir_vaciados(self) -> None:
        v = self.ventanas_aux.get('vaciados')
        if v is not None and v.winfo_exists():
            v.lift()
            return
        if self.sincro_vaciados:
            self.ventanas_aux['vaciados'] = VentanaVaciados(self, self.sincro_vaciados)

    def decidir_vaciados(self, vaciados: list, accion: str) -> None:
        """accion: 'vaciar' (los vació él: se copia la versión vacía) o 'recuperar' (vuelve la buena)."""
        claves = [clave_sincro(r) for r, _ in vaciados]
        self.sincro_vaciados = []
        self.bandeja.actualizar()
        self.ejecutar(lambda: self.sincro.decidir(claves, accion), lambda _: self.sincronizar_ahora(),
                      'guardar tu decisión sobre los archivos vacíos')

    def _hilo_sincro(self) -> None:
        sistema.hilo_en_segundo_plano()
        self._parar.wait(90)                         # que el PC acabe de arrancar (y Drive de conectarse)
        while not self._parar.is_set():
            espera = self.cfg.sincro_minutos * 60
            try:
                pedida = self._sincro_ya.is_set()
                self._sincro_ya.clear()
                if self.pausado() or (not pedida and (sistema.pantalla_completa() or sistema.bateria_baja())):
                    espera = 300
                else:
                    self._una_pasada()
            except Exception:
                log.exception('Falló la sincronización')
            self._sincro_ya.wait(espera)

    def _copias_word(self) -> None:
        """Antes de cada pasada: los Word de los Docs, del manifiesto de cada cuenta a OneDrive."""
        if not self.cfg.cuentas_docs:
            return
        inf = self.words.actualizar()
        self.sincro.excluir(self.words.excluidas())
        if inf.hubo_cambios:
            log.info('Copias Word: %s', inf.resumen())
            self.historial.registrar('docs', 'Copias Word de los Docs: ' + inf.resumen(), inf.pasos, 'hecho')
            self.historial.apuntar('docs', {'nuevos': inf.nuevos, 'actualizados': inf.actualizados,
                                            'movidos': inf.movidos, 'a_papelera': inf.a_papelera,
                                            'editados': inf.editados})
        if inf.editados:
            self.bandeja.notificar('Copias Word', f'Alguien editó {len(inf.editados)} Word de un Google Doc; no lo he '
                                                  'pisado: está apartado como «… (editado en Word fecha)». '
                                                  'Recuerda editar siempre el Doc.')
        for aviso in inf.avisos:
            self._avisar_una_vez(aviso, 'Copias Word', aviso)
        nuevos = [c for c in inf.pdf_definitivos if c[0] not in self._pdfs_vistos]
        if nuevos:
            self._pdfs_vistos |= {c[0] for c in nuevos}
            self.en_ui(lambda: VentanaPDF(self, nuevos))

    def borrar_doc(self, id_: str, ruta_pdf: str | None = None) -> None:
        """El PDF es la versión definitiva: el Doc editable a la papelera de Drive (su Word lo sigue)."""
        def trabajo():
            ruta = self.words.borrar_doc(id_)
            if ruta_pdf:
                self.words.decidir_pdf(ruta_pdf, 'borrado')
            self.historial.registrar('docs', f'Doc «{os.path.splitext(os.path.basename(ruta))[0]}» a la papelera de Drive '
                                             '(su versión definitiva es un PDF). Se recupera desde la papelera de '
                                             'drive.google.com.', [], 'nota')
            self.sincronizar_ahora()
        self.ejecutar(trabajo, que='borrar el Doc')

    def conservar_doc(self, ruta_pdf: str) -> None:
        """El PDF no es la versión definitiva: el Doc se queda y no se vuelve a preguntar."""
        self.ejecutar(lambda: self.words.decidir_pdf(ruta_pdf, 'conservar'), que='guardar tu decisión sobre el PDF')

    def _una_pasada(self) -> None:
        try:
            self._copias_word()
        except Exception:
            log.exception('Falló lo de las copias Word')
        if not self.sincro.inicializado():
            ok, msg = self.sincro.crear_estado_inicial()
            log.info('Sincronización, estado inicial: %s', msg)
            if not ok:
                self._avisar_una_vez('inicial', 'Sincronización', 'Aún no puedo empezar a sincronizar: ' + msg.split('\n')[0])
                return
        self.sincronizando = True
        self.bandeja.actualizar()
        try:
            inf = self.sincro.pasada()
        finally:
            self.sincronizando = False
        log.info('Sincronización%s (%.0f s): %s', ' [simulación]' if inf.simulacion else '', inf.segundos, inf.resumen())
        for error in inf.errores:                    # cuál no se pudo, la primera vez (luego se reintenta cada pasada)
            if error not in self._errores_sincro:
                log.warning('Sincronización: %s', error)
        self._errores_sincro = set(inf.errores)
        vaciados = [f'«{r}» se ha quedado vacío en {sitio}: espera tu confirmación' for r, sitio in inf.vaciados]
        with open(os.path.join(self.cfg.datos, 'sincro_plan.txt'), 'w', encoding='utf-8') as f:
            f.write(f'Última pasada {time.strftime("%Y-%m-%d %H:%M")}{" (SIMULACIÓN)" if inf.simulacion else ""}: '
                    f'{inf.resumen()}\n\n' + '\n'.join(inf.plan + inf.errores + inf.avisos + vaciados) + '\n')
        if inf.error:
            log.warning('Sincronización: %s', inf.error)
        if not inf.simulacion and not inf.error:
            self.historial.apuntar('sincro', {'copiados': dict(inf.copiados), 'movidos': dict(inf.movidos),
                                              'a_papelera': len(inf.a_papelera), 'conflictos': inf.conflictos,
                                              'errores': inf.errores[:20], 'segundos': round(inf.segundos, 1)})
        if inf.hubo_cambios:
            self.historial.registrar('sincro', ('[Simulación] ' if inf.simulacion else '') + 'Sincronización: ' +
                                     inf.resumen(), inf.pasos, 'simulado' if inf.simulacion else 'hecho')
        if inf.conflictos:
            self.bandeja.notificar('Sincronización', f'{len(inf.conflictos)} archivo(s) cambiado(s) en dos sitios a la vez: '
                                                     'he guardado las dos versiones («… (conflicto fecha)»).')
        for sitio, n in inf.sin_espacio.items():
            self._avisar_una_vez(f'espacio {sitio} {n}', 'Sincronización',
                                 f'{sitio} no tiene espacio: {n} archivo(s) esperan a que liberes sitio.')
        for aviso in inf.avisos + ([f'Cambios dentro de un repo en una copia: no se traen ({len(inf.repos_ignorados)})']
                                   if inf.repos_ignorados else []):
            self._avisar_una_vez(aviso, 'Sincronización', aviso)
        # Lo que se decidió con esta pasada ya en marcha se aplica en la siguiente: no se vuelve a preguntar.
        decididos = self.sincro.decisiones() if inf.retenidos or inf.vaciados else {}
        self.sincro_retenidos = [x for x in inf.retenidos if clave_sincro(x[0]) not in decididos]
        clave_ret = tuple(sorted(r for r, _ in self.sincro_retenidos))
        if self.sincro_retenidos and clave_ret != self._retenidos_vistos:
            self._retenidos_vistos = clave_ret
            self.en_ui(self.abrir_borrados)
        self.sincro_vaciados = [x for x in inf.vaciados if clave_sincro(x[0]) not in decididos]
        clave_vac = tuple(sorted(r for r, _ in self.sincro_vaciados))
        if self.sincro_vaciados and clave_vac != self._vaciados_vistos:
            self._vaciados_vistos = clave_vac
            self.en_ui(self.abrir_vaciados)
        self.bandeja.actualizar()

    def _avisar_una_vez(self, k: str, titulo: str, texto: str) -> None:
        if k not in self._avisos_vistos:
            self._avisos_vistos.add(k)
            self.bandeja.notificar(titulo, texto)

    # ── Trabajo en segundo plano ────────────────────────────────────────────
    def _puede_trabajar(self) -> bool:
        return (not self._parar.is_set() and not self.pausado() and not sistema.pantalla_completa()
                and not sistema.bateria_baja()
                and sistema.segundos_inactivo() >= self.cfg.minutos_inactivo * 60)

    def _hilo_indice(self) -> None:
        """Limpieza de Descargas (cada hora), escaneo del índice (cada media hora) y huellas con el PC quieto.

        Cada parte con su propio try: que falle una no para las demás ni el hilo."""
        sistema.hilo_en_segundo_plano()
        try:
            if not os.path.exists(self.cfg.aprendido):
                n = aprendizaje.crear_inicial(self.cfg.aprendido, self.cfg.onedrive, self.cfg.carpetas_indice,
                                              self.cfg.ruta_uni, self.cfg.webs_genericas,
                                              self.cfg.solo_huella + self.cfg.excluir)
                log.info('aprendido.txt creado con %d reglas', n)
        except Exception:
            log.exception('No pude crear aprendido.txt')
        ultimo_escaneo = ultima_limpieza = 0.0
        while not self._parar.is_set():
            try:
                if time.time() - ultima_limpieza > 3600 and not self.pausado():
                    ultima_limpieza = time.time()
                    self._intentar('la limpieza', self._limpiar)
                if time.time() - ultimo_escaneo > 1800 and not self.pausado():
                    ultimo_escaneo = time.time()
                    self._intentar('el escaneo del índice', self._escanear_indice)
                if self._puede_trabajar():
                    self._intentar('el índice', self._trabajar_indice)
                self._intentar('la poda del historial', self.historial.podar)
            except Exception:
                log.exception('Falló el trabajo de fondo')
            self._parar.wait(30)

    def _intentar(self, que: str, f) -> None:
        try:
            f()
        except Exception:
            log.exception('Falló %s', que)

    def _escanear_indice(self) -> None:
        cambios = self.indice.escanear()
        log.info('Índice: %d nuevos, %d cambiados, %d borrados', *cambios)
        if any(cambios) or not self.perfil.listo:
            self.perfil.construir(self.indice.filas_perfil())
        self.bandeja.actualizar()

    def _trabajar_indice(self) -> None:
        n = self.indice.trabajar(self._puede_trabajar)
        if n:
            log.info('Índice: %d archivos procesados', n)
            self.perfil.construir(self.indice.filas_perfil())
            self.bandeja.actualizar()

    # ── Arranque y salida ───────────────────────────────────────────────────
    def correr(self) -> None:
        log.info('Arranca el Organizador%s', ' (SIMULACIÓN)' if self.cfg.simulacion else '')
        if self.indice.progreso()[1]:
            self.perfil.construir(self.indice.filas_perfil())
        self.bandeja.arrancar()
        self.vigilante.arrancar()
        self._revisar_descargas()
        threading.Thread(target=self._hilo_indice, name='indice', daemon=True).start()
        threading.Thread(target=self._hilo_sincro, name='sincro', daemon=True).start()
        threading.Thread(target=self._hilo_vigia, name='vigia', daemon=True).start()
        self.root.after(200, self._bucle_ui)
        self.root.after(1500, self.bandeja.actualizar)
        if self.reinicios:
            self.root.after(5000, lambda: self.bandeja.notificar(
                'Organizador del PC', 'Me he reiniciado solo porque me había quedado bloqueado. Ya funciona; '
                                      'los detalles están en datos\\cuelgues.log.'))
        self.root.mainloop()

    def salir(self) -> None:
        log.info('Salida')
        self._parar.set()
        faulthandler.cancel_dump_traceback_later()
        self._sincro_ya.set()
        self.vigilante.parar()
        self.bandeja.parar()
        self.root.quit()


def configurar_registro(cfg) -> None:
    h = logging.handlers.RotatingFileHandler(os.path.join(cfg.datos, 'registro.log'), maxBytes=1 << 20,
                                             backupCount=3, encoding='utf-8')
    h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    raiz = logging.getLogger()
    raiz.setLevel(logging.INFO)
    raiz.addHandler(h)
    def excepcion(t, v, tb):
        log.error('Error: %s', ''.join(traceback.format_exception(t, v, tb)))
        if sys.stderr:                       # con consola, que se vea también (con pythonw no hay)
            sys.__excepthook__(t, v, tb)
    sys.excepthook = excepcion
    threading.excepthook = lambda a: log.error('Error en hilo %s: %s', a.thread.name,
                                               ''.join(traceback.format_exception(a.exc_type, a.exc_value,
                                                                                  a.exc_traceback)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--config')
    ap.add_argument('--esperar', type=int, help=argparse.SUPPRESS)          # reinicio solo: el que se cierra
    ap.add_argument('--reinicios', type=int, default=0, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.esperar:
        sistema.esperar_proceso(args.esperar, 60)
    cfg = config.cargar(args.config)
    import hashlib
    unica = sistema.InstanciaUnica('Local\\OrganizadorPC-' +
                                   hashlib.md5(os.path.normcase(cfg.datos).encode()).hexdigest()[:12])
    if unica.ya_abierto:
        return
    configurar_registro(cfg)
    App(cfg, args.reinicios).correr()
