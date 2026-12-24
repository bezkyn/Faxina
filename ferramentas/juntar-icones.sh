#!/usr/bin/env bash
# Junta os ícones de dados/icons em um arquivo só, dados/icones.gresource, que o Faxina lê para a memória ao abrir.
# Rode depois de acrescentar ou trocar um ícone. Precisa do pacote libglib2.0-dev-bin.
set -Eeuo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
LISTA=$(mktemp --suffix=.gresource.xml); trap 'rm -f "$LISTA"' EXIT
{
  echo '<gresources><gresource prefix="/local/faxina/icones">'
  (cd dados/icons/hicolor && find . -name '*.svg' | LC_ALL=C sort | sed 's|^\./\(.*\)$|<file compressed="true">\1</file>|')
  echo '</gresource></gresources>'
} > "$LISTA"
glib-compile-resources --sourcedir=dados/icons/hicolor --target=dados/icones.gresource "$LISTA"
ls -la dados/icones.gresource
