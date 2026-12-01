---
name: next-session-resume
description: "Punto de retoma de DocScan. Cierre del 2026-12-01: v0.1.12 publicada y PR #18-#25 en main SIN publicar (OCR en paquetes, PDF/A, Configurador, PDF por página, DPI, «Fusionar»); siguiente: la tarjeta «Que guardar no borre configuración ilegible». 2026-11-04: v0.1.11 publicada; deuda de revisión mergeada (PR #12); lote 4 (PR #13) y relocalización USB (PR #14) mergeados. 2026-11-03: DR-M160 funcionando en Ubuntu; v0.1.10 publicada (escáner SANE + actualizador AppImage); siguiente: escáner en Windows, eCAP, deuda de revisión."
metadata:
  node_type: memory
  type: project
  originSessionId: 3a621b7a-a295-426c-a170-73582379252a
  modified: 2026-10-27T09:52:10.312Z
---

# Punto de retoma — cierre del 2026-12-01

## Empezar por aquí (cierre del 2026-12-01)

`main` = `fef81e4` más el cierre (informe y memoria), **sin PR abiertos**. Publicada: **v0.1.12**;
**los PR #18-#25 no están en ninguna release**. Informe: última parte de `docs/progreso_2026-12-01.md`.
**2310 tests** con veraPDF (2307 y 3 omitidos sin él). Al cerrar, el CI de `main` en `fef81e4` seguía en
marcha (Docs, en verde): **mirarlo al retomar**.

| PR | Qué cambió |
|---|---|
| #18 | RapidOCR completo en los paquetes y `--check-ocr` en la release (Windows sin probar) |
| #19 | PDF/A, ver [[project-pdfa]] |
| #20, #21 | Abrir y guardar en el Configurador ya no cambia la transferencia |
| #23 | Se rechazan las opciones con un valor desconocido (decisión de Nicolás). **Las vacías o `null` se quedan como están** (otra decisión suya) |
| #22, #24 | PDF por página con el tamaño del papel, y DPI reales por página |
| #25 | «Fusionar» en el modo `pdf`, ver [[project-pdfa]] |

**Siguiente, en orden:**
1. Tarjeta **«Que guardar no borre configuración ilegible»**. Está sin iniciar en la sesión «El Configurador
   pierde opciones de transferencia» y caduca una semana después de proponerse (hacia el 2026-12-08).
   `tab_pipeline.py` deja `_steps = []` si `deserialize` falla (JSON ilegible o paso desconocido) y
   `apply_to` guarda esa lista vacía: **se pierde el pipeline**. Confirmado leyendo el código, sin
   reproducirlo. Hasta que se arregle, no guardar esas Apps. Nicolás decide antes de tocar código; la
   propuesta es desactivar «Guardar» y explicar el motivo, como el código de FlexibarNET10. El
   2026-12-01 le pregunté si la iniciaba y lo dejó para el día siguiente: **no está aprobada**.
2. **OCR en castellano y catalán**: Nicolás tiene que autorizar las descargas en la sesión «Hacer que el OCR
   funcione en los paquetes» (`rapidocr` 3.10.0, 27,3 MB y dependencias, y un modelo latino de unos 8 MB).
   Según esa sesión, Tesseract falla con `es` (valor por defecto) y con `ca`.
3. **`--direct-mode` no puede escanear**: `main.py:152` llama a `scanner.scan()`, que no existe (es
   `acquire`). Visto en el código, sin ejecutarlo. Sin tarjeta.
4. Antes de publicar: probar los paquetes, el AppImage, el instalador de Windows y `--check-ocr` en la
   release. En Windows, validar PDF/A con veraPDF y probar «Fusionar», sobre todo con ficheros de solo
   lectura. Sin probar: carpetas de red, DR-M160 con DPI reales, ventana del Workbench, documentos
   reales y firmas digitales en los visores.
