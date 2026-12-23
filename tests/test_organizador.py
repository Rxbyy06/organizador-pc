"""Pruebas de las reglas (sin tocar carpetas reales).  python -m unittest discover tests"""
import os
import sys
import tempfile
import types
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from organizador import aprendizaje, contenido, origen, zips
from organizador import sugeridor as S
from organizador.acciones import Ejecutor
from organizador.carpetas import EJERCICIOS, EXAMENES, PRACTICAS, SEMINARIOS, TEORIA
from organizador.config import Config
from organizador.huellas import huella
from organizador.nombres import limpiar_original, ruta_valida, sanear
from organizador.perfil import Perfil, tokenizar


def senales(limpio='', titulos=(), lineas=(), recurso=''):
    return {'limpio': limpio, 'recurso': recurso, 'titulos': list(titulos), 'lineas': list(lineas)}


class Nombres(unittest.TestCase):
    def test_sanear(self):
        self.assertEqual(sanear('Tema 3: Integrals?'), 'Tema 3 - Integrals')
        self.assertEqual(sanear('a/b|c "d" '), "a-b-c 'd'")
        self.assertEqual(sanear('CON'), 'CON_')
        self.assertEqual(sanear('fin. '), 'fin')
        self.assertEqual(sanear('Mate\u0300ries'), 'Matèries')          # NFD → NFC

    def test_limpiar_original(self):
        self.assertEqual(limpiar_original('1456_EXPS_resolucionAdaptacion_15.09.2026.14.29.49.813'),
                         'EXPS resolucion Adaptacion')
        self.assertEqual(limpiar_original('tema0_ca'), 'Tema0 ca')
        self.assertEqual(limpiar_original('apunts (1)'), 'Apunts')
        self.assertEqual(limpiar_original('P2-20261129'), 'P2')                       # la fecha de Aula Global
        self.assertEqual(limpiar_original('Practica_2_20261129 (1)'), 'Practica 2')
        self.assertEqual(limpiar_original('Informe 20261399'), 'Informe 20261399')     # no es una fecha
        self.assertEqual(limpiar_original('20261129'), '20261129')

    def test_sin_autores(self):
        self.assertEqual(limpiar_original('Informe_Extra_Seminari_4_(u100001_i_u100002)'), 'Informe Extra Seminari 4')
        self.assertEqual(limpiar_original('Entrega_u100001_u100002_P3'), 'Entrega P3')
        self.assertEqual(limpiar_original('Lab 3 de Ana Gil (u100001) and Pau Roca (u100002)'), 'Lab 3')
        self.assertEqual(limpiar_original('Memòria P1 - u100001, u100002 y u100003'), 'Memòria P1')
        self.assertEqual(limpiar_original('Menu100001'), 'Menu100001')

    def test_ruta_valida(self):
        self.assertIsNone(ruta_valida(r'C:\a\b.pdf'))
        self.assertIn('caracteres', ruta_valida('C:\\a\\' + 'x' * 260))
        self.assertIn('no permitidos', ruta_valida(r'C:\a\b?.pdf'))


class Origen(unittest.TestCase):
    def test_aula_global(self):
        o = origen.de_texto('[ZoneTransfer]\nZoneId=3\nReferrerUrl=https://aulaglobal.upf.edu/course/view.php?id=90444\n'
                            'HostUrl=https://aulaglobal.upf.edu/pluginfile.php/123/mod_resource/content/1/tema2_ca.pdf\n')
        self.assertTrue(o.aula_global)
        self.assertEqual((o.curso, o.contexto, o.componente, o.nombre_recurso), ('90444', '123', 'mod_resource', 'tema2_ca.pdf'))
        self.assertEqual(o.claves(), [('contexto', '123'), ('curso', '90444')])

    def test_web(self):
        o = origen.de_texto('ReferrerUrl=https://dictionary.cambridge.org/x\nHostUrl=https://cdn.x.org/a.pdf')
        self.assertEqual(o.claves(), [('web', 'dictionary.cambridge.org')])
        self.assertEqual(origen.de_texto('HostUrl=about:internet').claves(), [])


