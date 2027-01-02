#!/usr/bin/env bash
# Tira uma foto de cada tela do Faxina, nos temas escuro e claro, e abre a pasta fotos/.
# Usa dados de exemplo. Com --reais, mostra os programas e arquivos deste computador.
set -Eeuo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec > >(tee fotos.log) 2>&1
trap 'echo; echo "RESULTADO: FALHOU na linha $LINENO. O registro está em $PWD/fotos.log"; sleep 0.3' ERR
rm -f fotos/escuro/*.png fotos/claro/*.png
if [ "${1:-}" = --reais ]; then echo "== Fotos com os SEUS dados. Confira cada uma antes de postar."; else echo "== Fotos com dados de exemplo"; fi
echo "   Não clique nem feche a janela: ela fecha sozinha em cerca de 2 minutos."
# As fotos saem em português. Para outro idioma: FAXINA_IDIOMA=en bash fotos.sh
export FAXINA_IDIOMA="${FAXINA_IDIOMA:-pt_BR}"
timeout 400 /usr/bin/python3 -B -m faxina.fotos "$@"
echo; echo "RESULTADO: PRONTO. As fotos estão em $PWD/fotos"
xdg-open fotos >/dev/null 2>&1 || true
