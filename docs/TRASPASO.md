# Organizador del PC: traspaso técnico

> Para quien tenga que entender, ajustar o ampliar el programa (otra conversación con Claude incluida).
> El manual de uso es [LEEME.md](../LEEME.md). Estado al 28-10-2026: **terminado y en uso a diario**.

## 1. Qué es

Un único programa en Python que arranca con Windows y vive como un icono junto al reloj (bandeja). Hace cinco cosas:

| Parte | Qué hace | Archivos principales |
|---|---|---|
| Organizador de Descargas | Cuando termina una descarga, abre una ventanita con la carpeta y el nombre sugeridos; mueve solo con el clic del usuario | `vigilante.py`, `sugeridor.py`, `ventanas.py`, `acciones.py` |
| Limpieza y revisión semanal | Lo que lleva 7 días en Descargas va a la Papelera (con aviso el día antes). Los lunes, ventana con «Resumen» de la semana y «Capturas» (capturas y grabaciones de más de 7 días: Borrar / Guardar en… / Dejar) | `limpieza.py`, `revision.py`, `resumen.py`, `ventanas_revision.py` |
| Sincronizador | Estrella con OneDrive en el centro: OneDrive ↔ G: (solo la uni) y OneDrive ↔ H: (todas las carpetas principales). Al arrancar y cada hora | `sincro.py`, `ventanas_sincro.py` |
| Copias Word de los Google Docs | Un Apps Script en cada cuenta exporta los Docs a .docx; el PC coloca cada Word junto a su Doc en OneDrive (solo lectura) y nunca lo sube a la cuenta de origen | `apps_script/exportar_docs.gs`, `docs_word.py` |
| Avisos y copia | Aviso de espacio, resumen semanal y copia semanal de los datos en OneDrive | `espacio.py`, `resumen.py`, `copia.py` |

## 2. Principios de diseño

- **Nunca borrar definitivamente**: todo va a la Papelera de Windows o a la papelera de Drive. Toda acción importante tiene simulación, ejecución y deshacer.
- **Nada se mueve sin un clic del usuario** (salvo la limpieza de Descargas, que avisa el día antes).
- **El programa nunca pide ni guarda contraseñas**, y no automatiza los sistemas de la universidad (Aula Global): solo lee de qué web viene una descarga.
- **Lo dudoso lo decide el usuario**, con pocas decisiones y bien hechas: nada de pedirle que clasifique tipos de archivo.
- **Carpetas protegidas**: las de `excluir` no se tocan nunca; las de `solo_huella` (privadas) solo se sincronizan y se les calcula la huella, sin abrirlas ni mostrar sus nombres.
- **Que funcione solo**: lo ajustable está en archivos de texto (`config.toml`, `aprendido.txt`).

## 3. Dónde está cada cosa

