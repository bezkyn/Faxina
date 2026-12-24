#!/usr/bin/env bash
# Testa, monta o pacote .deb em dist/ e instala neste computador.
# Com --so-montar, para depois de criar o pacote. O registro fica em empacotamento.log.
set -Eeuo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec > >(tee empacotamento.log) 2>&1
trap 'echo; echo "RESULTADO: FALHOU na linha $LINENO. O registro está em $PWD/empacotamento.log"; sleep 0.3' ERR
{ command -v apt-get && command -v dpkg-query; } >/dev/null || { echo "O Faxina é feito para Ubuntu, Debian e sistemas baseados neles."; false; }
if [ "$(id -u)" = 0 ] && [ "${1:-}" != --so-montar ]; then echo "Rode sem sudo. O script pede a senha só para instalar."; false; fi

VERSAO=$(sed -n 's/^VERSAO = "\(.*\)"$/\1/p' faxina/__init__.py)
echo "== Faxina $VERSAO: testes da lógica"
/usr/bin/python3 -B testes/teste_fontes.py

echo "== Montando o pacote"
OBRA=$(mktemp -d); trap 'rm -rf "$OBRA"' EXIT
R="$OBRA/raiz"; D="$R/usr/share/faxina"
install -d -m 755 "$R" "$R/DEBIAN" "$R/usr/bin" "$D/faxina" "$R/usr/share/applications" "$R/usr/share/doc/faxina" \
  "$R/usr/share/icons/hicolor/scalable/apps"
install -m 644 faxina.py "$D/"
install -m 644 faxina/*.py "$D/faxina/"
cp -r dados "$D/"
install -m 644 dados/local.faxina.Faxina.svg "$R/usr/share/icons/hicolor/scalable/apps/"
for t in dados/icone/*; do
  install -Dm 644 "$t/local.faxina.Faxina.png" "$R/usr/share/icons/hicolor/$(basename "$t")/apps/local.faxina.Faxina.png"
done
install -m 644 LICENSE "$R/usr/share/doc/faxina/copyright"
install -m 644 README.md "$R/usr/share/doc/faxina/"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/share/faxina/faxina.py "$@"\n' > "$R/usr/bin/faxina"
cat > "$R/usr/share/applications/local.faxina.Faxina.desktop" <<FIM
[Desktop Entry]
Type=Application
Name=Faxina
GenericName=Limpeza do sistema
Comment=Limpar o sistema e remover aplicativos
Exec=/usr/bin/faxina
Icon=local.faxina.Faxina
Categories=System;Utility;
Keywords=desinstalar;remover;aplicativos;limpeza;
FIM
install -Dm 644 dados/local.faxina.Faxina.metainfo.xml "$R/usr/share/metainfo/local.faxina.Faxina.metainfo.xml"
rm -f "$D/dados/local.faxina.Faxina.metainfo.xml"
chmod -R u=rwX,go=rX "$R"; chmod 755 "$R/usr/bin/faxina"
# Deixa o código já compilado, para a janela abrir mais rápido, e tira o que foi gerado ao remover.
printf '#!/bin/sh\nset -e\nif [ "$1" = configure ] && command -v py3compile >/dev/null; then py3compile -p faxina /usr/share/faxina || true; fi\n' > "$R/DEBIAN/postinst"
printf '#!/bin/sh\nset -e\nif command -v py3clean >/dev/null; then py3clean -p faxina /usr/share/faxina || true; fi\n' > "$R/DEBIAN/prerm"
chmod 755 "$R/DEBIAN/postinst" "$R/DEBIAN/prerm"
cat > "$R/DEBIAN/control" <<FIM
Package: faxina
Version: $VERSAO
Architecture: all
Maintainer: Juscelino <faxina@localhost>
Installed-Size: $(du -sk "$R/usr" | cut -f1)
Depends: python3 (>= 3.12), python3-gi, gir1.2-gtk-4.0 (>= 4.14), gir1.2-adw-1 (>= 1.5), libglib2.0-bin, pkexec, qpdf, ca-certificates
Section: utils
Priority: optional
Description: Limpeza do sistema e remoção de aplicativos
 Limpa arquivos desnecessários, remove aplicativos .deb, Flatpak, Snap e
 AppImage e controla inicialização, processos, serviços e repositórios.
FIM
mkdir -p dist
PACOTE="dist/faxina_${VERSAO}_all.deb"
dpkg-deb --root-owner-group --build "$R" "$PACOTE"
if [ "${1:-}" = --so-montar ]; then echo; echo "RESULTADO: PACOTE PRONTO em $PWD/$PACOTE"; exit 0; fi

echo "== Instalando (pede a senha)"
chmod 755 "$OBRA"; cp "$PACOTE" "$OBRA/faxina.deb"; chmod 644 "$OBRA/faxina.deb"
sudo apt-get install -y --reinstall --allow-downgrades "$OBRA/faxina.deb"
# O atalho criado pelo instalar.sh esconderia o do pacote.
rm -f "$HOME/.local/share/applications/local.faxina.Faxina.desktop" "$HOME"/.local/share/icons/hicolor/*/apps/local.faxina.Faxina.*
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo; echo "RESULTADO: PRONTO. Faxina $VERSAO instalado. Abra pelo menu. O pacote está em $PWD/$PACOTE"
