"""Carpeta y nombre sugeridos para una descarga, y avisos de duplicados."""
import os
import re
from dataclasses import dataclass, field

from . import carpetas as C
from . import contenido, zips
from . import origen as O
from .huellas import huella
from .nombres import capitalizar, clave, limpiar_original, nfc, partir_ext, recortar, sanear, sin_autores, sin_tildes
from .perfil import STOP, tokenizar


def _n(s: str) -> str:
    return sin_tildes(nfc(s)).lower().replace('_', ' ')


# ── Palabras estables ───────────────────────────────────────────────────────
# (?![a-z]) en vez de \b: «tema4», «seminari3» también cuentan.
EXAM_FUERTE = re.compile(r'\b(examen|examens|examenes|exam|exams|parcial|parcials|parciales|midterm|'
                         r'recuperacio|recuperacion|recu|resit|simulacre|simulacro|extraordinari[ao]?)(?![a-z])')
EXAM_DEBIL = re.compile(r'\b(final|finals|control|test|quiz)(?![a-z])')
SEMINARIO = re.compile(r'\b(seminari|seminaris|seminario|seminarios|seminar|seminars)(?![a-z])|\bsem\s?\d')
PRACTICA = re.compile(r'\b(practica|practiques|practicas|lab|labs|laboratori|laboratorio|laboratory|'
                      r'assignment|projecte|proyecto|project)(?![a-z])|\bp\d{1,2}\b')
EJERCICIOS = re.compile(r'\b(exercicis?|ejercicios?|exercises?|problemes|problemas|problems|llista|'
                        r'lista|hoja|problem set)(?![a-z])')
TEORIA_RX = re.compile(r'\b(tema|temes|temas|teoria|apunts|apuntes|transparencies|diapositives|slides|'
                       r'lecture|unitat|unidad|chapter|capitol)(?![a-z])|\bt\d{1,2}\b')

SOL = re.compile(r'\b(sol|sols|solucio|solucions|solucion|soluciones|solution|solutions|solved|resolt|resolts|'
                 r'resuelto|resueltos|resolucio|resolucion|correccio|correccion|respostes|respuestas|answers)\b')
# En el texto, solo las palabras claras: «to be solved», «sol·licitud» o «answer the questions» no son soluciones.
SOL_LINEAS = re.compile(r'\b(solucio|solucions|solucion|soluciones|solution|solutions|resolts|resueltos|'
                        r'correccio|correccion|respostes|respuestas)\b')
ENUNC = re.compile(r'\b(enunciat|enunciats|enunciado|enunciados|statement)\b')
ENTREGA = re.compile(r'\b(entrega|lliurament|submission|entregable)\b')

TEMA_N = re.compile(r'\b(?:tema|temes|temas|unitat|unidad|unit|chapter|capitol|capitulo|lecture|leccio|leccion|'
                    r'lesson|t)\s*[-.]?\s*(\d{1,2})(?:\s*(?:-|a|i|y|&|and)\s*(?:t\s*)?(\d{1,2}))?\b')
# Varios temas juntos con alguna de estas palabras: un resumen («Resumen T1-T6»).
RESUMEN = re.compile(r'\b(resumen|resumenes|resum|resums|summary|apuntes|apunts|esquema|esquemas|notes)\b')
SEM_N = re.compile(r'\b(?:seminari|seminario|seminar|sem)\s*[-.]?\s*(\d{1,2})\b')
PRAC_N = re.compile(r'\b(?:practica|practiques|practicas|lab|laboratori|laboratorio|p)\s*[-.]?\s*(\d{1,2})\b')
SES_N = re.compile(r'\b(?:sessio|sesion|session)\s*[-.]?\s*(\d{1,2})\b')
CLASE = re.compile(r'\b(classe|clase|class)\b')
FECHA = re.compile(r'\b(20\d\d)[-./](\d{1,2})[-./](\d{1,2})\b|\b(\d{1,2})[-./](\d{1,2})[-./](20\d\d)\b')
CURSO = re.compile(r'\b(20\d\d)\s*[-/]\s*(?:20)?(\d\d)\b')
MESES = {'gener': 1, 'enero': 1, 'january': 1, 'febrer': 2, 'febrero': 2, 'february': 2, 'marc': 3,
         'marzo': 3, 'march': 3, 'abril': 4, 'april': 4, 'maig': 5, 'mayo': 5, 'may': 5, 'juny': 6,
         'junio': 6, 'june': 6, 'juliol': 7, 'julio': 7, 'july': 7, 'setembre': 9, 'septiembre': 9,
         'september': 9, 'octubre': 10, 'october': 10, 'novembre': 11, 'noviembre': 11, 'november': 11,
         'desembre': 12, 'diciembre': 12, 'december': 12}