| Qué | Dónde |
|---|---|
| Programa | `C:\Users\<usuario>\OrganizadorPC` (no está dentro de OneDrive a propósito: SQLite abierto y el programa se vigilaría a sí mismo) |
| Código | Este repositorio (rama `main`) |
| Configuración editable | `config.toml`, creado a partir de `config.example.toml` (rutas, días, umbrales, copias del sincronizador…), con comentarios |
| Lo aprendido (editable) | `aprendido.txt`: `curso N`, `contexto N`, `actividad N` (Aula Global) y `web dominio` → carpeta |
| Datos (no van a git) | `datos\`: `indice.sqlite` (huellas y palabras), `historial.sqlite` (historial, Descargas, estado, estadísticas, duplicados vistos), `sincro.sqlite` (estado por sitio y base acordada), `docs.sqlite` (Word ↔ Doc, PDF decididos), `registro.log`, `sincro_plan.txt` (última pasada), `cuelgues.log` (solo si la interfaz se queda colgada: en qué estaba cada hilo) |
| Copia semanal de los datos | `Organizador AAAA-MM-DD.zip` en la carpeta `[copia]` de `config.toml` (las 4 últimas) |
| Entorno Python | `.venv\` (Python 3.14, dependencias en `requirements.txt`; PyMuPDF fijado en 1.28.2 porque la 2.0 arrastra un modelo de IA de 170 MB) |
| Arranque | Acceso directo «Organizador del PC» en la carpeta Inicio y en el menú Inicio (`instalar.py` / `instalar.py --quitar`) |
| Apps Script | Un proyecto en script.google.com en cada cuenta de Google (en mi caso, la de la universidad y la personal), con el servicio «Drive API»; disparador cada 15 min. Deja `Mi unidad\_exportados_docs\` (un `<id>.docx` por Doc y `manifest.json`) |

Sitios (mi configuración): OneDrive (5 GB) en el centro, G: (Drive de la universidad; solo la carpeta de la uni) y H: (Drive personal; todas las carpetas principales). Las carpetas principales tienen «Mantener siempre en este dispositivo».

## 4. Cómo funciona por dentro

**Arranque** (`organizador.pyw` → `app.main`): mutex de instancia única, registro, `App` con estos hilos además del de las ventanas: el vigilante de Descargas (watchdog y `descargas-estables`), el de índice y limpieza (escaneo cada 30 min, huellas solo con el PC inactivo 5 min, limpieza/espacio/turno semanal cada hora), el del sincronizador (primera pasada a los 90 s, luego cada hora o con «Sincronizar ahora»), los dos del icono (`bandeja`, de pystray, y `bandeja-estado`, que cuenta pendientes y textos) y el vigía. Los hilos de fondo usan `THREAD_MODE_BACKGROUND` (procesador y disco en prioridad baja) y se pausan con pantalla completa, batería baja o «Pausar»; cada parte de su bucle tiene su propio `try`, así que un error no para el hilo.

**Hilos e interfaz** (lo que evita los cuelgues; ver «Cosas no obvias»):
- Tk solo se toca desde su hilo (`App.en_ui`), **también al liberar memoria**: `tk_hilos` hace que una fuente, variable o imagen de Tk que se libera en otro hilo se apunte y la libere el hilo de las ventanas (`_bucle_ui`, cada 0,3 s). Las fuentes se crean una vez (`ventanas.fuente`).
- El hilo de las ventanas y el del icono **nunca esperan un candado ni un disco lento**: el menú del icono solo lee textos ya calculados por `bandeja-estado` (`Bandeja.actualizar()` se puede llamar desde cualquier hilo y no espera); `Indice.progreso()` devuelve lo último contado y las lecturas largas del índice usan su propia conexión (WAL); `Words.filas()` devuelve lo de la última pasada; los datos de la revisión semanal se preparan en segundo plano; `Sincronizador._lock` dura toda la pasada, así que `decidir()` escribe con su propia conexión y `ultima()` está en memoria.
- Lo pesado va en `App.ejecutar` (hilo aparte) y vuelve a la interfaz al terminar; un error se avisa con una notificación (nunca con una ventana modal dentro de `_bucle_ui`). `_bucle_ui` se reprograma lo primero, así que ningún error lo para.
- **Vigía**: si la interfaz pasa 30 s sin responder, escribe en `datos\cuelgues.log` la pila de cada hilo (si Python entero está bloqueado, lo escribe `faulthandler`). Si sigue así 120 s, o se ha parado un hilo (`HILOS` y los del vigilante), **reinicia el programa**: lanza otra copia con `--esperar <pid> --reinicios N` (espera a que esta termine antes de coger el mutex) y sale con `os._exit(3)`; como mucho 3 reinicios seguidos (`_reinicios_seguidos`: tras una hora bien, el contador vuelve a 0). Una suspensión o hibernación no cuenta como cuelgue: se mira el salto del reloj monótono del propio vigía, porque el de la pared Windows lo pone en hora un poco después de despertar (el 29-11-2026, 46 min de hibernación parecieron un cuelgue y reiniciaron el programa). Cada 5 min repasa Descargas por si se perdió el aviso de alguna descarga. Los diálogos nativos (selector de carpetas, avisos) no paran el bucle de Tk.

**Organizador.** `vigilante` espera a que el tamaño se quede quieto (ignora `.crdownload`, `.part`…). `sugeridor` decide la carpeta por este orden: reglas de `aprendido.txt` (lee el flujo `Zone.Identifier` con la web de origen) → parecido TF-IDF del contenido con cada carpeta (`perfil.py`, a partir del índice), con las carpetas que el nombre o el título nombran por delante (`_nombradas`: el nombre de la asignatura en cualquier idioma, o sus siglas de 3 letras o más) → categoría por palabras (tema, examen, seminari…). Fuera de las asignaturas, `Perfil.subcarpeta` propone la subcarpeta donde están los archivos de nombre más parecido (votan los 5 más cercanos). `junto_al_duplicado` lleva la sugerencia junto a la copia idéntica, salvo dentro de un repo git. El nombre sigue unas normas fijas (`2024-25 - Final - Soluciones`, `Tema 03 - …`, `Práctica 2 - …`) con el título del PDF (`contenido.py` arregla los acentos de LaTeX) y el curso del examen sacado del texto o de la fecha de creación del PDF. Avisos: idéntico (índice de huellas), casi idéntico (huella del texto), versión nueva, enunciado/soluciones, PDF definitivo de un Doc. Los ZIP se descomprimen en el destino con nombres NFC; dentro de la uni, la carpeta nueva también sigue las normas (`P2.zip` → `Práctica 2`). Al aceptar se aprende la carpeta para ese curso, recurso o web.
- **Títulos**: se quita el nombre de la asignatura aunque esté en otro idioma u orden (`_sin_frase` y `es_la_asignatura` comparan las 4 primeras letras de cada palabra, con la y como i: «Sistemas Operativos» = «Sistemes Operatius» = «Operating Systems»; con una sola palabra no, es arriesgado), el código de 5 cifras, los dominios sueltos («Jutge.org») y lo que repite el principio del nombre (`Seminario 2 - Informe Seminari 2` → `Seminario 2 - Informe`). `nombres.sin_autores` quita los NIU («u123456») con el nombre de delante, también del nombre del archivo, y `limpiar_original` la fecha final que pone Aula Global («-20261129»). Varios temas con «apuntes/resumen…» → `Resumen T1-T6`.
- **Nombre del archivo o título**: el título gana, salvo que el nombre del archivo diga lo mismo y algo más (`_amplia`: «CV … - Versión con foto»; «v2 final» no cuenta) o, en el caso general de la uni, que el nombre ya diga de qué va (`descriptivo`: dos palabras o más que no sean el tipo, la serie o la semana). Lo que acompaña a un examen (`SOBRE_EXAMEN`: instrucciones, guía, normativa, horario…) se queda en Exámenes con su título. La teoría de un seminario lleva `Teoria`. «Soluciones» sale del nombre o el título, o del texto solo con palabras claras (`SOL_LINEAS`: no «solved», «sol», «answers»).
- **Webs**: de las de `webs_genericas` (Drive, correo, claude.ai…) ni se aprende ni se usa lo aprendido; si una web aprendida se contradice (lo guardas en otro sitio), la regla se olvida en vez de cambiarse.
- **Ventanita**: «Cambiar…» abre el selector de carpetas de Windows (`filedialog.askdirectory`, en la carpeta sugerida o la más cercana que exista). Si la sugerencia es la raíz de OneDrive o de la uni, el botón principal es «Elegir carpeta…». Aceptar donde ya está idéntico manda la descarga a la Papelera (no crea «… (2)»).
- Cada paso `mover`/`extraer` guarda lo que se sugirió (`sugerido`) y el registro apunta «Sugerencia cambiada» cuando se corrige: sirve para afinar las sugerencias con datos reales.

**Listas de rutas** (`ventanas.TablaRutas`, un `ttk.Treeview` con los colores de customtkinter): Pendientes, Historial (con «Ver archivos»: cada paso con su ruta), borrados retenidos (agrupados por carpeta, con cada nombre) y conflictos/duplicados del resumen. Columnas cortas primero y nombres enteros, con barra horizontal (y Mayús + rueda); doble clic, «mostrar en el Explorador».

**Acciones y deshacer** (`acciones.py`). Cada acción es una lista de pasos (`crear_carpeta`, `mover`, `papelera`, `extraer`); si uno falla se deshacen los anteriores. Antes de empezar (y antes de deshacer), `_esperar_libres` mira si otro programa tiene abierto alguno de los archivos (`sistema.abierto_por_otro`: `CreateFileW` pidiendo DELETE) y espera hasta 3 s; si sigue abierto, `EnUso` sin tocar nada y sin fila de error en el Historial. `App.ejecutar(..., mientras=…)` avisa «lo haré en cuanto lo cierres» y reintenta cada 15 s durante 30 min (`_cuando_se_cierre`); la limpieza deja el abierto para la próxima vez. `acciones.mover` usa `os.rename` y entre unidades copia y borra, quitando la copia si no puede borrar el original: nunca deja el archivo en los dos sitios (antes `shutil.move` lo hacía con un PDF abierto en el visor). `Deshacer` los recorre al revés; lo que fue a la Papelera se recupera leyendo los `$I` de `$Recycle.Bin` (`papelera.py`; en C: bajo la carpeta del SID, en G:/H: en la raíz).

**Sincronizador** (`sincro.py`, explicado en su cabecera):
1. Escanea cada sitio (tamaño y fecha) y compara con el estado de ese mismo sitio en la última pasada. Solo calcula la huella de lo cambiado (en OneDrive la reutiliza del índice).
2. Decide el objetivo de cada archivo: cambio en un solo sitio → gana; en varios con distinto contenido → conflicto (el más reciente conserva el nombre; el otro queda como `Nombre (conflicto AAAA-MM-DD)`); modificar gana a borrar.
3. Aplica primero en OneDrive y luego en G:/H:. Lo que desaparece y reaparece con la misma huella se mueve, y una carpeta renombrada entera se renombra con una sola operación (`_agrupar_carpetas`, al ejecutar y después del freno). Se prueba cada nivel que comparten origen y destino, así que también cuenta una carpeta metida en otra. También cuenta aunque dentro haya archivos que ya no deben estar (p. ej. el `.git\index` que git cambió): se mandan antes a la papelera desde su sitio, y si no se puede, se vuelve a mover archivo a archivo. El destino puede existir solo como carpetas vacías, que se quitan antes. La copia va a `…orgsync-tmp` y luego se renombra.
4. Guarda solo las filas que cambian (`_guardar` con diferencias).

**Protecciones del sincronizador:**
- Un sitio ilegible o con una carpeta principal desaparecida se salta entero.
- Freno de borrados: más de 20 archivos (cantidad fija) → para y abre una ventana para «Recuperar» o «Mandar a la papelera en todos». La decisión se guarda en segundo plano y vale desde la pasada siguiente.
- Lo que desaparece de OneDrive y reaparece (mismo nombre, tamaño y fecha) dentro de un repo aún ocupado no es un borrado: espera sin tocarse ni contar para el freno (`Informe.esperan_repo`). Tampoco se crea aún la carpeta del repo en las copias. Cuando el repo está quieto se mueve, normalmente con un solo renombrado.
- Un archivo que pasa a 0 bytes no se propaga (`Informe.vaciados`) hasta que se decide en `VentanaVaciados`: `vaciar` lo copia vacío; `recuperar` trae la versión buena (la vacía de OneDrive va antes a la Papelera). Usa la misma tabla `decisiones` que el freno de borrados.
- `_fuente` busca de dónde copiar en OneDrive, en el sitio del cambio y, si no, en cualquier sitio con esa huella (sin esto, «Recuperarlos» fallaba con lo borrado en OneDrive). Cada error nuevo de una pasada se apunta una vez en `registro.log` con su archivo.
- La versión de OneDrive que va a ser sustituida desde G:/H: se manda antes a la Papelera.
- Sin espacio en el destino → se deja pendiente.
- Repos git: solo de OneDrive a las copias y tras 10 min sin cambios ni `index.lock`.
- Nada que no quepa en la Papelera se borra: Windows lo eliminaría sin avisar, y en H: el límite es de 1,5 GB.

**Copias Word** (`docs_word.py`): antes de cada pasada lee los `manifest.json`. Doc nuevo, cambiado, renombrado o borrado → el Word se copia, actualiza, mueve o va a la papelera, y las carpetas que se quedan vacías se quitan (nunca una carpeta principal; el sincronizador lo propaga a las copias). Un Word que falta en OneDrive se vuelve a copiar mientras su Doc exista: para quitarlo hay que borrar el Doc. Un Word editado a mano se aparta como `(editado en Word fecha)`, y si choca con un Word propio se llama `… (Doc).docx`. `Sincronizador.excluir()` impide que el Word vuelva a la cuenta de su Doc. El PDF definitivo (mismo nombre o texto que un Doc) siempre se pregunta; «Borrar el Doc» manda su `.gdoc` a la papelera de G:, y Drive lo pasa a su papelera.

## 5. Decisiones de diseño

- Revisión semanal los **lunes**; en Capturas, «Borrar» marcado de entrada; «Dejar» sigue saliendo cada semana y a las 4 semanas de la primera vez se queda para siempre. Semana sin novedades → solo notificación.
- Avisos de espacio: OneDrive ≥ 90 % de 5 GB (estimado sumando la carpeta); G:/H: ≥ 95 % o < 500 MB libres; como mucho uno al día.
- Duplicados del resumen: sin contar los de dentro de repos; el primer resumen enseña los existentes una vez, luego solo los nuevos.
- El script de Apps Script mira las carpetas principales en las dos cuentas.

## 6. Cosas no obvias

- **No usar `git status` para «solo mirar»** los repos sincronizados: reescribe `.git\index`.
- **Pantalla completa**: `SHQueryUserNotificationState` no basta; también cuenta «la ventana activa ocupa el monitor y no está maximizada» (su barra de tareas se oculta sola, así que una maximizada ocupa lo mismo).
- **Drive** conserva la fecha de modificación al copiar, no guarda el atributo de solo lectura, y lo enviado a `G:\$Recycle.Bin` aparece también en la papelera web.
- Al renombrar un Doc, Google cambia su fecha: el Word se reexporta (en H: se copia de nuevo en vez de moverse).
- **Forzar una pasada desde fuera**: reiniciar el programa (la primera pasada es a los 90 s).
- **Tk y los hilos** (el cuelgue del 26-27/10, 9 veces): un objeto de Tk (fuente, variable, imagen) que Python libera en otro hilo hace que tkinter llame a Tk desde ese hilo y espere al de las ventanas; si el de las ventanas espera a su vez un candado de ese hilo, se esperan para siempre. Pasaba al cerrar ventanas («Más tarde» incluido): sus fuentes las liberaba el índice con su candado cogido mientras el icono pedía ese candado. `tk_hilos` lo evita; aun así, nunca tocar Tk desde otro hilo ni tener cogido un candado que la interfaz necesite durante un trabajo largo. `tests/test_hilos.py` reproduce el cuelgue en un proceso aparte.
- **customtkinter**: `resizable()` solo una vez por ventana (cada llamada oculta y vuelve a enseñar la ventana para pintar la barra de título, y dos seguidas la dejan oculta para siempre): `Ventana(..., redimensionable=True)`.
- **ttk.Treeview** pide tanto ancho como suman sus columnas: `TablaRutas` tiene su propio tamaño (`grid_propagate(False)`), así que un nombre largo saca la barra horizontal en vez de ensanchar la ventana.
- **pystray** evalúa los textos del menú en su hilo y en cada `update_menu()`: solo deben leer valores ya calculados. Windows no admite tooltips de más de 127 caracteres ni avisos de más de 255 (y entonces no enseña nada): `bandeja._corta`.
- La config de pruebas (`crear_sandbox.py`) no puede apuntar a nada fuera de `pruebas\` (lo comprueba al crearla). Hasta el 28-10-2026 la copia semanal de las pruebas se escapaba a la carpeta de copias de verdad.
- **Archivos abiertos**: el visor de PDF y Word los abren sin permitir borrarlos; `os.rename` falla con WinError 32 y `send2trash` con un `OSError` cuyo `winerror` es el HRESULT `0x80270027` (COPYENGINE_E_SHARING_VIOLATION_SRC). `acciones._es_en_uso` reconoce los dos. En las pruebas basta un `open()` de Python, que bloquea igual.
- **Relojes**: en Windows, `time.monotonic()` sí cuenta el tiempo de suspensión e hibernación; el de la pared (`time.time()`) se corrige desde el reloj del equipo un poco después de despertar.
- **pystray** no da de baja la clase de ventana de un icono que no llegó a mostrarse: dos iconos con el mismo `id()` en un proceso dan «Esta clase ya existe». Solo pasa en las pruebas (`test_hilos` guarda las bandejas vivas).
- Al editar archivos de Python desde PowerShell, cuidado con `@(@('a','b'))`: PowerShell lo aplana y `$p[0]` pasa a ser una letra. Mejor un editor.

## 7. Pruebas

| Orden | Qué prueba |
|---|---|
| `.venv\Scripts\python.exe -m unittest discover tests` | 127 pruebas: reglas del organizador (con casos reales de sugerencias corregidas), archivos abiertos en otro programa (`test_abiertos`), limpieza y revisión (reloj simulado), sincronizador (carpetas locales como OneDrive/G:/H:), copias Word, resumen/espacio/copia, hilos y cuelgues (`test_hilos`: el cuelgue de octubre reproducido, icono y ventanas sin esperas), vigía, suspensión y reinicio (`test_interfaz_sincro`) y las listas de rutas con ventanas de verdad (`test_ventanas`). Lo que mandan a la Papelera lo recuperan al acabar |
| `python tests/crear_sandbox.py pruebas` | Crea `pruebas\`, una copia de la estructura real con archivos de relleno (sin las notas privadas) y una config que **nunca** apunta fuera de `pruebas\` (ni a G:/H: ni a la carpeta de copias reales) |
| `python tests/prueba_organizador.py pruebas <capturas>` | De punta a punta con ventanas de verdad: descargas, sugerencias, Aceptar/Descartar/Más tarde, ZIP, deshacer (49 comprobaciones) |
| `python tests/prueba_limpieza_revision.py pruebas <capturas>` | Aviso del día 6, Papelera del día 7, ventana semanal, «Guardar en…», deshacer (18) |
| `python tests/prueba_drive.py <carpeta local>` | Contra Google Drive real, en `_prueba_sincro` de G: y H:. Úsese solo con permiso del usuario y luego manda esas carpetas a la papelera |
| `python -m organizador.herramientas sincro` | Una pasada del sincronizador en **simulación** sobre lo real (`--de-verdad` para aplicarla) |
| `python -m organizador.herramientas evaluar` / `indexar` / `aprender` / `sugerir <archivo>` / `sincro-inicial` | Calidad del clasificador, índice completo, regenerar `aprendido.txt`, probar una sugerencia, recrear el estado del sincronizador |

Antes de tocar algo que borre o mueva: prueba unitaria, luego la carpeta de pruebas, luego simulación sobre lo real, y solo entonces de verdad. Tras cambiar el programa: reiniciarlo, hacer commit y `git push`.
