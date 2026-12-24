# SPDX-License-Identifier: MIT
"""Lê os repositórios do apt e do dnf5 (.repo) e liga ou desliga os de terceiros. Não depende do GTK."""

import glob
import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import fontes
from .fontes import Cancelado, Falha, resumo_erro

OFICIAIS = ("ubuntu.com", "zorinos.com", "zorin.com", "debian.org", "linuxmint.com", "pop-os.org", "system76.com", "elementary.io", "neon.kde.org", "fedoraproject.org")
# Só as distribuições dividem os pacotes assim: reconhece também os espelhos, como o de uma universidade.
PARTES_DO_SISTEMA = {"universe", "multiverse", "restricted", "non-free-firmware"}
PASTA = "/etc/apt"
PASTA_FEDORA = "/etc/yum.repos.d"
PASTA_DNF5 = "/usr/share/dnf5/repos.d"
OFICIAIS_FEDORA = {"fedora", "updates", "updates-testing", "fedora-cisco-openh264", "fedora-modular", "updates-modular"}
LINHA = re.compile(r"^(?P<fora>\s*#\s*)?deb\s+(?:\[[^\]]*\]\s+)?(?P<uri>cdrom:\[[^\]]*\]\S*|[a-z+]+:\S+)\s+(?P<resto>.*)$")
SECAO = re.compile(r"^\s*\[([^\]]+)\]\s*$")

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


def secoes_repo(texto):
    """Intervalos (id, início, fim) de cada seção [repo] em um arquivo .repo."""
    linhas, atual, inicio, achados = texto.splitlines(), None, 0, []
    for i, linha in enumerate(linhas):
        if m := SECAO.match(linha):
            if atual is not None:
                achados.append((atual, inicio, i))
            atual, inicio = m[1].strip(), i
    if atual is not None:
        achados.append((atual, inicio, len(linhas)))
    return achados


def interpretar_repo(texto, arquivo):
    """Lê arquivos INI .repo do Fedora/DNF5."""
    linhas, achados = texto.splitlines(), []
    for n, (ident, a, b) in enumerate(secoes_repo(texto)):
        campos = {}
        for linha in linhas[a + 1:b]:
            if linha.lstrip().startswith(("#", ";")) or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            campos[chave.strip().lower()] = valor.strip()
        uri = campos.get("metalink") or campos.get("baseurl") or campos.get("mirrorlist") or ""
        try:
            maquina = urlsplit(uri).hostname or ""
        except ValueError:
            maquina = ""
        oficial = ident in OFICIAIS_FEDORA or any(maquina == o or maquina.endswith("." + o) for o in ("fedoraproject.org",))
        if maquina.startswith("download.copr.fedorainfracloud.org") or "copr" in ident:
            oficial = False
        nome = campos.get("name") or re.sub(r"[-_.:]+", " ", ident).strip().capitalize()
        ativo = campos.get("enabled", "1").lower() not in ("0", "false", "no", "off")
        achados.append(Repositorio(arquivo, n, nome, maquina or ident, ident, ativo, oficial, texto))
    return achados


def pasta_padrao():
    return PASTA_FEDORA if fontes.base_fedora() else PASTA


def listar(pasta=None):
    padrao = pasta is None
    pasta = pasta_padrao() if padrao else pasta
    achados = []
    caminhos = [f"{pasta}/sources.list", *sorted(glob.glob(f"{pasta}/sources.list.d/*")), *sorted(glob.glob(f"{pasta}/*.repo"))]
    if padrao and fontes.base_fedora() and os.path.isdir(PASTA_DNF5):
        no_etc = {os.path.basename(c) for c in glob.glob(f"{pasta}/*.repo")}
        caminhos += [c for c in sorted(glob.glob(f"{PASTA_DNF5}/*.repo")) if os.path.basename(c) not in no_etc]
    for caminho in caminhos:
        funcao = (interpretar_list if caminho.endswith(".list")
                  else interpretar_sources if caminho.endswith(".sources")
                  else interpretar_repo if caminho.endswith(".repo") else None)
        if funcao and os.path.isfile(caminho):
            try:
                with open(caminho, encoding="utf-8", newline="") as arq:
                    itens = funcao(arq.read(), caminho)
                if caminho.startswith(PASTA_DNF5 + os.sep):
                    for r in itens:
                        r.oficial = True
                achados += itens
            except (OSError, UnicodeError):
                continue  # arquivo restrito ao administrador
    return sorted(achados, key=lambda r: (r.oficial, r.nome.casefold(), r.detalhe))


def familia(repo):
    if repo.endereco == "cdrom":
        return "Disco de instalação"
    onde = f"{repo.nome} {repo.endereco}".casefold()
    if "fedora" in onde:
        return "Fedora"
    if "rpm fusion" in onde or "rpmfusion" in onde:
        return "RPM Fusion"
    if "google chrome" in onde or "google.com" in onde:
        return "Google Chrome"
    if "terra" in onde:
        return "Terra"
    if "zorin" in onde:
        return "Zorin OS"
    if "mint" in onde:
        return "Linux Mint"
    if "debian" in onde:
        return "Debian"
    return "Fedora" if repo.arquivo.endswith(".repo") else "Ubuntu"


def sem_repetir(textos):
    return ", ".join(dict.fromkeys(t for t in textos if t))


def listar_agrupado(pasta=None):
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
    if repo.arquivo.endswith(".repo"):
        _, a, b = secoes_repo(repo.original)[repo.posicao]
        valor = f"enabled={'1' if ligar else '0'}\n"
        for i in range(a + 1, b):
            if re.match(r"\s*enabled\s*=", linhas[i], re.I):
                linhas[i] = valor
                return "".join(linhas)
        linhas.insert(a + 1, valor)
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
