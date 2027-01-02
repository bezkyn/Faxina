# SPDX-License-Identifier: MIT
"""Anota o que o Faxina fez, só neste computador. Não depende do GTK."""

import json
import os
import time
from dataclasses import dataclass, field

from . import registro
from .idiomas import tr

LIMPEZA, REMOCAO, RESTAURACAO, ATUALIZACAO, LIXEIRA, PRIVACIDADE, AJUSTE, FALHA, INSTALACAO = (
    "limpeza", "remocao", "restauracao", "atualizacao", "lixeira", "privacidade", "ajuste", "falha", "instalacao")
MAXIMO = 500
MESES = (tr("janeiro"), tr("fevereiro"), tr("março"), tr("abril"), tr("maio"), tr("junho"),
         tr("julho"), tr("agosto"), tr("setembro"), tr("outubro"), tr("novembro"), tr("dezembro"))


@dataclass
class Entrada:
    quando: float
    tipo: str
    titulo: str
    detalhe: str = ""
    itens: list = field(default_factory=list)
    backup: str = ""  # nome da pasta do backup
    app: str = ""  # nome do programa removido. O título muda com o idioma, e este não
    estado: str = ""  # "guardado" ou "restaurado", calculado ao listar


def arquivo():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "faxina", "historico.jsonl")


def registrar(tipo, titulo, detalhe="", itens=(), backup="", app=""):
    """O histórico nunca atrapalha a tarefa: se não der para anotar, devolve o erro."""
    linha = json.dumps({"quando": time.time(), "tipo": tipo, "titulo": titulo, "detalhe": detalhe, "itens": list(itens),
                        "backup": backup, **({"app": app} if app else {})}, ensure_ascii=False)
    caminho = arquivo()
    try:
        os.makedirs(os.path.dirname(caminho), mode=0o700, exist_ok=True)
        with open(os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as arq:
            arq.write(linha + "\n")
        enxugar(caminho)
    except OSError as e:
        return e
    return None


def enxugar(caminho):
    with open(caminho, encoding="utf-8", errors="replace") as arq:
        linhas = arq.readlines()
    if len(linhas) > MAXIMO + 100:
        with open(os.open(caminho + ".novo", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as arq:
            arq.writelines(linhas[-MAXIMO:])
        os.replace(caminho + ".novo", caminho)


def ler():
    achadas = []
    try:
        with open(arquivo(), encoding="utf-8", errors="replace") as arq:
            linhas = arq.readlines()
    except FileNotFoundError:
        return []
    invalidas = 0
    for linha in linhas:
        try:
            d = json.loads(linha)
            achadas.append(Entrada(float(d["quando"]), str(d["tipo"]), str(d["titulo"]), str(d.get("detalhe", "")),
                                   [str(i) for i in d.get("itens", [])], str(d.get("backup", "")), str(d.get("app", ""))))
        except (ValueError, KeyError, TypeError):
            invalidas += 1  # uma linha estragada não esconde as outras
    if invalidas:
        registro.aviso("historico", "historico_linhas_invalidas", qtd=invalidas)
    return achadas


def listar(guardados=()):
    """Do mais novo para o mais antigo. `guardados` são os backups que ainda existem."""
    entradas = ler()
    existem = {os.path.basename(b.pasta): b for b in guardados}
    conhecidos = {e.backup for e in entradas if e.backup}
    voltaram = {e.backup for e in entradas if e.tipo == RESTAURACAO}
    # Backups feitos antes de existir histórico também entram.
    entradas += [Entrada(b.quando, REMOCAO, tr("Removeu {nome}", nome=b.app.nome), tr("Com backup"), backup=nome, app=b.app.nome)
                 for nome, b in existem.items() if nome not in conhecidos]
    for e in entradas:
        if e.tipo == REMOCAO and e.backup:
            e.estado = "restaurado" if e.backup in voltaram else "guardado" if e.backup in existem else ""
    return sorted(entradas, key=lambda e: -e.quando)


def apagar():
    try:
        os.unlink(arquivo())
    except FileNotFoundError:
        pass


def nome_do_dia(quando, agora=None):
    d, hoje = time.localtime(quando), time.localtime(agora or time.time())
    ontem = time.localtime(time.mktime((hoje.tm_year, hoje.tm_mon, hoje.tm_mday - 1, 12, 0, 0, 0, 0, -1)))
    if d[:3] == hoje[:3]:
        return tr("Hoje")
    if d[:3] == ontem[:3]:
        return tr("Ontem")
    mes = MESES[d.tm_mon - 1]
    return tr("{dia} de {mes}", dia=d.tm_mday, mes=mes) if d.tm_year == hoje.tm_year else tr("{dia} de {mes} de {ano}", dia=d.tm_mday, mes=mes, ano=d.tm_year)


def por_dia(entradas, agora=None):
    dias = {}
    for e in entradas:
        dias.setdefault(nome_do_dia(e.quando, agora), []).append(e)
    return list(dias.items())