MES_ANO = re.compile(r'\b(' + '|'.join(MESES) + r')\w*\s*(?:de |del |d\')?\s*(20\d\d)\b')
ANO = re.compile(r'\b(20[012]\d)\b')
IDIOMA_FINAL = re.compile(r'[\s-]+(ca|cat|es|esp|en|eng)$', re.I)
PREFIJO_TITULO = re.compile(
    r'^\s*(tema|temes|temas|unitat|unidad|unit|chapter|cap[ií]tol|cap[ií]tulo|lecture|seminari|seminario|seminar|'
    r'pr[àáa]ctica|practice|practical|lab|laboratori|laboratorio|sessi[óo]|sesi[óo]n|session|exercise|'
    r'exercici|ejercicio|t(?=\s?\d))\s*\d{1,2}(\s*[-–a]\s*\d{1,2})?\b\s*[-–:.)]*\s*', re.I)
# Palabras que solas no son un título.
GENERICOS = {'physics', 'fisica', 'matematiques', 'matematicas', 'mathematics', 'calculus', 'calcul', 'calculo',
             'algebra', 'lineal', 'linear', 'tema', 'lab', 'session', 'practice', 'seminar', 'unit',
             'introduccion', 'introduccio', 'introduction', 'presentacio', 'presentacion', 'presentation',
             'index', 'indice', 'contents', 'continguts', 'resum', 'summary', 'grup', 'grupo', 'group'}
QUITAR_TITULO = re.compile(r'\b(solucions|soluciones|solutions|enunciat|enunciado|amb solucions|'
                           r'con soluciones)\b', re.I)
# Cómo se nombra cada serie en un título (para no repetir «Seminari 2» detrás de «Seminario 2 - …»).
PALABRAS_SEM = r'seminari|seminario|seminar|sem'
PALABRAS_PRAC = r'pr[àáa]ctica|pr[àáa]cticas|pr[àáa]ctiques|lab|laboratori|laboratorio|p'
PALABRAS_TEMA = r'tema|temes|temas|t'
# Lo que acompaña a un examen sin ser el examen: se queda en Exámenes, pero con su título, no «2026-27 - Final».
SOBRE_EXAMEN = re.compile(r'\b(instrucci\w*|instruct\w*|guia|guide|manual|normativa|normas|normes|rules|plataforma|'
                          r'platform|horari\w*|schedule|timetable|calendari\w*|calendar|informacio|informacion|'
                          r'information)\b')
TEORIA_SEM = re.compile(r'\b(teoria|theory)\b')
# Palabras que no describen de qué va un archivo (el tipo, la serie, la semana…): «Exercises week 10».
NO_DESCRIBEN = re.compile('|'.join(rx.pattern for rx in (EXAM_FUERTE, EXAM_DEBIL, SEMINARIO, PRACTICA, EJERCICIOS,
                                                         TEORIA_RX, SOL, ENUNC, ENTREGA, CLASE)) +
                          r'|\b(sessio|sesion|session|week|weeks|setmana|semana|part|parte|bloc|bloque|block|'
                          r'document|documento|fitxer|archivo|file|def|definitiu|definitivo|draft|borrador|esborrany|'
                          r'old|antic|antiguo)\b')


@dataclass
class Aviso:
    tipo: str        # identico, casi, version, enunciado_sobra, soluciones_existen, carpeta_existe
    texto: str
    ruta: str = ''
    opcion: str = ''               # texto de la casilla, si la hay
    marcado: bool = True
    permite_descartar: bool = False


@dataclass
class Sugerencia:
    archivo: str
    carpeta: str
    nombre: str
    ext: str
    motivo: str
    seguro: bool
    origen: O.Origen
    contenido: contenido.Contenido
    hash: str
    tam: int
    zip: zips.InfoZip | None = None
    senales: dict = field(default_factory=dict)
    duplicados: list[Aviso] | None = None

    @property
    def es_zip(self) -> bool:
        return self.zip is not None and not self.zip.error


# ── Deducciones ─────────────────────────────────────────────────────────────
def deducir_categoria(t_nombre: str, t_lineas: str, o: O.Origen, z: zips.InfoZip | None) -> str | None:
    for texto, fuerte in ((_n(t_nombre), True), (_n(t_lineas), False)):
        if EXAM_FUERTE.search(texto):
            return C.EXAMENES
        if SEMINARIO.search(texto):
            return C.SEMINARIOS
        if PRACTICA.search(texto):
            return C.PRACTICAS
        if fuerte and EXAM_DEBIL.search(texto):
            return C.EXAMENES
        if EJERCICIOS.search(texto):
            return C.EJERCICIOS
        if TEORIA_RX.search(texto):
            return C.TEORIA
    if (z and z.tiene_codigo) or o.es_entrega:
        return C.PRACTICAS
    return None


