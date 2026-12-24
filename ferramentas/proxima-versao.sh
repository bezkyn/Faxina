#!/usr/bin/env bash
# Diz o número da próxima versão. Se o de faxina/__init__.py ainda não foi lançado, vale ele.
# Se já foi, soma um no final do último: 0.12.0 vira 0.12.1.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
ESCRITA=$(sed -n 's/^VERSAO = "\(.*\)"$/\1/p' faxina/__init__.py)
ULTIMA=$(git tag -l 'v[0-9]*' | sed 's/^v//' | sort -V | tail -1)
if [ -z "$ULTIMA" ] || { [ "$ESCRITA" != "$ULTIMA" ] && [ "$(printf '%s\n' "$ESCRITA" "$ULTIMA" | sort -V | tail -1)" = "$ESCRITA" ]; }; then
  echo "$ESCRITA"
else
  echo "${ULTIMA%.*}.$((${ULTIMA##*.} + 1))"
fi