class Contenido(unittest.TestCase):
    def test_reparar(self):
        self.assertEqual(contenido.reparar('N´umeros Complejos'), 'Números Complejos')
        self.assertEqual(contenido.reparar('V ECTOR S PACES (II)'), 'VECTOR SPACES (II)')
        self.assertEqual(contenido.reparar('ÀLGEBRA I ESTADÍSTICA'), 'ÀLGEBRA I ESTADÍSTICA')
        self.assertEqual(contenido.reparar('F´ ıSICA'), 'FÍSICA')


class Normas(unittest.TestCase):
    def test_categoria(self):
        o = origen.Origen()
        self.assertEqual(S.deducir_categoria('Examen final 2023 solucions', '', o, None), EXAMENES)
        self.assertEqual(S.deducir_categoria('Seminari 3', '', o, None), SEMINARIOS)
        self.assertEqual(S.deducir_categoria('Pràctica final', '', o, None), PRACTICAS)
        self.assertEqual(S.deducir_categoria('tema4 ca', '', o, None), TEORIA)

    def test_curso(self):
        self.assertEqual(S.curso_academico(['Examen 15 de gener de 2025']), '2024-25')
        self.assertEqual(S.curso_academico(['curs 2023/2024']), '2023-24')
        self.assertEqual(S.curso_academico(['final 2025'], trimestre=1), '2025-26')
        self.assertEqual(S.curso_academico(['final 2025'], trimestre=3), '2024-25')
        self.assertEqual(S.curso_academico(['recuperacio 2025'], trimestre=1, recuperacion=True), '2024-25')

    def test_examen(self):
        s = senales('Exam final sol', ['Càlcul II – 2023/2024 Examen final'])
        self.assertEqual(S.componer_nombre(EXAMENES, s, [], 'Càlcul II'), '2023-24 - Final - Soluciones')
        s = senales('parcial1', ['Midterm 1 — 3 November 2025'])
        self.assertEqual(S.componer_nombre(EXAMENES, s, [], 'X', 1), '2025-26 - Parcial 1')

    def test_tema(self):
        s = senales('Tema0 ca', ['Funcions'])
        self.assertEqual(S.componer_nombre(TEORIA, s, ['Tema 1 - Derivada.pdf']), 'Tema 0 - Funcions')
        self.assertEqual(S.componer_nombre(TEORIA, senales('tema 3', ['Integrals']), ['Tema 12 - X.pdf']),
                         'Tema 03 - Integrals')
        self.assertEqual(S.componer_nombre(TEORIA, senales('temes 1 i 2', ['Intro']), []), 'Tema 1-2 - Intro')

    def test_titulo_asignatura(self):
        s = senales('T3', ['Sistemes Operatius', 'Threads and locks'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], 'Sistemes Operatius'), 'Tema 3 - Threads and locks')
        s = senales('p2', ['FÍSICA — PHYSICS (27057/27188) PRACTICE 2: DAMPED OSCILLATIONS'])
        self.assertEqual(S.componer_nombre(PRACTICAS, s, [], 'Fonaments de Física'), 'Práctica 2 - Damped oscillations')

    def test_seminario(self):
        s = senales('seminari 4 solucions', ['Seminar 4: Recursion'])
        self.assertEqual(S.componer_nombre(SEMINARIOS, s, [], 'AED'), 'Seminario 4 - Recursion - Soluciones')

    # Casos reales de la semana del 21-10-2026, con el nombre que eligió el usuario.
    def test_informe_sin_repetir_seminario_ni_asignatura(self):
        s = senales('Informe Seminari 2 Sistemes Operatius (u100001 i u100002).docx',
                    ['Informe Seminari 2 Sistemes Operatius', 'Exercici 1 Read where a process is born'])
        self.assertEqual(S.componer_nombre(SEMINARIOS, s, [], 'Sistemes Operatius'), 'Seminario 2 - Informe')

    def test_resumen_de_varios_temas(self):
        s = senales('Apuntes de Sistemas Operativos — Temas 1 a 6',
                    ['Sistemas Operativos', 'Del computador al Sistema Operativo'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], 'Sistemes Operatius'), 'Resumen T1-T6')
        self.assertEqual(S.deducir_categoria('Temas 1 a 6', '', origen.Origen(), None), TEORIA)
        self.assertEqual(S.componer_nombre(TEORIA, senales('Resumen T1-T6'), [], 'X'), 'Resumen T1-T6')

    def test_tema_sin_repetir_el_numero(self):
        s = senales('t5', ['Tema 5: Memòria virtual'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], 'Sistemes Operatius'), 'Tema 5 - Memòria virtual')

    def test_asignatura_en_otro_idioma(self):
        self.assertEqual(S._sin_frase('Sistemas Operativos', 'Sistemes Operatius'), '')
        self.assertEqual(S._sin_frase('Problemes de Probabilidad y Estadística', 'Probabilitat i Estadística'),
                         'Problemes de')
        self.assertEqual(S._sin_frase('Sistemes de fitxers', 'Sistemes Operatius'), 'Sistemes de fitxers')
        self.assertEqual(S._sin_frase('Àlgebra', 'Àlgebra Lineal'), 'Àlgebra')          # una palabra suelta, no


    # Casos reales de noviembre y diciembre de 2026 (con nombres y NIU inventados).
    def test_autores_fuera(self):
        s = senales('Informe Extra Seminari 4 Sistemes Operatius',
                    ['Ana Pérez Gil (u100001) i Joan Puig Serra (u100002) Informe Extra Seminari 4 Sistemes Operatius'])
        self.assertEqual(S.componer_nombre(SEMINARIOS, s, [], 'Sistemes Operatius'), 'Seminario 4 - Informe Extra')

    def test_titulo_que_es_la_asignatura_en_otro_idioma(self):
        so, poo = 'Sistemes Operatius', 'Programació Orientada a Objectes'
        s = senales('T09', ['Operating systems', 'Lecture 9: Busy waiting, condition variables, semaphores'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], so), 'Tema 9 - Busy waiting, condition variables, semaphores')
        s = senales('session08', ['Session 8 – Problem solving 26858 – Object Oriented Programming'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], poo), 'Sesión 8 - Problem solving')
        s = senales('sessio05 2', ['Object-Oriented Programming', 'Parameters, Pointers and Dynamic Memory'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], poo), 'Sesión 5 - Parameters, Pointers and Dynamic Memory')
        s = senales('session09', ['Jutge.org – Exam Platform Guide', 'Purpose of this guide'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], poo), 'Sesión 9 - Exam Platform Guide')
        self.assertTrue(S.es_la_asignatura('Programación Orientada a Objetos', poo))
        self.assertFalse(S.es_la_asignatura('Introduction to operating systems', so))   # dice algo más
        self.assertFalse(S.es_la_asignatura('Problems', 'Probabilitat'))                 # una palabra: no
        self.assertEqual(S._sin_frase('Problem solving Object Oriented Programming', poo), 'Problem solving')

    def test_el_nombre_ya_dice_de_que_va(self):
        s = senales('Resumen Sistemas Operativos', ['Sistemas Operativos', 'Presentación de la asignatura'],
                    ['Sistemas Operativos', 'Apuntes de teoría · Curso 2026-2027'])
        self.assertEqual(S.componer_nombre(TEORIA, s, [], 'Sistemes Operatius'), 'Resumen Sistemas Operativos')
        s = senales('Exercises week 10', ['Week 10 - Advanced files'],          # «to be solved»: no son soluciones
                    ['Week 10 - Advanced files', 'The following exercises are to be solved in C by using the functions'])
        self.assertEqual(S.componer_nombre(EJERCICIOS, s, [], 'Sistemes Operatius'), 'Week 10 - Advanced files')
        self.assertEqual(S.elegir_titulo(senales('CV Nom Cognom - Colònies amb foto', ['CV Nom Cognom', 'Contacte'])),
                         'CV Nom Cognom - Colònies amb foto')
        self.assertEqual(S.elegir_titulo(senales('Derivades parcials v2 final', ['Derivades parcials'])),
                         'Derivades parcials')                                     # una versión no es un tema

    def test_lo_que_acompana_al_examen(self):
        s = senales('instruccion', ['MANUAL DE INSTRUCCIONES DEL EXAMEN'],
                    ['MANUAL DE INSTRUCCIONES DEL', 'EXAMEN', '1. Fecha, horario y ubicación'])
        self.assertEqual(S.componer_nombre(EXAMENES, s, [], 'X', 1), 'Manual de instrucciones del examen')
        s = senales('Examen final 2025', ['Examen final'], ["Instruccions: respon a l'espai indicat"])
        self.assertEqual(S.componer_nombre(EXAMENES, s, [], 'X', 1), '2025-26 - Final')    # el examen, sí
        recu = 'Recu 2020 Programació orientada a Objectes (enunciats)'
        self.assertEqual(S.deducir_categoria(recu, '', origen.Origen(), None), EXAMENES)
        self.assertEqual(S.componer_nombre(EXAMENES, senales(recu), [], 'X', 1), '2019-20 - Recuperación')

    def test_teoria_del_seminario(self):
        s = senales('s6 theory ca', ['Seminari 6 — Teoria: Crides al sistema i planificador, un repàs'])
        self.assertEqual(S.componer_nombre(SEMINARIOS, s, [], 'Sistemes Operatius'),
                         'Seminario 6 - Teoria - Crides al sistema i planificador, un repàs')
        s = senales('Seminar 3-1', ['Seminar 3 - Signal handling'])
        self.assertEqual(S.componer_nombre(SEMINARIOS, s, [], 'Sistemes Operatius'), 'Seminario 3 - Signal handling')


