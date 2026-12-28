# SPDX-License-Identifier: MIT
"""Mede e apaga arquivos que o sistema ou os aplicativos recriam. Não depende do GTK."""

import glob
import os
import platform
import re
import shlex
import shutil
import stat
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import unquote

from . import arch, config, fontes, nix, processos
from .fontes import Cancelado, Falha, ler_desktop, resumo_erro, rodar


@dataclass(frozen=True)
class Categoria:
    id: str
    icone: str
    nome: str
    descricao: str
    marcada: bool
    raiz: bool
    grupo: str


GRUPOS = ("Arquivos", "Jogos", "Sistema", "Rastros")
CATEGORIAS = [
    Categoria("lixeira", "ph-trash-symbolic", "Lixeira", "Arquivos que você já apagou", True, False, "Arquivos"),
    Categoria("externa", "ph-usb-symbolic", "Lixeira de pendrives e HDs externos",
              "O que você apagou neles e continua ocupando espaço", False, False, "Arquivos"),
    Categoria("miniaturas", "ph-image-symbolic", "Miniaturas", "Recriadas ao abrir as pastas de novo", True, False, "Arquivos"),
    Categoria("cache", "ph-stack-symbolic", "Cache de aplicativos",
              "Inclui os Flatpaks. Alguns apps podem abrir mais devagar na primeira vez", False, False, "Arquivos"),
    Categoria("jogos_cache", "ph-game-controller-symbolic", "Cache e registros de jogos",
              "Shaders, capas e cache de Steam, Lutris, Heroic e Heronite", False, False, "Jogos"),
    Categoria("jogos_dados", "ph-trash-symbolic", "Prefixos de jogos removidos",
              "Pastas Wine/Proton da Steam sem jogo instalado. Vão para a lixeira", False, False, "Jogos"),
    Categoria("pacotes", "ph-package-symbolic", "Pacotes baixados", "Instaladores que o sistema já usou", True, True, "Sistema"),
    Categoria("sobras", "ph-puzzle-piece-symbolic", "Pacotes que sobraram (órfãos)",
              "Vieram junto com programas que não usam mais eles", False, True, "Sistema"),
    Categoria("flatpaks", "ph-stack-symbolic", "Peças do Flatpak sem uso",
              "Vieram com Flatpaks que você já removeu. Se precisar, o Flatpak baixa de novo", False, False, "Sistema"),
    Categoria("snaps", "ph-clock-counter-clockwise-symbolic", "Versões antigas de Snap",
              "Guardadas para voltar atrás depois de uma atualização", False, True, "Sistema"),
    Categoria("falhas", "ph-bug-symbolic", "Relatórios de falha", "Só servem para enviar aos desenvolvedores", False, True, "Sistema"),
    Categoria("registros", "ph-file-text-symbolic", "Registros antigos",
              "Com mais de 7 dias, úteis para investigar erros", False, True, "Sistema"),
    Categoria("recentes", "ph-clock-symbolic", "Documentos recentes", "Limpa só a lista. Os documentos ficam onde estão", False, False, "Rastros"),
    Categoria("programas", "ph-play-circle-symbolic", "Recentes dos programas",
              "VLC, LibreOffice, mpv e Editor de Texto. Feche os programas antes", False, False, "Rastros"),
    Categoria("terminal", "ph-terminal-window-symbolic", "Histórico do terminal", "Comandos que você já digitou", False, False, "Rastros"),
    Categoria("atalhos", "ph-link-break-symbolic", "Atalhos quebrados",
              "Itens do menu que abrem programas que não existem mais", False, False, "Rastros"),
]

# Downloads grandes que ficam em ~/.cache, mas não são recriados sozinhos.
MODELOS = ("huggingface", "torch", "whisper", "ollama", "lm-studio", "gpt4all", "kagglehub")
# O rclone guarda aqui arquivos que ainda não subiram para a nuvem; o Playwright, navegadores que não voltam sozinhos.
NAO_VOLTAM = ("rclone", "ms-playwright")
# Em uso pela sessão, com categoria própria, ou índice de busca de arquivos, que leva horas para ser refeito.
CACHE_MANTIDO = ("thumbnails", "tracker", "localsearch", "keyring", "ibus", "gvfs", "dconf")

# Pela última anotação, como na lista. O journalctl --vacuum-time conta pela primeira, e levaria registros de ontem.
TIRAR_REGISTROS = "find /var/log/journal -xdev -mindepth 2 -maxdepth 2 -type f -name '*@*.journal*' -mtime +6 -delete || r=1"

# Textos fixos. Só as versões de Snap entram como argumentos, já conferidas, e nunca dentro do texto.
COMANDOS_RAIZ = {
    "sobras": "/usr/bin/apt-get -o DPkg::Lock::Timeout=30 autoremove -y || r=1",
    "snaps": 'while [ $# -ge 2 ]; do /usr/bin/snap remove "$1" --revision="$2" || r=1; shift 2; done',
    "pacotes": "/usr/bin/apt-get -o DPkg::Lock::Timeout=30 clean || r=1",
    "falhas": "/usr/bin/find /var/crash -xdev -mindepth 1 -maxdepth 1 -type f -delete || r=1",
    "registros": "/usr/bin/" + TIRAR_REGISTROS,
}
COMANDOS_RAIZ_ARCH = {
    "sobras": arch.TIRAR_SOBRAS,
    "pacotes": "/usr/bin/pacman -Sc --noconfirm || r=1",
    "falhas": "/usr/bin/find /var/lib/systemd/coredump -xdev -mindepth 1 -maxdepth 1 -type f -delete || r=1",
}
COMANDOS_RAIZ_FEDORA = {
    "sobras": "/usr/bin/dnf5 autoremove -y || r=1",
    "pacotes": "/usr/bin/dnf5 clean packages || r=1",
    "falhas": "/usr/bin/find /var/lib/systemd/coredump -xdev -mindepth 1 -maxdepth 1 -type f -delete || r=1",
}
# No NixOS nada fica em /usr/bin. O que sobra de programas é da loja do Nix, que tem as próprias regras.
COMANDOS_RAIZ_NIXOS = {
    "falhas": nix.PROGRAMAS + "/bin/find /var/lib/systemd/coredump -xdev -mindepth 1 -maxdepth 1 -type f -delete || r=1",
    "registros": nix.PROGRAMAS + "/bin/" + TIRAR_REGISTROS,
}
FORA_DO_NIXOS = ("pacotes", "sobras", "snaps")