def curso_academico(textos: list[str], trimestre: int | None = None, recuperacion: bool = False,
                    creado: tuple[int, int] | None = None) -> str | None:
    """«2024-25» a partir de lo que diga el documento: curso, mes y año, fecha o, en último caso, el año."""
    def curso(ano, mes):
        if not 1 <= mes <= 12:
            return None
        inicio = ano if mes >= 9 else ano - 1
        return f'{inicio}-{(inicio + 1) % 100:02d}'

    textos = [_n(t) for t in textos if t]
    for t in textos:
        for m in CURSO.finditer(t):
            a, b = int(m.group(1)), int(m.group(2))
            if b == (a + 1) % 100:
                return f'{a}-{b:02d}'
        if m := MES_ANO.search(t):
            return curso(int(m.group(2)), MESES[m.group(1)])
        if m := FECHA.search(t):
            return curso(int(m.group(1)), int(m.group(2))) if m.group(1) else curso(int(m.group(6)), int(m.group(5)))
    ano = next((int(m.group(1)) for t in textos if (m := ANO.search(t))), None)
    if creado and (ano is None or creado[0] == ano):
        return curso(*creado)            # el PDF se hizo ese mes: casi siempre, el del examen
    if ano:
        # Solo el año: los exámenes del T1 (salvo la recuperación de julio) son de oct.-dic.
        return curso(ano, 11 if trimestre == 1 and not recuperacion else 6)
    return None


def _tipo_examen(t: str) -> str:
    if re.search(r'\b(recuperacio|recuperacion|recu|resit|extraordinari[ao]?)\b', t):
        return 'Recuperación'
    if re.search(r'\b(parcial|parcials|parciales|midterm)\b', t):
        n = re.search(r'\b(?:parcial|midterm)\s*(\d)\b|\b(\d)\s*(?:r|er|o|º|n)?\s*parcial', t)
        if not n and re.search(r'\b(primer|first)\s+parcial', t):
            return 'Parcial 1'
        if not n and re.search(r'\b(segon|segundo|second)\s+parcial', t):
            return 'Parcial 2'
        return f'Parcial {n.group(1) or n.group(2)}' if n else 'Parcial'
    if re.search(r'\bcontrol\b', t):
        return 'Control'
    if re.search(r'\b(test|quiz)\b', t):
        return 'Test'
    if re.search(r'\b(simulacre|simulacro|mock)\b', t):
        return 'Simulacro'
    return 'Final'


def _raiz(w: str) -> str:
    """Las 4 primeras letras, sin tildes y con la y como i: «Operating systems» y «Sistemes Operatius» comparten
    raíces (sist, oper); «Object-Oriented Programming» y «Programació Orientada a Objectes», también."""
    return sin_tildes(w).lower().replace('y', 'i')[:4]


def _cuentan(texto: str) -> list[re.Match]:
    return [m for m in re.finditer(r'[^\W\d_]{3,}', texto)
            if sin_tildes(m.group()).lower() not in STOP and not re.fullmatch(r'(?i)iii', m.group())]


def _raices(texto: str) -> set[str]:
    return {_raiz(m.group()) for m in _cuentan(texto)}


def es_la_asignatura(texto: str, asignatura: str) -> bool:
    """¿Es solo el nombre de la asignatura, en el idioma que sea y en cualquier orden? (con dos palabras o más
    en los dos: con una sola, cuatro letras se parecen demasiado)."""
    r, a = _raices(texto), _raices(asignatura)
    return len(r) >= 2 and len(a) >= 2 and r <= a


def _sin_frase(texto: str, frase: str) -> str:
    """Quita «frase» (el nombre de la asignatura) de donde esté, aunque cambie el idioma, el orden o la terminación
    de las palabras: «Sistemes Operatius», «Sistemas Operativos», «Operating Systems». Solo nombres de dos palabras
    o más (una sola es arriesgado)."""
    objetivo = sorted(_raiz(m.group()) for m in _cuentan(frase))
    if len(objetivo) < 2:
        return texto
    palabras = _cuentan(texto)
    for i in range(len(palabras) - len(objetivo) + 1):
        if sorted(_raiz(m.group()) for m in palabras[i:i + len(objetivo)]) == objetivo:
            return f'{texto[:palabras[i].start()]} {texto[palabras[i + len(objetivo) - 1].end():]}'.strip()
    return texto


def _sin_numero_repetido(titulo: str, palabras: str, n: int) -> str:
    """El título sin lo que ya dice el principio del nombre: «Seminario 2 - Informe Seminari 2» → «Informe»."""
    t = re.sub(rf'(?i)\b(?:{palabras})\s*[-.]?\s*0?{n}\b', ' ', titulo)
    t = re.sub(r'\s+', ' ', t).strip(' -–:.,;')
    return t if tokenizar(t) else ''


