---
name: project-pdfa
description: "PDF/A y «Fusionar» en DocScan (PR #19 y #25, en main sin publicar): decisiones de Nicolás, prueba con veraPDF y lo que falta antes de publicar"
metadata:
  type: project
---

El modo `pdfa` (hasta la v0.1.12) nunca generó PDF/A y, con «Fusionar», `scrub()`
borraba contenido del PDF existente. Nicolás eligió el 2026-12-01 sustituirlo por
`pdf_conformance` en el modo `pdf`, con validación de pikepdf (`pikepdf[pdfa]`).

Decisiones de Nicolás (2026-12-01):
- Las Apps con `mode: "pdfa"` pasan a **PDF/A-2b**. Las nuevas empiezan en «Ninguna»
  y se puede elegir 1b o 2b, como en el manual de FlexibarNET10.
- En el mismo cambio, el PDF normal guarda el B/N puro en **CCITT G4** y el gris en
  JPEG de un canal.
- **Con PDF/A, «Fusionar» rechaza los PDF protegidos** (PR #25), aunque se abran sin
  contraseña: PDF/A no admite cifrado y DocScan no quita la protección. Sin PDF/A, la
  conserva.

Todo está en `main` (PR #19, merge `7976feb`; PR #25, merge `fef81e4`) y **sin publicar**.

**Why:** paridad con FlexibarNET10, que nunca entrega un PDF corriente en lugar del
PDF/A prometido. Poner marcas (XMP, OutputIntent) no demuestra nada: un PDF con
Helvetica sin incrustar, marcado a mano, incumplía la norma.

**How to apply:**
- No llamar PDF/A a un fichero sin una validación correcta. veraPDF es la referencia:
  `tools/install_verapdf.sh` y `tests/test_pdfa_verapdf.py`. En la prueba previa, los
  31 ficheros que aprobó pikepdf fueron conformes según veraPDF 1.30.4.
- MuPDF pone en el catálogo un `/Info` con su sello y pikepdf rechaza esa clave. Solo
  se quita si no contiene nada más.
- «Fusionar» amplía siempre una copia con guardado incremental, y PDF/A es un paso
  posterior. Los PDF que MuPDF tiene que reparar se rechazan: los repara sin avisar y
  puede perder páginas. Con PDF/A también se rechazan si qpdf da avisos, después de
  cargar todos los objetos.
- Falta probarlo en **Windows** (paquete y ejecución) antes de publicar. En Linux, el
  paquete de PyInstaller generó PDF/A conformes, sin red.
- Pendiente de decidir: PDF/A por página, nivel para los scripts (`ImageLib`) y campos
  de indexación en XMP (TRS-06 de `REQUIREMENTS.md`). Son fallos aparte: el paquete no
  arranca si el locale configurado no existe (lee `alembic.ini` como ASCII), y revisar
  la licencia de PyMuPDF (AGPL o comercial) frente al «proprietary» del README.

Ver [[project_paridad_flexibarnet10]], [[feedback_inline_tests_can_hide_bugs]].