RAIZ = {c.id for c in CATEGORIAS if c.raiz}


def categorias():
    """As que existem neste sistema."""
    return [c for c in CATEGORIAS if c.id not in FORA_DO_NIXOS] if fontes.base_nixos() else CATEGORIAS


def casa(*partes):
    return os.path.join(os.path.expanduser("~"), *partes)


def _pasta_xdg(nome, *padrao):
    valor = os.environ.get(nome, "").strip()
    if not valor or not os.path.isabs(valor):
        return casa(*padrao)
    if ".." in valor.split(os.sep):
        return casa(*padrao)
    norm = os.path.normpath(valor)
    home_abs = os.path.abspath(casa())
    home_real = os.path.realpath(home_abs)
    real = os.path.realpath(norm)
    if norm in ("/", home_abs, home_real) or real in ("/", home_real):
        return casa(*padrao)
    return norm


def pasta_cache():
    return _pasta_xdg("XDG_CACHE_HOME", ".cache")


def pasta_dados():
    return _pasta_xdg("XDG_DATA_HOME", ".local", "share")


def pasta_lixeira():
    return os.path.join(pasta_dados(), "Trash")


def ocupado(caminho):
    """Espaço em disco de um arquivo ou pasta, sem seguir links."""
    try:
        total = os.lstat(caminho).st_blocks * 512
    except OSError:
        return 0
    if os.path.isdir(caminho) and not os.path.islink(caminho):
        for pasta, subpastas, arquivos in os.walk(caminho):
            for nome in subpastas + arquivos:
                try:
                    total += os.lstat(os.path.join(pasta, nome)).st_blocks * 512
                except OSError:
                    pass
    return total


def tem_conteudo(caminho):
    """Verdadeiro se `caminho` for arquivo/link ou pasta com ao menos uma entrada não-diretório."""
    try:
        st = os.lstat(caminho)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode):
        return True
    for pasta, subpastas, arquivos in os.walk(caminho):
        if arquivos:
            return True
        if any(os.path.islink(os.path.join(pasta, d)) for d in subpastas):
            return True
    return False


def tamanho_se_conteudo(caminho):
    """Soma blocos em uma única passada; devolve 0 se for pasta vazia (mesmo em ext4/overlayfs)."""
    try:
        st = os.lstat(caminho)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return st.st_blocks * 512
    total = st.st_blocks * 512
    achou = False
    for pasta, subpastas, arquivos in os.walk(caminho):
        if arquivos:
            achou = True
        for nome in subpastas + arquivos:
            p = os.path.join(pasta, nome)
            if not achou and os.path.islink(p):
                achou = True
            try:
                total += os.lstat(p).st_blocks * 512
            except OSError:
                pass
    return total if achou else 0


def dentro(pasta):
    try:
        return [os.path.join(pasta, n) for n in os.listdir(pasta)]
    except OSError:
        return []


def alvos(cat):
    """Caminhos que a categoria inclui."""
    if cat == "lixeira":
        return [c for sub in ("files", "info", "expunged") for c in dentro(os.path.join(pasta_lixeira(), sub))]
    if cat == "pacotes":
        if fontes.base_arch():
            return arch.baixados_velhos()
        if fontes.base_fedora() and not fontes.base_debian():
            return glob.glob("/var/cache/libdnf5/*/packages/*.rpm")
        return glob.glob("/var/cache/apt/archives/*.deb") + glob.glob("/var/cache/apt/archives/partial/*.deb")
    if cat == "miniaturas":
        return dentro(os.path.join(pasta_cache(), "thumbnails"))
    if cat == "falhas":
        pasta = "/var/lib/systemd/coredump" if fontes.base_arch() or fontes.base_nixos() or (fontes.base_fedora() and not fontes.base_debian()) else "/var/crash"
        return [c for c in dentro(pasta) if os.path.isfile(c) and not os.path.islink(c)]
    if cat == "registros":
        limite = time.time() - 7 * 86400
        achados = []
        for c in glob.glob("/var/log/journal/*/*@*.journal*"):
            try:
                if os.stat(c).st_mtime < limite:
                    achados.append(c)
            except OSError:
                pass
        return achados
    if cat == "cache":
        from . import jogos
        achados = []
        for c in dentro(pasta_cache()):
            if not mantivel(c):
                continue
            nome = os.path.basename(c)
            if nome in jogos.SHADERS_ANINHADOS and os.path.isdir(c) and not os.path.islink(c):
                for filho in dentro(c):
                    if not jogos.e_cache_jogo(filho) and not os.path.ismount(filho):
                        achados.append(filho)
            else:
                achados.append(c)
        return achados
    raise ValueError(cat)


def mantivel(caminho):
    from . import jogos
    nome = os.path.basename(caminho)
    return not nome.startswith(CACHE_MANTIDO) and not jogos.e_cache_jogo(caminho) and not os.path.ismount(caminho)


def disponivel(cat_id):
    from . import jogos
    if cat_id == "jogos_cache":
        return bool(jogos.itens_cache())
    if cat_id == "jogos_dados":
        return bool(jogos.itens_prefixos_orfaos())
    return True


# ---------- pastas protegidas ----------

# Onde ficam os comandos, os atalhos e o que abre sozinho. Alguns programas moram no cache, e só isto aponta para eles.
APONTAM = (".local/bin", "bin", ".local/share/applications", ".config/autostart", ".config/systemd/user", ".config/systemd/user/*.wants",
           "Applications", "AppImages", "Aplicativos", ".local/opt", "opt", "")


