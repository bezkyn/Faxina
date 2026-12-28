#!/usr/bin/python3
# SPDX-License-Identifier: MIT
import sys

from faxina import appimage, registro

appimage.antes()
DEPURAR = "--depurar" in sys.argv
if DEPURAR:
    sys.argv.remove("--depurar")
if "--versao" in sys.argv:
    from faxina import VERSAO
    print("Faxina", VERSAO)
    sys.exit(0)
if "--nova-versao" in sys.argv:
    from faxina import VERSAO, novaversao
    if DEPURAR:
        registro.iniciar_sessao(prefixo="cli", limite=2, nivel=registro.DEPURAR, espelhar_stderr=True)
    try:
        ultima = novaversao.procurar().versao
    except novaversao.Falha as e:
        if DEPURAR:
            registro.erro("cli", "nova_versao_falhou", exc=e)
        sys.exit(str(e))
    print(f"Saiu o Faxina {ultima}. Você usa o {VERSAO}." if novaversao.mais_nova(ultima) else f"O Faxina {VERSAO} é o mais novo.")
    sys.exit(0)
if "--olhar" in sys.argv:
    # Para o terminal: faxina --olhar foto.jpg
    from faxina.metadados import olhar
    if DEPURAR:
        registro.iniciar_sessao(prefixo="cli", limite=2, nivel=registro.DEPURAR, espelhar_stderr=True)
    for arquivo in sys.argv[sys.argv.index("--olhar") + 1:]:
        o = olhar(arquivo)
        print(arquivo, *([o.erro] if o.erro else [f"{nome}: {valor}" for _, nome, valor in o.achados] or ["Nada escondido"]), *o.avisos, sep="\n  ")
    sys.exit(0)
if "--lembrete" in sys.argv:
    registro.instalar_ganchos()
    registro.iniciar_sessao(
        prefixo="lembrete",
        limite=registro.LIMITE_LEMBRETE,
        nivel=registro.DEPURAR if DEPURAR else None,
        espelhar_stderr=DEPURAR,
    )
    from faxina.lembrete import principal
else:
    if "--autoteste" not in sys.argv:
        registro.instalar_ganchos()
        registro.permitir_autoabertura(True)
    from faxina.janela import principal
appimage.depois()

codigo = principal() if "--lembrete" in sys.argv else principal(depurar=DEPURAR)
registro.encerrar(codigo)
sys.exit(codigo)