class Zips(unittest.TestCase):
    def test_nombres_y_estructura(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, 'P3.zip')
            with zipfile.ZipFile(ruta, 'w') as z:
                z.writestr('P3/main.c', 'int main(){}')
                z.writestr('P3/Pra\u0301ctica.txt', 'x')         # NFD, como los zips de Mac
                z.writestr('__MACOSX/P3/._main.c', 'x')
                z.writestr('P3/../../malo.txt', 'x')
            info = zips.analizar(ruta)
            self.assertEqual(info.raiz_unica, 'P3')
            self.assertTrue(info.tiene_codigo)
            self.assertEqual(sorted(r for _, r in info.miembros), ['P3\\Práctica.txt', 'P3\\main.c'])
            dest = [d2 for _, d2 in zips.destinos(info, r'C:\x', 'Práctica 3')]
            self.assertIn(r'C:\x\Práctica 3\main.c', dest)

    def test_en_la_uni_la_carpeta_sigue_las_normas(self):
        """«P2.zip» se descomprimió en «P2» y el usuario lo deshizo (23-10-2026): debe ser «Práctica 2»."""
        with tempfile.TemporaryDirectory() as d:
            practicas = os.path.join(d, 'O', 'U', '2n - T1 - Sistemes Operatius', '4 - Prácticas')
            os.makedirs(practicas)
            ruta = os.path.join(d, 'P2.zip')
            with zipfile.ZipFile(ruta, 'w') as z:
                z.writestr('P2.pdf', 'x')
                z.writestr('Code/fibonacci.c', 'int main(){}')
            cfg = Config(descargas=d, onedrive=os.path.join(d, 'O'), universidad='U', datos=d)
            sg = S.Sugeridor(cfg, types.SimpleNamespace(buscar=lambda claves: []), None, Perfil())
            s = sg.sugerir(ruta)
            self.assertEqual(sg.nombre_para(s, practicas), 'Práctica 2')
            self.assertEqual(sg.nombre_para(s, os.path.join(d, 'O', 'Otra')), 'P2')     # fuera de la uni, tal cual