def _donos_do_cache(texto):
    """Nomes das pastas do cache que um atalho ou roteiro cita, escritas de qualquer jeito: ~, $HOME, $XDG_CACHE_HOME ou por extenso."""
    return set(re.findall(r"(?:\.cache\}?|XDG_CACHE_HOME\}?|" + re.escape(pasta_cache()) + r")[\"']?/+[\"']?([\w.@+-]+)", texto))


def _saltos(link):
    """Todos os lugares por onde um link passa até o destino."""
    vistos = []
    while os.path.islink(link) and link not in vistos and len(vistos) < 40:
        vistos.append(link)
        link = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(link)), os.readlink(link)))
    return [*vistos[1:], link, os.path.realpath(link)]


def cache_em_uso(raiz="/proc"):
    """{pasta do cache: quem precisa dela}. São pastas que parecem cache, mas têm um programa dentro."""
    from . import espaco  # ele usa coisas daqui
    base = pasta_cache()
    bases = {os.path.abspath(base), os.path.realpath(base)}
    achadas = {}

    def anotar(caminho, quem):
        for b in bases:
            if caminho.startswith(b + os.sep):
                achadas.setdefault(os.path.join(base, os.path.relpath(caminho, b).split(os.sep)[0]), quem)

    pastas = [p for a in APONTAM for p in glob.glob(casa(a) if a else casa())]
    pastas += [*espaco.pastas_do_usuario({"DESKTOP": "Área de trabalho"}).values(), "/usr/local/bin"]
    for pasta in dict.fromkeys(pastas):
        for c in dentro(pasta):
            nome = os.path.basename(c)
            try:
                if os.path.islink(c):
                    for salto in _saltos(c):
                        anotar(salto, nome)
                if pasta == casa() or not os.path.isfile(c) or os.path.getsize(c) > 256 * 1024:
                    continue
                with open(c, encoding="utf-8", errors="replace") as arq:
                    texto = arq.read()
            except OSError:
                continue
            if citadas := _donos_do_cache(texto):
                quem = ler_desktop(c).get("Name") or nome if c.endswith(".desktop") else nome
                for x in citadas - {".", ".."}:
                    anotar(os.path.join(os.path.abspath(base), x), quem)
    for exe in glob.glob(f"{raiz}/[0-9]*/exe"):
        try:
            alvo = os.readlink(exe)
        except OSError:
            continue  # de outra pessoa, ou já fechou
        anotar(alvo.removesuffix(" (deleted)"), os.path.basename(alvo))
    return {c: quem for c, quem in achadas.items() if os.path.lexists(c)}


def cache_que_fica():
    """O que a revisão mostra que não vai sair."""
    return sorted((Item(os.path.basename(c), f"O programa “{quem}” precisa desta pasta para abrir", ocupado(c), [c]) for c, quem in cache_em_uso().items() if mantivel(c)),
                  key=lambda i: -i.tamanho)


def sempre_protegidas():
    pastas = [os.path.join(pasta_cache(), n) for n in (*MODELOS, *NAO_VOLTAM)]
    if fontes.base_arch():
        pastas.extend(os.path.join(pasta_cache(), n) for n in arch.CACHES_AUR if os.path.isdir(os.path.join(pasta_cache(), n)))
    return pastas


def e_protegido(caminho, pastas):
    """Vale para o que está dentro da pasta protegida e para o que a contém."""
    alvo = {os.path.abspath(caminho), os.path.realpath(caminho)}
    for pasta in pastas:
        for p in {os.path.abspath(pasta), os.path.realpath(pasta)}:
            if any(a == p or a.startswith(p + os.sep) or p.startswith(a + os.sep) for a in alvo):
                return True
    return False


# ---------- pacotes, snaps e atalhos ----------

def perigosos(saida, nucleo):
    """Nomes que impedem a limpeza automática. Kernels antigos podem sair, o que está em uso não."""
    achados = []
    for linha in saida.splitlines():
        nome, essencial, prot, prioridade = (linha.split("\t") + [""] * 4)[:4]
        curto_ = nome.split(":")[0]
        if "yes" in (essencial, prot) or prioridade == "required" or curto_ in fontes.PROTEGIDOS \
                or curto_.startswith("grub-") or curto_.endswith(nucleo):
            achados.append(nome)
    return achados