def limpiar_titulo(titulo: str, asignatura: str = '', evitar: set[str] = frozenset()) -> str:
    """Quita del título lo que ya dice el nombre: «Tema 3:», la asignatura, códigos, «Soluciones»…

    «evitar» son las palabras que salen en casi todo lo de la asignatura (su nombre en inglés,
    por ejemplo): un trozo hecho solo de ellas no es un título.
    """
    de_asignatura = set(tokenizar(asignatura)) | GENERICOS | evitar
    t = sin_autores(nfc(titulo).replace('​', ''))
    t = re.sub(r'\(?\b(last update|[úu]ltima actualizaci[óo]n|darrera actualitzaci[óo]).*$', '', t, flags=re.I)
    t = re.sub(r'\b20\d\d\s*[-/]\s*(20)?\d\d\b', '', t)                # «2024-25»
    partes = re.split(r'(\s+[—–|]\s+|:\s+|\s+-\s+|\.\s+)', t)
    res = ''
    for i in range(0, len(partes), 2):
        trozo = re.sub(r'^\(\w{1,5}\)\s*', '', partes[i].strip())       # «(B1) …»
        trozo = PREFIJO_TITULO.sub('', trozo)
        trozo = QUITAR_TITULO.sub('', trozo)
        trozo = re.sub(r'\s*\(\d[\d/ ,]*\)', '', trozo)                  # «(27057/27188)»
        trozo = re.sub(r'(?<![\d.,])\b\d{5}\b(?![\d.,])', '', trozo)     # el código de la asignatura: «26858»
        if re.fullmatch(r'(?i)[\w-]+(\.[\w-]+)*\.(org|com|net|edu|es|cat|eu|io|dev)', trozo.strip()):
            continue                                                     # «Jutge.org – Exam Platform Guide»
        trozo = _sin_frase(trozo, asignatura)                            # «Informe … Sistemes Operatius»
        trozo = re.sub(r'\b(continguts|contenidos|contents|[ií]ndex|[ií]ndice|outline)\s*$', '', trozo, flags=re.I)
        if trozo.count('(') != trozo.count(')'):
            trozo = trozo.replace('(', '').replace(')', '')
        # «Calculus I Derivada…»: fuera el nombre de la asignatura con su número romano del principio.
        w = trozo.split()
        for j in range(1, min(4, len(w) - 1)):
            if re.fullmatch(r'(?i)i{1,3}|iv', w[j]):
                if all(sin_tildes(x).lower().strip('.,') in de_asignatura for x in w[:j]):
                    trozo = ' '.join(w[j + 1:])
                break
        trozo = IDIOMA_FINAL.sub('', trozo).strip(' -–:.,;')
        palabras = set(tokenizar(trozo))
        if trozo and palabras and not palabras <= de_asignatura and not es_la_asignatura(trozo, asignatura):
            sep = partes[i - 1] if i and res else ''
            res += ('. ' if sep.strip() == '.' else ' - ' if sep else '') + trozo
    t = re.sub(r'\s+', ' ', res).strip(' -–:.,;')
    if len(t) > 70:
        t = t[:70].rsplit(' ', 1)[0].rstrip(' -–:.,;')
    return capitalizar(t) if t else ''


def _palabras(s: str) -> list[str]:
    return re.findall(r'[a-z0-9]+', _n(s))


def _amplia(largo: str, corto: str) -> bool:
    """¿«largo» es «corto» con algo más que sí dice algo? «CV Nom Cognom - Colònies amb foto» amplía «CV Nom
    Cognom»; «Derivades parcials v2 final» no amplía «Derivades parcials» (una versión no es un tema)."""
    a, b = _palabras(largo), _palabras(corto)
    i = next((i for i in range(len(a) - len(b) + 1) if a[i:i + len(b)] == b), None) if 0 < len(b) < len(a) else None
    if i is None:
        return False
    resto = ' '.join(a[:i] + a[i + len(b):])
    return bool(set(tokenizar(resto)) - GENERICOS) and not NO_DESCRIBEN.search(resto) and not re.search(
        r'\b(v\d+|\d+|copia|copy|final|versio|version|nou|nuevo|nueva|new)\b', resto)


def elegir_titulo(s: dict, asignatura: str = '') -> str:
    """El primer candidato que dice algo: ni vacío ni solo el nombre de la asignatura. Si el nombre del archivo
    dice lo mismo que el título y algo más, el nombre."""
    evitar = s.get('evitar', set())
    propio = limpiar_titulo(s['limpio'], asignatura, evitar)
    for cand in s['titulos'] + [s['recurso'], s['limpio']]:
        if t := limpiar_titulo(cand, asignatura, evitar):
            return propio if _amplia(propio, t) else t
    return ''


