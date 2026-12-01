# ¿Debería estar DocScan Studio en Rust?

**Fecha:** 2026-12-01 · **Código analizado:** v0.1.12 (commit [`513395e`](https://github.com/ferreret/docscan/tree/513395e)), sin la web archivada (`web/`) · **Alcance:** solo investigación; no se ha cambiado nada de la aplicación.

## 1. Respuesta corta

### ¿Es técnicamente posible?

**En parte.** El worker y el núcleo se pueden escribir en Rust, y también se puede hacer una interfaz nueva. Lo que no he encontrado es una forma probada de tener **el mismo DocScan sin Python**:

- Los scripts de las Apps son Python. Trabajan con imágenes de NumPy, con un cliente `httpx` y con `ImageLib`. Para que sigan funcionando sin cambios, hay que seguir distribuyendo Python y esas bibliotecas.
- El panel de verificación va más allá: el script **hereda de un widget de PySide6**. No he encontrado ninguna interfaz de Rust que no use Qt y tenga una forma documentada de mostrarlo como pestaña, al menos en Wayland.
- Hay piezas sin una alternativa estable y completa en Rust: TWAIN, el OCR con ONNX Runtime, el TIFF Group 4 y una interfaz con Qt Widgets.

### ¿Nos compensa?

**Hoy no.** Cambiar de lenguaje sin cambiar el diseño solo puede quitar el tiempo que se gasta en Python, y en las medidas es muy poco:

| Caso medido (A4 en color a 300 ppp) | Tiempo por página | Python, como máximo | Mejora máxima si Python no costara nada |
|---|---:|---:|---:|
| Pipeline A: enderezar, limpiar, binarizar, leer códigos y script | 55 ms | 0,9 ms (1,7 %) | ×1,02 |
| Worker completo, 24 páginas, sin OCR ni transferencia | 343 ms | 3,4 ms (1,0 %) | ×1,01 |
| Pipeline A con OCR de RapidOCR (tres rondas) | 3,2–3,8 s | 0,14–0,15 s (3,7–4,2 %) | ×1,04 |

Casi todo lo demás son OpenCV, zxing-cpp, NumPy y ONNX Runtime, que **ya están en C o C++**. Llamarlos desde Rust no los acelera por sí solo. Rust también permite procesar páginas en paralelo, pero esa mejora viene del diseño y ya se puede conseguir en Python:

Un prototipo **en Python** que procesa páginas en paralelo sin acumularlas en memoria pasó de unos **345 a 95–103 ms por página** con 4 hilos (**×3,4–3,6** en dos rondas). Con 48 páginas usó un pico de unos 500 MB, frente a los 1443 MB del worker actual. Los ficheros y los códigos leídos fueron idénticos. Todavía no incluye la base de datos ni los scripts (§5.7).

### Qué recomiendo

**Seguir en Python y aplicar primero las mejoras medidas.** Propongo empezar por una prueba de 5 días, como máximo, con criterios para seguir o abandonar (§8). Rust se puede reconsiderar para una pieza concreta si, después de optimizar, un perfil con trabajo real muestra que el problema es Python.

> **Importante, con o sin Rust.** Al medir he encontrado problemas que ya existen. El más urgente: **RapidOCR no funciona en un paquete de Linux generado con nuestro `.spec`**, porque faltan sus modelos, su configuración y parte de su código. El `.spec` de Windows tiene la misma carencia. Además, **el modo `pdfa` con «Fusionar» borra datos del PDF existente**. No he probado los instaladores publicados. Los demás problemas están en §9.

### Vocabulario mínimo

| Término | Qué significa aquí |
|---|---|
| **Rust** | Lenguaje compilado. Detecta al compilar muchos errores de memoria y de acceso simultáneo a datos. No evita los errores de lógica. |
| **Crate** | Una biblioteca de Rust. Se publican en crates.io. |
| **Enlace** (*binding*) | Código que permite usar desde un lenguaje una biblioteca escrita en otro. |
| **PyO3 y maturin** | PyO3 conecta Rust con Python en los dos sentidos. Maturin compila y empaqueta los módulos de Rust para Python. |
| **GIL** | Bloqueo que, en el Python normal, deja que un solo hilo ejecute código Python a la vez. Una biblioteca nativa puede soltarlo mientras trabaja. |
| **Candidata a versión (RC)** | Versión previa a la estable. |

## 2. Qué hay hoy

Líneas de código sin blancos, comentarios ni docstrings (`inventario.py`, anexo):

| Área | Ficheros | Líneas | De ellas, en ficheros que usan Qt |
|---|---:|---:|---:|
| Interfaz (`app/ui` y `main.py`) | 56 | 12.050 | 11.946 |
| Servicios | 20 | 5.495 | 0 |
| Worker desatendido | 4 | 845 | 0 |
| Pipeline | 8 | 742 | 0 |
| Base de datos y modelos | 17 | 633 | 0 |
| Hilos de Qt (`app/workers`) | 9 | 447 | 447 |
| Utilidades, idiomas y configuración | 9 | 375 | 58 |
| **Aplicación** | **123** | **20.587** | **12.451 (60 %)** |
| Migraciones de Alembic | 16 | 686 | 0 |
| Herramientas | 4 | 1.013 | 594 |
| Tests de escritorio | 53 | 15.189 | 5.100 |

Además hay 1.440 líneas de estilos QSS (contando blancos y comentarios) y 670 textos traducidos al inglés y al catalán.

**Tests.** Pytest reúne los 1480 tests. De ellos, **719 (49 %) usan Qt, la interfaz o los hilos** y 761 no. Además, 20 de los 51 ficheros con tests sustituyen piezas internas de Python (*mocks*), así que tampoco servirían tal cual para comprobar un programa en Rust. Los más fáciles de reutilizar serían los que comparan ficheros y resultados. El smoke de extremo a extremo del Arnau es un buen modelo.

**Qué depende de qué:**

| Pieza | Biblioteca actual | ¿El trabajo pesado es nativo? |
|---|---|---|
| Imagen | OpenCV 5.0, NumPy 2.5 y Pillow 12.3 | Sí |
| Códigos | pyzbar (libzbar, C) y zxing-cpp (C++) | Sí |
| OCR | RapidOCR con ONNX Runtime; EasyOCR (opcional, no instalado); Tesseract (programa aparte) | En RapidOCR y Tesseract sí; EasyOCR no se ha medido |
| PDF | PyMuPDF 1.28 (MuPDF, C) | Sí |
| Escáner en Linux | python-sane y el programa `scanimage` | Sí |
| Escáner en Windows | pytwain (TWAIN) y pywin32 (WIA) | Sí, en los controladores |
| Datos y secretos | SQLite con SQLAlchemy y Alembic; Fernet con `cryptography` | SQLite y el cifrado sí; SQLAlchemy y Alembic son sobre todo Python |
| Interfaz | PySide6 6.11 (Qt 6, C++) | Qt sí; la lógica de las ventanas es Python |

**El worker no va en los instaladores.** El paquete generado no contiene el módulo `docscan_worker`. El manual solo explica cómo ejecutarlo con `python -m docscan_worker`.

**Paridad con FlexibarNET10.** Lo que hay que respetar es su lógica, sus claves de configuración y sus tokens, **no su lenguaje**. Cambiar de lenguaje no da paridad ni la quita por sí solo. El riesgo está en volver a implementar comportamientos ya ajustados y cambiar alguno sin querer.

## 3. Los scripts de usuario

### 3.1 Qué reciben hoy

- **Pasos Script y eventos:** según el caso, `app`, `batch`, `page`, `pages` o `pipeline`. Son objetos de Python que los scripts pueden modificar. `page.image` es un array de NumPy y los pasos pueden sustituir la imagen.
- **En todos los pasos y eventos:** `log`, `http` (en uso normal, un `httpx.Client`), `re`, `json`, `datetime`, `Path` e `ImageLib`. También pueden importar cualquier módulo que incluya la aplicación.
- **Panel de verificación:** recibe `QtWidgets`, `QtCore` y `QtGui`. Aquí `http` es el módulo `httpx`, no un cliente compartido, y no se incluye `ImageLib`. El script debe definir una clase que herede de [`VerificationPanel`](https://github.com/ferreret/docscan/blob/513395e/app/ui/workbench/verification_panel.py#L177), que a su vez hereda de `QWidget`. El [Workbench](https://github.com/ferreret/docscan/blob/513395e/app/ui/workbench/workbench_window.py#L810) la muestra en una pestaña.
- **Tiempo máximo:** 30 s por defecto en los pasos y en la validación previa a la transferencia. Si uno de esos scripts se cuelga, DocScan deja de esperarlo, [pero no puede matar el hilo](https://github.com/ferreret/docscan/blob/513395e/app/services/script_engine.py#L523). La documentación de Python confirma que los hilos no se pueden detener ([F31](#f31)).

**Las Apps conocidas usan poco de esa API.** Los scripts de las seis Apps del Arnau incluidas en el repositorio ([`arnau_apps.py`](https://github.com/ferreret/docscan/blob/513395e/tools/arnau_apps.py)) solo importan `datetime`. No usan NumPy, `ImageLib`, `httpx` ni PySide6, así que serían fáciles de traducir a otro lenguaje. Pero todo lo anterior forma parte de la API documentada, y otras Apps pueden usarlo. **No he mirado las Apps guardadas en la base de datos real.**

Un script sencillo tarda **0,02 ms** por página. El motor de scripts no es un cuello de botella. Un script concreto sí puede serlo, por ejemplo si llama a una API lenta, y eso no lo arregla Rust.

### 3.2 Alternativas

| Alternativa | Apps actuales | Distribución | Paridad con FlexibarNET10 |
|---|---|---|---|
| **Python dentro de Rust (PyO3)** | Es la mejor opción en Rust para conservarlas. `numpy` para Rust debería poder leer arrays contiguos sin copiarlos. Es una inferencia a partir de su documentación ([F28](#f28)). Hay que recrear los objetos del contexto, y el panel de verificación exige mantener Qt y PySide6 en el mismo proceso. No he encontrado un ejemplo de Rust con esta combinación. | Hay que incluir Python y todo lo que importen los scripts. El enlace dinámico es el más sencillo; el estático no tiene soporte completo y solo se contempla en UNIX ([F27](#f27)). PyInstaller parte de un script de Python, así que el programa en Rust necesitaría su propio empaquetado (inferencia). PyOxidizer no publica una versión desde diciembre de 2022 ([F1](#f1)). | La lógica puede ser la misma, pero hay que comprobar cada evento. **No permite matar un script colgado.** |
| **Python en un proceso aparte** | Los scripts se conservan si se recrean los objetos: los cambios en `page`, `batch` y `pipeline` deben volver al proceso principal. El panel de verificación no se puede mover sin más a otro proceso. | Sigue haciendo falta Python, además de un protocolo entre procesos. | **Se puede matar al agotar el tiempo.** También aísla los fallos nativos. Lo que el script ya haya hecho fuera, como escribir un fichero, no se deshace. |
| **Cambiar de lenguaje** (Rhai, Lua, JavaScript, Starlark, WebAssembly, C# o RustPython) | **Ninguna ejecuta sin cambios los scripts con NumPy y PySide6** (inferencia). RustPython se define como «not totally production-ready» ([F30](#f30)). Su API para extensiones en C es nueva y mínima. No he comprobado NumPy ni PySide6 con ella. | Varía. Alojar C# exige un runtime de .NET compatible: las API oficiales solo admiten despliegues que dependen del framework ([F32](#f32)). | No la mejora: lo que debe coincidir es la lógica, no el lenguaje. Hay que migrar todas las Apps. |
| **Seguir como hoy** | Sin cambios | Sin cambios | Sin cambios |

**Pasar una página a otro proceso.** Medí el envío y la vuelta de una A4 de 26 MB (`ipc.py`), incluida una operación sencilla que lee toda la imagen:

| Variante | Mediana |
|---|---:|
| En el mismo proceso | 1,4 ms |
| Memoria compartida, con copias | 5,7 ms |
| Tubería con pickle | 13,8 ms |

Los dos extremos son Python, así que es una **referencia, no una medida de Rust**. El coste parece asumible frente a los 55 ms del pipeline A. Lo difícil sería trasladar los objetos, no la imagen.

**Conclusión.** Si el problema son los scripts que se cuelgan, la solución es **un proceso aparte**, que se puede hacer en Python. Cambiar el resto a Rust no lo arregla.

## 4. Viabilidad de cada pieza

Las versiones, fechas y licencias vienen de la API de crates.io ([F1](#f1)), consultada el 2026-12-01. Comprobé directamente en ella 62 crates, incluidos todos los que tienen enlace en las tablas. Una versión «estable» es la que crates.io marca así; un crate 0.x puede cambiar su API en cada versión.

🟢 hay un camino razonable · 🟡 es posible, pero con huecos o pruebas pendientes · 🔴 no hay una alternativa probada que conserve la función

**Resumen por pieza:**

| Pieza | | Motivo principal |
|---|:-:|---|
| Interfaz actual (PySide6) con módulos en Rust | 🟢 | La interfaz no cambia; falta probar los paquetes |
| Interfaz escrita por completo en Rust | 🔴 | Ninguna opción probada conserva el panel de verificación y la interfaz actual |
| Scripts de usuario | 🟡 | Se pueden conservar si se distribuye Python; falta probarlo (§3) |
| Operaciones de imagen | 🟡 | Se puede usar OpenCV; falta probar la versión 5 en Windows |
| TIFF y DPI | 🟢 | Hay bibliotecas para los formatos habituales |
| TIFF Group 4 | 🟡 | Hay que unir piezas, y la combinación no está probada |
| Códigos: motor 2 / motor 1 | 🟢 / 🟡 | El motor 2 tiene un crate oficial. El motor 1 depende de libzbar y de la LGPL |
| OCR: RapidOCR / Tesseract / EasyOCR | 🟡 / 🟢 / 🔴 | `ort` no tiene versión estable. Tesseract puede seguir como programa aparte. No hay un sustituto probado de EasyOCR |
| PDF / PDF/A nuevo / ampliar PDF/A | 🟢 / 🟡 / 🔴 | Para ampliar un PDF/A no he encontrado una opción consolidada |
| SANE: captura / opciones | 🟢 / 🟡 | Se puede seguir usando `scanimage`; los enlaces son muy recientes |
| TWAIN / WIA | 🔴 / 🟡 | TWAIN no tiene un crate mantenido. WIA obliga a usar otra API |
| SQLite / migraciones / Fernet | 🟢 / 🟡 / 🟡 | Hay que probar el cambio desde Alembic y la compatibilidad de los secretos |
| Anthropic y OpenAI / HTTP | 🟡 / 🟢 | No hay SDK oficiales para Rust; HTTP sí tiene bibliotecas mantenidas |
| Carpetas vigiladas / tareas programadas | 🟡 / 🟡 | Una biblioteca acaba de cambiar mucho y la otra lleva más de un año sin cambios |
| Instaladores / actualizador | 🟢 / 🟡 | Hay herramientas; falta probar la actualización en Linux y Windows |

### 4.1 Interfaz

| Opción | Versión, fecha y licencia | Qué cubre | Qué falta para DocScan | |
|---|---|---|---|:-:|
| **PySide6 (actual) con módulos en Rust** | [pyo3 0.30.1](https://crates.io/crates/pyo3/0.30.1), 2026-10-14, MIT/Apache | No cambian el visor, el editor, los QSS, las traducciones, Wayland ni el panel (inferencia por arquitectura) | Comprobar el módulo dentro de PyInstaller | 🟢 |
| **CXX-Qt (KDAB)** | [0.10.0](https://crates.io/crates/cxx-qt/0.10.0), 2026-08-24, MIT/Apache; Qt aparte (LGPL, GPL o comercial) | Conecta C++/QML con Rust. El CI cubre Linux y Windows ([F2](#f2)). Permite fijar el app_id ([F78](#f78)) | **No ofrece enlaces para la API de QWidgets** ([F2](#f2)). Un colaborador recomienda cautela con una interfaz completa de Widgets en Rust y sugiere dejarla en C++ ([F3](#f3)). Con QML habría que rehacer la interfaz | 🟡 |
| **Qt Bridge (oficial de Qt)** | [qtbridge 0.4.1](https://crates.io/crates/qtbridge/0.4.1), 2026-10-29, LGPL-3.0/comercial | QML; Linux y Windows x64 | **Vista previa técnica** ([F4](#f4)). Para Widgets, su documentación remite a CXX-Qt ([F5](#f5)). No he encontrado cómo fijar el app_id, ni cómo conservar el panel | 🔴 |
| **ritual** | [qt_widgets 0.5.0](https://crates.io/crates/qt_widgets/0.5.0), **2020-03-21**, MIT/Apache | Sí tiene Widgets | Solo Qt 5.9–5.14 ([F79](#f79)), incompatible con la PySide6 actual (Qt 6) | 🔴 |
| **Slint** | [1.19.1](https://crates.io/crates/slint/1.19.1), 2026-11-24, GPL-3.0, gratuita con condiciones o comercial | Windows y Linux, app_id ([F78b](#f78b)), traducciones gettext | En la documentación, el editor estándar no resalta código ([F77](#f77)). Hay que montar el visor y las tablas con miniaturas. La licencia gratuita **prohíbe distribuir aplicaciones que expongan sus API** ([F6](#f6)), algo que habría que aclarar en una aplicación con scripts | 🔴 |
| **egui** | [0.37.0](https://crates.io/crates/egui/0.37.0), 2026-10-15, MIT/Apache | Zoom, resaltado de código, tablas y app_id ([F78c](#f78c)) | El README avisa de cambios incompatibles en las versiones nuevas y dice que no es adecuado si se busca un aspecto nativo ([F7](#f7)). No he encontrado traducciones integradas. Hay que rehacer los QSS | 🔴 |
| **iced** | [0.14.0](https://crates.io/crates/iced/0.14.0), 2025-12-07, MIT | Visor con zoom, resaltado y app_id ([F78d](#f78d)) | Se define como «experimental» ([F8](#f8)). La accesibilidad sigue pendiente ([F60](#f60)). Casi un año sin versión estable | 🔴 |
| **GTK 4** | [gtk4 0.11.5](https://crates.io/crates/gtk4/0.11.5), 2026-09-20, MIT (GTK es LGPL) | Editor completo con GtkSourceView; gettext | En Windows hay que incluir GTK y probarlo. Un identificador de aplicación de GTK debe llevar un punto ([F58](#f58)), así que `docscan` no vale como tal | 🔴 |
| **Tauri 2 (web)** | [2.13.0](https://crates.io/crates/tauri/2.13.0), 2026-11-28, Apache/MIT | Windows y Linux; todo el ecosistema web | Dos motores: WebView2 en Windows y WebKitGTK en Linux ([F9](#f9)). Habría que rehacer toda la interfaz. No he evaluado bibliotecas web concretas | 🔴 |
| **GPUI (Zed)** | [0.2.2](https://crates.io/crates/gpui/0.2.2), **2025-10-22**, Apache | App_id ([F78e](#f78e)); es la base del editor Zed | El README de la versión publicada pide macOS o Linux ([F59](#f59)). El soporte de Windows está en la rama principal, no en esa versión | 🔴 |

También revisé Dioxus de escritorio ([0.7.10](https://crates.io/crates/dioxus/0.7.10), 2026-07-30, MIT/Apache), que usa el motor web del sistema, y qmetaobject ([0.2.10](https://crates.io/crates/qmetaobject/0.2.10), 2023-11-03, MIT), que solo cubre QML. No resuelven el panel de verificación.

El rojo en las opciones sin Qt se debe al **panel de verificación** y a que hay que rehacer la interfaz. No significa que sean malas bibliotecas.

- **Traducciones:** `lconvert` pasa los `.ts` a `.po` ([F10b](#f10b)), pero eso no basta: también deben coincidir los textos, contextos y marcadores del código nuevo. `lupdate` no incluye Rust entre los lenguajes que analiza ([F10](#f10)).
- **Incrustar widgets de Qt en otra interfaz:** la tabla de identificadores de ventana nativos de Qt incluye Windows y X11, pero **no Wayland** ([F11](#f11)).
- **Sin probar:** hojas de 2480×3508, acentos y teclas muertas, accesibilidad y app_id de estas opciones.

### 4.2 Imagen, TIFF y DPI

| Necesidad | Mejor opción en Rust | Qué falta o no está probado | |
|---|---|---|:-:|
| Operaciones de OpenCV | [opencv 0.102.0](https://crates.io/crates/opencv/0.102.0), 2026-11-08, MIT: enlace a la misma biblioteca de C++ | Compatible con OpenCV 5, pero el CI de Windows solo prueba OpenCV 4 ([F12](#f12)). Necesita libclang al compilar ([F61](#f61)). Su README avisa de que la API es «unstable and not very battle-tested» ([F13](#f13)) | 🟡 |
| Lo mismo solo con Rust | [imageproc 0.27.0](https://crates.io/crates/imageproc/0.27.0), 2026-06-02, MIT, e [image 0.25.10](https://crates.io/crates/image/0.25.10), 2026-03-10, MIT/Apache | imageproc no tiene HoughCircles ([F14](#f14)) ni un relleno por inundación con tolerancia. No hay pruebas de que los reescalados equivalgan a INTER_AREA o LANCZOS4. Cambiar los resultados afectaría a los umbrales ya ajustados | 🔴 |
| TIFF multipágina (sin comprimir, LZW o deflate) con DPI | [tiff 0.11.3](https://crates.io/crates/tiff/0.11.3), 2026-02-10, MIT | Probar los ficheros con los programas que los consumen | 🟢 |
| **TIFF Group 4** en 1 bit | [fax 0.3.0](https://crates.io/crates/fax/0.3.0), 2026-07-13, MIT, más un contenedor TIFF propio | `tiff` **lee Group 4, pero no lo escribe** ([F15](#f15)), y no tiene un tipo de 1 bit para codificar ([F74](#f74)). `fax` sí escribe Group 4 ([F80](#f80)), pero la combinación no está probada; los demás crates que dicen hacerlo son muy recientes | 🟡 |
| DPI en JPEG y PNG | `image` para JPEG y [png](https://crates.io/crates/png) para PNG | `image` escribe los DPI en JPEG ([F75](#f75)). PNG guarda píxeles por metro ([F75b](#f75b)), así que hay que convertir y redondear. Para leerlos hacen falta crates concretos | 🟢 |

### 4.3 Códigos de barras

| Motor | Mejor opción en Rust | Qué falta o no está probado | |
|---|---|---|:-:|
| Motor 2 | [zxing-cpp 0.5.4](https://crates.io/crates/zxing-cpp/0.5.4), 2026-11-24, Apache-2.0. Sale del **repositorio oficial** e incluye la versión 3.2.0 de C++ ([F16](#f16)). Da las cuatro esquinas y cubre nuestras simbologías (MaxiCode, en parte) | El CI de Rust solo usa Ubuntu. Aún es 0.x. No da la calidad de zbar, aunque el motor 2 actual tampoco | 🟢 |
| Motor 1 | [zbar-rust 0.1.1](https://crates.io/crates/zbar-rust/0.1.1), 2026-09-13, **LGPL-2.1**. Da calidad y posición | No incluye libzbar ([F76](#f76)), que hay que instalar o empaquetar. Hay que revisar la LGPL, que ya afecta a libzbar hoy | 🟡 |
| Solo Rust | [rxing 0.9.4](https://crates.io/crates/rxing/0.9.4), 2026-11-08, Apache-2.0 | Su README reconoce que no tiene pruebas negativas ([F62](#f62)). No están garantizadas las cuatro esquinas (inferencia). En la prueba de §5.8 dio falsos positivos | 🔴 |

Las licencias LGPL no son un obstáculo por sí mismas, pero conviene revisarlas antes de distribuir.

### 4.4 OCR

| Motor | Mejor opción en Rust | Qué falta o no está probado | |
|---|---|---|:-:|
| ONNX Runtime | [ort](https://crates.io/crates/ort) 2.0.0-rc.15, 2026-10-19, MIT/Apache | **No tiene ninguna versión estable disponible**: las 23 estables se retiraron y solo quedan candidatas ([F17](#f17)). Aun así, su documentación la considera «production-ready» ([F18](#f18)). Los binarios que ofrece piden Windows 11 reciente y, en Linux, glibc 2.39 o posterior ([F73](#f73)). Quizá se pueda evitar cargando una biblioteca propia, pero no lo he probado | 🟡 |
| RapidOCR / PaddleOCR | [oar-ocr 0.11.1](https://crates.io/crates/oar-ocr/0.11.1), 2026-12-01, y [rapidocr-core 0.3.1](https://crates.io/crates/rapidocr-core/0.3.1), 2026-11-19, Apache-2.0. Dan texto, posición y confianza | Dependen de esa candidata de `ort` ([F81](#f81), [F81b](#f81b)). `rapidocr-core` documenta diferencias con la versión de Python ([F19](#f19)). Sin pruebas propias en castellano ni en catalán | 🟡 |
| EasyOCR | [sceptre 0.10.5](https://crates.io/crates/sceptre), 2026-11-27, MIT, con modelos convertidos por el propio proyecto ([F82](#f82)) | Se publicó por primera vez en agosto de 2026. EasyOCR no incluye el catalán ([F63](#f63)) | 🔴 |
| Tesseract | Ejecutar el mismo programa desde Rust (inferencia) | Mantiene la dependencia externa actual. [tesseract-rs 0.5.1](https://crates.io/crates/tesseract-rs/0.5.1), 2026-11-30, MIT, es una alternativa muy activa: cinco versiones en cinco días | 🟢 |
| Otra opción | [ocrs 0.14.0](https://crates.io/crates/ocrs/0.14.0), 2026-11-08, MIT/Apache | Su alfabeto por defecto **no tiene tildes, ñ ni ç** ([F20b](#f20b)). No he encontrado un valor de confianza. Se define como «early preview» ([F20](#f20)) | 🔴 |

### 4.5 PDF y PDF/A

| Necesidad | Mejor opción en Rust | Qué falta | |
|---|---|---|:-:|
| Renderizar, crear y ampliar PDF | [mupdf 0.8.0](https://crates.io/crates/mupdf/0.8.0), 2026-06-22, **AGPL-3.0**, o [pdfium-render 0.9.6](https://crates.io/crates/pdfium-render/0.9.6), 2026-11-21, MIT/Apache (PDFium va aparte) | `mupdf` incluye MuPDF 1.27.2 ([F64](#f64)), anterior a la nuestra, y su CI cubre Windows ([F64b](#f64b)). `pdfium-render` pone las llamadas en fila, así que los hilos no las aceleran ([F21](#f21)) | 🟢 |
| **PDF/A** nuevo | [krilla 0.8.2](https://crates.io/crates/krilla/0.8.2), 2026-06-04, MIT/Apache: de PDF/A-1 a PDF/A-4 ([F22](#f22)). Devuelve un error si detecta que no cumple la norma | Su API de imágenes no admite 1 bit ([F65](#f65)). Faltaría validar nuestros ficheros con una herramienta independiente, como veraPDF | 🟡 |
| **Ampliar** un PDF/A | Sin opción consolidada en lo revisado | krilla **rechaza incrustar PDF cuando valida** ([F23](#f23)). Se podría rehacer el fichero completo desde las imágenes originales (inferencia). `printpdf` [0.13.0](https://crates.io/crates/printpdf/0.13.0) ofrece PDF/A de forma experimental ([F66](#f66)) | 🔴 |

**Nuestro modo `pdfa` tampoco produce PDF/A hoy** (§9). No se puede contar como una función que Rust deba conservar: antes hay que arreglarla. PyMuPDF tiene doble licencia, AGPL o comercial, así que **esa obligación ya existe** y no la introduce Rust.

### 4.6 Escáner

| Entorno | Mejor opción en Rust | Qué falta o no está probado | |
|---|---|---|:-:|
| SANE (Linux), captura | Ejecutar `scanimage --batch`, como ahora | Comprobar con el DR-M160 la cancelación y los atascos | 🟢 |
| SANE, dispositivos y opciones | [libsane 0.1.0](https://crates.io/crates/libsane/0.1.0), **2026-11-14**, MIT/Apache | Tiene dos semanas. Sus pruebas documentadas usan un escáner virtual ([F67](#f67)). Alternativas: enlace propio o analizar la salida de `scanimage` | 🟡 |
| **TWAIN (Windows)** | El único crate encontrado es [twain 0.1.0](https://crates.io/crates/twain/0.1.0), **2021-07-24**, MIT | Habría que crear y mantener el enlace con TWAIN: ventana de mensajes, capacidades, transferencia y la interfaz del fabricante. **Tampoco está probado hoy en Python con el DR-M160** | 🔴 |
| WIA (Windows) | [windows 0.101.0](https://crates.io/crates/windows/0.101.0), **2026-11-30**, MIT/Apache: incluye WIA 2.0 ([F24](#f24)) | Hoy usamos otra API, la de automatización, así que habría que reescribirlo. La versión de `windows` salió el día anterior a la consulta | 🟡 |

**Controladores TWAIN de 32 bits.** Un proceso de 64 bits no puede cargar una DLL de 32 bits ([F25](#f25)), y las fuentes TWAIN son DLL que se cargan dentro del proceso. La separación entre 32 y 64 bits aparece en la especificación y en el código del gestor TWAIN ([F26](#f26), [F26b](#f26b)). Por tanto, **un controlador solo de 32 bits necesita un proceso auxiliar de 32 bits, uses Python, Rust o .NET** (inferencia a partir de esas fuentes).

Canon da información distinta según la fuente:

- El manual del DR-M160II, que describe la situación en diciembre de 2019, dice que el controlador solo admite aplicaciones de 32 bits ([F33](#f33)).
- La página de Canon Asia para el DR-M160 y el DR-M160II, actualizada en marzo de 2026, anuncia «64bit TWAIN rapper» (*sic*) en el SP3 ([F34](#f34)). No explica en qué consiste.

Para salir de dudas, en el PC con Windows hay que buscar un `.ds` de Canon en `C:\Windows\twain_64` y comprobar si DocScan, en 64 bits, ve el escáner.

### 4.7 Datos, IA, automatización e instaladores

| Pieza | Mejor opción en Rust | Qué falta o no está probado | |
|---|---|---|:-:|
| SQLite en WAL | [rusqlite 0.43.0](https://crates.io/crates/rusqlite/0.43.0), 2026-11-15, MIT. Incluye SQLite 3.54.1 ([F35](#f35)) | Comprobar cómo se guardan fechas, booleanos y JSON. Revisar el SQLite de todos los procesos que abran la base de datos (§9) | 🟢 |
| **Migraciones de Alembic** | [sqlx 0.9.1](https://crates.io/crates/sqlx/0.9.1), 2026-11-18, MIT/Apache: permite marcar migraciones como aplicadas sin ejecutarlas ([F36](#f36)) | No he encontrado ninguna herramienta que lea `alembic_version`. **Nunca debe haber dos sistemas migrando a la vez.** Es delicado: DocScan ya tuvo una migración que borraba datos | 🟡 |
| `secrets.enc` (Fernet) | [fernet 0.2.2](https://crates.io/crates/fernet/0.2.2), **2024-05-16**, MPL-2.0 | Sigue la misma especificación ([F37](#f37)), así que debería ser compatible (inferencia). Probarlo con claves de usar y tirar, nunca con la real | 🟡 |
| **Anthropic y OpenAI** | HTTP directo o crates de terceros. [async-openai 0.43.0](https://crates.io/crates/async-openai/0.43.0), 2026-11-01, MIT, figura como biblioteca de la comunidad | **Ninguna de las dos publica un SDK oficial para Rust** ([F38](#f38), [F39](#f39)). Los crates `anthropic` y `openai` son de terceros. Habría que mantener los cambios de las API y repetir las pruebas reales | 🟡 |
| HTTP | [reqwest 0.13.5](https://crates.io/crates/reqwest/0.13.5), 2026-09-08, MIT/Apache | No sustituye al cliente `httpx` que reciben los scripts (inferencia) | 🟢 |
| Vigilar carpetas | [notify 9.0.0](https://crates.io/crates/notify/9.0.0), 2026-11-21, CC0 | Salió hace diez días, con cambios incompatibles. Puede no avisar en carpetas de red ([F68](#f68)) | 🟡 |
| Tareas programadas | [tokio-cron-scheduler 0.15.1](https://crates.io/crates/tokio-cron-scheduler/0.15.1), **2025-10-28**, MIT/Apache | Usa UTC por defecto ([F69](#f69)). Más de un año sin cambios | 🟡 |
| Instaladores | Inno Setup puede empaquetar un programa en Rust. [cargo-packager 0.11.8](https://crates.io/crates/cargo-packager/0.11.8), 2025-11-27, Apache/MIT, genera AppImage, NSIS y MSI, no Inno Setup ([F70](#f70)). [velopack 1.2.161](https://crates.io/crates/velopack/1.2.161), 2026-09-29, MIT, también admite Python ([F71](#f71)) | Empaquetar las bibliotecas nativas y, si sigue habiendo scripts, también Python | 🟢 |
| Actualizador | [self_update 1.3.4](https://crates.io/crates/self_update/1.3.4), **2026-12-01**, MIT: GitHub Releases y SHA-256 opcional ([F72](#f72)) | Salió el mismo día de la consulta. Su README no menciona AppImage. Sustituir un binario no equivale a ejecutar el instalador de Windows | 🟡 |

### 4.8 Mantenimiento y sistemas

Consulté directamente en GitHub los 48 repositorios principales (`repos.py`, 2026-12-01). **Ninguno está archivado.** También busqué si sus pruebas automáticas (CI) usan máquinas con Linux o Windows:

- **Linux y Windows:** 38 repositorios.
- **Solo Linux:** `image`, `zbar-rust`, `rxing`, `pdfium-render`, `libsane`, `fernet` y `async-openai`. En `libsane` es normal, porque SANE no es para Windows.
- **Sin CI en GitHub:** `qt_widgets`, `twain` y `tokio-cron-scheduler`. `twain` no cambia desde 2021 y `tokio-cron-scheduler`, desde octubre de 2025.

«Con CI» significa que alguna prueba del repositorio usa ese sistema, **no que el crate funcione por completo en él**. Hay tres casos que conviene distinguir: `opencv` solo prueba OpenCV 4 en Windows, `zxing-cpp` prueba su crate de Rust solo en Ubuntu y las pruebas de `gpui` corresponden al código actual de Zed, no a la versión publicada. Que no haya CI en un sistema tampoco significa que el crate no funcione en él. **No he compilado ninguno.** La licencia y la versión de cada crate están en las tablas anteriores; para los que no aparecen en ellas, las da `crates.py`.

<details>
<summary>Los 48 repositorios, uno por uno</summary>

| Crate | Repositorio | Archivado | Último *push* (cualquier rama) | CI en Linux | CI en Windows |
|---|---|:-:|---|:-:|:-:|
| cxx-qt | [KDAB/cxx-qt](https://github.com/KDAB/cxx-qt) | no | 2026-11-30 | sí | sí |
| slint | [slint-ui/slint](https://github.com/slint-ui/slint) | no | 2026-12-01 | sí | sí |
| egui | [emilk/egui](https://github.com/emilk/egui) | no | 2026-12-01 | sí | sí |
| iced | [iced-rs/iced](https://github.com/iced-rs/iced) | no | 2026-12-01 | sí | sí |
| gtk4 | [gtk-rs/gtk4-rs](https://github.com/gtk-rs/gtk4-rs) | no | 2026-11-29 | sí | sí |
| tauri | [tauri-apps/tauri](https://github.com/tauri-apps/tauri) | no | 2026-12-01 | sí | sí |
| dioxus | [DioxusLabs/dioxus](https://github.com/DioxusLabs/dioxus) | no | 2026-11-30 | sí | sí |
| gpui | [zed-industries/zed](https://github.com/zed-industries/zed) | no | 2026-12-01 | sí | sí |
| qmetaobject | [woboq/qmetaobject-rs](https://github.com/woboq/qmetaobject-rs) | no | 2026-04-13 | sí | sí |
| qt_widgets | [rust-qt/ritual](https://github.com/rust-qt/ritual) | no | 2023-04-12 | no | no |
| opencv | [twistedfall/opencv-rust](https://github.com/twistedfall/opencv-rust) | no | 2026-11-09 | sí | sí |
| image | [image-rs/image](https://github.com/image-rs/image) | no | 2026-11-11 | sí | no |
| imageproc | [image-rs/imageproc](https://github.com/image-rs/imageproc) | no | 2026-11-30 | sí | sí |
| tiff | [image-rs/image-tiff](https://github.com/image-rs/image-tiff) | no | 2026-09-06 | sí | sí |
| png | [image-rs/image-png](https://github.com/image-rs/image-png) | no | 2026-09-23 | sí | sí |
| fax | [pdf-rs/fax](https://github.com/pdf-rs/fax) | no | 2026-11-30 | sí | sí |
| zxing-cpp | [zxing-cpp/zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) | no | 2026-12-01 | sí | sí |
| zbar-rust | [magiclen/zbar-rust](https://github.com/magiclen/zbar-rust) | no | 2026-09-13 | sí | no |
| rxing | [rxing-core/rxing](https://github.com/rxing-core/rxing) | no | 2026-11-30 | sí | no |
| ort | [pykeio/ort](https://github.com/pykeio/ort) | no | 2026-11-30 | sí | sí |
| oar-ocr | [GreatV/oar-ocr](https://github.com/GreatV/oar-ocr) | no | 2026-12-01 | sí | sí |
| rapidocr-core | [White-NX/rapidocr-rs](https://github.com/White-NX/rapidocr-rs) | no | 2026-11-21 | sí | sí |
| sceptre | [xberg-io/sceptre](https://github.com/xberg-io/sceptre) | no | 2026-11-29 | sí | sí |
| ocrs | [robertknight/ocrs](https://github.com/robertknight/ocrs) | no | 2026-11-28 | sí | sí |
| tesseract-rs | [cafercangundogdu/tesseract-rs](https://github.com/cafercangundogdu/tesseract-rs) | no | 2026-12-01 | sí | sí |
| mupdf | [messense/mupdf-rs](https://github.com/messense/mupdf-rs) | no | 2026-11-16 | sí | sí |
| pdfium-render | [ajrcarey/pdfium-render](https://github.com/ajrcarey/pdfium-render) | no | 2026-11-28 | sí | no |
| krilla | [LaurenzV/krilla](https://github.com/LaurenzV/krilla) | no | 2026-11-29 | sí | sí |
| printpdf | [fschutt/printpdf](https://github.com/fschutt/printpdf) | no | 2026-11-25 | sí | sí |
| libsane | [AlixANNERAUD/libsane_rust](https://github.com/AlixANNERAUD/libsane_rust) | no | 2026-11-14 | sí | no |
| twain | [oussama/twain](https://github.com/oussama/twain) | no | 2021-07-24 | no | no |
| windows | [microsoft/windows-rs](https://github.com/microsoft/windows-rs) | no | 2026-11-30 | sí | sí |
| pyo3 | [PyO3/pyo3](https://github.com/PyO3/pyo3) | no | 2026-12-01 | sí | sí |
| numpy | [PyO3/rust-numpy](https://github.com/PyO3/rust-numpy) | no | 2026-11-18 | sí | sí |
| maturin | [PyO3/maturin](https://github.com/PyO3/maturin) | no | 2026-11-29 | sí | sí |
| pyoxidizer | [indygreg/PyOxidizer](https://github.com/indygreg/PyOxidizer) | no | 2024-12-24 | sí | sí |
| rustpython | [RustPython/RustPython](https://github.com/RustPython/RustPython) | no | 2026-12-01 | sí | sí |
| netcorehost | [OpenByteDev/netcorehost](https://github.com/OpenByteDev/netcorehost) | no | 2026-12-01 | sí | sí |
| rusqlite | [rusqlite/rusqlite](https://github.com/rusqlite/rusqlite) | no | 2026-11-30 | sí | sí |
| sqlx | [transact-rs/sqlx](https://github.com/transact-rs/sqlx) | no | 2026-11-29 | sí | sí |
| fernet | [mozilla-services/fernet-rs](https://github.com/mozilla-services/fernet-rs) | no | 2026-06-01 | sí | no |
| async-openai | [64bit/async-openai](https://github.com/64bit/async-openai) | no | 2026-11-17 | sí | no |
| reqwest | [seanmonstar/reqwest](https://github.com/seanmonstar/reqwest) | no | 2026-11-23 | sí | sí |
| notify | [notify-rs/notify](https://github.com/notify-rs/notify) | no | 2026-11-30 | sí | sí |
| tokio-cron-scheduler | [mvniekerk/tokio-cron-scheduler](https://github.com/mvniekerk/tokio-cron-scheduler) | no | 2025-10-28 | no | no |
| cargo-packager | [crabnebula-dev/cargo-packager](https://github.com/crabnebula-dev/cargo-packager) | no | 2026-11-30 | sí | sí |
| velopack | [velopack/velopack](https://github.com/velopack/velopack) | no | 2026-11-30 | sí | sí |
| self_update | [jaemk/self_update](https://github.com/jaemk/self_update) | no | 2026-12-01 | sí | sí |

</details>

## 5. Qué mejoraría de verdad

### 5.1 Cómo se ha medido

- **Equipo:** AMD Ryzen AI 9 HX 370 (24 hilos), 59 GiB de RAM, Ubuntu 26.04.1, Python 3.14.8 y perfil de energía `balanced`.
- **Datos:** ocho hojas sintéticas A4 en color, a 300 ppp (2480×3508), con texto, un Code128, un Code39, giro de ±1,5° y algo de ruido. Se generan siempre iguales. No hay escáner, datos reales ni llamadas a las API de IA.
- **Aislamiento:** copia del commit `513395e`, `HOME` y carpetas XDG temporales, Qt en modo `offscreen` y **sin red**. Los ficheros están en `/tmp`, que aquí es **memoria RAM (tmpfs)**.
- **Código real:** se usan el `PipelineExecutor`, el `_process_files` del worker, `TransferService` y `main.py` de DocScan.
- **Cifras:** medianas, con mínimo y máximo entre corchetes cuando ayudan. En memoria, MB significa 1024² bytes. En ficheros y paquetes, 10⁶ bytes.

**Separar Python del código nativo.** `perf` está bloqueado en este equipo y no cambié su configuración. En su lugar, `nativo.py` cronometra las llamadas a OpenCV, NumPy, Pillow, zxing-cpp, zbar, MuPDF, ONNX Runtime y procesos externos. Lo que no se puede envolver, como `a < b` o `.copy()` de NumPy, **cuenta como Python aunque sea C**. Por eso la columna «Python, como máximo» es un **límite superior**. Como control, cada paso se repite con una imagen de 32×32, para aislar el coste fijo.

**Mediciones descartadas.** La primera medida del arranque no valía: la sesión tenía definida `PYTHONDONTWRITEBYTECODE=1` y Python recompilaba todo en cada ejecución. Importar `main` tardaba 1,17 s en lugar de 0,30 s. Ahora el script se niega a medir si no hay bytecode en caché.

### 5.2 Arranque

| Medida (sin pantalla) | Mediana |
|---|---:|
| Desde que se lanza hasta que se pinta el launcher (n = 15) | **2,65 s** [2,61–2,70] |
| Esperas del splash | **2,01 s** [2,00–2,02] |
| Trabajo real | **0,64 s** [0,60–0,69] |
| Importar `main`, dentro del trabajo real | 0,30 s [0,28–0,36] |
| Arranque sin interfaz desde el código (n = 10) | 0,63 s [0,59–0,83] |
| Arranque sin interfaz desde el paquete (n = 10) | 0,83 s [0,82–0,87] |

**Las esperas del splash no son cálculo:**

- **1 s en `finish()`.** DocScan llama a [`splash.finish(launcher)` antes de `launcher.show()`](https://github.com/ferreret/docscan/blob/513395e/main.py#L484). En Qt 6.11, `finish()` espera hasta 1000 ms a que la ventana sea visible ([F40](#f40)). Un control sin DocScan tarda 1,0 s con ese orden y 0 ms con el contrario. Por el código de Qt, no depende del modo sin pantalla. **Cambiar el orden de las dos líneas debería evitar esa espera.** Falta medirlo en un escritorio real.
- **1 s en `show()`.** Qt hace la misma espera al mostrar el splash. Se reproduce sin DocScan, pero **no sé si ocurre en una pantalla real**.

Algunos imports tardan bastante en un proceso aparte, como `anthropic` (337 ms) u `openai` (379 ms). Estos tiempos no se pueden sumar, porque comparten dependencias. `ai_mode_assistant` solo carga los dos SDK cuando se necesitan.

Al arrancar, Rust podría acortar **como mucho esos 0,64 s**. Parte de ese tiempo es trabajo de Qt y SQLite, que seguiría ahí.

### 5.3 Memoria

| Proceso | RSS (memoria residente) |
|---|---:|
| Python vacío | 12 MB |
| Con OpenCV (incluye NumPy) | 57 MB |
| Con PySide6 y `QApplication` | 50 MB |
| RapidOCR con sus modelos | 141 MB |
| Launcher desde el código | 223 MB |
| Launcher desde el paquete, 6 s después de abrirlo | 222 MB |

Son procesos independientes y comparten bibliotecas, así que no se pueden sumar.

**Worker según el tamaño del lote** (pipeline A, sin transferencia):

| Páginas | 1 | 8 | 24 | 48 |
|---|---:|---:|---:|---:|
| Pico de memoria | 265 MB | 447 MB | 846 MB | **1443 MB** |

Entre 1 y 48 páginas crece **unos 25 MB por página**, justo lo que ocupa una A4 en color sin comprimir. El worker guarda todas las imágenes en [`all_images`](https://github.com/ferreret/docscan/blob/513395e/docscan_worker/worker_main.py#L307) y después en [`page_contexts`](https://github.com/ferreret/docscan/blob/513395e/docscan_worker/worker_main.py#L362). **Es una decisión de diseño.** Si se copia a Rust, crecerá igual. La solución es procesar el lote sin acumular las páginas, en cualquier lenguaje.

### 5.4 Tamaño

El instalador publicado de la v0.1.12 ocupa **200,6 MB** (AppImage) y **119,0 MB** (Windows) ([F41](#f41)). El paquete de Linux que generé ocupa **566,5 MB** sin comprimir, los mismos 542 MiB de la medida de partida:

| Componente | MB | % |
|---|---:|---:|
| OpenCV y sus bibliotecas | 188,9 | 33 % |
| PySide6 y shiboken6 (Qt 6) | 123,1 | 22 % |
| PyMuPDF | 51,8 | 9 % |
| NumPy y OpenBLAS | 39,5 | 7 % |
| ONNX Runtime | 31,0 | 5 % |
| Ejecutable con los `.pyc` | 22,0 | 4 % |
| `libpython` | 21,0 | 4 % |
| Resto | 89,2 | 16 % |

`libpython`, el ejecutable y los enlaces entre Python y Qt (17,5 MB, ya incluidos en PySide6) suman **60,5 MB (11 %)**. Eso **no es el ahorro** de usar Rust: habría que añadir el programa en Rust y, para conservar los scripts, mantener Python y NumPy. Casi todo el resto son bibliotecas nativas que seguirían haciendo falta.

- OpenCV lleva su **propio Qt 5** (25,6 MB) y **FFmpeg con sus códecs** (42,2 MB). DocScan no usa las ventanas ni el vídeo de OpenCV. `opencv-python-headless` baja la descarga de Linux de 73,8 a 61,2 MB, pero en Windows apenas cambia: de 44,0 a 43,8 MB ([F42](#f42), [F42b](#f42b)). Sigue incluyendo FFmpeg y **no lo he probado**.
- El paquete también incluye Qt Quick y QML (16,5 MB), aunque la interfaz usa Widgets. No he comprobado si se pueden quitar.

### 5.5 Tiempo por página y por paso

Mediana de 24 ejecuciones (8 hojas × 3). La tabla completa la da `pasos.py`.

| Paso | Total | Nativo | Python, como máximo | Coste fijo (imagen de 32×32) |
|---|---:|---:|---:|---:|
| Leer códigos, motor 1, todos | 309 ms | 307 ms | 2,0 ms | 0,04 ms |
| Leer códigos, motor 2, todos | 157 ms | 156 ms | 0,2 ms | 0,08 ms |
| Leer códigos, motor 2, solo Code128 y Code39 | **29 ms** | 29 ms | 0,2 ms | 0,03 ms |
| RemoveHolePunch | 85 ms | 83 ms | 2,4 ms | 0,09 ms |
| CropWhiteBorders | 49 ms | 46 ms | 1,5 ms | 0,01 ms |
| AutoDeskew | 31 ms | 30 ms | 1,5 ms | 0,01 ms |
| FxDespeckle | 2,3 ms | 2,3 ms | 0,02 ms | 0,01 ms |
| ConvertTo1Bpp | 0,8 ms | 0,8 ms | 0,02 ms | 0,01 ms |
| SwapColor | **150 ms** | 83 ms | 67 ms ⁽¹⁾ | 0,02 ms |
| ScaleChannel | 16 ms | 5 ms | 11 ms ⁽¹⁾ | 0,01 ms |
| Script sencillo | 0,02 ms | — | 0,02 ms | 0,02 ms |
| Tesseract (proceso aparte) ⁽²⁾ | 2,28 s | 2,28 s | 3 ms | — |
| RapidOCR ⁽²⁾ | 3,4–4,4 s ⁽³⁾ | 3,3–4,2 s | 0,15–0,16 s | — |
| **Pipeline A** | **55 ms** [51–65] | 54 ms | **0,9 ms (1,7 %)** | 0,08 ms |
| **Pipeline A con RapidOCR** ⁽²⁾ | **3,2–3,8 s** ⁽³⁾ | 3,1–3,6 s | 0,14–0,15 s (3,7–4,2 %) | — |

⁽¹⁾ No es un bucle de Python. Son operaciones de NumPy en C que la herramienta no puede cronometrar; el coste fijo es de unas centésimas de milisegundo. ⁽²⁾ Seis ejecuciones: 3 hojas × 2. ⁽³⁾ Rango de las medianas de tres rondas completas. El resto de la tabla es de la segunda.

**Las 24 operaciones de imagen hacen el trabajo pesado en OpenCV o NumPy, sin bucles de Python por píxel.**

### 5.6 El worker completo

Con un lote de 24 páginas, el worker tardó **342–346 ms por página** en tres ejecuciones. Reparto de una de ellas (343 ms):

| Parte | ms | % |
|---|---:|---:|
| **Guardar la página en TIFF** (`cv2.imwrite`) | 193,2 | **56 %** |
| **Leer el PNG de entrada** (`cv2.imread`) | 93,1 | **27 %** |
| Leer los códigos (zxing-cpp) | 19,7 | 6 % |
| `np.where`, `warpAffine`, `minAreaRect` y `threshold` | 27,6 | 8 % |
| Otras llamadas nativas | 6,3 | 2 % |
| **Python, SQLite y lo que no se puede envolver** | **3,4** | **1,0 %** |

Leer el PNG pesa tanto en parte porque las hojas sintéticas tienen ruido. Con otros formatos o escaneos, el reparto cambiará.

### 5.7 Lo que se puede mejorar sin Rust

**Varias páginas a la vez.** Los hilos escalan casi como los procesos, señal de que **el GIL no es el freno** en esta prueba: las bibliotecas nativas pueden trabajar a la vez. El código de OpenCV y de zxing-cpp, y la documentación de `ctypes`, que usa pyzbar, indican que sueltan el GIL ([F43](#f43), [F44](#f44), [F45](#f45)). Son 24 páginas en memoria, con los mismos resultados en cada variante:

| Prueba | Serie | 4 hilos | 8 hilos | 8 procesos |
|---|---:|---:|---:|---:|
| Pipeline A | 53 ms | 24 ms (×2,2) | 17 ms (×3,1) | 16 ms (×3,3) |
| Solo códigos, motor 1 | 298 ms | 78 ms (×3,8) | 53 ms (×5,6) | 52 ms (×5,7) |
| Solo códigos, motor 2 | 28 ms | 10 ms (×2,9) | 8 ms (×3,5) | 7 ms (×4,0) |

Para no crear demasiados hilos, las variantes paralelas limitan OpenCV a un hilo interno. La variante en serie usa los 24 de por defecto.

**Prototipo con lectura, pipeline A y guardado** (`flujo.py`, 48 páginas, sin acumular imágenes):

| | 1 hilo | 2 hilos | **4 hilos** | 8 hilos |
|---|---:|---:|---:|---:|
| Tiempo por página | 344 ms | 185 ms | **95 ms (×3,6)** | 60 ms (×5,8) |
| Pico de memoria | 242 MB | 370 MB | **521 MB** | 823 MB |

En la segunda ronda, 4 hilos tardaron 103 ms (×3,4) y 8 hilos, 61 ms (×5,7). Los ficheros TIFF y los códigos leídos fueron **idénticos** en todas las variantes; los ficheros, byte a byte. **No es el worker terminado:** faltan la base de datos, los eventos y los scripts, y escribe en memoria RAM. En un disco o en una carpeta de red, la mejora puede ser menor.

**Otros experimentos** (`mejoras.py`):

| Cambio | Antes | Después | ¿Mismo resultado? |
|---|---:|---:|---|
| Tesseract: temporal BMP en lugar de PNG | 2,16 s | **1,10 s** | Sí: texto, posición izquierda y confianza, en 3 hojas |
| SwapColor: `cv2.inRange` en lugar de enteros de NumPy ⁽⁴⁾ | 231 ms | **78 ms** | Sí, píxel a píxel, en 8 hojas |
| AutoDeskew: solo el cálculo del ángulo, con `cv2.findNonZero` | 19,7 ms | **10,6 ms** | Sí: mismo rectángulo y ángulo en 8 hojas |
| Motor 2: elegir solo Code128 y Code39 | 157 ms | **29 ms** | Sí: los mismos códigos en las 8 hojas. Es configuración, pero deja de leer las demás simbologías |
| TIFF de trabajo sin comprimir | 190 ms | **7 ms** | Mismos píxeles, pero el fichero pasa de **16,3 a 26,1 MB (+60 %)** |

⁽⁴⁾ Con otros colores y tolerancia que en §5.5; por eso cambia el tiempo inicial. La prueba solo cubre esos parámetros.

### 5.8 Datos de terceros

Los publican autores con interés en sus proyectos. **No se pueden aplicar directamente a DocScan:**

- **RapidOCR en Rust frente a Python, con los mismos modelos:** **315,5 ms frente a 322,0 ms**. Pico de memoria: unos **400 MB en Rust y 177 MB en Python**. Es una prueba del autor de la versión en Rust, del 2026-07-02, en Windows 11 y sin decir la CPU. Solo usa una imagen y el autor avisa de que no es una comparación general ([F46](#f46)).
- **zxing-cpp frente a rxing, escrito en Rust:** **17 ms frente a 432 ms** en una imagen. En 25 imágenes sin códigos, rxing detectó 8 falsos y zxing-cpp, ninguno. Lo publica quien mantiene zxing-cpp, que reconoce no ser imparcial. Los tiempos son de un Apple M4 Pro y el README se actualizó el 2026-11-25 ([F47](#f47), [F47b](#f47b)). Es solo un ejemplo, pero ilustra que **usar Rust no garantiza un algoritmo más rápido**.

No he encontrado una comparación actual e independiente entre imageproc y OpenCV.

### 5.9 Qué puede aportar Rust aparte de velocidad

- **Más comprobaciones al compilar** y menos errores de memoria y de acceso simultáneo en nuestro código. Es una ventaja real. Pero en una búsqueda por palabras clave en el CHANGELOG, el único fallo de memoria que encontré es un cierre de **libtiff, que está en C**, al usar Group 4 con imágenes en gris o color. Llamar a la misma biblioteca desde Rust no lo habría evitado.
- **Hilos sin GIL** para código que calcule mucho en Python. No he encontrado ese caso en lo medido.
- **Un programa más pequeño**, quizá. No será un único ejecutable ligero si incluye OpenCV, Qt, ONNX Runtime y Python para los scripts.

Varios fallos importantes registrados en la memoria del proyecto eran de lógica: una migración que borraba datos, scripts que fallaban sin avisar, códigos que no se leían en el worker o el destino con `~`. Rust no los habría evitado por sí mismo.

## 6. Comparación de opciones

**Cómo se han estimado los rangos.** El historial de escritorio, sin la web, tiene 184 commits repartidos en **36 días distintos** entre el 2026-03-07 y el 2026-12-01: menos de uno por semana. 169 llevan una IA como coautora. Un «día activo» es un día con commits, no una jornada de ocho horas.

Las opciones 3 y 4 parten de ese dato y **suponen que portar el código cuesta entre 2 y 5 veces más que escribirlo**. Cuentan con aprender Rust, dos plataformas, comparar los resultados y resolver las piezas que faltan. Ese factor **es una hipótesis, no una medida**. La opción 3 se aplica al 39,5 % del código, que no usa Qt. Las opciones 1 y 2 son estimaciones por tareas. Los problemas con el hardware quedan fuera. **La confianza es baja en todas.**

| | **1. Python y optimizar** | **2. Rust en piezas concretas** | **3. Núcleo o worker en Rust** | **4. Reescribirlo todo** |
|---|---|---|---|---|
| **Beneficios** | Mejoras ya medidas: ×3,4–3,6 en el prototipo con 4 hilos y menos memoria | Acelerar un punto concreto de Python, si aparece | Tipos y memoria más seguros; un worker sin PySide6 | Un diseño nuevo con las comprobaciones de Rust |
| **Mejora de velocidad posible** | La más alta de lo medido | Casi nula en los pasos actuales | ×1,01–1,04 por quitar Python, salvo que cambie también el diseño | La misma, más una parte de los 0,64 s de arranque |
| **Riesgos** | Orden de las páginas, estado compartido y tiempo de espera de los scripts | Compilar para Linux y Windows; fallos que solo aparecen en el paquete | **Dos implementaciones de la misma lógica** o un núcleo compartido difícil de unir a Python | Empezar de cero, sin fecha clara, con dos versiones a la vez |
| **Funciones en peligro** | Pocas, si los scripts siguen en serie | Solo la pieza cambiada | Scripts, transferencia, migraciones, OCR, Group 4 y paridad | Todo lo anterior, además del panel de verificación, TWAIN, la interfaz y los atajos |
| **Impacto en los tests** | Se conservan. Hay que añadir una comparación entre serie y paralelo | Se conservan. Hay que comparar la versión de Python con la de Rust | Hay que rehacer o adaptar buena parte de los 761 tests sin Qt | Hay que rehacer los tests, también los 719 ligados a Qt, la interfaz o los hilos |
| **Mantenimiento para una persona** | Un lenguaje, como ahora | Dos lenguajes y dos sistemas de compilación | Dos lenguajes, más una frontera complicada | Mientras dure, dos aplicaciones. Después, Rust y, para los scripts, Python |
| **Esfuerzo estimado** | 5–15 días activos; la prueba, hasta 5 | 5–15 días activos para la primera pieza, incluido aprender lo básico | 30–70 días activos (de 7 a 17 meses al ritmo actual) | 70–180 días activos (de un año y medio a casi cuatro al ritmo actual) |
| **Valoración** | **Recomendada** | Solo con una medida que la justifique | No recomendada hoy | No recomendada |

**Qué falta en cada opción**

1. **Python y optimizar.** Cada mejora se puede probar, comparar y deshacer por separado. Los pasos Script no deben empezar a ejecutarse en paralelo sin decidirlo antes: el motor tiene [un solo hilo](https://github.com/ferreret/docscan/blob/513395e/app/services/script_engine.py#L117) y el tiempo que pasan en cola también cuenta para el límite. Además, dos scripts podrían modificar el mismo lote a la vez.
2. **Rust en piezas concretas.** En lo medido no hay una candidata. `SwapColor`, el paso de imagen más lento, es 3 veces más rápido con OpenCV. La documentación de PyInstaller explica cómo incluye módulos de Cython ([F29](#f29)). Lo mismo debería servir para uno de PyO3, pero **no está probado**. Para que otros hilos de Python avancen mientras trabaja Rust, hay que soltar el GIL con `Python::detach` (antes, `allow_threads`) ([F48](#f48)).
3. **Núcleo o worker en Rust.** La interfaz y el worker comparten servicios. Por regla del proyecto, la validación y la transferencia usan el mismo código en los dos. Reescribir solo el worker rompería esa regla. Un núcleo común necesitaría enlaces con Python para la interfaz **y** con los scripts.
4. **Reescribirlo todo.** Tiene el mayor coste y no resuelve los puntos lentos medidos. El panel de verificación y los controladores de Windows son problemas aparte, incluso si el resto sale bien.

## 7. Riesgos que impedirían el cambio

Cualquiera de estos puntos puede detener una reescritura completa:

| Riesgo | Qué haría falta para seguir |
|---|---|
| **El panel de verificación hereda de un widget de PySide6** | Una prueba en Linux (Wayland) y Windows, o decidir expresamente cambiar cómo se crean los paneles |
| **Los scripts usan Python, NumPy, `httpx` e `ImageLib`** | Distribuir Python y mantener esos objetos, o migrar todas las Apps |
| **TWAIN no tiene un crate mantenido, y el DR-M160 tampoco se ha probado con TWAIN en Windows** | Probar primero el DR-M160 con la versión actual. Después, comparar con él un enlace en Rust |
| **No hay una opción estable que conserve nuestra interfaz de Qt Widgets en Rust** | Un enlace mantenido para Widgets o aceptar una interfaz nueva |
| **`ort`, la base del OCR, no tiene una versión estable disponible** | Una versión estable, o aceptar una candidata tras validar el OCR en los dos sistemas |
| **Faltan Group 4 de escritura y la ampliación de PDF/A** | Una solución probada con ficheros reales y validadores independientes |
| **Migrar las bases de datos actuales** | Un solo sistema de migración en cada momento y una prueba con una copia, comparando el número de registros antes y después |
| **Los umbrales y algoritmos de imagen y códigos pueden dar resultados distintos** | Un conjunto de hojas de referencia sin datos personales, comparado píxel a píxel y código a código |
| **Todo depende de una persona** | Más tiempo o más ayuda, y una fecha clara para abandonar la versión anterior |

## 8. Recomendación

**Opción 1: seguir en Python y optimizar lo que señalan las medidas.** Si surge un caso claro, probar la opción 2 con una sola pieza. Las opciones 3 y 4 no compensan con los datos actuales.

Antes de empezar, conviene arreglar los problemas de §9 que afectan a los usuarios, sobre todo el OCR del paquete.

### Prueba propuesta: páginas en paralelo, sin Rust (sin hacer)

**Alcance:** un cambio en una rama, solo en `_process_files` del worker, con 4 hilos y **sin guardar en memoria todas las imágenes del lote**. No se cambian los scripts, el JSON del pipeline, la base de datos ni la interfaz. Las Apps con algún paso Script siguen en serie. **Máximo: 5 días activos.**

**Referencia:** 48 páginas A4 sintéticas con el pipeline A; **343 ms por página y un pico de 1443 MB** en este equipo (§5.3 y §5.6). Antes de empezar, hay que repetirla en un **disco real**, porque estas medidas se hicieron en memoria RAM, y usar el resultado como nueva referencia.

**Seguir solo si se cumplen todos estos criterios:**

1. **Velocidad:** al menos **2,4 veces** más rápido que la nueva referencia en disco. Si fuera de 343 ms, serían 143 ms por página o menos. El prototipo, en RAM, llegó a ×3,4–3,6.
2. **Memoria:** pico de **700 MB o menos** con 48 páginas. De 48 a 96 páginas, no debe crecer más de **2 MB por página**.
3. **Mismo resultado:** comparación automática de imágenes (byte a byte), códigos, separadores, orden, estados, campos y errores frente a la versión en serie. **Cero diferencias.**
4. **Tests:** los 1480 tests y el smoke del Arnau, en verde en Linux. También hay que pasar los tests una vez en Windows, porque el CI actual solo usa Linux.
5. **Scripts:** una App con pasos Script se comporta igual que ahora.

**Abandonar si** la mejora queda por debajo de **×1,5**, si se superan los 5 días, si queda alguna diferencia sin explicar o si hay que cambiar cómo se comportan los scripts. Entre ×1,5 y ×2,4, no se sigue automáticamente: habrá que decidir si compensa el cambio.

### Cuándo probar una pieza en Rust

Solo después de optimizar y de hacer un **perfil de trabajo real**, con escaneos del DR-M160 sin datos personales, si:

- el código Python propio, sin contar las bibliotecas nativas, ocupa **al menos el 20 %** del tiempo por página, y
- no se puede resolver con OpenCV, NumPy o un cambio de diseño.

La prueba sería **una sola función** con PyO3, en un máximo de 10 días activos. Solo se seguiría si el **tiempo total** por página mejora al menos un 15 %, los resultados son idénticos, funciona en los paquetes de Linux y Windows, el paquete sin comprimir crece 10 MB como máximo y pasan todos los tests. Se abandonaría si falla cualquiera de esos puntos.

Los umbrales son **criterios de decisión propuestos**, no resultados de las medidas.

### Qué cambiaría la recomendación

- **Un perfil real en el que Python supere el 20 % del tiempo** después de optimizar. Para plantearse un núcleo en Rust, habría que superar el 50 % en varios flujos importantes.
- **Un objetivo concreto que no se alcance** con Python en paralelo, por ejemplo un número de páginas por minuto en un equipo concreto.
- **Fallos en uso real** causados por la memoria o por la concurrencia de **nuestro** código, no de una biblioteca nativa.
- **Dejar de admitir scripts en Python o el panel con PySide6**, como decisión expresa.
- **Un requisito nuevo:** un worker independiente sin Python, un equipo muy limitado o un cliente que exija Rust.
- **Un ecosistema más maduro:** un enlace estable para Qt Widgets, una versión estable de `ort`, un crate de TWAIN mantenido y Group 4 en `tiff`.
- **Más personas que mantengan DocScan y conozcan Rust**, o que aprender Rust sea un objetivo en sí mismo. En ese caso, es mejor hacerlo en un proyecto separado.

## 9. Problemas encontrados, independientes de Rust

No he cambiado nada. Están ordenados por urgencia:

1. **El OCR principal no funciona en un paquete generado con nuestro `.spec`.** El [`.spec`](https://github.com/ferreret/docscan/blob/513395e/build/docscan-linux.spec#L58) solo incluye una parte de RapidOCR. Faltan sus modelos, su `config.yaml` y los tres submódulos de detección, clasificación y reconocimiento (`modulos_ocr.py`). RapidOCR los carga por nombre con `importlib`, y PyInstaller no los detecta. Por eso **no basta con añadir los modelos y la configuración**. El paquete de DocScan que generé no contiene ningún `.onnx` (`paquete.sh`). Para ejecutar la prueba, creé otro paquete con el mismo `.spec` y solo cambié el programa inicial, el nombre y la salida por consola. El mismo `OcrService` funciona desde el código y falla en el paquete con `config.yaml does not exist` (`ocr_paquete.sh`). El `.spec` de Windows tampoco los incluye. No he descargado ni probado los instaladores publicados. Con un paso de OCR de RapidOCR, el fallo enviaría la página a revisión.
2. **El modo `pdfa` no genera PDF/A.** [Solo llama a `scrub()`](https://github.com/ferreret/docscan/blob/513395e/app/services/transfer_service.py#L767), que elimina datos que pueden ser sensibles, entre ellos los metadatos XMP ([F49](#f49)). PDF/A exige una identificación en esos metadatos ([F50](#f50)). Mi prueba (`pdfa.py`) genera la misma estructura con `pdf` y `pdfa`: sin XMP y sin perfil de salida (*OutputIntent*). El responsable de PyMuPDF dijo en 2023 que no convierte a PDF/A ni lo tenía previsto ([F51](#f51)). No es una validación completa, pero la falta de identificación basta para que no cumpla la norma. **Además, `scrub()` se aplica al PDF completo.** Al usar «Fusionar» con un PDF de prueba, `pdfa` borró el título, los enlaces y los adjuntos, mientras que `pdf` los conservó (`pdfa_fusion.py`). El texto oculto se mantuvo en esa prueba. Hasta corregirlo, **no hay que usar `pdfa` con «Fusionar» sobre ficheros que se quieran conservar intactos**. Si alguien archiva con este modo, **no debe confiar en que sea PDF/A**.
3. **El modelo de RapidOCR incluido es chino.** Su lista de caracteres no tiene `ñ`, `ç`, `Á`, `Í`, `Ú`, `Ñ`, `Ç`, `ï`, `¿` ni `¡`. En una hoja de prueba leyó **0 tildes o eñes** y Tesseract con `spa`, **81**. DocScan tampoco envía a RapidOCR el idioma elegido en el paso: [`_run_rapidocr`](https://github.com/ferreret/docscan/blob/513395e/app/services/ocr_service.py#L147) solo recibe la imagen. Los modelos latinos de PP-OCRv5 indican que admiten castellano y catalán ([F52](#f52)), pero hay que probarlos.
4. **El splash espera 1 s de más** por el orden de `finish()` y `show()` (§5.2). Falta confirmarlo en una pantalla real.
5. **SQLite puede tener un fallo poco frecuente que corrompe bases de datos en WAL** cuando varias conexiones escriben o consolidan el registro (*checkpoint*) a la vez. Probablemente afecta de la 3.7.0 a la 3.51.2. Está corregido en la 3.51.3, la 3.50.7 y la 3.44.6 ([F53](#f53)). Este entorno y el paquete que generé usan la **3.53.1, ya corregida**. Falta comprobar los publicados: el script de compilación de Python 3.14.8 para Windows descarga la **3.50.4** ([F54](#f54)), pero eso no demuestra qué versión lleva el instalador.
6. **zxing-cpp 3.2.0 corrige dos vulnerabilidades** ([F55](#f55)) y nosotros usamos la 3.1.0. La nota no dice qué versiones están afectadas. PyMuPDF 2.0 también corrige un desbordamiento y una vulnerabilidad en su línea de comandos ([F56](#f56)). Usamos la 1.28.0 y no he comprobado si nos afectan. Antes de actualizar, hay que comparar los resultados.
7. **Windows 10:** la documentación de Qt dice que la 6.12 será la última versión compatible ([F57](#f57)). Conviene tenerlo en cuenta antes de pasar a una posterior.
8. **El worker no se distribuye en los paquetes** (§2). Conviene decidir si es intencionado.

## 10. Lo que no he podido comprobar

- **Rust en la práctica:** no he compilado, ejecutado ni medido nada en Rust. No hay pruebas de su tamaño, memoria, velocidad o compatibilidad con DocScan.
- **Uso real:** pantallas reales, Windows, arranque en frío (sin ficheros en la caché), escaneos reales, discos o carpetas de red, Apps de producción y la interfaz del Workbench.
- **Hardware de Windows:** el DR-M160 con TWAIN o WIA, qué es el «64bit TWAIN rapper» de Canon y si el escáner admite WIA.
- **Instaladores publicados:** solo he consultado sus tamaños. No he comprobado si fallan igual con el OCR ni qué versión de SQLite llevan.
- **PDF/A:** no he usado veraPDF. La prueba comprueba la ausencia de marcas obligatorias, no toda la norma.
- **Conteo de tests:** la división «con o sin Qt» se basa en el código de cada fichero, no en cada test.
- **Bugs anteriores:** la búsqueda en el CHANGELOG fue por palabras clave, no una revisión completa.
- **Tiempo de OCR:** cambia bastante entre ejecuciones (§5.5). No he medido EasyOCR, que no está instalado.
- **Crates:** no he comprobado todos los sistemas compatibles, el consumo de recursos, los términos de las licencias ni el estado de mantenimiento de las dependencias indirectas. Las observaciones sobre licencias no son asesoramiento jurídico.
- **Fuentes:** varios agentes de IA hicieron la búsqueda inicial. Verifiqué directamente 62 crates y más de 20 afirmaciones clave. El resto procede de las páginas enlazadas que consultaron los agentes; algunas se leyeron buscando palabras clave, no completas. «Inferencia» indica una conclusión que ninguna fuente formula así.
- **FlexibarNET10:** no he consultado en qué lenguaje escribe sus scripts ni cómo gestiona su tiempo máximo.

## 11. Fuentes

Todas se consultaron el **2026-12-01**. Las versiones de las tablas enlazan además con la página del crate.

- <a id="f1"></a>**F1** · [API de crates.io: versiones, fechas y licencias (ejemplo; se cambia `pyo3` por cada crate)](https://crates.io/api/v1/crates/pyo3) · consultada el 2026-12-01
- <a id="f2"></a>**F2** · [CXX-Qt, README (comparación y Widgets)](https://raw.githubusercontent.com/KDAB/cxx-qt/main/README.md) · consultada el 2026-12-01
- <a id="f3"></a>**F3** · [CXX-Qt, comentario de un colaborador sobre interfaces de Widgets en Rust (2026-05-08)](https://github.com/KDAB/cxx-qt/pull/622#issuecomment-4405905969) · consultada el 2026-12-01
- <a id="f4"></a>**F4** · [The Qt Company, vista previa técnica de Qt Bridges (2026-10-27)](https://www.qt.io/blog/qt-bridges-technology-preview-rust-csharp) · consultada el 2026-12-01
- <a id="f5"></a>**F5** · [Qt Bridge para Rust, documentación](https://doc.qt.io/qtbridge-rust/qtbridge/index.html) · consultada el 2026-12-01
- <a id="f6"></a>**F6** · [Slint, licencia gratuita 2.0](https://raw.githubusercontent.com/slint-ui/slint/master/LICENSES/LicenseRef-Slint-Royalty-free-2.0.md) · consultada el 2026-12-01
- <a id="f7"></a>**F7** · [egui, README](https://raw.githubusercontent.com/emilk/egui/main/README.md) · consultada el 2026-12-01
- <a id="f8"></a>**F8** · [iced, README](https://raw.githubusercontent.com/iced-rs/iced/master/README.md) · consultada el 2026-12-01
- <a id="f9"></a>**F9** · [Tauri, versiones del motor web](https://v2.tauri.app/reference/webview-versions/) · consultada el 2026-12-01
- <a id="f10"></a>**F10** · [Qt Linguist, `lupdate` (lenguajes)](https://doc.qt.io/qt-6/linguist-lupdate.html) · consultada el 2026-12-01
- <a id="f10b"></a>**F10b** · [Qt Linguist, `lconvert` (formatos)](https://doc.qt.io/qt-6/linguist-lconvert.html) · consultada el 2026-12-01
- <a id="f11"></a>**F11** · [Qt, combinar Qt con otras interfaces (identificadores de ventana)](https://doc.qt.io/qt-6/mixing-qt-with-other-ui-toolkits.html) · consultada el 2026-12-01
- <a id="f12"></a>**F12** · [Crate opencv, CI](https://raw.githubusercontent.com/twistedfall/opencv-rust/master/.github/workflows/opencv-rust.yml) · consultada el 2026-12-01
- <a id="f13"></a>**F13** · [Crate opencv, README](https://raw.githubusercontent.com/twistedfall/opencv-rust/master/README.md) · consultada el 2026-12-01
- <a id="f14"></a>**F14** · [imageproc 0.27.0, índice de la API](https://docs.rs/imageproc/0.27.0/imageproc/all.html) · consultada el 2026-12-01
- <a id="f15"></a>**F15** · [image-tiff, README (tabla de compresiones)](https://raw.githubusercontent.com/image-rs/image-tiff/main/README.md) · consultada el 2026-12-01
- <a id="f16"></a>**F16** · [zxing-cpp 3.2.0, definición del crate en el repositorio oficial](https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/v3.2.0/wrappers/rust/Cargo.toml) · consultada el 2026-12-01
- <a id="f17"></a>**F17** · [ort, lista de versiones](https://crates.io/api/v1/crates/ort/versions?per_page=100) · consultada el 2026-12-01
- <a id="f18"></a>**F18** · [ort, documentación](https://raw.githubusercontent.com/pykeio/ort/main/docs/content/index.mdx) · consultada el 2026-12-01
- <a id="f19"></a>**F19** · [rapidocr-rs, diferencias con la versión de Python](https://raw.githubusercontent.com/White-NX/rapidocr-rs/master/parity-gaps.md) · consultada el 2026-12-01
- <a id="f20"></a>**F20** · [ocrs, README](https://raw.githubusercontent.com/robertknight/ocrs/main/README.md) · consultada el 2026-12-01
- <a id="f20b"></a>**F20b** · [ocrs, alfabeto por defecto](https://raw.githubusercontent.com/robertknight/ocrs/main/ocrs/src/lib.rs) · consultada el 2026-12-01
- <a id="f21"></a>**F21** · [pdfium-render, README](https://raw.githubusercontent.com/ajrcarey/pdfium-render/master/README.md) · consultada el 2026-12-01
- <a id="f22"></a>**F22** · [krilla 0.8.2, niveles de PDF/A](https://docs.rs/krilla/0.8.2/krilla/configure/validate/enum.Archival.html) · consultada el 2026-12-01
- <a id="f23"></a>**F23** · [krilla 0.8.2, errores de validación](https://docs.rs/krilla/0.8.2/krilla/configure/validate/enum.ValidationError.html) · consultada el 2026-12-01
- <a id="f24"></a>**F24** · [Crate windows 0.101.0, módulos que incluye (`Win32_Devices_ImageAcquisition`)](https://crates.io/api/v1/crates/windows/0.101.0) · consultada el 2026-12-01
- <a id="f25"></a>**F25** · [Microsoft, compatibilidad entre procesos de 32 y 64 bits](https://learn.microsoft.com/en-us/windows/win32/winprog64/process-interoperability) · consultada el 2026-12-01
- <a id="f26"></a>**F26** · [TWAIN, especificación 2.4](https://raw.githubusercontent.com/twain/twain-specification/master/versions/2.4/TWAIN-2.4-Specification.pdf) · consultada el 2026-12-01
- <a id="f26b"></a>**F26b** · [TWAIN DSM, carpetas y carga de fuentes](https://raw.githubusercontent.com/twain/twain-dsm/master/TWAIN_DSM/README.txt) · consultada el 2026-12-01
- <a id="f27"></a>**F27** · [PyO3 0.30.1, compilar y distribuir](https://pyo3.rs/v0.30.1/building-and-distribution.html) · consultada el 2026-12-01
- <a id="f28"></a>**F28** · [Crate numpy 0.30.0, préstamos de arrays](https://docs.rs/numpy/0.30.0/numpy/borrow/index.html) · consultada el 2026-12-01
- <a id="f29"></a>**F29** · [PyInstaller 6.22.3, cómo funciona](https://raw.githubusercontent.com/pyinstaller/pyinstaller/v6.22.3/doc/operating-mode.rst) · consultada el 2026-12-01
- <a id="f30"></a>**F30** · [RustPython, README](https://raw.githubusercontent.com/RustPython/RustPython/main/README.md) · consultada el 2026-12-01
- <a id="f31"></a>**F31** · [Python 3.14, `threading`](https://docs.python.org/3.14/library/threading.html) · consultada el 2026-12-01
- <a id="f32"></a>**F32** · [Microsoft, alojar .NET en otro programa](https://learn.microsoft.com/en-us/dotnet/core/tutorials/netcore-hosting) · consultada el 2026-12-01
- <a id="f33"></a>**F33** · [Canon, manual del DR-M160II (situación de diciembre de 2019)](https://gdlp01.c-wss.com/gds/1/0300034111/02/DR-M160II_User_Manual_EN.pdf) · consultada el 2026-12-01
- <a id="f34"></a>**F34** · [Canon Asia, controlador para DR-M160 y DR-M160II](https://asia.canon/en/support/0101031719?model=DR-M160+II) · consultada el 2026-12-01
- <a id="f35"></a>**F35** · [rusqlite 0.43.0, SQLite incluido](https://raw.githubusercontent.com/rusqlite/rusqlite/v0.43.0/libsqlite3-sys/sqlite3/sqlite3.h) · consultada el 2026-12-01
- <a id="f36"></a>**F36** · [sqlx 0.9.1, `Migrator::skip`](https://docs.rs/sqlx/0.9.1/sqlx/migrate/struct.Migrator.html) · consultada el 2026-12-01
- <a id="f37"></a>**F37** · [Especificación de Fernet](https://raw.githubusercontent.com/fernet/spec/master/Spec.md) · consultada el 2026-12-01
- <a id="f38"></a>**F38** · [Anthropic, SDK oficiales](https://platform.claude.com/docs/en/cli-sdks-libraries/overview) · consultada el 2026-12-01
- <a id="f39"></a>**F39** · [OpenAI, bibliotecas oficiales y de la comunidad](https://developers.openai.com/api/docs/libraries) · consultada el 2026-12-01
- <a id="f40"></a>**F40** · [Qt 6.11, código de `QSplashScreen`](https://raw.githubusercontent.com/qt/qtbase/6.11/src/widgets/widgets/qsplashscreen.cpp) · consultada el 2026-12-01
- <a id="f41"></a>**F41** · [DocScan v0.1.12, tamaños de los instaladores](https://github.com/ferreret/docscan/releases/tag/v0.1.12) · consultada el 2026-12-01
- <a id="f42"></a>**F42** · [PyPI, `opencv-python` 5.0.0.93](https://pypi.org/pypi/opencv-python/5.0.0.93/json) · consultada el 2026-12-01
- <a id="f42b"></a>**F42b** · [PyPI, `opencv-python-headless` 5.0.0.93](https://pypi.org/pypi/opencv-python-headless/5.0.0.93/json) · consultada el 2026-12-01
- <a id="f43"></a>**F43** · [OpenCV 5.0.0, macro `ERRWRAP2` que suelta el GIL](https://raw.githubusercontent.com/opencv/opencv/5.0.0/modules/python/src2/cv2_util.hpp) · consultada el 2026-12-01
- <a id="f44"></a>**F44** · [zxing-cpp 3.1.0, módulo de Python](https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/v3.1.0/wrappers/python/zxing.cpp) · consultada el 2026-12-01
- <a id="f45"></a>**F45** · [Python, `ctypes` (suelta el GIL durante la llamada)](https://docs.python.org/3/library/ctypes.html) · consultada el 2026-12-01
- <a id="f46"></a>**F46** · [rapidocr-rs, comparación del autor con Python](https://raw.githubusercontent.com/White-NX/rapidocr-rs/master/benchmark-baseline.md) · consultada el 2026-12-01
- <a id="f47"></a>**F47** · [zxing-bench, resultados de Rust](https://raw.githubusercontent.com/axxel/zxing-bench/main/rust/README.md) · consultada el 2026-12-01
- <a id="f47b"></a>**F47b** · [zxing-bench, propósito y opinión del autor](https://raw.githubusercontent.com/axxel/zxing-bench/main/README.md) · consultada el 2026-12-01
- <a id="f48"></a>**F48** · [PyO3, cambios (`allow_threads` pasa a llamarse `detach`)](https://raw.githubusercontent.com/PyO3/pyo3/v0.30.1/CHANGELOG.md) · consultada el 2026-12-01
- <a id="f49"></a>**F49** · [PyMuPDF, `Document.scrub()`](https://pymupdf.readthedocs.io/en/latest/document.html) · consultada el 2026-12-01
- <a id="f50"></a>**F50** · [veraPDF, reglas de PDF/A-2 y PDF/A-3](https://github.com/veraPDF/veraPDF-validation-profiles/wiki/PDFA-Parts-2-and-3-rules) · consultada el 2026-12-01
- <a id="f51"></a>**F51** · [PyMuPDF, respuesta sobre PDF/A (2023)](https://github.com/pymupdf/PyMuPDF/discussions/2169) · consultada el 2026-12-01
- <a id="f52"></a>**F52** · [PP-OCRv5, idiomas de los modelos](https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md) · consultada el 2026-12-01
- <a id="f53"></a>**F53** · [SQLite, fallo de reinicio del WAL (sección 11)](https://sqlite.org/wal.html) · consultada el 2026-12-01
- <a id="f54"></a>**F54** · [CPython 3.14.8, SQLite que descarga la compilación de Windows](https://raw.githubusercontent.com/python/cpython/v3.14.8/PCbuild/get_externals.bat) · consultada el 2026-12-01
- <a id="f55"></a>**F55** · [zxing-cpp 3.2.0, notas de la versión](https://github.com/zxing-cpp/zxing-cpp/releases/tag/v3.2.0) · consultada el 2026-12-01
- <a id="f56"></a>**F56** · [PyMuPDF, cambios](https://pymupdf.readthedocs.io/en/latest/changes.html) · consultada el 2026-12-01
- <a id="f57"></a>**F57** · [Qt 6, plataformas compatibles](https://doc.qt.io/qt-6/supported-platforms.html) · consultada el 2026-12-01
- <a id="f58"></a>**F58** · [GTK/GIO, identificadores de aplicación válidos](https://docs.gtk.org/gio/type_func.Application.id_is_valid.html) · consultada el 2026-12-01
- <a id="f59"></a>**F59** · [gpui 0.2.2, README publicado](https://crates.io/api/v1/crates/gpui/0.2.2/readme) · consultada el 2026-12-01
- <a id="f60"></a>**F60** · [iced, accesibilidad pendiente](https://github.com/iced-rs/iced/issues/552) · consultada el 2026-12-01
- <a id="f61"></a>**F61** · [Crate opencv, instalación](https://raw.githubusercontent.com/twistedfall/opencv-rust/master/INSTALL.md) · consultada el 2026-12-01
- <a id="f62"></a>**F62** · [rxing, README](https://raw.githubusercontent.com/rxing-core/rxing/main/README.md) · consultada el 2026-12-01
- <a id="f63"></a>**F63** · [EasyOCR, idiomas](https://raw.githubusercontent.com/JaidedAI/EasyOCR/master/easyocr/config.py) · consultada el 2026-12-01
- <a id="f64"></a>**F64** · [Crate mupdf, versiones](https://github.com/messense/mupdf-rs/releases.atom) · consultada el 2026-12-01
- <a id="f64b"></a>**F64b** · [Crate mupdf, CI](https://raw.githubusercontent.com/messense/mupdf-rs/main/.github/workflows/CI.yml) · consultada el 2026-12-01
- <a id="f65"></a>**F65** · [krilla 0.8.2, bits por componente en imágenes](https://docs.rs/krilla/0.8.2/krilla/image/enum.BitsPerComponent.html) · consultada el 2026-12-01
- <a id="f66"></a>**F66** · [printpdf, README](https://raw.githubusercontent.com/fschutt/printpdf/master/README.md) · consultada el 2026-12-01
- <a id="f67"></a>**F67** · [libsane 0.1.0, README](https://crates.io/api/v1/crates/libsane/0.1.0/readme) · consultada el 2026-12-01
- <a id="f68"></a>**F68** · [notify 9.0.0, documentación](https://docs.rs/notify/9.0.0/notify/) · consultada el 2026-12-01
- <a id="f69"></a>**F69** · [tokio-cron-scheduler, README](https://raw.githubusercontent.com/mvniekerk/tokio-cron-scheduler/main/README.md) · consultada el 2026-12-01
- <a id="f70"></a>**F70** · [cargo-packager, README](https://raw.githubusercontent.com/crabnebula-dev/cargo-packager/main/README.md) · consultada el 2026-12-01
- <a id="f71"></a>**F71** · [Velopack, uso con Python](https://docs.velopack.io/getting-started/python) · consultada el 2026-12-01
- <a id="f72"></a>**F72** · [self_update 1.3.4, README](https://raw.githubusercontent.com/jaemk/self_update/v1.3.4/README.md) · consultada el 2026-12-01
- <a id="f73"></a>**F73** · [ort, sistemas compatibles con sus binarios](https://raw.githubusercontent.com/pykeio/ort/main/docs/core/platform.tsx) · consultada el 2026-12-01
- <a id="f74"></a>**F74** · [tiff 0.11.3, tipos de color para codificar](https://docs.rs/tiff/0.11.3/tiff/encoder/colortype/index.html) · consultada el 2026-12-01
- <a id="f75"></a>**F75** · [image 0.25.10, DPI en JPEG](https://docs.rs/image/0.25.10/image/codecs/jpeg/struct.JpegEncoder.html) · consultada el 2026-12-01
- <a id="f75b"></a>**F75b** · [png 0.18.1, unidades de resolución](https://docs.rs/png/0.18.1/png/struct.PixelDimensions.html) · consultada el 2026-12-01
- <a id="f76"></a>**F76** · [zbar-rust, README](https://raw.githubusercontent.com/magiclen/zbar-rust/master/README.md) · consultada el 2026-12-01
- <a id="f77"></a>**F77** · [Slint, editor de texto estándar](https://docs.slint.dev/latest/docs/slint/reference/std-widgets/views/textedit/) · consultada el 2026-12-01
- <a id="f78"></a>**F78** · [app_id en CXX-Qt](https://raw.githubusercontent.com/KDAB/cxx-qt/main/crates/cxx-qt-lib/src/gui/qguiapplication.rs) · consultada el 2026-12-01
- <a id="f78b"></a>**F78b** · [app_id en Slint](https://docs.rs/slint/1.19.1/slint/fn.set_xdg_app_id.html) · consultada el 2026-12-01
- <a id="f78c"></a>**F78c** · [app_id en egui](https://docs.rs/egui/0.37.0/egui/viewport/struct.ViewportBuilder.html) · consultada el 2026-12-01
- <a id="f78d"></a>**F78d** · [app_id en iced](https://docs.rs/iced/0.14.0/x86_64-unknown-linux-gnu/iced/window/settings/struct.PlatformSpecific.html) · consultada el 2026-12-01
- <a id="f78e"></a>**F78e** · [app_id en GPUI](https://docs.rs/gpui/0.2.2/gpui/struct.WindowOptions.html) · consultada el 2026-12-01
- <a id="f79"></a>**F79** · [qt_widgets y ritual, versiones de Qt compatibles](https://rust-qt.github.io/qt/) · consultada el 2026-12-01
- <a id="f80"></a>**F80** · [fax, README (escribe Group 4)](https://raw.githubusercontent.com/pdf-rs/fax/master/README.md) · consultada el 2026-12-01
- <a id="f81"></a>**F81** · [Crates oar-ocr y rapidocr-core, dependencia de `ort`](https://crates.io/api/v1/crates/oar-ocr/0.11.1/dependencies) · consultada el 2026-12-01
- <a id="f81b"></a>**F81b** · [rapidocr-core, dependencias](https://crates.io/api/v1/crates/rapidocr-core/0.3.1/dependencies) · consultada el 2026-12-01
- <a id="f82"></a>**F82** · [sceptre, README](https://crates.io/api/v1/crates/sceptre/0.10.5/readme) · consultada el 2026-12-01

## Anexo. Cómo repetir las medidas

**Hace falta:** Linux, el `.venv` del proyecto (Python 3.14 y `requirements-dev.txt`), PyInstaller 6.22.3 para las medidas del paquete (ya estaba en el `.venv`; **no lo instalé para esta investigación**), Tesseract con el idioma `spa` y unos 4 GB libres en la carpeta temporal. La serie completa tarda unos minutos. Los scripts no usan el escáner, no llaman a las API de IA y no tocan los datos ni la configuración reales. `crates.py`, `repos.py` y `fuentes.py` son los únicos que usan la red. Se ejecutan en otro terminal, y `repos.py` necesita `gh` con la sesión iniciada.

**1. Extraer los scripts de este documento:**

```bash
export REPO=~/Projects/Personal/docscan S="$(mktemp -d)"; mkdir "$S/medidas"
python3 - "$REPO/docs/investigacion_rust_2026-12-01.md" "$S/medidas" <<'PY'
import re, sys
from pathlib import Path
texto = Path(sys.argv[1]).read_text(encoding="utf-8")
for nombre, codigo in re.findall(r"<!-- fichero: (\S+) -->\n\n`{3}\w+\n(.*?)\n`{3}\n", texto, re.S):
    Path(sys.argv[2], nombre).write_text(codigo + "\n", encoding="utf-8")
    print(nombre)
PY
```

Con `mktemp -d`, los datos suelen estar en `/tmp`, que en el equipo usado es memoria RAM. Para medir con un disco real, define `S` como una carpeta nueva y vacía de ese disco.

**2. Ejecutar las medidas.** `entorno.sh` cambia `HOME` y otras variables, así que conviene usar un terminal aparte:

```bash
M="$S/medidas"; source "$M/entorno.sh"
"$PY" "$M/inventario.py" "$S/src"
"$PY" "$M/contar_tests.py"
"$PY" "$M/generar.py" "$S/hojas" 8
"$PY" "$M/arranque.py" 15
"$PY" "$M/control_splash.py"
"$PY" "$M/perfil_arranque.py"
"$PY" "$M/memoria.py"
for n in 1 8 24 48; do "$PY" "$M/worker_mem.py" "$S/hojas" "$n"; done
for i in 1 2 3; do NATIVO=1 "$PY" "$M/worker_mem.py" "$S/hojas" 24; done
"$PY" "$M/pasos.py" "$S/hojas" 3
"$PY" "$M/hilos.py" "$S/hojas" 3
"$PY" "$M/flujo.py" "$S/hojas" 48
"$PY" "$M/mejoras.py" "$S/hojas"
"$PY" "$M/ipc.py"
"$PY" "$M/pdfa.py" "$S/hojas/hoja_000.png"
"$PY" "$M/pdfa_fusion.py" "$S/hojas/hoja_000.png"
"$PY" "$M/modelo_ocr.py" "$S/hojas/hoja_000.png"
```

**3. Medir el paquete** en el mismo terminal:

```bash
"$PY" -m PyInstaller build/docscan-linux.spec --distpath "$S/dist" --workpath "$S/pyi-work" --noconfirm
bash "$M/paquete.sh" "$S/dist/docscan/_internal"
"$PY" "$M/modulos_ocr.py" "$S/dist/docscan/docscan"
"$PY" "$M/binario.py" "$S/dist/docscan/docscan" 10
bash "$M/ocr_paquete.sh" "$S/hojas/hoja_000.png"
```

**4. Datos que no salen de los scripts:**

```bash
git -C "$REPO" log --date=short --format=%ad 513395e -- app docscan_worker config main.py tests alembic tools build | sort -u | wc -l
git -C "$REPO" rev-list --count 513395e -- app docscan_worker config main.py tests alembic tools build
gh release view v0.1.12 --repo ferreret/docscan --json assets -q '.assets[]|"\(.name) \(.size)"'
```

El primer comando cuenta los días con commits y el segundo, los commits. El tercero da el tamaño de los instaladores; hay que ejecutarlo en otro terminal, porque `entorno.sh` bloquea la red.

**Al comparar resultados:** lo importante son las proporciones, no los milisegundos exactos. Conviene cerrar otros programas y repetir la serie. El OCR es lo que más varía.

### Comprobación de que las medidas se pueden repetir

El 2026-12-01 extraje los scripts de este documento y ejecuté los pasos 2 y 3 completos en una carpeta nueva. Solo cambié las rutas `REPO` y `S`. Terminaron sin errores. El equipo hacía a la vez otras tareas ligeras, como comprobar enlaces. Después añadí `repos.py`, `modulos_ocr.py` y `pdfa_fusion.py`, que ejecuté por separado; el resto de los scripts no cambió.

| Medida | Informe | Repetición |
|---|---:|---:|
| Launcher pintado / trabajo real | 2,65 s / 0,64 s | 2,65 s / 0,64 s |
| Arranque sin interfaz: código / paquete | 0,63 s / 0,83 s | 0,71 s / 0,87 s |
| Worker, 24 páginas, por página (tres ejecuciones) | 342–346 ms | 340–341 ms |
| Python, SQLite y lo no envuelto en el worker | 3,1–3,4 ms (0,9–1,0 %) | 3,2–3,4 ms (0,9–1,0 %) |
| Pico del worker con 48 páginas | 1443 MB | 1444 MB |
| Pipeline A / Python, como máximo | 55 ms / 1,7 % | 52 ms / 1,7 % |
| Pipeline A con RapidOCR / Python, como máximo | 3,7–3,8 s / 3,7–4,1 % | 3,2 s / 4,2 % |
| Prototipo, 4 hilos | 95 ms (×3,6), 521 MB | 103 ms (×3,4), 493 MB |
| Prototipo, 8 hilos | 60 ms (×5,8), 823 MB | 61 ms (×5,7), 768 MB |
| Tesseract, PNG → BMP | 2,16 → 1,10 s | 2,30 → 1,06 s |
| SwapColor, actual → `inRange` | 231 → 78 ms | 236 → 78 ms |
| Enviar una página: memoria compartida / tubería | 5,7 / 13,8 ms | 5,3 / 14,7 ms |
| Paquete sin comprimir | 566,5 MB | 566,5 MB |
| RapidOCR: desde el código / desde el paquete | funciona / falla | funciona / falla |
| Marcas de PDF/A en el modo `pdfa` | ninguna | ninguna |

### Scripts

<details>
<summary><code>entorno.sh</code> · Aislamiento y copia del commit medido</summary>

<!-- fichero: entorno.sh -->

```bash
# Antes: export REPO=<raíz del repo con .venv> S=<carpeta temporal vacía>;  después: source entorno.sh
: "${REPO:?falta REPO}" "${S:?falta S}"
export REPO S PY="$REPO/.venv/bin/python"
mkdir -p "$S"/{src,salida,pycache,pyi-cache,aislado/{home,data,config,cache}}
# Copia exacta del código medido (v0.1.12): «app» se importa de aquí, no del repo
[ -e "$S/src/main.py" ] || git -C "$REPO" archive 513395e | tar -x -C "$S/src"
# Nada toca ~/.local/share/docscan ni ~/.config/docscan
export HOME="$S/aislado/home" XDG_DATA_HOME="$S/aislado/data" XDG_CONFIG_HOME="$S/aislado/config" XDG_CACHE_HOME="$S/aislado/cache"
export QT_QPA_PLATFORM=offscreen PYTHONPATH="$S/src"
# Bytecode fuera del .venv. Sin caché, Python recompila todo en cada arranque y la medida no vale
export PYTHONPYCACHEPREFIX="$S/pycache" PYINSTALLER_CONFIG_DIR="$S/pyi-cache"
unset PYTHONDONTWRITEBYTECODE DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS ANTHROPIC_API_KEY OPENAI_API_KEY
# Sin red: la comprobación de actualizaciones falla al instante
export HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9
cd "$S/src"
```

</details>

<details>
<summary><code>inventario.py</code> · Líneas de código y dependencias (§2)</summary>

<!-- fichero: inventario.py -->

```python
"""Inventario del código: líneas por área y dependencias. Uso: python inventario.py RAIZ"""
import ast, io, sys, tokenize, collections
from pathlib import Path
R = Path(sys.argv[1])
AREAS = {
 "Interfaz (app/ui + main.py)": ["app/ui", "main.py"],
 "Servicios (app/services)": ["app/services"],
 "Pipeline (app/pipeline)": ["app/pipeline"],
 "Hilos de Qt (app/workers)": ["app/workers"],
 "Base de datos (app/db + app/models)": ["app/db", "app/models"],
 "Utilidades e idiomas (app/utils, app/i18n)": ["app/utils", "app/i18n"],
 "Configuración (config)": ["config"],
 "Worker desatendido (docscan_worker)": ["docscan_worker"],
 "Migraciones (alembic)": ["alembic"],
 "Herramientas (tools)": ["tools"],
 "Tests de escritorio": ["tests"],
}
WEB = ("test_web_", "test_arq_", "test_pipeline_runner_events")
def files(specs):
    for s in specs:
        p = R / s
        it = [p] if p.is_file() else sorted(p.rglob("*.py"))
        for f in it:
            if "__pycache__" in f.parts: continue
            if s == "tests" and f.name.startswith(WEB): continue
            yield f
def code_lines(src):
    """Líneas con código: sin blancos, comentarios ni docstrings."""
    tree = ast.parse(src)
    doc = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            b = n.body[0]
            if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                doc.update(range(b.lineno, b.end_lineno + 1))
    L = set()
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER}
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type in skip: continue
        L.update(range(t.start[0], t.end[0] + 1))
    return len(L - doc)
def tops(src):
    out = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            out.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            out.add(n.module.split(".")[0])
    return out
std = set(sys.stdlib_module_names) | {"app", "config", "docscan_worker", "main", "tests", "tools", "web"}
print(f"{'Área':45} {'fich':>5} {'líneas':>7} {'código':>7}  con Qt (fich/código)")
tot = [0, 0, 0]; imp = collections.defaultdict(list)
for a, sp in AREAS.items():
    nf = nl = nc = qf = qc = 0
    for f in files(sp):
        s = f.read_text(encoding="utf-8")
        c = code_lines(s); t = tops(s)
        nf += 1; nl += s.count("\n"); nc += c
        if "PySide6" in t: qf += 1; qc += c
        for m in t - std: imp[m].append((str(f.relative_to(R)), a))
    print(f"{a:45} {nf:5} {nl:7} {nc:7}  {qf}/{qc}")
    if not a.startswith("Tests"): tot = [tot[0] + nf, tot[1] + nl, tot[2] + nc]
print("Total sin tests:", tot)
print()
for m, fs in sorted(imp.items(), key=lambda x: -len(x[1])):
    p = [f for f, a in fs if not a.startswith("Tests") and not a.startswith("Migr") and not a.startswith("Herr")]
    print(f"{m:28} app={len(p):3} tests={sum(a.startswith('Tests') for _, a in fs):3}  {', '.join(p[:6])}")
```

</details>

<details>
<summary><code>contar_tests.py</code> · Reparto de los tests (§2)</summary>

<!-- fichero: contar_tests.py -->

```python
"""Reparto de los tests recogidos por pytest (por el contenido de su fichero). Ejecutar desde la copia del código."""
import collections, re, subprocess, sys
from pathlib import Path
out = subprocess.run([sys.executable, "-m", "pytest", "tests", "--collect-only", "-q", "-p", "no:cacheprovider"], capture_output=True, text=True).stdout
n = collections.Counter(l.split("::")[0].split("/")[-1] for l in out.splitlines() if "::" in l)
texto = {f: Path("tests", f).read_text(encoding="utf-8") for f in n}
qt = {f for f, t in texto.items() if "PySide6" in t or "qtbot" in t or "qapp" in t or re.search(r"from app\.(ui|workers)", t)}
print("recogidos:", sum(n.values()), "| con Qt, interfaz o hilos:", sum(n[f] for f in qt), "| sin Qt:", sum(k for f, k in n.items() if f not in qt))
print("ficheros con tests:", len(n), "| con mock o monkeypatch:", sum(1 for t in texto.values() if re.search(r"monkeypatch|mock\.patch|@patch|patch\(", t)))
```

</details>

<details>
<summary><code>generar.py</code> · Hojas sintéticas</summary>

<!-- fichero: generar.py -->

```python
"""Genera hojas A4 sintéticas a 300 ppp (2480x3508, BGR). Uso: generar.py SALIDA N

Texto con Inter (fuente del repo), un Code128 y un Code39 reales (zxing-cpp),
giro de entre -1,5 y +1,5 grados y ruido gaussiano suave (sigma 2), como un
escaneo en color. Semilla fija: siempre salen las mismas hojas.
"""
import sys
from pathlib import Path
import cv2, numpy as np, zxingcpp
from PIL import Image, ImageDraw, ImageFont

out, n = Path(sys.argv[1]), int(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
font_file = Path.cwd() / "resources/fonts/inter/Inter-Regular.otf"
body = ImageFont.truetype(str(font_file), 42)
head = ImageFont.truetype(str(font_file), 72)
W, H = 2480, 3508
rng = np.random.default_rng(20261201)
WORDS = ("albarán cliente pedido fecha importe entrega referencia documento "
         "código archivo página lote número total dirección servicio hospital "
         "informe original copia firma recibido conforme material unidades").split()

def barcode(value, fmt, scale, height):
    img = np.array(zxingcpp.create_barcode(value, getattr(zxingcpp.BarcodeFormat, fmt)).to_image(scale=scale))
    return cv2.resize(img, (img.shape[1], height), interpolation=cv2.INTER_NEAREST)

for i in range(n):
    im = Image.new("L", (W, H), 250)
    d = ImageDraw.Draw(im)
    d.text((200, 520), f"Albarán de entrega {2026000 + i}", font=head, fill=20)
    y = 680
    for _ in range(38):
        line = " ".join(rng.choice(WORDS, 9))
        d.text((200, y), line, font=body, fill=30)
        y += 66
    a = np.array(im)
    for value, fmt, x, yy in ((f"DOC-{i:06d}", "Code128", 200, 200), (f"ALB{i:05d}", "Code39", 1300, 3260)):
        b = barcode(value, fmt, 4, 150)
        a[yy:yy + b.shape[0], x:x + b.shape[1]] = np.where(b < 128, 20, 250)
    ang = float(rng.uniform(-1.5, 1.5))
    m = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
    a = cv2.warpAffine(a, m, (W, H), flags=cv2.INTER_LINEAR, borderValue=250)
    c = cv2.cvtColor(a, cv2.COLOR_GRAY2BGR).astype(np.int16)
    c += np.array([-6, 0, 3], np.int16)  # tono cálido del papel
    c += np.rint(rng.normal(0, 2, c.shape)).astype(np.int16)
    cv2.imwrite(str(out / f"hoja_{i:03d}.png"), np.clip(c, 0, 255).astype(np.uint8))
print(n, "hojas en", out)
```

</details>

<details>
<summary><code>nativo.py</code> · Cronómetro de las llamadas nativas</summary>

<!-- fichero: nativo.py -->

```python
"""Cronómetro de llamadas a bibliotecas nativas (cv2, numpy, Pillow, zxing, zbar, ONNX...).

Se envuelven las funciones y se suma solo la llamada más externa, para no
contar dos veces. Lo que NO se envuelve (operadores de NumPy como «a < b»,
índices, ctypes...) cuenta como Python: el tiempo de Python es una COTA
SUPERIOR. Es por hilo: solo para medidas en serie.
"""
import functools, threading, time
_l = threading.local()
def _st():
    if not hasattr(_l, "t"): _l.t, _l.d, _l.by = 0.0, 0, {}
    return _l
def reset():
    s = _st(); s.t = 0.0; s.by = {}
def total(): return _st().t
def detalle(): return dict(_st().by)
def wrap(fn, name):
    @functools.wraps(fn, assigned=("__name__", "__doc__"), updated=())
    def w(*a, **k):
        s = _st()
        if s.d: return fn(*a, **k)
        s.d = 1; t = time.perf_counter()
        try: return fn(*a, **k)
        finally:
            dt = time.perf_counter() - t
            s.d = 0; s.t += dt; s.by[name] = s.by.get(name, 0.0) + dt
    return w
def instalar():
    import cv2, numpy as np, zxingcpp, pymupdf
    import pyzbar.pyzbar as pz
    from PIL import Image
    import onnxruntime as ort
    for n in dir(cv2):
        f = getattr(cv2, n)
        if type(f).__name__ == "builtin_function_or_method": setattr(cv2, n, wrap(f, "cv2." + n))
    for n in ("where", "column_stack", "count_nonzero", "unique", "array_equal", "abs", "all", "around", "clip", "frombuffer", "array"):
        f = getattr(np, n)
        if n != "abs": setattr(np, n, wrap(f, "np." + n))
    zxingcpp.read_barcodes = wrap(zxingcpp.read_barcodes, "zxingcpp.read_barcodes")
    for n in ("zbar_scan_image", "zbar_image_set_data"):
        if hasattr(pz, n): setattr(pz, n, wrap(getattr(pz, n), "zbar." + n))
    Image.Image.save = wrap(Image.Image.save, "Pillow.save")
    Image.Image.convert = wrap(Image.Image.convert, "Pillow.convert")
    Image.Image.getcolors = wrap(Image.Image.getcolors, "Pillow.getcolors")
    import subprocess
    subprocess.Popen.communicate = wrap(subprocess.Popen.communicate, "proceso externo")
    subprocess.Popen.wait = wrap(subprocess.Popen.wait, "proceso externo")
    ort.InferenceSession.run = wrap(ort.InferenceSession.run, "onnxruntime.run")
    pymupdf.Page.get_pixmap = wrap(pymupdf.Page.get_pixmap, "pymupdf.get_pixmap")
    pymupdf.Page.insert_image = wrap(pymupdf.Page.insert_image, "pymupdf.insert_image")
    pymupdf.Document.save = wrap(pymupdf.Document.save, "pymupdf.save")
```

</details>

<details>
<summary><code>arranque.py</code> · Arranque del launcher e imports (§5.2 y §5.3)</summary>

<!-- fichero: arranque.py -->

```python
"""Arranque: desde lanzar el proceso hasta el launcher visible y pintado (sin pantalla).

Uso: arranque.py N [ruta_binario_pyinstaller]
Ejecuta main.py REAL. Un sitecustomize temporal NO hace falta: el proceso hijo
se lanza con --hijo, que importa main, engancha LauncherWindow.showEvent y sale
en la primera vuelta del bucle de eventos. Es CPU+disco en caché (no arranque en frío).
"""
import os, statistics as st, subprocess, sys, time
if "--hijo" in sys.argv:
    t0 = float(os.environ["T0"])
    sys.argv = ["main.py"]
    sys.path.insert(0, os.getcwd())
    import main
    t_imp = time.time()
    from PySide6.QtCore import QTimer
    import app.ui.launcher.launcher_window as lw
    # En «offscreen» QSplashScreen.show() y finish() agotan su espera de 1 s por
    # «ventana expuesta» (ver control_splash.py): se cronometran para descontarlas.
    import app.ui.splash_screen as sp
    esperas = []
    def cron(nombre):
        o = getattr(sp.SplashScreen, nombre)
        def f(self, *a):
            t = time.time(); r = o(self, *a); esperas.append(time.time() - t); return r
        setattr(sp.SplashScreen, nombre, f)
    cron("show"); cron("finish")
    def mem():
        d = dict(l.split(":", 1) for l in open("/proc/self/smaps_rollup") if ":" in l)
        return int(d["Rss"].split()[0]) / 1024, int(d["Pss"].split()[0]) / 1024
    orig = lw.LauncherWindow.showEvent
    def show(self, ev):
        orig(self, ev)
        def fin():
            self.grab()  # fuerza el pintado completo
            t = time.time(); rss, pss = mem()
            print(f"R {t_imp - t0:.4f} {t - t0:.4f} {sum(esperas):.4f} {t - t0 - sum(esperas):.4f} {rss:.1f} {pss:.1f}", flush=True)
            os._exit(0)
        QTimer.singleShot(0, fin)
    lw.LauncherWindow.showEvent = show
    raise SystemExit(main.main())
n = int(sys.argv[1]); env = dict(os.environ)
def lanzar(cmd):
    env["T0"] = repr(time.time())
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    for l in r.stdout.splitlines():
        if l.startswith("R "): return [float(x) for x in l.split()[1:]]
    raise SystemExit(r.stdout + r.stderr)
cmd = [sys.executable, __file__, "--hijo"]
lanzar(cmd); lanzar(cmd)
pyc = os.environ.get('PYTHONPYCACHEPREFIX')
assert not sys.dont_write_bytecode and any(f.endswith('.pyc') for _, _, fs in os.walk(pyc) for f in fs), 'sin bytecode en caché: la medida no vale'
v = [lanzar(cmd) for _ in range(n)]
for i, nom in enumerate(["main importado (s)", "launcher pintado (s)", "  esperas del splash (s)", "  resto: trabajo real (s)", "RSS (MB)", "PSS (MB)"]):
    c = [x[i] for x in v]
    print(f"{nom:24} mediana {st.median(c):8.3f}  [{min(c):.3f}-{max(c):.3f}]  n={n}")
def solo(nom, code):
    T = []
    for k in range(n + 1):
        t = time.perf_counter(); subprocess.run([sys.executable, "-c", code], check=True, env=env, capture_output=True); T.append(time.perf_counter() - t)
    T = T[1:]; print(f"{nom:34} {st.median(T)*1e3:8.0f} ms  [{min(T)*1e3:.0f}-{max(T)*1e3:.0f}]")
print("\nProceso completo con solo ese import (mediana):")
for nom, code in [("python vacío", "pass"), ("numpy", "import numpy"), ("cv2 (incluye numpy)", "import cv2"),
                  ("PySide6.QtWidgets", "import PySide6.QtWidgets"), ("sqlalchemy + alembic", "import sqlalchemy.orm, alembic.command"),
                  ("pymupdf", "import pymupdf"), ("PIL.Image", "import PIL.Image"), ("pydantic_settings", "import pydantic_settings"),
                  ("httpx", "import httpx"), ("anthropic", "import anthropic"), ("openai", "import openai"),
                  ("rapidocr_onnxruntime", "import rapidocr_onnxruntime")]:
    solo(nom, code)
```

</details>

<details>
<summary><code>control_splash.py</code> · Control del splash, sin DocScan (§5.2)</summary>

<!-- fichero: control_splash.py -->

```python
"""Control sin DocScan: cuánto espera QSplashScreen en la plataforma «offscreen».

Dos órdenes: el que recomienda Qt (ventana.show() y después finish) y el de
main.py en la v0.1.12 (finish y después ventana.show()).
"""
import time
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow, QSplashScreen
a = QApplication([]); pm = QPixmap(400, 200); pm.fill()
for titulo, antes in (("orden recomendado: show() -> finish()", False), ("orden de main.py: finish() -> show()", True)):
    s = QSplashScreen(pm); w = QMainWindow(); w.resize(1000, 700)
    pasos = [("splash.show()", s.show), ("processEvents()", a.processEvents)]
    fin, ver = ("splash.finish(ventana)", lambda: s.finish(w)), ("ventana.show()", w.show)
    pasos += [fin, ver] if antes else [ver, fin]
    print(titulo)
    for nombre, f in pasos:
        t = time.perf_counter(); f(); print(f"  {nombre:24} {(time.perf_counter() - t) * 1e3:8.1f} ms")
    w.close()
```

</details>

<details>
<summary><code>perfil_arranque.py</code> · Perfil del arranque con cProfile (§5.2)</summary>

<!-- fichero: perfil_arranque.py -->

```python
"""Perfil del arranque real (cProfile). Los porcentajes orientan; cProfile añade coste."""
import cProfile, os, pstats, sys, time
sys.path.insert(0, os.getcwd()); sys.argv = ["main.py"]
pr = cProfile.Profile(); t0 = time.perf_counter(); pr.enable()
import main
from PySide6.QtCore import QTimer
import app.ui.launcher.launcher_window as lw
orig = lw.LauncherWindow.showEvent
def show(self, ev):
    orig(self, ev)
    def fin():
        self.grab(); pr.disable()
        print(f"total con perfilador: {time.perf_counter() - t0:.2f} s")
        st = pstats.Stats(pr, stream=sys.stdout)
        st.sort_stats("tottime").print_stats(14)
        st.sort_stats("cumtime").print_stats("main.py|launcher_window|theme_manager|fonts|database|splash|i18n", 30)
        sys.stdout.flush(); os._exit(0)
    QTimer.singleShot(0, fin)
lw.LauncherWindow.showEvent = show
main.main()
```

</details>

<details>
<summary><code>binario.py</code> · Código frente a paquete (§5.2 y §5.3)</summary>

<!-- fichero: binario.py -->

```python
"""Código fuente frente a paquete de PyInstaller. Uso: binario.py RUTA_BINARIO [N]

a) Sin interfaz: «--direct-mode» con una App que no existe. Carga la configuración,
   abre y migra la BD y sale con código 1 antes de tocar el escáner.
b) Memoria con el launcher abierto: RSS/PSS a los 6 s (solo el paquete).
"""
import os, statistics as st, subprocess, sys, time
binario = sys.argv[1]; n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
for nom, cmd in (("código fuente", [sys.executable, os.path.join(os.environ["S"], "src", "main.py")]), ("paquete", [binario])):
    T = []
    for i in range(n + 2):
        t = time.perf_counter(); r = subprocess.run(cmd + ["--direct-mode", "NoExiste"], capture_output=True, text=True); T.append(time.perf_counter() - t)
    assert r.returncode == 1 and "no encontrada" in r.stderr, r.stderr[-500:]
    T = T[2:]; print(f"{nom:14} arranque sin interfaz: mediana {st.median(T):.3f} s  [{min(T):.3f}-{max(T):.3f}]  n={n}")
p = subprocess.Popen([binario], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(6)
assert p.poll() is None, "el paquete se ha cerrado solo"
d = dict(l.split(":", 1) for l in open(f"/proc/{p.pid}/smaps_rollup") if ":" in l)
print(f"paquete: launcher abierto, RSS {int(d['Rss'].split()[0]) / 1024:.0f} MB, PSS {int(d['Pss'].split()[0]) / 1024:.0f} MB")
p.terminate(); p.wait(10)
```

</details>

<details>
<summary><code>memoria.py</code> · Memoria por biblioteca (§5.3)</summary>

<!-- fichero: memoria.py -->

```python
"""Memoria (MB): RSS/PSS de un proceso con cada import, en procesos separados."""
import subprocess, sys
M = '''
def m():
    d=dict(l.split(":",1) for l in open("/proc/self/smaps_rollup") if ":" in l)
    return int(d["Rss"].split()[0])/1024, int(d["Pss"].split()[0])/1024
print("%.0f %.0f" % m())
'''
for nom, imp in [("python vacío", ""), ("numpy", "import numpy"), ("cv2", "import cv2"), ("PySide6.QtWidgets", "import PySide6.QtWidgets"),
                 ("PySide6 + QApplication", "from PySide6.QtWidgets import QApplication; a=QApplication([])"),
                 ("sqlalchemy + alembic", "import sqlalchemy.orm, alembic.command"), ("pymupdf", "import pymupdf"),
                 ("RapidOCR con modelos", "from rapidocr_onnxruntime import RapidOCR; r=RapidOCR()")]:
    r = subprocess.run([sys.executable, "-c", imp + M], capture_output=True, text=True)
    print(f"{nom:26} RSS / PSS MB: {r.stdout.strip() or r.stderr[-300:]}")
```

</details>

<details>
<summary><code>worker_mem.py</code> · Worker real: memoria y reparto del tiempo (§5.3 y §5.6)</summary>

<!-- fichero: worker_mem.py -->

```python
"""Pico de memoria y tiempo del worker REAL (_process_files) según el tamaño del lote.

Uso: worker_mem.py CARPETA_HOJAS N   (un proceso por N; ru_maxrss = pico de RSS)
Repite las hojas hasta llegar a N páginas. Pipeline A. Sin transferencia.
"""
import logging, os, resource, sys, tempfile, time
from pathlib import Path
from itertools import cycle, islice
from app.db.database import create_db_engine, get_session_factory, run_migrations
from app.models.application import Application
from app.models.batch import Batch  # noqa
from app.models.page import Page  # noqa
from app.models.barcode import Barcode  # noqa
from app.models.template import Template  # noqa
from app.models.operation_history import OperationHistory  # noqa
from app.pipeline.serializer import serialize
from app.pipeline.steps import BarcodeStep, ImageOpStep
from app.services.import_service import ImportService
from app.services.script_engine import ScriptEngine
from docscan_worker import worker_main as wm
logging.disable(logging.CRITICAL)
hojas, n = sorted(Path(sys.argv[1]).glob("*.png")), int(sys.argv[2])
base = Path(tempfile.mkdtemp(dir=os.environ["S"] + "/salida"))
engine = create_db_engine(db_path=base / "m.db"); run_migrations(engine)
sf = get_session_factory(engine)
steps = [ImageOpStep(id="d", op="AutoDeskew"), ImageOpStep(id="k", op="FxDespeckle"), ImageOpStep(id="bn", op="ConvertTo1Bpp"),
         BarcodeStep(id="b", engine="motor2", symbologies=["Code128", "Code39"])]
with sf() as s:
    s.add(Application(name="Medida", pipeline_json=serialize(steps))); s.commit()
    rec = s.query(Application).one(); s.expunge(rec)
se = ScriptEngine()
if os.environ.get("NATIVO"):
    sys.path.insert(0, str(Path(__file__).parent)); import nativo, cv2
    nativo.instalar(); nativo.reset()
ex = wm._build_executor(rec, se)
antes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
t = time.perf_counter()
wm._process_files(list(islice(cycle(hojas), n)), rec, ex, ImportService(), se, {}, sf, base / "img")
dt = time.perf_counter() - t
pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
with sf() as s:
    b = s.query(Batch).one(); k = len(b.pages)
    print(f"páginas={k} estado={b.state} pico={pico:.0f} MB (antes {antes:.0f}) tiempo={dt:.1f} s ({dt/n*1e3:.0f} ms/pág)")
if os.environ.get("NATIVO"):
    nt = nativo.total()
    print(f"  nativo {nt/n*1e3:.1f} ms/pág; resto (Python + SQLite + lo no envuelto) {(dt-nt)/n*1e3:.1f} ms/pág ({100*(dt-nt)/dt:.1f}%)")
    print("  " + ", ".join(f"{k} {v/n*1e3:.1f}" for k, v in sorted(nativo.detalle().items(), key=lambda x: -x[1])[:7]))
engine.dispose(); se.shutdown()
import shutil; shutil.rmtree(base)
```

</details>

<details>
<summary><code>paquete.sh</code> · Reparto del paquete (§5.4)</summary>

<!-- fichero: paquete.sh -->

```bash
#!/bin/bash
# Reparto del paquete de PyInstaller en MB (10^6 bytes). Uso: paquete.sh RUTA/dist/docscan/_internal
cd "$1"
t() { awk '{s+=$1} END {printf "%.1f\n", s/1e6}'; }
mb() { find "$@" -type f -printf '%s\n' 2>/dev/null | t; }
echo "total (con el ejecutable):        $(mb ..)"
echo "OpenCV (cv2 + sus bibliotecas):   $(mb cv2 opencv_python.libs)"
echo "  Qt5 propio de OpenCV:           $(find opencv_python.libs cv2 -type f \( -name 'libQt5*' -o -path '*/qt/*' \) -printf '%s\n' | t)"
echo "  FFmpeg y sus códecs:            $(find opencv_python.libs -type f \( -name 'libav*' -o -name 'libsw*' -o -name 'libaom*' -o -name 'libvpx*' -o -name 'libx26*' \) -printf '%s\n' | t)"
echo "PySide6 y shiboken6 (Qt 6):       $(mb PySide6 shiboken6)"
echo "  Qt Quick/QML:                   $(find PySide6 -type f \( -name 'libQt6Quick*' -o -name 'libQt6Qml*' -o -path '*/qml/*' \) -printf '%s\n' | t)"
echo "  enlaces Python-Qt (*.abi3.so):  $(find PySide6 shiboken6 -type f \( -name '*.abi3.so*' -o -name '*.cpython*.so' \) -printf '%s\n' | t)"
echo "PyMuPDF:                          $(mb pymupdf)"
echo "NumPy y OpenBLAS:                 $(mb numpy numpy.libs)"
echo "ONNX Runtime:                     $(mb onnxruntime)"
echo "modelos de RapidOCR:              $(find . -name '*.onnx' -printf '%s\n' | t) (en el .venv ocupan 13.7)"
echo "libpython3.14:                    $(mb libpython3.14.so.1.0)"
echo "ejecutable con los .pyc:          $(mb ../docscan)"
```

</details>

<details>
<summary><code>pasos.py</code> · Tiempo por paso (§5.5)</summary>

<!-- fichero: pasos.py -->

```python
"""Tiempo por página y por paso, usando el PipelineExecutor REAL de DocScan.

Uso: pasos.py CARPETA_HOJAS [repeticiones]   (en serie; una pasada previa de calentamiento)
"""
import logging, statistics as st, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import nativo
import cv2, numpy as np
from app.pipeline.executor import PipelineExecutor
from app.pipeline.page_context import AppContext, BatchContext, PageContext
from app.pipeline.steps import BarcodeStep, ImageOpStep, OcrStep, ScriptStep
from app.services.barcode_service import BarcodeService
from app.services.image_pipeline import IMAGE_OPS, ImagePipelineService
from app.services.ocr_service import OcrService
from app.services.script_engine import ScriptEngine
logging.disable(logging.CRITICAL)
nativo.instalar()
hojas = sorted(Path(sys.argv[1]).glob("*.png"))
rep = int(sys.argv[2]) if len(sys.argv) > 2 else 3
imgs = [cv2.imread(str(h), cv2.IMREAD_UNCHANGED) for h in hojas]
eng, img_svc, bar, ocr = ScriptEngine(), ImagePipelineService(), BarcodeService(), OcrService()
SCRIPT = '''
import re
def clasificar(app, batch, page, pipeline):
    docs = [b.value for b in page.barcodes if re.match(r"^DOC-\\d{6}$", b.value)]
    page.fields["documento"] = docs[0] if docs else ""
    page.fields["lineas"] = len((page.ocr_text or "").splitlines())
    pipeline.set_metadata("visto", True)
'''
def ej(steps):
    for s in steps:
        if isinstance(s, ScriptStep): eng.compile_step(s)
    return PipelineExecutor(steps, img_svc, eng, bar, ocr)
def correr(ex, im):
    p = PageContext(page_index=0, image=im)
    nativo.reset(); t = time.perf_counter()
    ex.execute(p, BatchContext(), AppContext())
    return (time.perf_counter() - t) * 1e3, nativo.total() * 1e3, nativo.detalle(), p
MINI = np.full((32, 32, 3), 250, np.uint8); MINI[8:24, 8:24] = 20
def interprete(ex):
    """Coste fijo (Python + llamada) con una imagen de 32x32: los pasos no tienen bucles por píxel en Python."""
    r = []
    for _ in range(60):
        t = time.perf_counter(); ex.execute(PageContext(page_index=0, image=MINI), BatchContext(), AppContext()); r.append((time.perf_counter() - t) * 1e3)
    return st.median(r[10:])
def medir(nombre, steps, imgs=imgs, rep=rep, mini=True):
    ex = ej(steps); correr(ex, imgs[0])
    fijo = f"{interprete(ex):8.3f}" if mini else "       -"
    T, N, acc, errs = [], [], {}, set()
    for _ in range(rep):
        for im in imgs:
            t, n, d, p = correr(ex, im)
            T.append(t); N.append(n)
            for k, v in d.items(): acc[k] = acc.get(k, 0) + v * 1e3
            errs.update(p.flags.processing_errors); errs.update(str(e) for e in p.flags.script_errors)
    tot, nat = st.median(T), st.median(N)
    py = st.median([a - b for a, b in zip(T, N)])
    top = ", ".join(f"{k} {v/len(T):.1f}" for k, v in sorted(acc.items(), key=lambda x: -x[1])[:3])
    q = sorted(T)
    print(f"{nombre:34} {tot:9.2f} {nat:9.2f} {py:9.2f} {100*py/tot:6.1f}% {fijo} [{q[0]:.1f}-{q[-1]:.1f}] n={len(T)}  {top}" + (f"  ERR {errs}" if errs else ""), flush=True)
    return p
print(f"{'Paso':34} {'total ms':>9} {'nativo':>9} {'Py(máx)':>9} {'Py %':>7} {'32x32 ms':>8} [mín-máx]")
PARAMS = {"Crop": {"x": 100, "y": 100, "w": 2000, "h": 3000}, "Resize": {"scale": 0.5}, "RotateAngle": {"angle": 1.0},
          "SetBrightness": {"value": 10}, "SetContrast": {"factor": 1.2}, "ScaleChannel": {"factor": 1.1}}
for op in IMAGE_OPS:
    medir("Imagen: " + op, [ImageOpStep(id="i", op=op, params=PARAMS.get(op, {}))])
for e in ("motor1", "motor2"):
    p = medir(f"Barcode: {e} (todas)", [BarcodeStep(id="b", engine=e)])
    print("    leídos:", sorted((b.symbology, b.value) for b in p.barcodes))
medir("Barcode: motor2 Code128+Code39", [BarcodeStep(id="b", engine="motor2", symbologies=["Code128", "Code39"])])
medir("Script sencillo", [ScriptStep(id="s", label="s", entry_point="clasificar", script=SCRIPT)])
medir("Ejecutor vacío (sin pasos)", [])
p = medir("OCR: RapidOCR", [OcrStep(id="o", engine="rapidocr")], imgs[:3], 2, False)
print("    caracteres:", len(p.ocr_text), "| muestra:", p.ocr_text[:70].replace("\n", " / "))
p = medir("OCR: Tesseract (proceso aparte)", [OcrStep(id="o", engine="tesseract", languages=["spa"])], imgs[:3], 2, False)
print("    caracteres:", len(p.ocr_text))
A = [ImageOpStep(id="d", op="AutoDeskew"), ImageOpStep(id="k", op="FxDespeckle"), ImageOpStep(id="bn", op="ConvertTo1Bpp"),
     BarcodeStep(id="b", engine="motor2", symbologies=["Code128", "Code39"]),
     ScriptStep(id="s", label="s", entry_point="clasificar", script=SCRIPT)]
medir("PIPELINE A (enderezar+...+script)", A)
medir("PIPELINE B (A + RapidOCR)", A[:4] + [OcrStep(id="o", engine="rapidocr")] + A[4:], imgs[:3], 2, False)
eng.shutdown()
```

</details>

<details>
<summary><code>hilos.py</code> · Hilos y procesos (§5.7)</summary>

<!-- fichero: hilos.py -->

```python
"""¿Escala en Python procesar varias páginas a la vez? Uso: hilos.py CARPETA_HOJAS [vueltas]

Mismo PipelineExecutor (pipeline A sin script, o solo códigos), 1-8 hilos o procesos.
Se fija OpenCV a 1 hilo interno en todas las variantes paralelas y se da
también la variante en serie con los hilos que OpenCV usa por defecto.
"""
import logging, os, statistics as st, sys, time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from pathlib import Path
import multiprocessing as mp
import cv2
from app.pipeline.executor import PipelineExecutor
from app.pipeline.page_context import AppContext, BatchContext, PageContext
from app.pipeline.steps import BarcodeStep, ImageOpStep
from app.services.barcode_service import BarcodeService
from app.services.image_pipeline import ImagePipelineService
from app.services.script_engine import ScriptEngine
logging.disable(logging.CRITICAL)
B2 = BarcodeStep(id="b", engine="motor2", symbologies=["Code128", "Code39"])
P = {"A (imagen + motor2)": [ImageOpStep(id="d", op="AutoDeskew"), ImageOpStep(id="k", op="FxDespeckle"), ImageOpStep(id="bn", op="ConvertTo1Bpp"), B2],
     "solo códigos motor1": [BarcodeStep(id="b", engine="motor1")], "solo códigos motor2": [B2]}
_g = {}
def ini(hojas, hilos):
    cv2.setNumThreads(hilos)
    _g["imgs"] = [cv2.imread(str(h)) for h in hojas]
    _g["ex"] = {k: PipelineExecutor(v, ImagePipelineService(), ScriptEngine(), BarcodeService()) for k, v in P.items()}
def una(a):
    k, i = a
    p = PageContext(page_index=i, image=_g["imgs"][i % len(_g["imgs"])])
    _g["ex"][k].execute(p, BatchContext(), AppContext())
    return sorted(b.value for b in p.barcodes)
if __name__ == "__main__":
    hojas = sorted(Path(sys.argv[1]).glob("*.png")); v = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    pag = len(hojas) * 3
    defecto = cv2.getNumThreads(); print("hilos internos de OpenCV por defecto:", defecto, "| páginas por medida:", pag)
    for k in P:
        ini(hojas, defecto); ref = [una((k, i)) for i in range(pag)]
        def med(f):
            T = []
            for _ in range(v):
                t = time.perf_counter(); r = f(); T.append(time.perf_counter() - t)
                assert r == ref, "los resultados no coinciden"
            return st.median(T)
        base = med(lambda: [una((k, i)) for i in range(pag)])
        print(f"{k:22} serie, OpenCV por defecto {base/pag*1e3:7.1f} ms/pág")
        cv2.setNumThreads(1)
        s1 = med(lambda: [una((k, i)) for i in range(pag)])
        print(f"{k:22} serie, OpenCV con 1 hilo  {s1/pag*1e3:7.1f} ms/pág")
        for n in (2, 4, 8):
            with ThreadPoolExecutor(n) as ex:
                list(ex.map(una, [(k, i) for i in range(n)]))
                t = med(lambda: list(ex.map(una, [(k, i) for i in range(pag)])))
            with ProcessPoolExecutor(n, mp_context=mp.get_context("spawn"), initializer=ini, initargs=(hojas, 1)) as ex:
                list(ex.map(una, [(k, i) for i in range(n * 4)]))
                q = med(lambda: list(ex.map(una, [(k, i) for i in range(pag)])))
            print(f"{k:22} {n} hilos {t/pag*1e3:7.1f} ms/pág (x{base/t:.2f}) | {n} procesos {q/pag*1e3:7.1f} ms/pág (x{base/q:.2f})", flush=True)
```

</details>

<details>
<summary><code>flujo.py</code> · Prototipo en paralelo (§5.7)</summary>

<!-- fichero: flujo.py -->

```python
"""Prototipo sin Rust: leer -> pipeline A -> guardar TIFF, en paralelo y sin acumular páginas.

Uso: flujo.py CARPETA_HOJAS [PÁGINAS]. Un proceso por variante (ru_maxrss = pico de RSS).
No incluye BD ni eventos: orienta el objetivo de la prueba, no sustituye al worker.
Compara los ficheros y los códigos con los de la variante en serie.
"""
import hashlib, logging, os, resource, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
if "--hijo" in sys.argv:
    import cv2
    from app.pipeline.executor import PipelineExecutor
    from app.pipeline.page_context import AppContext, BatchContext, PageContext
    from app.pipeline.steps import BarcodeStep, ImageOpStep
    from app.services.barcode_service import BarcodeService
    from app.services.image_pipeline import ImagePipelineService
    from app.services.script_engine import ScriptEngine
    logging.disable(logging.CRITICAL)
    hojas, n, hilos = sorted(Path(sys.argv[1]).glob("*.png")), int(sys.argv[2]), int(sys.argv[3])
    if hilos > 1: cv2.setNumThreads(1)
    steps = [ImageOpStep(id="d", op="AutoDeskew"), ImageOpStep(id="k", op="FxDespeckle"), ImageOpStep(id="bn", op="ConvertTo1Bpp"),
             BarcodeStep(id="b", engine="motor2", symbologies=["Code128", "Code39"])]
    se = ScriptEngine()
    ex = PipelineExecutor(steps, ImagePipelineService(), se, BarcodeService())
    out = Path(tempfile.mkdtemp(dir=os.environ["S"] + "/salida"))
    def una(i):
        im = cv2.imread(str(hojas[i % len(hojas)]), cv2.IMREAD_UNCHANGED)
        f = out / f"page_{i:04d}.tiff"; cv2.imwrite(str(f), im)
        p = PageContext(page_index=i, image=im)
        ex.execute(p, BatchContext(), AppContext())
        return sorted(b.value for b in p.barcodes)
    t = time.perf_counter()
    if hilos == 1: r = [una(i) for i in range(n)]
    else:
        with ThreadPoolExecutor(hilos) as pool: r = list(pool.map(una, range(n)))
    dt = time.perf_counter() - t
    pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    h = hashlib.sha256(repr(r).encode())
    for f in sorted(out.iterdir()): h.update(f.read_bytes())
    shutil.rmtree(out); se.shutdown()
    print(f"{dt / n * 1e3:.1f} {pico:.0f} {h.hexdigest()[:16]}"); sys.exit()
n = sys.argv[2] if len(sys.argv) > 2 else "48"
ref = None
for hilos in (1, 2, 4, 8):
    v = [subprocess.run([sys.executable, __file__, sys.argv[1], n, str(hilos), "--hijo"], capture_output=True, text=True).stdout.split() for _ in range(3)]
    ref = ref or v[0][2]; ms = sorted(float(x[0]) for x in v)
    print(f"{hilos} hilo(s): {ms[1]:6.1f} ms/página [{ms[0]:.1f}-{ms[2]:.1f}] | pico {max(int(x[1]) for x in v):5} MB | salida idéntica: {all(x[2] == ref for x in v)}", flush=True)
```

</details>

<details>
<summary><code>mejoras.py</code> · Otros experimentos (§5.7)</summary>

<!-- fichero: mejoras.py -->

```python
"""Pruebas sueltas de mejoras SIN Rust (no cambian DocScan). Comprueban que el resultado es idéntico.

Uso: mejoras.py CARPETA_HOJAS
"""
import logging, os, statistics as st, sys, tempfile, time
from pathlib import Path
import cv2, numpy as np
from app.services.image_pipeline import swap_color
logging.disable(logging.CRITICAL)
imgs = [cv2.imread(str(h)) for h in sorted(Path(sys.argv[1]).glob("*.png"))]
def med(f, n=3):
    T = []
    for _ in range(n):
        for im in imgs:
            t = time.perf_counter(); f(im); T.append((time.perf_counter() - t) * 1e3)
    return st.median(T)
d = Path(tempfile.mkdtemp(dir=os.environ["S"] + "/salida"))
print("1) Guardar la página (cv2.imwrite, en tmpfs)")
for nom, ext, par in (("TIFF por defecto (app)", ".tiff", []), ("TIFF sin comprimir", ".tiff", [cv2.IMWRITE_TIFF_COMPRESSION, 1]),
                      ("TIFF LZW", ".tiff", [cv2.IMWRITE_TIFF_COMPRESSION, 5]), ("TIFF deflate", ".tiff", [cv2.IMWRITE_TIFF_COMPRESSION, 8]),
                      ("PNG por defecto", ".png", []), ("JPEG por defecto (con pérdida)", ".jpg", [])):
    f = d / ("p" + ext); ms = med(lambda im: cv2.imwrite(str(f), im, par))
    ok = np.array_equal(cv2.imread(str(f), cv2.IMREAD_UNCHANGED), imgs[-1])
    print(f"   {nom:32} {ms:7.1f} ms  {f.stat().st_size / 1e6:6.1f} MB  sin pérdida: {ok}")
print("2) SwapColor con cv2.inRange en lugar de NumPy int64")
P = {"from": [247, 250, 253], "to": [255, 255, 255], "tolerance": 4}
def swap2(image, p):
    s, t = np.array(p["from"], int), p["tolerance"]
    r = image.copy()
    r[cv2.inRange(image, np.clip(s - t, 0, 255), np.clip(s + t, 0, 255)) > 0] = np.array(p["to"], np.uint8)
    return r
igual = all(np.array_equal(swap_color(im, P), swap2(im, P)) for im in imgs)
print(f"   actual {med(lambda im: swap_color(im, P)):.1f} ms | inRange {med(lambda im: swap2(im, P)):.1f} ms | idéntico: {igual}")
print("3) AutoDeskew: puntos con cv2.findNonZero en lugar de np.where + column_stack")
def bina(im): return cv2.threshold(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
B = [bina(im) for im in imgs]
a = lambda b: cv2.minAreaRect(np.column_stack(np.where(b > 0)))
c = lambda b: cv2.minAreaRect(cv2.findNonZero(b).reshape(-1, 2)[:, ::-1].copy())
def medb(f): 
    T = []
    for _ in range(3):
        for b in B: t = time.perf_counter(); f(b); T.append((time.perf_counter() - t) * 1e3)
    return st.median(T)
print(f"   actual {medb(a):.1f} ms | findNonZero {medb(c):.1f} ms | mismo rectángulo y ángulo: {all(a(b) == c(b) for b in B)}")
print("4) Tesseract: temporal BMP en lugar de PNG")
import pytesseract
from PIL import Image
def tes(im, fmt):
    g = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)); g.format = fmt
    return pytesseract.image_to_data(g, lang="spa", output_type=pytesseract.Output.DICT)
R = {}
for fmt in ("PNG", "BMP"):
    T = []
    for im in imgs[:3]:
        t = time.perf_counter(); r = tes(im, fmt); T.append((time.perf_counter() - t) * 1e3); R.setdefault(fmt, []).append((r["text"], r["left"], r["conf"]))
    print(f"   {fmt} {st.median(T):.0f} ms", end=" |")
print(" idéntico:", R["PNG"] == R["BMP"])
print("5) Motor 2: todas las simbologías frente a solo Code128 y Code39")
from app.services.barcode_service import BarcodeService
lee = BarcodeService().read
def cod(im, sims): return sorted((b.symbology, b.value) for b in lee(im, engine="motor2", symbologies=sims))
todas, dos = [cod(im, []) for im in imgs], [cod(im, ["Code128", "Code39"]) for im in imgs]
print(f"   mismos códigos en las {len(imgs)} hojas: {todas == dos} | códigos por hoja: {sorted({len(x) for x in todas})}")
import shutil; shutil.rmtree(d)
```

</details>

<details>
<summary><code>ipc.py</code> · Enviar una página a otro proceso (§3.2)</summary>

<!-- fichero: ipc.py -->

```python
"""Coste de pasar una A4 en color (26 MB) a otro proceso y recibirla de vuelta.

Orienta sobre la opción «scripts en un proceso aparte». Los dos extremos son
Python: es una referencia, no una medida de Rust. Cada ida y vuelta incluye un
script trivial que invierte la imagen, para que el otro proceso la lea entera.
"""
import multiprocessing as mp, statistics as st, time
from multiprocessing import shared_memory
import numpy as np
F = (3508, 2480, 3)
def por_tuberia(c):
    while (im := c.recv()) is not None: c.send(255 - im)
def por_memoria(c, nom):
    m = shared_memory.SharedMemory(name=nom); a = np.ndarray(F, np.uint8, m.buf)
    while c.recv() is not None: a[:] = 255 - a; c.send(1)
    del a; m.close()
if __name__ == "__main__":
    ctx = mp.get_context("spawn"); im = np.random.default_rng(1).integers(0, 255, F, np.uint8); ref = 255 - im
    def med(f, n=30):
        T = []
        for _ in range(n):
            t = time.perf_counter(); f(); T.append((time.perf_counter() - t) * 1e3)
        return f"{st.median(T[5:]):6.1f} ms [{min(T[5:]):.1f}-{max(T[5:]):.1f}]"
    print("mismo proceso (sin pasar nada): ", med(lambda: 255 - im))
    a, b = ctx.Pipe(); p = ctx.Process(target=por_tuberia, args=(b,)); p.start()
    def f1(): a.send(im); assert np.array_equal(a.recv()[::500], ref[::500])
    print("tubería (pickle), ida y vuelta: ", med(f1)); a.send(None); p.join()
    m = shared_memory.SharedMemory(create=True, size=im.nbytes); v = np.ndarray(F, np.uint8, m.buf)
    a, b = ctx.Pipe(); p = ctx.Process(target=por_memoria, args=(b, m.name)); p.start()
    def f2(): v[:] = im; a.send(1); a.recv(); r = v.copy(); assert np.array_equal(r[::500], ref[::500])
    print("memoria compartida, con copias: ", med(f2)); a.send(None); p.join()
    t = time.perf_counter(); p = ctx.Process(target=por_tuberia, args=(b,)); p.start(); p.terminate(); p.join()
    del v; m.close(); m.unlink()
```

</details>

<details>
<summary><code>ocr_paquete.sh</code> · RapidOCR dentro del paquete (§9)</summary>

<!-- fichero: ocr_paquete.sh -->

```bash
#!/bin/bash
# ¿Funciona RapidOCR dentro de un paquete hecho con el .spec de DocScan? Uso: ocr_paquete.sh HOJA.png
set -e; D="$(cd "$(dirname "$0")" && pwd)"; cp "$D/prueba_ocr.py" "$S/src/"
sed -e 's/"main.py"/"prueba_ocr.py"/; s/name="docscan"/name="prueba_ocr"/g; s/console=False/console=True/' \
  "$S/src/build/docscan-linux.spec" > "$S/src/build/prueba-ocr.spec"
"$PY" -m PyInstaller "$S/src/build/prueba-ocr.spec" --distpath "$S/dist-prueba" --workpath "$S/pyi-work-prueba" --noconfirm > "$S/salida/pyinstaller-prueba.log" 2>&1
echo "desde el código:";  "$PY" "$S/src/prueba_ocr.py" "$1" 2>/dev/null
echo "desde el paquete:"; "$S/dist-prueba/prueba_ocr/prueba_ocr" "$1" 2>/dev/null
```

</details>

<details>
<summary><code>prueba_ocr.py</code> · Programa que usa <code>ocr_paquete.sh</code> (§9)</summary>

<!-- fichero: prueba_ocr.py -->

```python
"""Ejecuta el OcrService real dentro de un paquete creado con el .spec de DocScan."""
import sys
import cv2
from app.services.ocr_service import OcrService
im = cv2.imread(sys.argv[1])
try:
    r = OcrService().recognize(im, engine="rapidocr")
    print("OCR OK:", len(r.text), "caracteres")
except Exception as e:
    print("OCR FALLA:", type(e).__name__, str(e)[:250])
```

</details>

<details>
<summary><code>modulos_ocr.py</code> · Módulos de RapidOCR que faltan en el paquete (§9)</summary>

<!-- fichero: modulos_ocr.py -->

```python
"""Módulos de RapidOCR instalados que faltan en el paquete. Uso: modulos_ocr.py RUTA/dist/docscan/docscan"""
import pathlib, sys
import rapidocr_onnxruntime as r
from PyInstaller.archive.readers import CArchiveReader
a = CArchiveReader(sys.argv[1])
z = set(a.open_embedded_archive(next(n for n in a.toc if n.startswith("PYZ"))).toc)
base = pathlib.Path(r.__file__).parent
inst = sorted({".".join(p.relative_to(base.parent).with_suffix("").parts).removesuffix(".__init__") for p in base.rglob("*.py")})
print("incluidos:", [m for m in inst if m in z]); print("faltan:   ", [m for m in inst if m not in z])
```

</details>

<details>
<summary><code>pdfa.py</code> · Marcas de PDF/A (§9)</summary>

<!-- fichero: pdfa.py -->

```python
"""¿El modo «pdfa» de DocScan genera PDF/A? Uso: pdfa.py HOJA.png
Genera un PDF con TransferService (mode=pdf y mode=pdfa) y busca las marcas que
exige PDF/A: identificación XMP pdfaid:part y un OutputIntent GTS_PDFA1.
No es una validación completa (para eso haría falta veraPDF).
"""
import logging, sys, tempfile
from pathlib import Path
import cv2, pymupdf
from app.services.transfer_service import TransferConfig, TransferService
logging.disable(logging.CRITICAL)
for modo in ("pdf", "pdfa"):
    d = Path(tempfile.mkdtemp()); tmp = d / "x.tmp"
    cfg = TransferConfig(mode=modo)
    TransferService()._write_pdf([cv2.imread(sys.argv[1])], d / "x.pdf", tmp, cfg, False)
    raw = tmp.read_bytes(); doc = pymupdf.open(stream=raw, filetype="pdf")
    cat = doc.xref_object(doc.pdf_catalog())
    print(f"{modo:5} pdfaid:part en XMP: {'pdfaid' in (doc.get_xml_metadata() or '') or b'pdfaid' in raw} | OutputIntents: {'OutputIntents' in cat} | XMP presente: {bool(doc.get_xml_metadata())} | catálogo: {' '.join(cat.split())}")
```

</details>

<details>
<summary><code>pdfa_fusion.py</code> · Datos que se pierden al fusionar con <code>pdfa</code> (§9)</summary>

<!-- fichero: pdfa_fusion.py -->

```python
"""¿Qué pierde un PDF existente al ampliarlo con «Fusionar»? Uso: pdfa_fusion.py HOJA.png  (datos sintéticos)"""
import logging, sys, tempfile
from pathlib import Path
import cv2, pymupdf
from app.services.transfer_service import TransferConfig, TransferService
logging.disable(logging.CRITICAL)
im = cv2.imread(sys.argv[1])
for modo in ("pdf", "pdfa"):
    d = Path(tempfile.mkdtemp()); orig = d / "x.pdf"
    doc = pymupdf.open(); p = doc.new_page()
    p.insert_text((72, 72), "texto visible"); p.insert_text((72, 120), "capa OCR oculta", render_mode=3)
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 200, 80), "uri": "https://example.com"})
    doc.embfile_add("adjunto.txt", b"datos"); doc.set_metadata({"title": "Título"}); doc.save(str(orig)); doc.close()
    TransferService()._write_pdf([im], orig, d / "x.tmp", TransferConfig(mode=modo), True)
    r = pymupdf.open(stream=(d / "x.tmp").read_bytes(), filetype="pdf")
    print(f"{modo:5} páginas={len(r)} título={r.metadata.get('title')!r} enlaces={len(r[0].get_links())} adjuntos={r.embfile_count()} texto oculto={'capa OCR' in r[0].get_text()}")
```

</details>

<details>
<summary><code>modelo_ocr.py</code> · Modelo de RapidOCR y versión de SQLite (§9)</summary>

<!-- fichero: modelo_ocr.py -->

```python
"""Modelo de RapidOCR incluido, sus caracteres y lectura de tildes frente a Tesseract. Uso: modelo_ocr.py HOJA.png"""
import logging, pathlib, sqlite3, sys
import cv2, onnxruntime as ort, rapidocr_onnxruntime as r
from app.services.ocr_service import OcrService
logging.disable(logging.CRITICAL)
base = pathlib.Path(r.__file__).parent
for f in sorted(base.rglob("*.onnx")):
    m = ort.InferenceSession(str(f), providers=["CPUExecutionProvider"]).get_modelmeta().custom_metadata_map
    L = set(m.get("character", "").splitlines())
    print(f.name, f"{f.stat().st_size / 1e6:.1f} MB", f"| {len(L)} caracteres" if L else "")
    if L: print("  ausentes:", [c for c in "áéíóúüñçÁÉÍÓÚÑÇàèòï·¿¡" if c not in L])
im, o = cv2.imread(sys.argv[1]), OcrService()
for e, l in (("rapidocr", ["es"]), ("tesseract", ["spa"])):
    t = o.recognize(im, engine=e, languages=l).text
    print(f"{e}: {sum(t.count(c) for c in 'áéíóúñÁÉÍÓÚÑ')} tildes o eñes leídas")
print("SQLite de este Python:", sqlite3.sqlite_version)
```

</details>

<details>
<summary><code>crates.py</code> · Versiones en crates.io (§4)</summary>

<!-- fichero: crates.py -->

```python
"""Versión estable, fecha y licencia según la API de crates.io. Uso: crates.py NOMBRE..."""
import json, sys, time, urllib.request
for n in sys.argv[1:]:
    r = urllib.request.Request(f"https://crates.io/api/v1/crates/{n}", headers={"User-Agent": "rust-research/1.0"})
    try:
        d = json.load(urllib.request.urlopen(r, timeout=20)); c = d["crate"]
        est = c.get("max_stable_version"); num = est or c["newest_version"]
        v = next(v for v in d["versions"] if v["num"] == num)
        print(f"{n:22} {'estable' if est else 'SIN ESTABLE':11} {num:16} {v['created_at'][:10]}  {v.get('license')}  yanked={v['yanked']}")
    except Exception as e: print(n, "ERROR", e)
    time.sleep(1)
```

</details>

<details>
<summary><code>repos.py</code> · Mantenimiento y CI en GitHub (§4.8)</summary>

<!-- fichero: repos.py -->

```python
"""Mantenimiento y sistemas de CI según GitHub (solo lectura; usa la sesión de «gh»).

«CI» indica que algún workflow nombra una máquina ubuntu-* o windows-*. No demuestra
que el crate se pruebe por completo ahí, y que falte no significa que no funcione.
"""
import base64, json, re, subprocess
REPOS = """cxx-qt KDAB/cxx-qt
slint slint-ui/slint
egui emilk/egui
iced iced-rs/iced
gtk4 gtk-rs/gtk4-rs
tauri tauri-apps/tauri
dioxus DioxusLabs/dioxus
gpui zed-industries/zed
qmetaobject woboq/qmetaobject-rs
qt_widgets rust-qt/ritual
opencv twistedfall/opencv-rust
image image-rs/image
imageproc image-rs/imageproc
tiff image-rs/image-tiff
png image-rs/image-png
fax pdf-rs/fax
zxing-cpp zxing-cpp/zxing-cpp
zbar-rust magiclen/zbar-rust
rxing rxing-core/rxing
ort pykeio/ort
oar-ocr GreatV/oar-ocr
rapidocr-core White-NX/rapidocr-rs
sceptre xberg-io/sceptre
ocrs robertknight/ocrs
tesseract-rs cafercangundogdu/tesseract-rs
mupdf messense/mupdf-rs
pdfium-render ajrcarey/pdfium-render
krilla LaurenzV/krilla
printpdf fschutt/printpdf
libsane AlixANNERAUD/libsane_rust
twain oussama/twain
windows microsoft/windows-rs
pyo3 PyO3/pyo3
numpy PyO3/rust-numpy
maturin PyO3/maturin
pyoxidizer indygreg/PyOxidizer
rustpython RustPython/RustPython
netcorehost OpenByteDev/netcorehost
rusqlite rusqlite/rusqlite
sqlx transact-rs/sqlx
fernet mozilla-services/fernet-rs
async-openai 64bit/async-openai
reqwest seanmonstar/reqwest
notify notify-rs/notify
tokio-cron-scheduler mvniekerk/tokio-cron-scheduler
cargo-packager crabnebula-dev/cargo-packager
velopack velopack/velopack
self_update jaemk/self_update"""
def api(r):
    p = subprocess.run(["gh", "api", r], capture_output=True, text=True)
    return json.loads(p.stdout) if p.returncode == 0 else None
for linea in REPOS.splitlines():
    c, repo = linea.split(); d = api(f"repos/{repo}")
    if not d: print(f"{c:22} {repo:34} NO ACCESIBLE"); continue
    w = api(f"repos/{d['full_name']}/contents/.github/workflows") or []
    txt = ""
    for f in w:
        if f["name"].endswith((".yml", ".yaml")):
            x = api(f"repos/{d['full_name']}/contents/.github/workflows/{f['name']}")
            if x and x.get("content"): txt += base64.b64decode(x["content"]).decode("utf-8", "replace")
    lin, win = bool(re.search(r"\bubuntu-(latest|\d)", txt)), bool(re.search(r"\bwindows-(latest|\d)", txt))
    print(f"{c:22} {d['full_name']:34} archivado={'sí' if d['archived'] else 'no'} último push={d['pushed_at'][:10]} CI: Linux={'sí' if lin else '-'} Windows={'sí' if win else '-'}{'' if w else ' (sin workflows de GitHub)'}", flush=True)
```

</details>

<details>
<summary><code>fuentes.py</code> · Buscar una frase en una fuente</summary>

<!-- fichero: fuentes.py -->

```python
"""Busca una expresión en una página y muestra su contexto. Uso: fuentes.py URL REGEX [contexto]"""
import html, re, sys, urllib.request
r = urllib.request.Request(sys.argv[1], headers={"User-Agent": "rust-research/1.0"})
t = urllib.request.urlopen(r, timeout=30).read().decode("utf-8", "replace")
t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", t))))
c = int(sys.argv[3]) if len(sys.argv) > 3 else 160
m = list(re.finditer(sys.argv[2], t, re.I)); print(f"== {sys.argv[1]}  ({len(m)} coincidencias)")
for x in m[:2]: print("   …" + t[max(0, x.start() - c):x.end() + c] + "…")
```

</details>
