# :material-monitor: Workbench

El Workbench es la ventana de explotación donde se realiza la captura y procesamiento diario.

![Workbench de DocScan Studio](../assets/screenshots/workbench_full.png)

## Áreas de la interfaz

El Workbench se compone de cinco áreas:

1. **Barra de herramientas** — Escanear, ⚙ escáner, Importar…, Procesar, Transferir
   y Cerrar lote, como en FlexibarNET 10 (ver más abajo)
2. **Panel de miniaturas** — Miniaturas con estados de color; la de la página que
   se ve en el visor lleva un marco del color de acento
3. **Visor de documentos** — Imagen con zoom, pan y recuadros de barcodes, con su
   barra de herramientas debajo
4. **Panel derecho** — Barcodes de la página, campos de lote y las pestañas
   Verificación / OCR / Log (ver más abajo)
5. **Barra de estado** — Mensajes, contadores del lote (páginas, con barcode,
   separadores y a revisión), tamaño de la página del visor y sus DPI si la
   imagen los guarda y son fiables (`1240×1754 — 300 DPI`) y una barra de progreso fina mientras corre el pipeline.
   Al terminar dice `Procesado N/M`, con los errores si los hubo.

## Panel derecho

Funciona como en FlexibarNET 10. De arriba abajo:

- **SEPARADOR DE DOCUMENTO** — solo si la página del visor es separadora: una
  tarjeta con borde naranja que dice qué documento abre y cuántas páginas
  tiene, el valor del separador en monoespaciada y el botón **Editar valor**
  (abre el mismo diálogo que al marcar, con el valor actual).
- **BARCODES DE LA PÁGINA · N** — una fila por código: punto de color (el mismo que
  su recuadro en el visor), valor, «simbología · motor · rol» y el distintivo
  **MANUAL** si se añadió a mano. Crece hasta 280 px y luego hace scroll.
    - Pasar el ratón por una fila resalta su recuadro en el visor, y al revés.
    - **+ Añadir**, **Ctrl+N**, **Ctrl+B** o **Insert** añaden un código a mano.
    - La papelera de la fila, o **Supr** con la fila seleccionada, lo borran sin
      preguntar: **Ctrl+Z** deshace la última edición de códigos.
- **CAMPOS DE LOTE · N** — los campos de lote de la aplicación (solo si tiene).
  Crece hasta 180 px.
- **Pestañas** — **Verificación** (panel de la aplicación, si tiene), **OCR**
  (texto de la página) y **Log**.

Los dos paneles se pliegan con su flecha. Qué paneles y pestañas se ven, y el orden
de las pestañas, se configura por aplicación en **Configurador → General →
Pestañas del Workbench**; ahí también se puede ocultar **+ Añadir**.

Al abrir una página a revisión, la barra de estado muestra el motivo y cuántos
errores de procesado tiene (el detalle, en la pestaña Log).

## Estados de página

Las miniaturas muestran el estado mediante bordes de color:

| Color | Estado |
|-------|--------|
| :material-circle:{ style="color: #f0718c" } Rojo | A revisión o excluida |
| :material-circle:{ style="color: #f97316" } Naranja | Página separadora (abre un documento) |
| :material-circle:{ style="color: #60a5fa" } Azul | Con campos de indexación |
| :material-circle:{ style="color: #4ade80" } Verde | Con códigos de barras |
| :material-circle:{ style="color: #9fadc7" } Gris | Sin reconocimiento |

## Visor de documentos

El visor central permite:

- **Zoom**: Ctrl++ / Ctrl+- o rueda del ratón
- **Pan**: Clic y arrastrar
- **Ajustar a ventana**: Ctrl+F
- **Tamaño real**: Ctrl+0
- **Rotar**: Ctrl+R o el botón de rotar de la barra del visor (90° a la derecha)
- **Overlays**: recuadros de los códigos de barras sobre la imagen

La barra del visor tiene además:

- **Navegación**: primera, anterior, siguiente y última página (Inicio, ←, →,
  Fin) y una casilla donde escribir el número de página y pulsar Intro.
- **Siguiente con barcode** (Ctrl+→), **siguiente a revisión** (Ctrl+Mayús+→)
  y **navegación programable** (Ctrl+G, ejecuta el evento `on_navigate_script`).
- **Excluir página** (icono de bandera, Ctrl+M): marca o desmarca la página
  como excluida; la miniatura se pone en rojo.
- **Eliminar página actual** (Supr) y **Borrar desde aquí** (de la página actual
  al final del lote). Las dos piden confirmación.

**Ctrl+P** reprocesa la página actual con el pipeline: los barcodes leídos en la
pasada anterior se sustituyen por los nuevos y los añadidos a mano se conservan.
Si ya hay un procesado en curso (una captura o **Procesar**), Ctrl+P no hace nada
y la barra de estado lo avisa. Se puede borrar o reordenar páginas mientras se
procesan: cada resultado se guarda en su página. La lista completa de
atajos está en [Atajos de teclado](../reference/shortcuts.md).

## Separadores de documento