def sobras_dnf(levantar=False):
    """{pacote: (versão, bytes)} que o dnf5 removeria por não serem mais usados."""
    if not shutil.which("dnf5"):
        return {}
    r = rodar(["dnf5", "--cacheonly", "autoremove", "--assumeno"])
    texto = (r.stdout or "") + "\n" + (r.stderr or "")
    abortado = r.returncode == 1 and "Operation aborted by the user" in texto
    if r.returncode != 0 and not abortado:
        if levantar:
            raise Falha("Não deu para conferir os pacotes órfãos. " + resumo_erro(r))
        return {}
    nomes = fontes.interpretar_simulacao_dnf(texto)
    if not nomes:
        return {}
    r = rodar(["rpm", "-q", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\t%{SIZE}\n", "--", *nomes])
    if r.returncode != 0:
        if levantar:
            raise Falha("Não deu para conferir os pacotes órfãos. " + resumo_erro(r))
        return {}
    nucleo = platform.release()
    achados = {}
    for linha in r.stdout.splitlines():
        c = linha.split("\t")
        if len(c) < 3:
            continue
        nome, versao, bytes_ = c[0], c[1], c[2]
        if nome in fontes.PROTEGIDOS or nome.startswith("grub2-") or (nome.startswith("kernel-") and versao in nucleo):
            return {}
        tam = int(bytes_) if bytes_.isdigit() else 0
        if nome in achados:
            achados[nome] = (achados[nome][0], achados[nome][1] + tam)
        else:
            achados[nome] = (versao, tam)
    return achados


def sobras(levantar=False):
    """{pacote: (versão, bytes)} que o gerenciador removeria por não serem mais usados."""
    if fontes.base_arch():
        try:
            return {p.nome: (p.versao, p.tamanho) for p in arch.sobras()}
        except Falha:
            if levantar:
                raise
            return {}
    if fontes.base_fedora() and not fontes.base_debian():
        return sobras_dnf(levantar=levantar)
    if not shutil.which("apt-get"):
        return {}
    r = rodar(["apt-get", "-s", "autoremove"])
    nomes = fontes.interpretar_simulacao(r.stdout) if r.returncode == 0 else []
    if not nomes:
        return {}
    r = rodar(["dpkg-query", "-W", "-f=${binary:Package}\t${Essential}\t${Protected}\t${Priority}\t${Version}\t${Installed-Size}\n", *nomes])
    if r.returncode != 0 or perigosos(r.stdout, platform.release()):
        return {}
    achados = {}
    for linha in r.stdout.splitlines():
        c = linha.split("\t")
        achados[c[0]] = (c[4], int(c[5]) * 1024 if c[5].isdigit() else 0)
    return achados


def interpretar_snaps(saida):
    """(nome, versão, revisão) das versões desativadas em `snap list --all`."""
    achados = []
    for linha in saida.splitlines()[1:]:
        c = linha.split()
        if len(c) >= 6 and "disabled" in c[-1].split(",") and re.fullmatch(r"[a-z0-9][a-z0-9_-]*", c[0]) \
                and re.fullmatch(r"x?\d+", c[2]):
            achados.append((c[0], c[1], c[2]))
    return achados


def snaps_antigos():
    return interpretar_snaps(rodar(["snap", "list", "--all"]).stdout) if fontes.snap_responde() else []


def interpretar_sem_uso(saida):
    """(peça, ramo) da lista numerada que `flatpak uninstall --unused` mostra antes de perguntar."""
    return re.findall(r"^\s*\d+\.\s.*?([A-Za-z_][\w-]*(?:\.[\w-]+){2,})\t+\s*([^\t\s]+)\s*\t+\s*r\s*$", saida, flags=re.M)


def flatpaks_sem_uso(levantar=False):
    """[(onde, referência, nome, ramo, bytes)] que o próprio Flatpak diz que nenhum programa usa.

    Sem alguém para responder, o Flatpak mostra a lista, entende como "não" e sai sem mexer em nada.
    """
    if not shutil.which("flatpak"):
        return []
    r = rodar(["flatpak", "list", "--all", "--columns=ref,size,installation,name"])
    if r.returncode != 0:
        if levantar:
            raise Falha("Não deu para conferir as peças do Flatpak. " + resumo_erro(r))
        return []
    tem = {}
    for linha in r.stdout.splitlines():
        c = linha.split("\t")
        partes = c[0].split("/")
        if len(c) >= 4 and len(partes) == 3:
            tem.setdefault((c[2].strip(), partes[0], partes[2]), []).append((c[0], c[3], fontes.tamanho_em_bytes(c[1])))
    achados = []
    for onde in ("system", "user"):
        if not any(k[0] == onde for k in tem):
            continue
        for peca, ramo in interpretar_sem_uso(rodar(["flatpak", "uninstall", f"--{onde}", "--unused"]).stdout):
            iguais = tem.get((onde, peca, ramo), [])
            if len(iguais) == 1:  # com duas arquiteturas, não dá para saber qual delas está sem uso
                ref, nome, bytes_ = iguais[0]
                if peca.endswith(".Locale"):  # o Flatpak soma todos os idiomas, até os que não baixou
                    base = "/var/lib/flatpak" if onde == "system" else casa(".local/share/flatpak")
                    bytes_ = min(bytes_, ocupado(os.path.realpath(f"{base}/runtime/{ref}/active")))
                achados.append((onde, ref, nome or peca, ramo, bytes_))
    return achados


class NadaApagado(Falha):
    """A limpeza parou antes de apagar qualquer coisa, em geral porque a autorização não veio."""


def tirar_flatpaks(itens_):
    """Remove só as peças que estavam na revisão e que continuam sem uso."""
    ainda = {(onde, ref) for onde, ref, *_ in flatpaks_sem_uso(levantar=True)}
    querem = [i.dados for i in itens_]
    if set(querem) - ainda:
        raise Falha("Algumas peças do Flatpak voltaram a ser usadas desde a revisão. Tente de novo.")
    for onde in ("system", "user"):
        if refs := [ref for o, ref in querem if o == onde]:
            r = rodar(["flatpak", "uninstall", "-y", "--noninteractive", f"--{onde}", *(f"runtime/{ref}" for ref in refs)], tempo=None)
            if r.returncode != 0 and re.search(r"not allowed|dismissed|cancell?ed", r.stderr, re.I):
                raise NadaApagado("O sistema não autorizou tirar as Peças do Flatpak sem uso. Para limpar o resto, desmarque essa opção.")
            if r.returncode != 0:
                raise Falha("O Flatpak não conseguiu tirar as peças sem uso. " + resumo_erro(r))


def quebrado(d):
    """Só afirma que está quebrado quando o programa não existe mesmo."""
    if d.get("Type") != "Application" or not d.get("Exec"):
        return False
    try:
        partes = shlex.split(d["Exec"])
    except ValueError:
        return False
    while partes and (os.path.basename(partes[0]) == "env" or re.match(r"[A-Za-z_]\w*=", partes[0])):
        partes.pop(0)
    if not partes or partes[0].startswith("-"):
        return False
    programa = partes[0]
    if programa.startswith(("/media/", "/mnt/", "/run/media/")):
        return False  # pode estar em um disco desconectado
    if programa.startswith("/"):
        return not os.path.exists(programa)
    caminhos = [os.environ.get("PATH", ""), casa(".local/bin"), casa("bin"), "/usr/local/bin:/usr/bin:/bin:/usr/games:/snap/bin"]
    return "/" not in programa and shutil.which(programa, path=":".join(caminhos)) is None


def documentos_recentes(arquivo):
    """Nome e pasta de cada documento da lista de recentes."""
    try:
        marcas = ET.parse(arquivo).getroot().iter("bookmark")
    except (OSError, ET.ParseError):
        return []
    achados = []
    for m in marcas:
        caminho = unquote(m.get("href", "")).removeprefix("file://")
        achados.append((os.path.basename(caminho.rstrip("/")) or caminho, curto(os.path.dirname(caminho))))
    return achados


@dataclass
class Item:
    nome: str
    detalhe: str
    tamanho: int
    caminhos: list = field(default_factory=list)

    onde: str = ""  # quando não é o próprio caminho
    dados: tuple = ()

    @property
    def local(self):
        return self.onde or (curto(self.caminhos[0]) if self.caminhos else "")


def curto(caminho):
    inicio = casa()
    return "~" + caminho[len(inicio):] if caminho.startswith(inicio + os.sep) or caminho == inicio else caminho


def dia(caminho):
    try:
        return time.strftime("%d/%m/%Y", time.localtime(os.lstat(caminho).st_mtime))
    except OSError:
        return ""


def origem_na_lixeira(info):
    """Caminho original de um arquivo da lixeira."""
    try:
        with open(info, encoding="utf-8", errors="replace") as arq:
            for linha in arq:
                if linha.startswith("Path="):
                    return unquote(linha[5:].rstrip("\n"))
    except OSError:
        pass
    return ""


# ---------- lixeira de outros discos ----------

def montagens(montados="/proc/self/mounts"):
    """Origem, pasta e indicação de somente leitura, inclusive para montagens de rede."""
    achados = []
    try:
        with open(montados, encoding="utf-8", errors="replace") as arq:
            linhas = arq.read().splitlines()
    except OSError:
        return []
    for linha in linhas:
        c = linha.split(" ")
        if len(c) < 4:
            continue
        ponto = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), c[1])  # espaços vêm como \040
        achados.append((c[0], ponto, "ro" in c[3].split(",")))
    return achados


