# :material-export: Transferencia

## Transferencia simple

Copia los ficheros procesados a una carpeta de destino con patrón de nombres configurable.

### Configuración general

| Opción | Qué hace |
|--------|----------|
| Habilitar transferencia estándar | Desmarcada, solo se ejecuta el evento `on_transfer_advanced` (si está definido) |
| Modo | Ver la tabla de abajo |
| Destino | Carpeta donde se dejan los ficheros. Tiene que ser una ruta absoluta o empezar por `~`, la carpeta personal (ver las notas) |
| Crear subdirectorios por lote | En modo `folder`, una subcarpeta `batch_<id>` por lote |
| Incluir metadatos JSON | En modo `folder`, un `.json` junto a cada fichero con los barcodes, el texto OCR y los campos de indexación |
| Si ya existe | Política de colisión (ver más abajo) |

!!! warning "El destino no puede ser una ruta relativa"
    `salida/` o `./export` dependen de la carpeta desde la que se arranca
    DocScan, que puede ser distinta en el Workbench y en el worker. Con un
    destino así la transferencia falla con el motivo y no se escribe nada,
    aunque la App solo use `on_transfer_advanced` (en ese caso el destino puede
    quedar vacío). Como en FlexibarNET 10, usa una ruta absoluta:

    - **Linux**: `/archivo/salida`.
    - **Windows**: `C:\Salida` o una ruta de red, `\\servidor\compartido`.

    Las variables como `$HOME` o `%USERPROFILE%` no se sustituyen. Una ruta de
    Windows no vale en Linux: si llevas una App de un equipo a otro, cambia su
    destino.

!!! note "Destinos que empiezan por `~`"
    `~/salida` es la carpeta `salida` dentro de la carpeta personal del usuario
    que **ejecuta** DocScan. Si el worker desatendido corre con otro usuario, no
    es la misma carpeta que en el Workbench: en ese caso, usa una ruta absoluta.
    Si no se puede resolver (por ejemplo, `~usuario` con un usuario que no
    existe), la transferencia falla con el motivo y no se escribe nada.

### Modos