Un **documento** es el tramo de páginas que va de una página separadora a la
siguiente. Las separadoras las marca el paso Barcode (ver
[Pipeline](pipeline.md#separador-de-documento)) o el operador:

- **Marcar**: el botón de separador de la barra del visor (icono de capas) o
  **Ctrl+D**. Un diálogo pide el valor, pre-rellenado con el código que cumple
  la condición del paso Barcode; si no hay, con el primer código de la
  página; si tampoco, con el valor por defecto del paso. Si el paso define
  una regex para el valor manual, se valida mientras escribes y **Aceptar**
  no se habilita hasta que cumple. Se admite dejarlo vacío. **Cancelar** no
  marca nada.
- **Desmarcar**: el mismo botón o **Ctrl+D** sobre una separadora. Quita la
  marca y el valor; los códigos de barras de la página no se tocan.
- **Reordenar**: **Alt+↑** / **Alt+↓** mueven la página una posición. La
  página viaja con todos sus datos, marca incluida, así que los documentos se
  recalculan solos. No se puede reordenar mientras corre el pipeline.

El botón de separador se pone naranja cuando la página es separadora. Si el
paso Barcode tiene la detección activa, reprocesar la página recalcula la
marca y pisa la manual.

## Barra de herramientas

| Botón | Atajo | Qué hace |
|-------|-------|----------|
| **Escanear** (azul) | F5 | Captura con el escáner elegido en ⚙. Mientras captura pasa a **Cancelar escaneo** (F5 o Esc) |
| **⚙** | — | Abre el panel del escáner: dispositivo (con ↻ para volver a buscar), fuente Flatbed/ADF y «Mostrar las opciones del escáner al capturar» |
| **Escáner: …** | — | Indica el escáner y la fuente con los que se capturará |
| **Importar…** | Ctrl+I | Añade ficheros al lote actual |
| **Procesar** | F9 | Pasa el pipeline por **todas** las páginas del lote |
| **Transferir** (verde) | Ctrl+T | Valida y transfiere el lote |
| **Cerrar lote** (rojo) | Ctrl+W | Cierra el lote sin transferir |

Mientras corre el pipeline, Escanear, Importar y Procesar quedan deshabilitados.
A la derecha están el cambio de tema y el tamaño de letra.

Con una transferencia en curso (o su validación) la ventana no se cierra: avisa y
hay que esperar a que termine, para no dejarla cortada a medias.

## Escaneo

1. La primera vez, abrir **⚙** y elegir el escáner. La lista se busca al abrir el
   panel, no al abrir el Workbench (en Linux puede tardar unos segundos). El escáner
   elegido se recuerda por aplicación.
2. Clic en **Escanear** (o F5). Si no hay escáner elegido, DocScan lo busca y, si no
   encuentra ninguno, avisa y abre ⚙.
3. Las páginas se importan y procesan automáticamente por el pipeline. En Linux (SANE)
   con alimentador, cada hoja aparece en cuanto el escáner la termina, sin esperar al
   final del lote.
4. Para parar a mitad, **Cancelar escaneo** (el mismo botón, F5 o Esc). Las hojas que ya
   han pasado por el escáner se quedan en el lote y pasan por el pipeline; el lote no se
   da por terminado ni se transfiere solo. En Windows (TWAIN/WIA), las páginas llegan
   todavía al final del lote.

En Linux (SANE), con «Mostrar las opciones del escáner al capturar» marcada se abre
un diálogo con las opciones reales del dispositivo: fuente (`ADF Front`, `ADF Duplex`…),
modo, resolución y, en los escáneres de alimentador, **Tamaño de página** (A4 por
defecto, A5, Carta, Legal o el del escáner). Los alimentadores no detectan el final de
la hoja: escanean el alto configurado, así que un tamaño menor que el real corta la
página y uno mayor añade una franja de fondo. Las opciones elegidas se recuerdan por
aplicación y escáner, y la fuente del diálogo manda sobre la del panel ⚙.

Si el escáner se detiene a mitad de lote (atasco, doble alimentación, grapa), las
páginas ya capturadas se conservan y pasan por el pipeline, pero DocScan muestra el
error y el lote **no** se da por terminado: no se dispara `on_scan_complete` ni la
transferencia automática. Se resuelve el problema en el escáner y se sigue escaneando
en el mismo lote.

En Linux (SANE), los escáneres USB se nombran por su dirección en el bus
(`canon_dr:libusb:003:010`), y esa dirección cambia al desconectar y volver a conectar
el escáner. Al pulsar **Escanear**, si la dirección guardada ya no responde, DocScan
vuelve a buscar los escáneres (unos segundos, con «Buscando el escáner…» en la barra de
estado) y, si encuentra **uno solo** del mismo tipo, sigue con él: lo cambia en ⚙, lo
recuerda para la próxima vez y conserva sus opciones. Si no encuentra ninguno, o hay
varios del mismo tipo conectados, avisa de que el escáner ya no está en esa dirección y
abre ⚙ para elegirlo (con la lista ya actualizada si ha encontrado alguno; si estaba
apagado, basta con encenderlo y volver a pulsar Escanear).

## Importación

- Clic en **Importar…** (Ctrl+I) y seleccionar ficheros. Si la aplicación define el
  evento `on_import` y este devuelve un valor, sustituye a la importación estándar.
- O **arrastrar** ficheros directamente sobre el visor
- Formatos: TIFF (multi-página), JPEG, PNG, BMP, PDF
