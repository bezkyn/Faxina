# SPDX-License-Identifier: MIT
"""Lê os repositórios do apt e liga ou desliga os de terceiros. Não depende do GTK."""

import glob
import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from urllib.parse import urlsplit

from .fontes import Cancelado, Falha, resumo_erro

OFICIAIS = ("ubuntu.com", "zorinos.com", "zorin.com", "debian.org", "linuxmint.com", "pop-os.org", "system76.com", "elementary.io", "neon.kde.org")
# Só as distribuições dividem os pacotes assim: reconhece também os espelhos, como o de uma universidade.
PARTES_DO_SISTEMA = {"universe", "multiverse", "restricted", "non-free-firmware"}
PASTA = "/etc/apt"
LINHA = re.compile(r"^(?P<fora>\s*#\s*)?deb\s+(?:\[[^\]]*\]\s+)?(?P<uri>cdrom:\[[^\]]*\]\S*|[a-z+]+:\S+)\s+(?P<resto>.*)$")

# Texto fixo. Confere se o arquivo não mudou, guarda uma cópia .save e troca de uma vez só.
TROCAR = """set -e
f=$1
[ -f "$f" ] && [ ! -L "$f" ]
[ "$(sha256sum < "$f" | cut -c1-64)" = "$2" ]
t=$(mktemp "$f.faxina.XXXXXX")
trap 'rm -f -- "$t"' EXIT
cat > "$t"
[ "$(sha256sum < "$t" | cut -c1-64)" = "$3" ]
cp -p -- "$f" "$f.save"
chmod 644 "$t"
mv -- "$t" "$f"
"""


@dataclass
class Repositorio:
    arquivo: str
    posicao: int  # número da linha (.list) ou do bloco (.sources)
    nome: str
    endereco: str
    detalhe: str
    ativo: bool
    oficial: bool
    original: str  # texto do arquivo quando foi lido


def apresentar(uri, arquivo):
    """(nome, endereço, oficial). Nunca mostra usuário e senha que estejam no link."""
    try:
        partes = urlsplit(uri)
        maquina = partes.hostname or ""
    except ValueError:
        partes, maquina = None, ""
    if uri.startswith("cdrom:"):
        return "Disco de instalação", "cdrom", True
    oficial = any(maquina == o or maquina.endswith("." + o) for o in OFICIAIS)
    if maquina.startswith("ppa.launchpad"):
        dono = partes.path.strip("/").split("/")[:2]
        return "PPA " + "/".join(dono), maquina, dono[0].startswith("zorinos")
    base = re.sub(r"\.(list|sources)$", "", os.path.basename(arquivo))
    nome = {"sources": "Repositório do sistema", "ubuntu": "Ubuntu", "zorin": "Zorin OS"}.get(base, base)
    if nome == base:
        nome = re.sub(r"[-_.]+", " ", base).strip().capitalize()
    return nome, maquina or uri.split(":", 1)[0], oficial


def espelho(componentes):
    return "main" in componentes and bool(PARTES_DO_SISTEMA & set(componentes))


def interpretar_list(texto, arquivo):
    achados = []
    for i, linha in enumerate(texto.splitlines()):
        if m := LINHA.match(linha):
            nome, endereco, oficial = apresentar(m["uri"], arquivo)
            resto = m["resto"].split("#")[0].split()
            oficial = oficial or espelho(resto[1:])
            achados.append(Repositorio(arquivo, i, nome, endereco, resto[0] if resto else "", not m["fora"], oficial, texto))
    return achados


def blocos(texto):
    """Intervalos (início, fim) de linhas de cada bloco do formato .sources."""
    linhas, inicio, achados = texto.splitlines(), None, []
    for i, linha in enumerate(linhas + [""]):
        if linha.strip():
            inicio = i if inicio is None else inicio
        elif inicio is not None:
            achados.append((inicio, i))
            inicio = None
    return achados


