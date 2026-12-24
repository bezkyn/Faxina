#!/usr/bin/env bash
# Escreve o número da versão no programa e na ficha do aplicativo. Uso: carimbar.sh 0.12.1
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
[[ "${1:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Uso: carimbar.sh 0.12.1" >&2; exit 1; }
sed -i "s/^VERSAO = .*/VERSAO = \"$1\"/" faxina/__init__.py
FICHA=dados/local.faxina.Faxina.metainfo.xml
grep -q "<release version=\"$1\"" "$FICHA" || sed -i "s|  <releases>|&\n    <release version=\"$1\" date=\"$(date +%F)\"/>|" "$FICHA"
