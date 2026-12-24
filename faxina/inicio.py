# SPDX-License-Identifier: MIT
"""Aplicativos que abrem ao entrar na conta. Só altera arquivos em ~/.config/autostart."""

import glob
import os
import tempfile
from dataclasses import dataclass

from .fontes import aparece_no_menu, ler_desktop

CHAVE = "X-GNOME-Autostart-enabled"


@dataclass
class Item:
    arquivo: str  # nome do .desktop
    origem: str
    nome: str
    descricao: str
    ativo: bool


def pasta_usuario():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart")


def ligado(d):
    return d.get("Hidden", "").lower() != "true" and d.get(CHAVE, "true").lower() != "false"


def listar(usuario=None, sistema="/etc/xdg/autostart"):
    itens = {}
    for pasta in (sistema, usuario or pasta_usuario()):  # o do usuário vale mais
        for caminho in glob.glob(os.path.join(pasta, "*.desktop")):
            d = ler_desktop(caminho)
            # Hidden aqui significa desligado, então não esconde o item da lista.
            if aparece_no_menu({**d, "Hidden": ""}):
                arq = os.path.basename(caminho)
                itens[arq] = Item(arq, caminho, d["Name"], d["Comment"], ligado(d))
            else:
                itens.pop(os.path.basename(caminho), None)
    return sorted(itens.values(), key=lambda i: i.nome.casefold())


def definir(texto, valores):
    """Troca ou acrescenta chaves no grupo [Desktop Entry], preservando o resto."""
    linhas, dentro, faltam, fim = [], False, dict(valores), None
    for linha in texto.splitlines():
        if linha.strip().startswith("["):
            dentro = linha.strip() == "[Desktop Entry]"
        elif dentro and "=" in linha and linha.split("=", 1)[0].strip() in valores:
            chave = linha.split("=", 1)[0].strip()
            if chave not in faltam:
                continue
            linha = f"{chave}={faltam.pop(chave)}"
        linhas.append(linha)
        if dentro and linha.strip():
            fim = len(linhas)
    if fim is None:
        raise ValueError("O arquivo não é um atalho válido.")
    linhas[fim:fim] = [f"{c}={v}" for c, v in faltam.items()]
    return "\n".join(linhas) + "\n"


def gravar(origem, nome, ativo, usuario=None):
    pasta = usuario or pasta_usuario()
    with open(origem, encoding="utf-8") as arq:
        texto = definir(arq.read(), {CHAVE: "true" if ativo else "false", "Hidden": "false"})
    os.makedirs(pasta, exist_ok=True)
    fd, temporario = tempfile.mkstemp(dir=pasta, prefix=".faxina-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arq:
            arq.write(texto)
        os.chmod(temporario, 0o644)
        os.replace(temporario, os.path.join(pasta, nome))
    except BaseException:
        if os.path.exists(temporario):
            os.unlink(temporario)
        raise


def alternar(item, ativo, usuario=None):
    gravar(item.origem, item.arquivo, ativo, usuario)


def disponiveis():
    """Aplicativos do menu que ainda não estão na lista: (nome, caminho, ícone)."""
    ja = {i.arquivo for i in listar()}
    pastas = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
              *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    achados = {}
    for pasta in pastas:
        for caminho in glob.glob(os.path.join(pasta, "applications", "*.desktop")):
            arq = os.path.basename(caminho)
            if arq in ja or arq in achados:
                continue
            d = ler_desktop(caminho)
            achados[arq] = (d["Name"], caminho, d.get("Icon", "")) if d and aparece_no_menu(d) else None
    return sorted((v for v in achados.values() if v), key=lambda v: v[0].casefold())