def interpretar_sources(texto, arquivo):
    linhas, achados = texto.splitlines(), []
    for n, (a, b) in enumerate(blocos(texto)):
        campos = {}
        for linha in linhas[a:b]:
            if m := re.match(r"([A-Za-z-]+):\s*(.*)$", linha):
                campos[m[1].lower()] = m[2].strip()
        uris = campos.get("uris", "").split()
        if uris and "deb" in campos.get("types", "").split():
            nome, endereco, oficial = apresentar(uris[0], arquivo)
            nome = campos.get("x-repolib-name") or nome
            oficial = oficial or espelho(campos.get("components", "").split())
            ativo = campos.get("enabled", "yes").lower() not in ("no", "false", "0", "off", "without", "disable")
            achados.append(Repositorio(arquivo, n, nome, endereco, campos.get("suites", ""), ativo, oficial, texto))
    return achados


def listar(pasta=PASTA):
    achados = []
    for caminho in [f"{pasta}/sources.list", *sorted(glob.glob(f"{pasta}/sources.list.d/*"))]:
        funcao = interpretar_list if caminho.endswith(".list") else interpretar_sources if caminho.endswith(".sources") else None
        if funcao and os.path.isfile(caminho):
            try:
                with open(caminho, encoding="utf-8", newline="") as arq:
                    achados += funcao(arq.read(), caminho)
            except (OSError, UnicodeError):
                continue  # arquivo restrito ao administrador
    return sorted(achados, key=lambda r: (r.oficial, r.nome.casefold(), r.detalhe))


def familia(repo):
    if repo.endereco == "cdrom":
        return "Disco de instalação"
    onde = f"{repo.nome} {repo.endereco}".casefold()
    return "Zorin OS" if "zorin" in onde else "Linux Mint" if "mint" in onde else "Debian" if "debian" in onde else "Ubuntu"


def sem_repetir(textos):
    return ", ".join(dict.fromkeys(t for t in textos if t))


def listar_agrupado(pasta=PASTA):
    """Os de terceiros, um a um, e os do sistema juntos por origem."""
    todos = listar(pasta)
    grupos = {}
    for r in todos:
        if r.oficial:
            grupos.setdefault(familia(r), []).append(r)
    juntos = []
    for nome, itens in sorted(grupos.items()):
        ligados = [r for r in itens if r.ativo] or itens
        partes = [r.nome if r.nome.startswith("PPA ") else r.endereco for r in ligados]
        detalhe = sem_repetir(s for r in ligados for s in r.detalhe.split())
        fora = sum(not r.ativo for r in itens)
        if fora and fora < len(itens):
            detalhe += " · 1 parte desligada" if fora == 1 else f" · {fora} partes desligadas"
        juntos.append(Repositorio("", 0, nome, sem_repetir(partes), detalhe, any(r.ativo for r in itens), True, ""))
    return [r for r in todos if not r.oficial] + juntos


def novo_texto(repo, ligar):
    linhas = repo.original.splitlines(keepends=True)
    if repo.arquivo.endswith(".list"):
        linha = linhas[repo.posicao]
        linhas[repo.posicao] = re.sub(r"^\s*#\s*", "", linha) if ligar else "# " + linha
        return "".join(linhas)
    a, b = blocos(repo.original)[repo.posicao]
    valor = f"Enabled: {'yes' if ligar else 'no'}\n"
    for i in range(a, b):
        if re.match(r"enabled\s*:", linhas[i], re.I):
            linhas[i] = valor
            return "".join(linhas)
    # Antes do primeiro campo, e não depois do último, que pode ser uma chave de várias linhas.
    while linhas[a].startswith("#"):
        a += 1
    linhas.insert(a, valor)
    return "".join(linhas)


def alternar(repo, ligar, executar=("pkexec",)):
    if repo.oficial:
        raise Falha("Este repositório é oficial do sistema.")
    novo = novo_texto(repo, ligar)
    sha = [hashlib.sha256(t.encode()).hexdigest() for t in (repo.original, novo)]
    r = subprocess.run([*executar, "/bin/sh", "-c", TROCAR, "faxina", repo.arquivo, *sha],
                       input=novo.encode(), capture_output=True, check=False)
    if r.returncode == 126:
        raise Cancelado()
    if r.returncode != 0:
        r.stderr, r.stdout = r.stderr.decode(errors="replace"), ""
        raise Falha(resumo_erro(r) if r.stderr.strip() else "O arquivo mudou desde a leitura. Atualize e tente de novo.")
