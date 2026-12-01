#!/usr/bin/env bash
# Instala el CLI de veraPDF, el validador de PDF/A de referencia (necesita Java).
#
# Es solo para desarrollo y CI: no se distribuye con DocScan. El SHA-256 es el
# del instalador 1.30.4, comprobado el 2026-12-01 con la firma GPG del proyecto
# (clave 13DD 102B 4DD6 9354 D12D E5A8 3184 8632 78B1 7FE7). Al subir de
# versión hay que comprobar la firma nueva antes de cambiarlo.
#
# Uso: tools/install_verapdf.sh CARPETA_NUEVA [ZIP_YA_DESCARGADO]
# Después: DOCSCAN_VERAPDF=CARPETA_NUEVA/verapdf pytest tests/test_pdfa_verapdf.py
set -euo pipefail

VERSION=1.30.4
SHA256=04415ef3f149526a3048b9889723e81320ddf013bd891bcc7f0f297f3eadcc23
NAME="verapdf-greenfield-${VERSION}"
URL="https://software.verapdf.org/releases/${VERSION%.*}/${NAME}-installer.zip"

dest=$(realpath -m "${1:?Indica una carpeta nueva}")
zip=${2:-}
# El instalador vacía la carpeta de destino.
if [ -e "$dest" ]; then
    echo "La carpeta ya existe: $dest" >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [ -z "$zip" ]; then
    zip="$work/verapdf.zip"
    curl -fsSL --proto '=https' --retry 3 --max-time 300 -o "$zip" "$URL"
fi
echo "$SHA256  $zip" | sha256sum --check --quiet
unzip -q "$zip" -d "$work/src"

cat > "$work/auto-install.xml" <<XML
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<AutomatedInstallation langpack="eng">
  <com.izforge.izpack.panels.htmlhello.HTMLHelloPanel id="welcome"/>
  <com.izforge.izpack.panels.target.TargetPanel id="install_dir">
    <installpath>$dest</installpath>
  </com.izforge.izpack.panels.target.TargetPanel>
  <com.izforge.izpack.panels.packs.PacksPanel id="sdk_pack_select">
    <pack index="0" name="veraPDF GUI" selected="true"/>
    <pack index="1" name="veraPDF CLI" selected="true"/>
    <pack index="2" name="veraPDF Documentation" selected="false"/>
    <pack index="3" name="veraPDF Sample Plugins" selected="false"/>
  </com.izforge.izpack.panels.packs.PacksPanel>
  <com.izforge.izpack.panels.install.InstallPanel id="install"/>
  <com.izforge.izpack.panels.finish.FinishPanel id="finish"/>
</AutomatedInstallation>
XML
java -Djava.awt.headless=true \
    -jar "$work/src/$NAME/verapdf-izpack-installer-${VERSION}.jar" \
    "$work/auto-install.xml" </dev/null
"$dest/verapdf" --version </dev/null