def descriptivo(limpio: str) -> bool:
    """¿El nombre del archivo ya dice de qué va? (dos palabras o más que no son el tipo, la serie ni la fecha:
    «Resumen Sistemas Operativos» sí; «Exercises week 10» o «T14 summary» no)"""
    return len([w for w in tokenizar(limpio) if w not in GENERICOS and not NO_DESCRIBEN.search(w)]) >= 2


def _ancho(palabra: str, n: int, hermanos: list[str]) -> str:
    """Ceros a la izquierda solo si la serie llega a 10."""
    dos = n >= 10 or any(
        (m := re.match(rf'{palabra} (\d+)', h)) and (len(m.group(1)) == 2 or int(m.group(1)) >= 10)
        for h in hermanos)
    return f'{n:02d}' if dos else str(n)


def componer_nombre(categoria: str | None, s: dict, hermanos: list[str], asignatura: str = '',
                    trimestre: int | None = None) -> str:
    """Nombre según las normas del apartado 1 del traspaso (sin extensión)."""
    t = _n(f"{s['limpio']} {s['recurso']} {' '.join(s['titulos'])}")
    t_lineas = _n(' '.join(s['lineas'][:3]))
    titulo = elegir_titulo(s, asignatura)
    sol = bool(SOL.search(t) or SOL_LINEAS.search(t_lineas))
    tipo_doc = 'Soluciones' if sol else 'Entrega' if ENTREGA.search(t) else 'Enunciado' if ENUNC.search(t) else ''

    def unir(*partes):
        return ' - '.join(p for p in partes if p)

    if categoria == C.EXAMENES and SOBRE_EXAMEN.search(_n(' '.join([s['limpio'], s['recurso']] + s['titulos'][:1]))):
        return titulo or capitalizar(s['limpio'])     # «Manual de instrucciones del examen», la guía de la plataforma…
    if categoria == C.EXAMENES:
        tipo = _tipo_examen(t)
        ano = curso_academico([f"{s['limpio']} {s['recurso']} {' '.join(s['titulos'])}", ' '.join(s['lineas'][:8])],
                              trimestre, tipo == 'Recuperación', s.get('creado'))
        return unir(ano, tipo, 'Soluciones' if sol else '')
    if categoria == C.SEMINARIOS and (m := SEM_N.search(t)):
        n = int(m.group(1))
        resto = _sin_numero_repetido(titulo, PALABRAS_SEM, n)
        # La teoría del seminario («s6_theory_ca», «Seminari 6 — Teoria: …»): «Seminario 6 - Teoria - …».
        teoria = TEORIA_SEM.search(_n(f"{s['limpio']} {s['recurso']}")) or re.search(
            rf'\b(?:{PALABRAS_SEM})\s*0?{n}\s*[-.:]*\s*{TEORIA_SEM.pattern}', _n(' '.join(s['titulos'][:2])))
        if teoria:
            resto = re.sub(r'(?i)^(teor[ií]a|theory)\b[\s:.,-]*', '', resto)
        return unir(f"Seminario {_ancho('Seminario', n, hermanos)}", 'Teoria' if teoria else '', resto, tipo_doc)
    if categoria == C.PRACTICAS and (m := PRAC_N.search(t)):
        n = int(m.group(1))
        return unir(f"Práctica {_ancho('Práctica', n, hermanos)}", _sin_numero_repetido(titulo, PALABRAS_PRAC, n),
                    tipo_doc)
    if re.search(r'\b(sessio|sesion|session)\b', t) and (m := FECHA.search(t)):
        a, mes, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(5), m.group(4))
        return unir(f'Sesión {a}-{int(mes):02d}-{int(d):02d}', titulo)
    if m := SES_N.search(t):
        return unir(f"Sesión {_ancho('Sesión', int(m.group(1)), hermanos)}", titulo)
    if CLASE.search(t) and (m := FECHA.search(t)):
        a, mes, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(5), m.group(4))
        return f'Clase {a}-{int(mes):02d}-{int(d):02d}'
    if categoria in (C.TEORIA, None) and (m := TEMA_N.search(t)):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) and int(m.group(2)) > a else None
        if b and RESUMEN.search(t):                     # apuntes de varios temas juntos
            return f'Resumen T{a}-T{b}'
        num = _ancho('Tema', max(a, b or 0), hermanos)
        ancho = len(num) if max(a, b or 0) < 10 else 2
        tema = f'Tema {a:0{ancho}d}' + (f'-{b:0{ancho}d}' if b else '')
        return unir(tema, titulo if b else _sin_numero_repetido(titulo, PALABRAS_TEMA, a))
    # El nombre del archivo, si ya dice de qué va: el título del PDF puede ser el de una sección («Resumen Sistemas
    # Operativos», cuyo primer apartado es «Presentación de la asignatura»).
    nombre = capitalizar(s['limpio']) if descriptivo(s['limpio']) or not titulo else titulo
    if sol and categoria == C.EJERCICIOS and 'soluciones' not in _n(nombre):
        nombre = unir(nombre, 'Soluciones')
    return nombre