| Modo | Qué genera |
|------|-----------|
| `folder` | Un fichero por página en la carpeta de destino (con conversión de formato opcional) |
| `pdf` | PDF multipágina, por lote o por documento, con [conformidad PDF/A](#conformidad-pdfa) opcional |
| `tiff` | TIFF multipágina, por lote o por documento |
| `csv` | Un CSV con los campos de indexación |

### Opciones con un valor desconocido

Una App importada o editada a mano puede traer un valor que DocScan no conoce,
como `skip` en *Si ya existe*. La transferencia **falla sin escribir nada** y dice
qué opción es y qué valor tiene. Se comprueba el *Modo* y, si influyen en esa
transferencia, estas opciones:

| Opción | Clave | Valores | Cuándo se comprueba |
|--------|-------|---------|---------------------|
| Agrupación | `grouping` | `batch`, `document` | `pdf` y `tiff` |
| Página separadora | `separator_page` | `include`, `exclude` | `folder`, `pdf` y `tiff` |
| Nombre por | `name_mode` | `pattern`, `script` | `folder`, `pdf` y `tiff` |
| Si ya existe | `collision_policy` | `suffix`, `overwrite`, `merge` | `folder`, `pdf` y `tiff` |
| Color | `output_color_mode` | `color`, `grayscale`, `bw` | `pdf`, `tiff` y, si se convierte el formato, `folder` |
| Compresión TIFF | `output_tiff_compression` | `lzw`, `zip`, `none`, `group4` | `tiff` y, si se escribe un TIFF comprimido, `folder` |

Los valores tienen que ser exactos: `Script`, con mayúscula, no vale. Si la opción
está vacía o es `null`, no se rechaza.

Para corregirlo, elige otro valor en la pestaña Transferencia del Configurador y
guarda la App. *Color* no se ve en el modo `pdf`, y *Compresión TIFF* no siempre
se ve en `folder`: cambia el modo a `tiff`, elige el valor y vuelve a poner el
modo anterior. Con la transferencia estándar desactivada no se comprueba nada
de esto.

### Imágenes de salida

En el modo `folder`, el grupo «Imágenes de salida» convierte cada página al
transferirla:

| Formato | Extensión | Características |
|---------|-----------|----------------|
| Original | la de origen | Se copia sin convertir |
| TIFF | .tif | Compresión LZW, Deflate (zip), Group4 o ninguna |
| JPEG | .jpg | Calidad configurable (1-100) |
| PNG | .png | Sin pérdida, compresión 0-9 |
| PDF | .pdf | Un PDF de una página por cada página, sin PDF/A |

También se pueden cambiar los DPI y el color (original, gris o B/N). Para un PDF
multipágina o para PDF/A, usa el modo `pdf`.

En B/N, los grises por encima del umbral salen blancos y los demás, negros. El
umbral es 128 y no tiene control en el Configurador: se cambia con el AI Mode
(`output_bw_threshold`, de 0 a 255). No es el umbral de la pestaña Imagen, que se
aplica al guardar las páginas del lote.

Al cambiar los DPI, la imagen se redimensiona desde los que tiene guardados. Si
faltan o no son fiables, se suponen 300, tanto en este modo como en `pdf` y `tiff`.
No son fiables los menores de 50, ni 72 y 96, que son los valores que muchos
programas escriben cuando no los conocen. DocScan guarda con cada página los DPI
del escáner o del fichero importado, y los conserva al rotarla. En las páginas de
un PDF son 300, los que usa para generar la imagen.

En el **PDF por página**:

- **El tamaño de la página es el del papel**, según los DPI de la imagen, con el
  mismo criterio. Con los DPI en «(original)», la resolución de la imagen no
  cambia. Si eliges otros, cambia la imagen, pero no el tamaño de la página.
- **La compresión es la del modo `pdf`**: CCITT G4 sin pérdida para el blanco y
  negro puro, JPEG de un canal para el gris y JPEG para el color. La calidad JPEG
  es la de «Imágenes de salida» (85 por defecto). El Configurador solo la muestra
  con `jpg`: para cambiarla, elige `jpg`, ajústala y vuelve a `pdf`.
- **«Fusionar»** añade la página al final del PDF y conserva lo que ya tenía:
  páginas, enlaces, marcadores, adjuntos, metadatos y protección. Si algo falla, el
  PDF queda como estaba.

Si una App trae otro formato, como `jpeg` o `bmp`, el Configurador lo muestra y lo
conserva al guardar. Si DocScan no sabe generarlo, la transferencia falla.

!!! warning "Límites del PDF por página"
    - **Tamaño**: si no se conocen los DPI reales, se suponen 300. Si eran otros, el
      tamaño no es el del papel. Por ejemplo, un A4 a 200 DPI sale un tercio más
      estrecho y más bajo. La imagen es la misma. Pasa con:
        - las imágenes sin DPI, o con unos que no son fiables;
        - las páginas guardadas con la v0.1.12 o una anterior, que tienen 300 o
          ninguno fiable. Para corregirlas, hay que volver a escanearlas o importarlas.
    - **Cambios de escala**: si un script cambia la escala de la imagen, la página
      conserva sus DPI y sale con otro tamaño. También pasa con un paso `Resize` con
      «Guardar el resultado en el fichero de la página» marcado.
    - **«Fusionar»**: no se puede ampliar un PDF que pide contraseña para abrirlo, ni
      uno en el que se detectan daños, porque se podría perder contenido. La
      transferencia falla con el motivo y el PDF queda como estaba.
    - **PDF/A**: no está disponible; ver [Conformidad PDF/A](#conformidad-pdfa).

!!! info "Group4 es solo blanco y negro"
    Como en FlexibarNET 10, un TIFF cuyas páginas son todas blanco y negro se
    guarda a 1 bit en Group4. Si alguna página está en gris o en color, el
    fichero entero va en LZW y no se binariza nada.

En el modo `tiff` se aplican también el color, los DPI y la compresión del
grupo «Imágenes de salida».

### Opciones PDF y CSV

- **Opciones PDF** (modo `pdf`): *DPI del PDF* (200 por defecto, de 72 a 600),
  *Calidad JPEG* de las imágenes dentro del PDF (85) y
  [*Conformidad PDF/A*](#conformidad-pdfa).
- **Compresión de las páginas** en el modo `pdf`, también sin PDF/A: las páginas en
  blanco y negro puro van a 1 bit en CCITT G4, sin pérdida; las grises, en JPEG
  de un canal, y las de color, en JPEG. La calidad JPEG no afecta al blanco y
  negro.
- **Opciones CSV** (modo `csv`): *Separador* (`;` por defecto) y *Campos*, los
  campos de indexación que forman las columnas, separados por coma. Vacío = los
  de la primera página. El CSV lleva además `page_index` e `image_path`, una
  fila por página, y su nombre sale siempre del patrón, nunca del script de
  nombre.

### Conformidad PDF/A

PDF/A (ISO 19005) es un PDF restringido para que se vea igual dentro de muchos
años. Lo piden administraciones, hospitales y archivos. Se elige en **Opciones
PDF** y solo afecta al modo `pdf`:

| Opción | Cuándo usarla |
|--------|---------------|
| Ninguna | Por defecto: PDF corriente |
| PDF/A-1b | Cuando el cliente lo pide por su nombre. Es el más exigido en licitaciones |
| PDF/A-2b | En los demás casos. Admite más contenido al ampliar ficheros, por ejemplo transparencias |

No se ofrecen los niveles «a» ni «u»: piden una estructura o un texto que las
páginas escaneadas no tienen.

El fichero se valida después de guardarlo. **Si no cumple el nivel, la
transferencia falla** y muestra el motivo entre corchetes: nunca se entrega un
PDF corriente en lugar del PDF/A pedido. El destino queda como estaba.

Con «Fusionar» se convierte el fichero entero cada vez que se amplía, incluido lo
que ya tenía:

- **Falla** si el PDF existente no se puede validar. Pasa, por ejemplo, con
  fuentes sin incrustar, formularios o ficheros adjuntos. La validación solo
  aprueba lo que sabe comprobar, así que puede rechazar un PDF que sí cumple.
- **Falla** si se detectan daños en el PDF existente: al convertirlo se perdería
  lo que no se puede leer.
- **Falla** si el PDF existente está protegido, aunque se abra sin contraseña.
  PDF/A no admite cifrado y DocScan no quita la protección. Para seguir, quítala
  con la clave del propietario, usa otro nombre de fichero o elige **Ninguna** en
  *Conformidad PDF/A*: así se amplía y sigue protegido.
- **Se conservan** los enlaces, el título, el autor y el resto de datos básicos.
- **Se quitan**, porque la norma no los admite, las anotaciones ocultas, el
  JavaScript del documento, las presentaciones alternativas y los metadatos XMP
  no estándar. Si se quita algo, se avisa en el panel Log.

Los ficheros que crean los scripts con `ImageLib` **no** heredan este nivel: son
PDF corrientes.

PDF/A tampoco está disponible con un **PDF por página** (modo `folder` con formato
`pdf`). Si la App tiene un nivel PDF/A, la transferencia falla sin escribir nada. En esa
combinación, la pestaña Transferencia muestra *Conformidad PDF/A* y un aviso. Hay
dos formas de seguir:

- **Para generar PDF/A**, elige el modo `pdf`.
- **Para seguir con un PDF por página sin PDF/A**, elige **Ninguna** en *Conformidad
  PDF/A* y guarda. El formato `pdf` se conserva.

!!! warning "Apps con el antiguo modo `pdfa`"
    Hasta la v0.1.12, `pdfa` generaba un PDF corriente y, con «Fusionar», borraba
    contenido del PDF existente, como los enlaces, los adjuntos y el título. Esas
    Apps pasan a usar el modo `pdf` con **PDF/A-2b**, sin tocar nada. Los ficheros
    ya exportados no cambian y **no son PDF/A**. Si una App guardada con esta
    versión se abre en la v0.1.12 o una anterior, la conformidad se ignora y sale
    un PDF corriente.

### Documentos

Un **documento** es el tramo de páginas que va de una página separadora a la
siguiente (ver [Pipeline](pipeline.md#separador-de-documento)). En los modos
`pdf` y `tiff`, la **agrupación** decide si sale un fichero por lote o
uno **por documento**. Sin separadores, el lote entero es un documento y
ambas opciones dan lo mismo.

La **página separadora** puede:

- **Incluirse** (por defecto): es la portada del documento, como en
  FlexibarNET 10.
- **Descartarse**: es una hoja separadora que no se transfiere. Vale para
  `folder`, `pdf` y `tiff`; en `csv` no aparece el grupo Documentos.

Con la página separadora descartada, la transferencia no empieza si:

- un documento solo tiene la hoja separadora (quedaría vacío), o
- hay páginas antes de la primera hoja separadora (no pertenecen a ningún
  documento).

### Nombre de los ficheros

- **Por patrón**: ver [Patrones de nombre](../reference/naming-patterns.md),
  con las variables de documento `{separator}`, `{document_index}` y
  `{document_id}`.
- **Por script**: una función `file_name(page, document, batch, app)` devuelve
  la subruta sin extensión. Ver
  [Script de nombre de fichero](scripting.md#script-de-nombre-de-fichero).

Los nombres de todos los ficheros se calculan **antes de escribir el
primero**: si el script de nombre falla o un documento no tiene el valor que
pide el patrón, la transferencia no se hace y no queda salida a medias.

Si algo falla **durante** la escritura (disco lleno, permisos, un fichero
ilegible) o después falla `on_transfer_advanced`, DocScan **retira lo ya
escrito**: borra los ficheros nuevos y devuelve a su contenido anterior los que
había sobrescrito o ampliado con «Fusionar». El destino queda como estaba y el
reintento no duplica páginas ni crea ficheros `_1`.

### Política de colisión

| Política | Comportamiento |
|----------|---------------|
| Sufijo | Añade `_1`, `_2`… si ya existe |
| Sobreescribir | Reemplaza el fichero existente |
| Fusionar | Añade las páginas **al final** del PDF/TIFF existente |

Con un modo multipágina y «Fusionar», las páginas que acaban con el mismo
nombre se juntan en un fichero aunque no sean consecutivas o lleguen en otro
lote. Es el archivo «un TIFF por número de petición» de las Apps del Hospital
Arnau de Vilanova. El fichero se amplía de forma atómica, también el PDF por
página: un fallo a mitad no lo deja corrupto.

#### Ampliar un PDF

Vale para el modo `pdf`, por lote o por documento, y para el
[PDF por página](#imagenes-de-salida):

- **Sin PDF/A**, las páginas se añaden sin reescribir lo anterior. Se conservan las
  páginas, los enlaces, los marcadores, los adjuntos, los metadatos y la protección,
  con las mismas claves y restricciones.
- **Con PDF/A**, que solo existe en el modo `pdf`, se convierte el fichero entero (ver
  [Conformidad PDF/A](#conformidad-pdfa)).
- El PDF conserva sus permisos. En Linux también se puede ampliar uno de solo lectura.
  Mientras se amplía, la copia de seguridad y los temporales de PDF/A pueden tener un
  momento los permisos por defecto. Si el contenido es confidencial, limita el acceso
  a la carpeta de destino.

**La transferencia falla** con el motivo, y el PDF queda como estaba, si:

- pide contraseña para abrirlo;
- se detectan daños, porque se podría perder contenido. Con PDF/A se detectan más:
  sin PDF/A no hace falta, porque no se reescribe lo que ya tenía el fichero;
- con PDF/A, está protegido aunque se abra sin contraseña.

## Transferencia avanzada

Para necesidades complejas, usar el evento `on_transfer_advanced`:

```python
def on_transfer_advanced(app, batch, pages, result):
    # Corre después de la transferencia simple (si está activada), igual en
    # el Workbench y en el worker desatendido.
    for p in pages:
        destino = Path(f"/archivo/{batch.fields['cliente']}/{p.fields['id_doc']}.pdf")
        destino.parent.mkdir(parents=True, exist_ok=True)
        # ... lógica de exportación personalizada
    return True  # False (o una excepción) hace fallar la transferencia
```

Cada página de `pages` tiene `image_path`, `page_index`, `fields`, `ocr_text`,
`first_barcode`, `barcodes`, `is_separator`, `separator_value` e `image`; el
evento también puede declarar `documents`. Para un fichero por documento no
hace falta script: ver [Documentos](#documentos).