def disco_local(origem, ponto):
    return ponto.startswith(("/media/", "/run/media/", "/mnt/")) and origem.startswith("/dev/") and origem != "/dev/fuse"


def discos_externos(montados="/proc/self/mounts"):
    """A lixeira só pode usar discos que aceitam escrita."""
    return sorted({p for origem, p, leitura in montagens(montados) if disco_local(origem, p) and not leitura})


def lixeiras_externas():
    """[(pasta da lixeira, raiz do disco)]. Só as da própria pessoa."""
    eu, achadas = os.getuid(), []
    for topo in discos_externos():
        for base in (f"{topo}/.Trash-{eu}", f"{topo}/.Trash/{eu}"):
            if os.path.isdir(base) and not os.path.islink(base) and not os.path.islink(os.path.dirname(base)):
                achadas.append((base, topo))
    return achadas


def itens_da_lixeira(base, topo=""):
    achados, usados = [], set()
    for c in dentro(os.path.join(base, "files")):
        info = os.path.join(base, "info", os.path.basename(c) + ".trashinfo")
        usados.add(info)
        origem = origem_na_lixeira(info)
        if origem and not origem.startswith("/"):
            origem = os.path.join(topo, origem)  # em outro disco, o caminho é relativo a ele
        achados.append(Item(os.path.basename(origem) or os.path.basename(c),
                            f"Estava em {curto(os.path.dirname(origem))}" if origem else "Origem desconhecida",
                            ocupado(c), [c, info]))
    soltos = [c for sub in ("info", "expunged") for c in dentro(os.path.join(base, sub)) if c not in usados]
    if soltos:
        achados.append(Item("Restos da lixeira", "Anotações de arquivos que já não existem", sum(map(ocupado, soltos)), soltos,
                            curto(base)))
    return achados


# ---------- recentes guardados dentro de cada programa ----------

def _tirar_vlc(texto):
    """Esvazia só a parte [RecentsMRL] das preferências do VLC."""
    return re.sub(r"(?ms)^\[RecentsMRL\]\n.*?(?=^\[|\Z)", "", texto)


def _tirar_libreoffice(texto):
    return re.sub(r'(?s)<item oor:path="/org\.openoffice\.Office\.Histories/(?:(?!</item>).)*</item>\n?', "", texto)


# (programa, nomes do processo, função, arquivos)
EDITAVEIS = [
    ("VLC", ("vlc",), _tirar_vlc, (".config/vlc/vlc-qt-interface.conf", ".var/app/org.videolan.VLC/config/vlc/vlc-qt-interface.conf",
                                   "snap/vlc/current/.config/vlc/vlc-qt-interface.conf")),
    ("LibreOffice", ("soffice.bin",), _tirar_libreoffice, (".config/libreoffice/*/user/registrymodifications.xcu",
                                                           ".var/app/org.libreoffice.LibreOffice/config/libreoffice/*/user/registrymodifications.xcu",
                                                           "snap/libreoffice/current/.config/libreoffice/*/user/registrymodifications.xcu")),
]
APAGAVEIS = [
    ("mpv", "Onde parou cada vídeo", (".local/state/mpv/watch_later/*", ".config/mpv/watch_later/*", ".var/app/io.mpv.Mpv/config/mpv/watch_later/*",
                                      ".var/app/io.github.celluloid_player.Celluloid/config/celluloid/watch_later/*")),
    ("Editor de Texto", "Só a lista. Os textos ficam", (".local/share/gnome-text-editor/recently-used.xbel",
                                                        ".var/app/org.gnome.TextEditor/data/gnome-text-editor/recently-used.xbel")),
]


def _ler(caminho):
    with open(caminho, encoding="utf-8", newline="") as arq:
        return arq.read()


def itens_dos_programas():
    achados = []
    for nome, _, tirar, padroes in EDITAVEIS:
        for c in (c for p in padroes for c in glob.glob(casa(p))):
            try:
                texto = _ler(c)
            except (OSError, UnicodeError):
                continue
            if sobra := len(texto.encode()) - len(tirar(texto).encode()):
                achados.append(Item(nome, "Só a lista de recentes. O resto das preferências fica", sobra, [c], dados=("editar", nome)))
    for nome, detalhe, padroes in APAGAVEIS:
        if cs := [c for p in padroes for c in glob.glob(casa(p)) if os.path.isfile(c)]:
            achados.append(Item(nome, detalhe, sum(map(ocupado, cs)), cs, curto(os.path.dirname(cs[0]) if len(cs) > 1 else cs[0])))
    return achados