class Sugeridor:
    UMBRAL = 0.03

    def __init__(self, cfg, aprendido, indice, perfil):
        self.cfg, self.aprendido, self.indice, self.perfil = cfg, aprendido, indice, perfil
        self.words = None                     # copias Word de los Docs, para el aviso de PDF definitivo

    def sugerir(self, archivo: str) -> Sugerencia:
        base, ext = partir_ext(os.path.basename(archivo))
        o = O.leer(archivo)
        z = zips.analizar(archivo) if ext == '.zip' else None
        c = contenido.Contenido() if z else contenido.analizar(archivo)
        s = {'limpio': limpiar_original(base),
             'recurso': limpiar_original(partir_ext(o.nombre_recurso)[0]) if o.nombre_recurso else '',
             'titulos': c.titulos, 'lineas': c.lineas, 'creado': c.creado,
             'zip': ' '.join(rel for _, rel in z.miembros[:200]) if z else ''}
        tokens = tokenizar(f"{s['limpio']} {s['recurso']} {' '.join(c.titulos)} {c.texto[:6000]} {s['zip']}")
        carpeta, motivo, seguro = self._donde(o, tokens, s)

        asig = C.asignatura_de(carpeta, self.cfg.ruta_uni)
        if asig and os.path.normcase(carpeta) in (os.path.normcase(asig.ruta), os.path.normcase(asig.base())):
            cat = deducir_categoria(f"{s['limpio']} {s['recurso']} {c.titulo}", ' '.join(c.lineas[:6]), o, z) \
                or self.perfil.categoria(os.path.relpath(asig.ruta, self.cfg.onedrive), tokens) \
                or (C.TEORIA if ext == '.pdf' else C.OTROS)
            carpeta = asig.categoria(cat)
        sug = Sugerencia(archivo, carpeta, '', ext, motivo, seguro, o, c, huella(archivo),
                         os.path.getsize(archivo), z, s)
        sug.nombre = self.nombre_para(sug, carpeta)
        return sug

    def _nombradas(self, clases: list[str], texto: str) -> set[str]:
        """Las carpetas (asignaturas, sobre todo) que el nombre o el título del archivo nombran, en el idioma que
        sea («Final 2018 Programació Orientada a Objectes», «Resumen Sistemas Operativos») o por sus siglas, si
        tienen tres letras o más («Ejercicio 1 Clase 7 POO», «EDA»)."""
        res = set()
        for clase in clases:
            asig = C.asignatura_de(os.path.join(self.cfg.onedrive, clase), self.cfg.ruta_uni)
            nombre = asig.nombre if asig else re.sub(r'^\d+\s*-\s*', '', os.path.basename(clase)).lstrip('_')
            siglas = ''.join(m.group()[0] for m in _cuentan(nombre))
            if _sin_frase(texto, nombre) != texto or (
                    len(siglas) >= 3 and re.search(rf'(?<![^\W\d_]){siglas}(?![^\W\d_])', texto, re.I)):
                res.add(clase)
        return res

    def _en_repo(self, carpeta: str) -> bool:
        """¿Está dentro de un repositorio git? (ahí dentro no se deja nada: es del repo)"""
        raiz, d = os.path.normcase(self.cfg.onedrive), carpeta
        while len(d) > len(raiz) and os.path.normcase(d).startswith(raiz):
            if os.path.exists(os.path.join(d, '.git')):
                return True
            d = os.path.dirname(d)
        return False

    def _donde(self, o: O.Origen, tokens: list[str], s: dict | None = None) -> tuple[str, str, bool]:
        textos = {'curso': 'curso {} de Aula Global, ya aprendido',
                  'contexto': 'este recurso de Aula Global ya lo conocía',
                  'actividad': 'esta actividad de Aula Global ya la conocía',
                  'web': 'lo que bajas de {} va aquí (aprendido)'}
        # Una web genérica (Drive, el correo, claude.ai…) sirve para todo: no dice dónde va (aunque se aprendiera antes).
        claves = [k for k in o.claves() if not (k[0] == 'web' and k[1] in self.cfg.webs_genericas)]
        for (tipo, valor), destino in self.aprendido.buscar(claves):
            ruta = os.path.join(self.cfg.onedrive, destino)
            if os.path.isdir(ruta) or os.path.isdir(os.path.dirname(ruta)):
                return ruta, textos[tipo].format(valor), True
        ranking = self.perfil.clasificar(tokens) if self.perfil.listo else []
        if o.aula_global:     # casi todo lo de Aula Global es de la uni (pero no todo: el inglés C1 también)
            uni = self.cfg.universidad + os.sep
            ranking = sorted(((c, p * (1.3 if c.startswith(uni) else 1)) for c, p in ranking), key=lambda x: -x[1])
        # Si el nombre o el título dicen la asignatura, cuenta mucho más que el parecido del texto (un resumen en
        # castellano se parecía más a lo de japonés, también en castellano, que a lo de Sistemes Operatius).
        nombradas = self._nombradas([c for c, _ in ranking], ' '.join([s['limpio'], s['recurso']] + s['titulos'][:3])) \
            if s and ranking else set()
        antes = dict(ranking)
        if nombradas:                    # por delante de las demás (y, entre las nombradas, la que más se parece)
            arriba = ranking[0][1]
            ranking = sorted(((c, p + arriba + 0.05 if c in nombradas else p) for c, p in ranking), key=lambda x: -x[1])
        if ranking and ranking[0][1] >= self.UMBRAL:
            clase, p = ranking[0]
            segundo = ranking[1][1] if len(ranking) > 1 else 0
            seguro = p >= 0.12 and p >= segundo * 1.25
            if o.aula_global and o.curso:
                motivo = f'curso nuevo de Aula Global ({o.curso}): comprueba la asignatura y lo recordaré'
                seguro = False
            elif clase in nombradas:
                seguro = seguro and antes[clase] >= 0.3 * max(antes.values())
                motivo = 'el nombre dice la asignatura' if seguro else \
                    'el nombre dice la asignatura, aunque el contenido se parece más a otra: revísalo'
            else:
                motivo = 'se parece a lo que ya tienes aquí' + ('' if seguro else '; no estoy seguro, revísalo')
            carpeta = os.path.join(self.cfg.onedrive, clase)
            # Fuera de las asignaturas: la subcarpeta donde están los de nombre parecido (los CV, juntos).
            if s and not C.asignatura_de(carpeta, self.cfg.ruta_uni) and \
                    (sub := self.perfil.subcarpeta(clase, tokenizar(f"{s['limpio']} {s['recurso']}"))):
                ruta = os.path.join(self.cfg.onedrive, sub)
                if os.path.isdir(ruta) and not self._en_repo(ruta):
                    carpeta, motivo = ruta, motivo.replace('lo que ya tienes aquí', 'los que ya tienes aquí')
            return carpeta, motivo + self._web_nueva(o), seguro
        raiz = self.cfg.ruta_uni if o.aula_global else self.cfg.onedrive
        return raiz, 'no sé dónde va: elígelo con «Cambiar…»' + self._web_nueva(o), False

    def _web_nueva(self, o: O.Origen) -> str:
        if o.web and not o.aula_global and o.web not in self.cfg.webs_genericas:
            return f' · web nueva ({o.web}): recordaré dónde lo guardas'
        return ''

    def nombre_para(self, s: Sugerencia, carpeta: str) -> str:
        """Nombre sugerido para esa carpeta (cambia con la categoría y con los hermanos)."""
        asig = C.asignatura_de(carpeta, self.cfg.ruta_uni)
        senales = s.senales
        if s.es_zip:
            z = s.zip
            if z.archivo_unico:
                base = partir_ext(os.path.basename(z.miembros[0][1]))[0]
            else:
                base = z.raiz_unica or s.senales['limpio']
            if not asig:
                return recortar(carpeta, sanear(base), '')
            # En la uni, lo que sale del zip sigue las mismas normas: «P2.zip» → «Práctica 2».
            senales = dict(s.senales, limpio=limpiar_original(base))
        categoria = None
        if asig:
            nombres_cat = {C._sin_numero(x): x for x in C.CATEGORIAS}
            for parte in os.path.relpath(carpeta, asig.ruta).split(os.sep):
                categoria = nombres_cat.get(C._sin_numero(parte), categoria)
        try:
            hermanos = [nfc(h) for h in os.listdir(carpeta)]
        except OSError:
            hermanos = []
        if asig:
            senales = dict(senales, evitar=self.perfil.tipicas(os.path.relpath(asig.ruta, self.cfg.onedrive)))
            nombre = componer_nombre(categoria, senales, hermanos, asig.nombre, asig.trimestre)
        else:
            nombre = elegir_titulo(senales)
        if s.es_zip:
            return recortar(carpeta, sanear(nombre or base), '')
        return recortar(carpeta, sanear(nombre), s.ext)

    @staticmethod
    def es_igual(ruta: str, s: Sugerencia) -> bool:
        """¿Ese archivo es idéntico a la descarga? (mismo tamaño y misma huella)"""
        try:
            return os.path.getsize(ruta) == s.tam and huella(ruta) == s.hash
        except OSError:
            return False

    def ext_final(self, s: Sugerencia, descomprimir: bool) -> str:
        if s.es_zip and descomprimir:
            return os.path.splitext(s.zip.miembros[0][1])[1].lower() if s.zip.archivo_unico else ''
        return s.ext

    def duplicados(self, s: Sugerencia) -> list[Aviso]:
        """Idénticos y casi idénticos en todo el índice (no depende de la carpeta elegida)."""
        rel = lambda r: self.cfg.relativa(os.path.dirname(r))
        iguales = [r for r in self.indice.iguales(s.hash, s.tam)
                   if os.path.normcase(r) != os.path.normcase(s.archivo)]
        if iguales:
            return [Aviso('identico', f'Ya tienes este archivo, idéntico, en {rel(iguales[0])}: '
                                      f'«{os.path.basename(iguales[0])}».', iguales[0], permite_descartar=True)]
        if casi := self.indice.mismo_texto(s.contenido.texto_hash, s.hash):
            return [Aviso('casi', f'DUDOSO: parece el mismo PDF que «{os.path.basename(casi[0])}» '
                                  f'({rel(casi[0])}): mismo texto, archivo distinto. Decide tú.',
                          casi[0], permite_descartar=True)]
        return []

    def junto_al_duplicado(self, s: Sugerencia) -> None:
        """Si ya lo tiene idéntico, lo lógico es la misma carpeta y el mismo nombre (y casi seguro, Descartar).
        Salvo si la copia está dentro de un repositorio: el PDF que trae un repo no dice dónde guardar el tuyo."""
        for a in s.duplicados or []:
            if a.tipo == 'identico' and not s.es_zip and not self._en_repo(os.path.dirname(a.ruta)):
                s.carpeta = os.path.dirname(a.ruta)
                s.nombre = partir_ext(os.path.basename(a.ruta))[0]
                s.motivo, s.seguro = 'ahí está la copia idéntica que ya tienes', True
                return

    def avisos(self, s: Sugerencia, carpeta: str, nombre: str, descomprimir: bool) -> list[Aviso]:
        if s.duplicados is None:
            s.duplicados = self.duplicados(s)
        av = list(s.duplicados)
        iguales = [a.ruta for a in av if a.tipo == 'identico']
        ext = self.ext_final(s, descomprimir)
        if s.es_zip and descomprimir and not s.zip.archivo_unico:
            if os.path.isdir(os.path.join(carpeta, nombre)):
                av.append(Aviso('carpeta_existe', f'Ya existe la carpeta «{nombre}»: se añadirán dentro los '
                                                  'archivos que falten (los idénticos se saltan).'))
            return av
        destino = os.path.join(carpeta, nombre + ext)
        if os.path.exists(destino) and os.path.normcase(destino) not in map(os.path.normcase, iguales):
            av.append(Aviso('version', f'Ya hay un «{nombre}{ext}» distinto en esa carpeta: '
                                       'parece una versión nueva.', destino,
                            opcion='Sustituir la antigua (va a la Papelera)'))
        try:
            hermanos = {clave(h): h for h in os.listdir(carpeta)}
        except OSError:
            hermanos = {}
        if m := re.search(r'\s-\sSoluciones\b', nombre):
            enunciado = nombre[:m.start()] + nombre[m.end():]
            for k in (clave(enunciado + ext), clave(enunciado + ' - Enunciado' + ext)):
                if k in hermanos:
                    av.append(Aviso('enunciado_sobra', f'Tienes el enunciado «{hermanos[k]}»; con las soluciones '
                                                       'ya no hace falta.', os.path.join(carpeta, hermanos[k]),
                                    opcion='Mandar el enunciado a la Papelera'))
        else:
            base = clave(re.sub(r'\s-\sEnunciado\b', '', nombre))
            for k, h in hermanos.items():
                if k.startswith(base + ' - soluciones') and k.endswith(clave(ext)):
                    av.append(Aviso('soluciones_existen', f'Ya tienes la versión con soluciones: «{h}». '
                                                          'Mejor quedarse solo con esa.',
                                    os.path.join(carpeta, h), permite_descartar=True))
                    break
        # ¿Es la versión definitiva de un Google Doc de esa carpeta? Se pregunta; nunca se decide solo.
        if ext == '.pdf' and self.words is not None:
            rel_carpeta = clave(self.cfg.relativa(carpeta))
            for id_, _copia, nombre_doc, _ruta, rel, _exp, _h in self.words.filas():
                if clave(os.path.dirname(rel)) == rel_carpeta and clave(nombre_doc) == clave(nombre):
                    av.append(Aviso('pdf_definitivo', f'Este PDF parece la versión definitiva de «{nombre_doc}» '
                                                      '(Google Doc). ¿Borro el Doc editable o lo conservas?', id_,
                                    opcion='Mandar el Doc editable a la papelera (y su Word)', marcado=False))
        return av