class Carpetas(unittest.TestCase):
    """Dónde va: la asignatura que dice el nombre, la subcarpeta de los de nombre parecido y nunca dentro de un repo."""
    POO = os.path.join('U', '2n - T1 - Programació Orientada a Objectes')
    DA = os.path.join('U', "2n - T1 - Disseny d'Algorismes")
    MAT = os.path.join('U', '_Matrícula y planificación')

    def montar(self, d, filas):
        cfg = Config(descargas=os.path.join(d, 'D'), onedrive=os.path.join(d, 'O'), universidad='U', datos=d)
        for rel, _, _ in filas:
            os.makedirs(os.path.join(cfg.onedrive, os.path.dirname(rel)), exist_ok=True)
        perfil = Perfil()
        perfil.construir(filas)
        return cfg, S.Sugeridor(cfg, types.SimpleNamespace(buscar=lambda claves: []), None, perfil)

    def asignaturas(self, d):
        return self.montar(d, [
            (os.path.join(self.POO, '1 - Teoría', 'Sesión 1.pdf'), 'classes objects inheritance polymorphism exam', 0),
            (os.path.join(self.DA, '1 - Teoría', 'Tema 1.pdf'), 'algorithms recursion sorting graphs complexity exam', 0)])

    def test_el_nombre_dice_la_asignatura(self):
        """«Final 2018 Programació Orientada a Objectes» fue a Disseny d'Algorismes (8-12-2026)."""
        with tempfile.TemporaryDirectory() as d:
            cfg, sg = self.asignaturas(d)
            texto = tokenizar('exam recursion sorting classes')                # se parece más a lo de DA
            self.assertEqual(sg._donde(origen.Origen(), texto, senales('Examen 2018'))[0],
                             os.path.join(cfg.onedrive, self.DA))
            for s in (senales('Final 2018 Programació Orientada a Objectes (enunciats)'),
                      senales('Ejercicio 1 Clase 7 POO'),                           # por las siglas
                      senales('exam', ['Object-Oriented Programming'])):            # en otro idioma, en el título
                carpeta, motivo, _ = sg._donde(origen.Origen(), texto, s)
                self.assertEqual(carpeta, os.path.join(cfg.onedrive, self.POO), s)
                self.assertIn('el nombre dice la asignatura', motivo)

    def test_subcarpeta_de_los_parecidos(self):
        with tempfile.TemporaryDirectory() as d:
            cv = os.path.join(self.MAT, 'Curriculum Vitae')
            cfg, sg = self.montar(d, [
                (os.path.join(cv, 'CV Nom Cognom - Colònies sense foto.docx'), 'contacte experiencia', 0),
                (os.path.join(cv, 'CV Nom Cognom - Informàtica amb foto.docx'), 'contacte experiencia', 0),
                (os.path.join(self.MAT, 'Impreso de matrícula 2025-26.pdf'), 'matricula import', 0),
                (os.path.join(self.MAT, 'Resguard Matrícula A1.pdf'), 'matricula resguard', 0)])
            carpeta, motivo, _ = sg._donde(origen.Origen(), tokenizar('contacte experiencia'),
                                           senales('CV Nom Cognom - Colònies amb foto'))
            self.assertEqual(carpeta, os.path.join(cfg.onedrive, cv))
            carpeta, _, _ = sg._donde(origen.Origen(), tokenizar('matricula resguard'), senales('Resguard Matrícula C1'))
            self.assertEqual(carpeta, os.path.join(cfg.onedrive, self.MAT))      # los parecidos están sueltos

    def test_no_se_mete_en_un_repo_por_un_duplicado(self):
        """Un PDF idéntico al que trae un repo clonado (egos-2000, noviembre de 2026) no va dentro del repo."""
        with tempfile.TemporaryDirectory() as d:
            cfg, sg = self.asignaturas(d)
            repo = os.path.join(cfg.onedrive, self.POO, '4 - Prácticas', 'repo')
            os.makedirs(os.path.join(repo, '.git'))
            os.makedirs(os.path.join(repo, 'docs'))
            teoria = os.path.join(cfg.onedrive, self.POO, '1 - Teoría')
            s = types.SimpleNamespace(es_zip=False, carpeta=teoria, nombre='Guía', motivo='', seguro=False,
                                      duplicados=[S.Aviso('identico', '', os.path.join(repo, 'docs', 'guia.pdf'))])
            sg.junto_al_duplicado(s)
            self.assertEqual((s.carpeta, s.nombre), (teoria, 'Guía'))
            s.duplicados = [S.Aviso('identico', '', os.path.join(teoria, 'Guía de la plataforma.pdf'))]
            sg.junto_al_duplicado(s)
            self.assertEqual((s.carpeta, s.nombre), (teoria, 'Guía de la plataforma'))