def rodando(nomes, raiz="/proc"):
    alvos_cf = {n.casefold() for n in nomes}
    alvos_comm = alvos_cf | {n[:15] for n in alvos_cf if len(n) > 15}
    alvos_comm_14 = {n[:14] for n in alvos_cf if len(n) >= 14}
    checar_py = alvos_cf & {"lutris", "bottles"}
    for pid in filter(str.isdigit, os.listdir(raiz)):
        try:
            with open(f"{raiz}/{pid}/comm", encoding="utf-8", errors="replace") as arq:
                comm_bruto = arq.read().strip()
            comm = processos.nome_do_processo(comm_bruto).casefold()
            if comm in alvos_comm or (comm_bruto.startswith(".") and len(comm_bruto) == 15 and comm in alvos_comm_14):
                return True
            if checar_py and comm.startswith("python"):
                with open(f"{raiz}/{pid}/cmdline", "rb") as arq:
                    args = [a.decode("utf-8", errors="ignore") for a in arq.read(4096).split(b"\x00") if a]
                idx = 1
                while idx < len(args):
                    arg = args[idx]
                    if arg in ("-c", "-") or arg.startswith("-c"):
                        break
                    if arg == "-m":
                        if idx + 1 < len(args):
                            mod = args[idx + 1].split(".", 1)[0].casefold()
                            if mod in checar_py:
                                return True
                        break
                    if arg.startswith("-m"):
                        mod = arg[2:].split(".", 1)[0].casefold()
                        if mod in checar_py:
                            return True
                        break
                    if arg in ("-W", "-X", "--check-hash-based-pycs"):
                        idx += 2
                        continue
                    if arg.startswith("--check-hash-based-pycs="):
                        idx += 1
                        continue
                    if arg.startswith("-"):
                        idx += 1
                        continue
                    base = processos.sem_embrulho(os.path.basename(arg)).removesuffix(".py").casefold()
                    if base in checar_py:
                        return True
                    break
        except OSError:
            continue
    return False


def editar(nome, caminho):
    """Tira os recentes de dentro das preferências do programa. Aberto, ele gravaria tudo de volta."""
    _, executaveis, tirar, _ = next(e for e in EDITAVEIS if e[0] == nome)
    if rodando(executaveis) or os.path.islink(caminho):
        return False
    novo = caminho + ".faxina"
    try:
        texto = tirar(_ler(caminho))
        with open(novo, "w", encoding="utf-8", newline="") as arq:
            arq.write(texto)
        shutil.copymode(caminho, novo)
        os.replace(novo, caminho)
    except (OSError, UnicodeError):
        apagar(novo)
        return False
    return True


HISTORICOS = [(".bash_history", "Terminal (bash)"), (".zsh_history", "Terminal (zsh)"), (".local/share/fish/fish_history", "Terminal (fish)"),
              (".python_history", "Python"), (".node_repl_history", "Node"), (".sqlite_history", "SQLite"), (".lesshst", "Buscas no less")]


def itens(cat):
    """O que será apagado, item por item, do maior para o menor."""
    achados = []
    if cat == "sobras":
        achados = [Item(n, f"Versão {v}", t) for n, (v, t) in sobras().items()]
    elif cat == "jogos_cache":
        from . import jogos
        achados = jogos.itens_cache()
    elif cat == "jogos_dados":
        from . import jogos
        achados = jogos.itens_prefixos_orfaos()
    elif cat == "snaps":
        for nome, versao, rev in snaps_antigos():
            c = f"/var/lib/snapd/snaps/{nome}_{rev}.snap"
            achados.append(Item(nome, f"Versão {versao}, revisão {rev}", ocupado(c), onde=c, dados=(nome, rev)))
    elif cat == "flatpaks":
        achados = [Item(nome, f"Versão {ramo}", bytes_, onde=ref.split("/")[0], dados=(onde, ref)) for onde, ref, nome, ramo, bytes_ in flatpaks_sem_uso()]
    elif cat == "recentes":
        lista = os.path.join(pasta_dados(), "recently-used.xbel")
        docs = documentos_recentes(lista)
        if docs:
            achados = [Item("Lista de documentos recentes", "Só a lista é apagada", ocupado(lista), [lista])]
            achados += [Item(n, "Sai da lista, o arquivo continua", 0, onde=p) for n, p in docs]
    elif cat == "atalhos":
        for c in glob.glob(os.path.join(pasta_dados(), "applications", "*.desktop")):
            d = ler_desktop(c)
            if quebrado(d) and not nix.da_loja(c):
                achados.append(Item(d.get("Name") or os.path.basename(c), "Abria: " + d["Exec"], ocupado(c), [c]))
    elif cat == "lixeira":
        achados = itens_da_lixeira(pasta_lixeira())
    elif cat == "externa":
        achados = [i for base, topo in lixeiras_externas() for i in itens_da_lixeira(base, topo)]
    elif cat == "programas":
        achados = itens_dos_programas()
    elif cat == "terminal":
        achados = [Item(nome, "Terminais abertos podem gravar de novo ao fechar" if "Terminal" in nome else "", ocupado(casa(c)), [casa(c)])
                   for c, nome in HISTORICOS if os.path.isfile(casa(c)) and os.path.getsize(casa(c))]
    else:
        for c in alvos(cat):
            nome, detalhe = os.path.relpath(c, pasta_cache()) if cat == "cache" else os.path.basename(c), ""
            if cat == "pacotes":
                if partes := arch.partes_do_arquivo(c):
                    nome, detalhe = partes[0], f"Versão {partes[1]}"
                elif nome.endswith(".rpm"):
                    base = re.sub(r"\.(?:x86_64|i686|i386|noarch|aarch64|armv7hl|ppc64le|s390x|riscv64|src)$", "", nome.removesuffix(".rpm"))
                    partes = base.rsplit("-", 2)
                    nome, detalhe = partes[0], f"Versão {'-'.join(partes[1:])}" if len(partes) == 3 else detalhe
                else:
                    partes = unquote(nome).removesuffix(".deb").split("_")
                    nome, detalhe = partes[0], f"Versão {partes[1]}" if len(partes) > 1 else detalhe
            elif cat in ("falhas", "registros"):
                detalhe = f"De {dia(c)}"
            achados.append(Item(nome, detalhe, ocupado(c), [c]))
        if cat == "cache":
            from . import jogos
            for pasta in glob.glob(casa(".var/app/*/cache")):
                # tmp está em uso enquanto o aplicativo está aberto; caches de launchers ficam em jogos_cache.
                partes = [
                    c for c in dentro(pasta)
                    if mantivel(c)
                    and os.path.basename(c) not in ("tmp", *MODELOS)
                    and not jogos.e_cache_jogo_flatpak(c)
                ]
                if partes:
                    achados.append(Item(pasta.split(os.sep)[-2], "Cache do Flatpak", sum(map(ocupado, partes)), partes, curto(pasta)))
    pastas = [*sempre_protegidas(), *config.protegidas(), *(cache_em_uso() if cat == "cache" else ())]
    if cat not in RAIZ:
        achados = [i for i in achados if not any(e_protegido(c, pastas) for c in i.caminhos)]
    return sorted(achados, key=lambda i: (-i.tamanho, i.nome.casefold()))


