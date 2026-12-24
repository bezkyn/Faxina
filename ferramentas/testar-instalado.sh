#!/usr/bin/env bash
# Usado no GitHub, dentro de um Ubuntu, Debian ou Mint limpo: instala, abre de verdade e passa por todas as telas.
# Uso: testar-instalado.sh deb|appimage
set -Eeuo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
export DEBIAN_FRONTEND=noninteractive FAXINA_TELAS="$PWD/telas-$1"
. /etc/os-release; echo "== $PRETTY_NAME, $1"
apt-get update -qq
# O xterm é só para a lista de aplicativos não ficar vazia.
apt-get install -y -qq xvfb xauth dbus-x11 xterm hicolor-icon-theme fonts-dejavu-core libegl1 libgl1-mesa-dri libxkbcommon0 >/dev/null
if [ "$1" = deb ]; then
  apt-get install -y ./dist/faxina.deb | tail -3
  ABRIR=(faxina)
else
  # Sem GTK 4 instalado: o AppImage precisa trazer tudo.
  if dpkg-query -W gir1.2-adw-1 >/dev/null 2>&1; then echo "Aviso: este sistema já tem a libadwaita"; fi
  chmod +x dist/Faxina.AppImage
  ABRIR=(dist/Faxina.AppImage --appimage-extract-and-run)
fi
"${ABRIR[@]}" --versao
useradd -m pessoa 2>/dev/null || true
mkdir -p "$FAXINA_TELAS"; chmod 777 "$FAXINA_TELAS"
timeout 300 xvfb-run -a -s "-screen 0 1280x900x24" dbus-run-session -- "${ABRIR[@]}" --autoteste
ls "$FAXINA_TELAS" | wc -l
if [ "$1" = deb ]; then apt-get remove -y faxina | tail -1; test ! -e /usr/share/faxina; echo "Saiu sem deixar nada"; fi
