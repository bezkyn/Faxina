#!/usr/bin/python3
# SPDX-License-Identifier: MIT
import sys

from faxina import appimage

appimage.antes()
if "--versao" in sys.argv:
    from faxina import VERSAO
    print("Faxina", VERSAO)
    sys.exit(0)
if "--nova-versao" in sys.argv:
    from faxina import VERSAO, novaversao
    try:
        ultima = novaversao.procurar().versao
    except novaversao.Falha as e:
        sys.exit(str(e))
    print(f"Saiu o Faxina {ultima}. Você usa o {VERSAO}." if novaversao.mais_nova(ultima) else f"O Faxina {VERSAO} é o mais novo.")
    sys.exit(0)
if "--olhar" in sys.argv:
    # Para o terminal: faxina --olhar foto.jpg
    from faxina.metadados import olhar
    for arquivo in sys.argv[sys.argv.index("--olhar") + 1:]:
        o = olhar(arquivo)
        print(arquivo, *([o.erro] if o.erro else [f"{nome}: {valor}" for _, nome, valor in o.achados] or ["Nada escondido"]), *o.avisos, sep="\n  ")
    sys.exit(0)
if "--lembrete" in sys.argv:
    from faxina.lembrete import principal
else:
    from faxina.janela import principal
appimage.depois()

sys.exit(principal())