def tem_montagem(pasta, montados="/proc/self/mounts"):
    """Um pendrive ou uma nuvem montada dentro da pasta seria esvaziada junto com ela."""
    real = os.path.normpath(os.path.realpath(pasta)).rstrip("/") or "/"
    try:
        with open(montados, encoding="utf-8", errors="replace") as arq:
            pontos = []
            for linha in arq:
                partes = linha.split()
                if len(partes) >= 3 and partes[1].startswith("/"):
                    p = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), partes[1])
                    pontos.append(os.path.normpath(p).rstrip("/") or "/")
    except OSError:
        return True
    return any(p == real or real == "/" or p.startswith(real + os.sep) for p in pontos)


def _destravar(topo):
    """Pastas somente leitura, como as do Go, só saem depois de liberadas. Nada fora de `topo` muda."""
    def liberar(_funcao, caminho, _erro):
        for p in (os.path.dirname(caminho), caminho):
            if (p == topo or p.startswith(topo + os.sep)) and os.path.isdir(p) and not os.path.islink(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    return liberar


def _apagar_arvore_fd(dir_fd, dev_raiz):
    """Remove recursivamente via dir_fd usando pilha explícita (sem RecursionError)."""
    pilha = [(dir_fd, False, None, None, None)]
    try:
        while pilha:
            fd, fechar, pai_fd, nome_dir, nomes = pilha[-1]
            if nomes is None:
                try:
                    os.chmod(fd, 0o700)
                except OSError:
                    pass
                pilha[-1] = (fd, fechar, pai_fd, nome_dir, os.listdir(fd))
                continue
            if not nomes:
                pilha.pop()
                if fechar:
                    os.close(fd)
                if pai_fd is not None and nome_dir is not None:
                    try:
                        os.rmdir(nome_dir, dir_fd=pai_fd)
                    except FileNotFoundError:
                        pass
                continue
            nome = nomes.pop()
            try:
                st = os.lstat(nome, dir_fd=fd)
                if stat.S_ISDIR(st.st_mode):
                    if st.st_dev != dev_raiz:
                        raise OSError("ponto de montagem interno")
                    sub_fd = os.open(nome, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    pilha.append((sub_fd, True, fd, nome, None))
                else:
                    os.unlink(nome, dir_fd=fd)
            except FileNotFoundError:
                continue
    finally:
        for fd, fechar, _, _, _ in pilha:
            if fechar:
                try:
                    os.close(fd)
                except OSError:
                    pass


def _apagar_jogo_cache(caminho, raiz):
    """Apaga item de jogos_cache ancorado por `dir_fd` a partir de `raiz`, sem seguir symlinks (anti-TOCTOU)."""
    if tem_montagem(caminho):
        return False
    raiz_abs = os.path.abspath(raiz)
    alvo_abs = os.path.abspath(caminho)
    try:
        rel = os.path.relpath(alvo_abs, raiz_abs)
    except ValueError:
        return False
    if rel in (".", "..") or rel.startswith(".." + os.sep):
        return False
    partes = [p for p in rel.split(os.sep) if p and p != "."]
    if not partes or ".." in partes:
        return False
    flags_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fds = []
    try:
        home_abs = os.path.abspath(casa())
        if raiz_abs != home_abs and os.path.realpath(raiz_abs) != os.path.realpath(home_abs):
            if os.path.realpath(raiz_abs) != os.path.normpath(raiz_abs):
                return False
        cur_fd = os.open(raiz_abs, os.O_RDONLY | os.O_DIRECTORY)
        fds.append(cur_fd)
        for parte in partes[:-1]:
            cur_fd = os.open(parte, flags_dir, dir_fd=cur_fd)
            fds.append(cur_fd)
        pai_fd = cur_fd
        alvo_nome = partes[-1]
        st = os.lstat(alvo_nome, dir_fd=pai_fd)
        if stat.S_ISLNK(st.st_mode):
            return False
        if stat.S_ISDIR(st.st_mode):
            pai_dev = os.fstat(pai_fd).st_dev
            alvo_fd = os.open(alvo_nome, flags_dir, dir_fd=pai_fd)
            fds.append(alvo_fd)
            alvo_dev = os.fstat(alvo_fd).st_dev
            if alvo_dev != pai_dev:
                return False
            _apagar_arvore_fd(alvo_fd, alvo_dev)
            os.close(alvo_fd)
            fds.pop()
            os.rmdir(alvo_nome, dir_fd=pai_fd)
        else:
            os.unlink(alvo_nome, dir_fd=pai_fd)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
    finally:
        for fd in reversed(fds):
            try:
                os.close(fd)
            except OSError:
                pass


def apagar(caminho):
    """Apaga um item sem seguir links. Devolve False se sobrou algo."""
    caminho = caminho.rstrip("/") or "/"
    if os.path.islink(caminho):
        try:
            os.unlink(caminho)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return not os.path.lexists(caminho)
    try:
        if os.path.isdir(caminho) and not os.path.islink(caminho):
            if tem_montagem(caminho):
                return False
            shutil.rmtree(caminho, onexc=_destravar(caminho))
            if os.path.lexists(caminho):
                shutil.rmtree(caminho, ignore_errors=True)
        else:
            os.unlink(caminho)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return not os.path.lexists(caminho)


def medir():
    return {c.id: sum(i.tamanho for i in itens(c.id)) for c in categorias()}


def comando_raiz(ids, snaps=()):
    """Junta o que precisa de senha em um pedido só."""
    fedora = fontes.base_fedora() and not fontes.base_debian()
    tabela = {**COMANDOS_RAIZ, **(COMANDOS_RAIZ_ARCH if fontes.base_arch() else COMANDOS_RAIZ_FEDORA if fedora else {})}
    if fontes.base_nixos():
        tabela = COMANDOS_RAIZ_NIXOS
    partes = [tabela[i] for i in COMANDOS_RAIZ if i in ids and i in tabela]
    argumentos = [x for par in snaps for x in par] if "snaps" in ids else []
    preparo = "trap '' PIPE; r=0; " if fedora or fontes.base_arch() or fontes.base_nixos() else "trap '' PIPE; export DEBIAN_FRONTEND=noninteractive; r=0; "
    return ["pkexec", "/bin/sh", "-c", preparo + "; ".join(partes) + "; exit $r", "faxina", *argumentos] if partes else []


def o_que_saiu(grupos, tamanhos):
    """(bytes, nomes) das categorias que diminuíram, pela medida nova. Conta só o que saiu mesmo."""
    saiu = [(c.nome, max(0, sum(i.tamanho for i in itens) - tamanhos[c.id])) for c, itens in grupos]
    return sum(n for _, n in saiu), [nome for nome, n in saiu if n]


def limpar(escolhidos):
    """Recebe {categoria: itens mostrados na revisão}. Devolve quantos não puderam ser apagados."""
    pastas = [*sempre_protegidas(), *config.protegidas()]
    if "sobras" in escolhidos and set(sobras(levantar=True)) - {i.nome for i in escolhidos["sobras"]}:
        raise NadaApagado("A lista de pacotes mudou desde a revisão. Tente de novo.")
    if "pacotes" in escolhidos and fontes.base_arch():
        vistos = {c for item in escolhidos["pacotes"] for c in item.caminhos}
        if not vistos or vistos != set(arch.baixados_velhos()):
            raise NadaApagado("A lista de pacotes baixados mudou ou não pôde ser conferida. Tente de novo.")
    # A senha vem primeiro: se ela não vier, nada é apagado.
    falha = ""
    comando = comando_raiz(set(escolhidos), [i.dados for i in escolhidos.get("snaps", [])])
    if comando:
        r = rodar(comando, tempo=None)
        if r.returncode == 126:
            raise Cancelado()
        if r.returncode == 127:  # é sempre do pkexec, antes de rodar: o roteiro só sai com 0 ou 1
            raise NadaApagado(resumo_erro(r) + " Nada foi apagado.")
        if r.returncode != 0:
            falha = resumo_erro(r)  # o resto da limpeza não depende disto
    if escolhidos.get("cache"):
        pastas += cache_em_uso()  # pode ter mudado desde a revisão
    restaram = 0
    if escolhidos.get("flatpaks"):
        try:
            tirar_flatpaks(escolhidos["flatpaks"])
        except NadaApagado as e:
            if not comando:
                raise NadaApagado(f"{e} Nada foi apagado.") from e
            raise Falha(f"{falha} {e} O resto ficou como estava.".strip()) from e
        except Falha as e:
            falha = f"{falha} {e}".strip()
    for cat in CATEGORIAS:
        if not cat.raiz and cat.id != "flatpaks":
            # Só o que a pessoa viu: o que chegou depois à lixeira fica.
            orfaos_atuais = None
            if cat.id == "jogos_dados" and escolhidos.get("jogos_dados"):
                from . import jogos
                orfaos_atuais = {p for it in jogos.itens_prefixos_orfaos() for p in it.caminhos}
            for item in escolhidos.get(cat.id, []):
                if item.dados[:1] == ("editar",):
                    restaram += e_protegido(item.caminhos[0], pastas) or not editar(item.dados[1], item.caminhos[0])
                    continue
                if item.dados[:1] == ("processos",) and rodando(item.dados[1]):
                    restaram += 1
                    continue
                if cat.id == "jogos_dados":
                    from . import jogos
                    if rodando(("steam", "steamwebhelper", "wineserver", "gamescope", "reaper")):
                        restaram += 1
                        continue
                    falhou_item = False
                    for c in item.caminhos:
                        if c not in (orfaos_atuais or set()) or not jogos.prefixo_orfao_seguro(c, pastas):
                            falhou_item = True
                            continue
                        r = rodar(["gio", "trash", "--", c], tempo=600)
                        if r.returncode != 0 or os.path.lexists(c):
                            falhou_item = True
                    restaram += int(falhou_item)
                    continue
                if cat.id == "jogos_cache":
                    from . import jogos

                    def _apagar_um_jogo_cache(c):
                        if e_protegido(c, pastas):
                            return False
                        raiz_c = jogos._raiz_cache_permitida(c)
                        if raiz_c is None or not jogos.cache_seguro_para_apagar(c):
                            return False
                        return _apagar_jogo_cache(c, raiz_c)
                    saiu = [_apagar_um_jogo_cache(c) for c in item.caminhos]
                    restaram += not all(saiu)
                    continue
                saiu = (not e_protegido(c, pastas) and apagar(c) for c in item.caminhos)
                # Na lixeira, a anotação de onde o arquivo estava só sai se ele saiu.
                restaram += not all(saiu if cat.id in ("lixeira", "externa") and item.nome != "Restos da lixeira" else list(saiu))
    if falha:
        raise Falha("Os itens do sistema não foram todos limpos. " + falha)
    return restaram
