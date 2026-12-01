---
name: reference-gitguardian
description: "GitGuardian analiza todos los commits de cada PR: una clave inventada en un test lo pone en rojo, y solo Nicolás puede cerrar la incidencia y relanzar el check"
metadata:
  type: reference
---

GitGuardian revisa **todos los commits del PR**, no solo el estado final. En el PR #25
(2026-12-01) marcó una contraseña inventada, escrita como literal en la llamada de un test.
Cambiarla por una constante en otro commit no bastó, porque el commit anterior seguía en la
rama.

**Cómo evitarlo:** en los tests, las claves de prueba salen de una constante desde el primer
commit (por ejemplo, `OWNER["owner_pw"]` en `tests/test_pdf_fusionar.py`), nunca de un
literal en un argumento de contraseña.

**Si vuelve a ocurrir:**
- Comprobar primero que no sea una credencial real. Si lo es, hay que revocarla: el repo es
  público.
- No reescribir el historial ni añadir exclusiones sin permiso de Nicolás.
- Si es un falso positivo, **la incidencia la cierra Nicolás** en el panel de GitGuardian y
  después pulsa *Re-run* en el check, con su cuenta de GitHub. Con `gh`, relanzarlo da 404.
  En el PR #25 pasó a verde al relanzarlo.
- El bot deja un comentario en el PR y lo actualiza cuando deja de detectar secretos.

Ver [[feedback_github_api]].