5. **Rust: hoy no compensa** (`docs/investigacion_rust_2026-12-01.md`). Propone una prueba de páginas en
   paralelo en Python (5 días como máximo): sin empezar ni decidir.
6. De antes: AI Mode real con scripts y sin destino, transferencia a mano en el Workbench,
   actualizador de Linux hasta la v0.1.12, DR-M160 por TWAIN, aviso de destino no válido en el
   Configurador, lote 5, eCAP y resto del lote 6.

**Sesiones:** al cerrar, ninguna de las 8 trabajaba. No se archivó ninguna ni se borraron ramas o worktrees
(Nicolás no lo ha pedido). Antes de archivar, mirar si tienen tarjetas sin iniciar.
**Merges:** se consulta cada uno con Nicolás. `CLEAN` no basta, porque `main` no exige checks:
`lint-and-test` tiene que existir y todos los checks tienen que estar en verde. Se usa
`--match-head-commit` y después se comprueba que `main` sea idéntico al commit probado. Para los avisos
de secretos, ver [[reference-gitguardian]].
**Entorno:** `pikepdf[pdfa]` ya está en el `.venv` de minis-nick-linux. En los demás equipos hay que
instalar `requirements-dev.txt`.

## Estado a 2026-10-27 (histórico)

- `main` = **v0.1.8** publicada el 2026-10-27 (commit `0ba7fbb`, tag `v0.1.8`; binario
  Linux validado en local contra copia de BD real: migra b4e2a7c9d1f3 → f3a8c1d72b95 con
  recuentos intactos). La v0.1.7 (merge `7a002c9` del PR #2) fue la anterior. Las ramas `docs/paridad-flexibarnet10`,
  `fix/lote3-nada-falla-en-silencio` y `feat/rediseno-ui` están subsumidas en main
  (borrables).
- **Lote 6 mergeado en `main`** el 2026-10-27 (PR #3, merge `985bcad`), tras la
  pasada manual de Nicolás con `~/Projects/Personal/docscan-entornos/arnau/arrancar.sh` (todo OK, incluido VS Code
  para el script de nombre). Incluye separadores + Apps de archivo del Arnau, el
  Configurador revisado frente a Flexibar y los PR #4 (grupos en el launcher) y #5
  (Configurador al estilo Flexibar). **1240 tests verdes en main.** Publicado en v0.1.8. Ramas `feat/lote6-separadores` y las de #4/#5 borrables.
- `.mcp.json`: el servidor sqlite recibía `--db-path` como ruta y creaba un fichero
  vacío con ese nombre en la raíz del repo; arreglado (7991c0c). Si vuelve a aparecer,
  es otra cosa.

## Sesiones anteriores

**Sesión del 2026-12-01 — v0.1.12 publicada** (commit `513395e`, tag `v0.1.12`; informe
`docs/progreso_2026-12-01.md`; PR #15 y #16 en el punto 0). 1480 tests; binario Linux validado en
local sobre copias (migra `b4e2a7c9d1f3` → `f3a8c1d72b95` y abre la App 01 del Arnau); AppImage y
setup.exe publicados con SHA-256 correctos, **sin descargarlos ni probarlos**.
**Decisión de Nicolás: los destinos relativos se rechazan** (PR #17, merge `060fd97`): solo valen rutas
absolutas, también de red, o con `~`; en Linux tampoco vale `W:\`. También en las Apps que solo
transfieren por script si el destino no está vacío (más estricto que Flexibar). El Configurador aún
deja guardar un destino relativo: falla al transferir. `tools/seed_apps_arnau.py` usa `W:\` por
defecto: en Linux hay que pasarle `--export-base`.
**Sesión del 2026-11-03 — escáner DR-M160 conectado y funcionando** (ver
[[reference-dr-m160-sane]]). DocScan escanea las 5 hojas del Arnau y lee bien los
códigos. **Mergeado en main** (PR #11, merge `85f5c9b`, rama borrada):
A4 por defecto y «Tamaño de página» en el diálogo SANE, un solo `scanimage --batch`
por lote, dúplex → `ADF Duplex`, atasco a mitad de lote → `ScanIncompleteError`
(páginas conservadas + error), y el Workbench ya no cierra ni auto-transfiere un lote
tras error/cancelación del escaneo. 1255 tests. Validado con el escáner real vía
`SaneScanner` (2480×3508 a 300 ppp) y **por la GUI** con la App 01 del Arnau (5 páginas,
separadores 0-2, lote → read). Al probar, Nicolás tenía elegida la HP: destapó que las
opciones del escáner se guardaban por App (ahora por dispositivo, clave QSettings
`scan_options_by_device`) y que la fuente del diálogo no mandaba sobre ⚙. 1259 tests.
**v0.1.10 publicada el 2026-11-03** (commit `4f9d520`, tag `v0.1.10`; AppImage + setup.exe + SHA256SUMS; binario Linux validado en local contra copia de la BD del Arnau). Es la primera cuyo actualizador de Linux funciona: probarlo de verdad requiere la futura v0.1.11. **Pendiente**: reversos negros en dúplex (driver; probar en Windows/TWAIN), escáner en Windows.

**Sesión del 2026-10-29 (solo docs, todo empujado)**: cifras remedidas sobre el tag v0.1.9
(1226 tests, 75 % de cobertura; `c93227d`) en README, informe y `docs/portfolio/metricas.md`;
README sin FlexibarNET10 ni clientes (`96308a6`, ver [[feedback-readme-sin-flexibar-ni-clientes]]).
La ficha del portfolio la está terminando **Nicolás directamente en el repo del portfolio**
(rama local `content/docscan-v0.1.8`: borrador `2e6e316` + mis cifras v0.1.9 `2f1eaf0`); no
tocarla desde DocScan. SANE ya comprobado: `canon_dr` habilitado, DR-M160 en `canon_dr.conf` y
en el hwdb de udev (acceso sin sudo); el escáner seguía sin conectar.

**Próxima sesión (decidido 2026-10-28, sigue vigente): conectar el Canon DR-M160 en Ubuntu** y probar
las Apps del Arnau (`~/Projects/Personal/docscan-entornos/arnau/arrancar.sh`, backend sane; hojas de
`~/Projects/Personal/docscan-entornos/arnau/paginas/` impresas). Hoy solo SANE ve la HP DeskJet por red (escl).
`main` lleva el arreglo del actualizador (PR #10, merge `44b8b9b`) sin publicar: v0.1.10
pendiente.

0. **v0.1.9 publicada 2026-10-27** (commit `4e2344d`, tag `v0.1.9`; binario Linux validado en local
   contra copia de BD real). Lleva: documentación pública al día (PR #6), autoría de Nicolás Barceló
   sin la empresa (PR #8, ver [[feedback-sin-nombre-empresa]]), bugs de scripting corregidos (PR #7),
   Pipeline Assistant retirado e inglés/catalán completos con 652 textos (PR #9). 1226 tests.
   **Pendiente**: la ficha del portfolio (la termina Nicolás en ese repo, 2026-10-29); ~~modelo Anthropic por
   defecto del AI Mode~~ (cambiado el 2026-12-01 a `claude-sonnet-5-5`: el anterior estaba retirado desde
   el 2026-06-15 y daba 404, también en la v0.1.11; **PR #15 mergeado el 2026-12-01, merge `db09b98`, publicado
   en la v0.1.12**. Llamada real hecha por Nicolás ese día: 200 OK en ≤14 s y App «Code128 a
   PDF» creada; con la API real solo se probó esa petición sencilla). La prueba destapó un fallo anterior:
   **`~` en el destino de la transferencia no se expandía** (escribía en una carpeta `~` del directorio de
   trabajo y daba éxito): **arreglado en el PR #16, merge `6896118`, v0.1.12** («Code128 a PDF» ya tiene una ruta
   completa como destino). Sin probar: el nuevo
   prompt del AI Mode con un modelo real, Windows y la ventana del Workbench. Los destinos relativos
   se rechazan desde el PR #17.
   La BD real de minis-nick-linux se migró ese día a `f3a8c1d72b95` (copia previa en la misma carpeta:
   `docscan.db.bak-pre-f3a8c1d72b95-2026-12-01`). El repo tiene el auto-merge desactivado y `main` sin checks
   obligatorios: los merges se hacen a mano con el CI en verde. Las métricas de README/portfolio son de la v0.1.9
   (`docs/portfolio/metricas.md`, medidas el 2026-10-29).
1. Probar las Apps del Arnau con escáner real (DR-M160) y escaneos de verdad.
2. Familia eCAP del Arnau (04, 08): secretos en scripts + ODBC contra BD simulada.
3. ~~Pendientes de la revisión de código~~ **HECHO 2026-11-04, mergeado en main (PR #12, merge `2a4c4ef`)**: 1278 tests, smoke e2e y prueba manual de Nicolás en `docscan-entornos/arnau-lento` (copia con pipeline frenado 2 s/página y validación de 10 s, borrable). Eran: eventos que no compilan
   se saltan en silencio (viola la regla de lote 3), `on_transfer_validate` corre en el
   hilo de UI sin timeout, el reproceso duplica barcodes en BD, Ctrl+P/F9 pisan un
   RecognitionWorker vivo y los resultados se asocian por page_index y no por id.
4. ~~Lote 4~~ **HECHO y MERGEADO 2026-11-04 (PR #13, merge `3e6559d`; probado con el DR-M160)** (rama `feat/lote4-transferencia-y-escaner`, 1298 tests): D3 `OutputJournal` (retira la salida si la transferencia o el avanzado fallan), E6 (no cierra con transferencia en curso), E1+E3 SANE (páginas al vuelo vía `on_page`, «Cancelar escaneo» con F5/Esc vía `should_stop` + SIGTERM a scanimage), i18n de 8 textos. TWAIN/WIA pendientes de Windows. **PR #14 mergeado (`456cef9`)**: relocaliza el escáner SANE USB cuando cambia su dirección `libusb:BBB:DDD` al reconectarlo (`SaneScanner.resolve_source`, `ScannerLocateWorker`); probado con el DR-M160 (3 casos). `main` = 1322 tests. Siguiente: lote 5 o eCAP; **v0.1.11 publicada 2026-11-04** (commit `36823cd`, tag `v0.1.11`; AppImage + setup.exe + SHA256SUMS; binario Linux validado en local contra copia de la BD del Arnau). Pendiente: probar el actualizador de Linux de verdad (v0.1.10 instalada → 0.1.11). GOTCHA GitHub: tras una incidencia, un PR puede quedarse con la cabeza vieja y rechazar el merge («Head branch is out of date»); cerrar y reabrir el PR lo resincroniza.
5. Resto del lote 6: `{pagefield:}`, arrastrar miniaturas, cabeceras de documento.

## Pendientes de campo (solo el usuario)

- ~~Validar la v0.1.9 instalada~~ HECHO 2026-10-28 en Linux (AppImage aislado en `~/Projects/Personal/docscan-entornos/prueba`): Acerca de, BD de la v0.1.8 e idiomas EN/CA OK. **El actualizador de Linux no sustituía el AppImage** (leía `sys.argv[0]` en vez de `APPIMAGE`, y `rename` tmpfs→ext4 falla) y decía «aplicada»: arreglado en PR #10 (rama `fix/actualizador-appimage`, CI verde), va en la v0.1.10. Desde ≤0.1.9 en Linux hay que actualizar a mano una vez. Ubuntu 26.04 necesita `libfuse2t64` para los AppImage. Falta probar el instalador de Windows.
- Escáner físico en Ubuntu.