class Aprendido(unittest.TestCase):
    def test_editar_sin_perder_lo_suyo(self):
        with tempfile.TemporaryDirectory() as d:
            arch = os.path.join(d, 'aprendido.txt')
            with open(arch, 'w', encoding='utf-8') as f:
                f.write('# mi comentario\ncurso 1 = A\nweb x.com = B\n')
            a = aprendizaje.Aprendido(arch, d)
            a.aprender({('curso', '1'): 'C', ('curso', '2'): 'D'})
            with open(arch, encoding='utf-8') as f:
                texto = f.read()
            self.assertIn('# mi comentario', texto)
            self.assertIn('curso 1 = C', texto)
            self.assertIn('curso 2 = D', texto)
            self.assertEqual(a.buscar([('web', 'X.com')]), [(('web', 'X.com'), 'B')])

    def test_sin_lineas_en_blanco_de_mas(self):
        with tempfile.TemporaryDirectory() as d:
            arch = os.path.join(d, 'aprendido.txt')
            with open(arch, 'w', encoding='utf-8') as f:
                f.write('# cabecera\n\ncurso 1 = A\nweb x.com = B\n')
            a = aprendizaje.Aprendido(arch, d)
            a.aprender({('contexto', '5'): 'C'})
            a.aprender({('contexto', '6'): 'D'})
            with open(arch, encoding='utf-8') as f:
                self.assertEqual(f.read(), '# cabecera\n\ncurso 1 = A\nweb x.com = B\ncontexto 5 = C\ncontexto 6 = D\n')

    def test_web_contradicha_deja_de_decidir(self):
        """Una web que no es genérica pero de la que bajas cosas para sitios distintos: se olvida, no se pisa."""
        with tempfile.TemporaryDirectory() as d:
            arch = os.path.join(d, 'aprendido.txt')
            with open(arch, 'w', encoding='utf-8') as f:
                f.write('# cabecera\nweb x.com = U\\A\ncurso 7 = U\\A\n')
            cfg = Config(descargas=d, onedrive=d, universidad='U', datos=d)
            yo = types.SimpleNamespace(cfg=cfg, aprendido=aprendizaje.Aprendido(arch, d))
            s = types.SimpleNamespace(origen=origen.de_texto('HostUrl=https://x.com/a.pdf'))
            Ejecutor._aprender(yo, s, os.path.join(d, 'U', 'A'))          # el mismo sitio: sigue
            self.assertEqual(yo.aprendido.regla('web', 'x.com'), 'U\\A')
            Ejecutor._aprender(yo, s, os.path.join(d, 'Otra'))             # otro: deja de fiarse
            self.assertIsNone(yo.aprendido.regla('web', 'x.com'))
            self.assertEqual(yo.aprendido.regla('curso', '7'), 'U\\A')     # lo demás, intacto
            Ejecutor._aprender(yo, s, os.path.join(d, 'Otra'))             # sin regla: vuelve a aprender
            self.assertEqual(yo.aprendido.regla('web', 'x.com'), 'Otra')

    def test_web_generica_no_decide_aunque_se_aprendiera(self):
        """El 26-10-2026 aprendió «web claude.ai = …\\1 - Teoría»: todo lo de claude.ai habría ido ahí."""
        with tempfile.TemporaryDirectory() as d:
            teoria = os.path.join(d, 'O', 'U', 'A', '1 - Teoría')
            os.makedirs(teoria)
            arch = os.path.join(d, 'aprendido.txt')
            with open(arch, 'w', encoding='utf-8') as f:
                f.write('web claude.ai = U\\A\\1 - Teoría\nweb cambridge.org = U\\A\\1 - Teoría\n')
            cfg = Config(descargas=d, onedrive=os.path.join(d, 'O'), universidad='U', datos=d,
                         webs_genericas={'claude.ai'})
            sg = S.Sugeridor(cfg, aprendizaje.Aprendido(arch, cfg.onedrive), None, Perfil())
            carpeta, motivo, seguro = sg._donde(origen.de_texto('HostUrl=https://claude.ai/api/files/x'), [])
            self.assertNotEqual(carpeta, teoria)
            self.assertFalse(seguro)
            self.assertNotIn('web nueva', motivo)                    # tampoco promete aprenderla
            carpeta, _, seguro = sg._donde(origen.de_texto('HostUrl=https://cambridge.org/x.pdf'), [])
            self.assertEqual((carpeta, seguro), (teoria, True))       # las demás webs, como siempre

    def test_identico_es_igual(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = (os.path.join(d, n) for n in 'abc')
            for ruta, texto in ((a, 'hola'), (b, 'hola'), (c, 'adiós')):
                with open(ruta, 'w', encoding='utf-8') as f:
                    f.write(texto)
            s = types.SimpleNamespace(tam=os.path.getsize(a), hash=huella(a))
            self.assertTrue(S.Sugeridor.es_igual(b, s))
            self.assertFalse(S.Sugeridor.es_igual(c, s))
            self.assertFalse(S.Sugeridor.es_igual(os.path.join(d, 'no'), s))


if __name__ == '__main__':
    unittest.main()
