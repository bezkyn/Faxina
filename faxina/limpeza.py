# SPDX-License-Identifier: MIT
"""Mede e apaga arquivos que o sistema ou os aplicativos recriam. Não depende do GTK."""

import glob
import os
import platform
import re
import shlex
import shutil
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


GRUPOS = ("Arquivos", "Sistema", "Rastros")
CATEGORIAS = [
    Categoria("lixeira", "ph-trash-symbolic", "Lixeira", "Arquivos que você já apagou", True, False, "Arquivos"),
    Categoria("externa", "ph-usb-symbolic", "Lixeira de pendrives e HDs externos",
              "O que você apagou neles e continua ocupando espaço", False, False, "Arquivos"),
    Categoria("miniaturas", "ph-image-symbolic", "Miniaturas", "Recriadas ao abrir as pastas de novo", True, False, "Arquivos"),
    Categoria("cache", "ph-stack-symbolic", "Cache de aplicativos",
              "Inclui os Flatpaks. Alguns apps podem abrir mais devagar na primeira vez", False, False, "Arquivos"),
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


def pasta_cache():
    return os.environ.get("XDG_CACHE_HOME") or casa(".cache")


def pasta_dados():
    return os.environ.get("XDG_DATA_HOME") or casa(".local", "share")


def pasta_lixeira():
    return os.path.join(pasta_dados(), "Trash")


def ocupado(caminho):
    """Espaço em disco de um arquivo ou pasta, sem seguir links nem descer em montagens remotas."""
    montagens = _ler_montagens_ou_none()
    if montagens is None or _e_remoto_em(caminho, montagens):
        return 0
    try:
        total = os.lstat(caminho).st_blocks * 512
    except OSError:
        return 0
    if os.path.isdir(caminho) and not os.path.islink(caminho):
        for pasta, subpastas, arquivos in os.walk(caminho):
            subpastas[:] = [s for s in subpastas if not _e_remoto_em(os.path.join(pasta, s), montagens)]
            arquivos = [a for a in arquivos if not _e_remoto_em(os.path.join(pasta, a), montagens)]
            for nome in subpastas + arquivos:
                try:
                    total += os.lstat(os.path.join(pasta, nome)).st_blocks * 512
                except OSError:
                    pass
    return total


def dentro(pasta):
    try:
        return [os.path.join(pasta, n) for n in os.listdir(pasta)]
    except OSError:
        return []


def alvos(cat):
    """Caminhos que a categoria inclui."""
    if cat == "lixeira":
        montagens = _ler_montagens_ou_none()
        if montagens is None:
            return []
        raiz = pasta_lixeira()
        if _e_remoto_em(raiz, montagens):
            return []
        achados = []
        remotos_files = set()
        files_dir = os.path.join(raiz, "files")
        if _e_remoto_em(files_dir, montagens):
            return []
        for c in dentro(files_dir):
            if _e_remoto_em(c, montagens) or (os.path.isdir(c) and not os.path.islink(c) and _tem_montagem_em(c, montagens)):
                remotos_files.add(os.path.basename(c))
                continue
            achados.append(c)
        for sub in ("info", "expunged"):
            sub_dir = os.path.join(raiz, sub)
            if _e_remoto_em(sub_dir, montagens):
                continue
            for c in dentro(sub_dir):
                if _e_remoto_em(c, montagens):
                    continue
                if sub == "info" and os.path.basename(c).removesuffix(".trashinfo") in remotos_files:
                    continue
                achados.append(c)
        return achados
    if cat == "pacotes":
        if fontes.base_arch():
            return arch.baixados_velhos()
        if fontes.base_fedora() and not fontes.base_debian():
            return glob.glob("/var/cache/libdnf5/*/packages/*.rpm")
        return glob.glob("/var/cache/apt/archives/*.deb") + glob.glob("/var/cache/apt/archives/partial/*.deb")
    if cat == "miniaturas":
        montagens = _ler_montagens_ou_none()
        if montagens is None:
            return []
        thumbs = os.path.join(pasta_cache(), "thumbnails")
        if _e_remoto_em(thumbs, montagens):
            return []
        return [c for c in dentro(thumbs)
                if not _e_remoto_em(c, montagens) and not (os.path.isdir(c) and not os.path.islink(c) and _tem_montagem_em(c, montagens))]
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
        montagens = _ler_montagens_ou_none()
        if montagens is None:
            return []
        base = pasta_cache()
        if _e_remoto_em(base, montagens):
            return []
        return [c for c in dentro(base) if mantivel(c, montagens)]
    raise ValueError(cat)


def mantivel(caminho, montagens=None):
    if os.path.basename(caminho).startswith(CACHE_MANTIDO):
        return False
    if montagens is None:
        return not e_remoto(caminho) and not os.path.ismount(caminho) and not tem_montagem(caminho)
    return (not _e_remoto_em(caminho, montagens)
            and not os.path.ismount(caminho)
            and not (os.path.isdir(caminho) and not os.path.islink(caminho) and _tem_montagem_em(caminho, montagens)))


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
    montagens = _ler_montagens_ou_none()
    if montagens is None:
        return {}
    base = pasta_cache()
    if _e_remoto_em(base, montagens):
        return {}
    bases = {os.path.abspath(base), os.path.realpath(base)}
    achadas = {}

    def anotar(caminho, quem):
        if _e_remoto_em(caminho, montagens):
            return
        for b in bases:
            if caminho.startswith(b + os.sep):
                achadas.setdefault(os.path.join(base, os.path.relpath(caminho, b).split(os.sep)[0]), quem)

    pastas = [p for a in APONTAM for p in glob.glob(casa(a) if a else casa())]
    pastas += [*espaco.pastas_do_usuario({"DESKTOP": "Área de trabalho"}).values(), "/usr/local/bin"]
    for pasta in dict.fromkeys(pastas):
        if _e_remoto_em(pasta, montagens):
            continue
        for c in dentro(pasta):
            if _e_remoto_em(c, montagens):
                continue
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
    return {c: quem for c, quem in achadas.items() if not _e_remoto_em(c, montagens) and os.path.lexists(c)}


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
        with open(montados, encoding="utf-8", errors="surrogateescape") as arq:
            linhas = list(arq)
    except OSError:
        return []
    for linha in linhas:
        limpa = linha.strip(" \t\r\n")
        if not limpa or limpa.startswith("#"):
            continue
        c = re.split(r"[ \t]+", limpa)
        if len(c) < 4:
            continue
        ponto = _desescapar_octal(c[1])  # espaços vêm como \040
        tipo = _desescapar_octal(c[2]).casefold()
        if "\x00" in ponto or "\x00" in tipo or not ponto.startswith("/") or ".." in ponto.split("/"):
            continue
        ponto = _normalizar_ponto(ponto)
        achados.append((c[0], ponto, "ro" in c[3].split(",")))
    return achados


def disco_local(origem, ponto):
    return ponto.startswith(("/media/", "/run/media/", "/mnt/")) and origem.startswith("/dev/") and origem != "/dev/fuse"


def discos_externos(montados="/proc/self/mounts"):
    """A lixeira só pode usar discos locais que aceitam escrita."""
    m_remotos = _ler_montagens_ou_none(montados)
    if m_remotos is None:
        return []
    return sorted({
        p for origem, p, leitura in montagens(montados)
        if disco_local(origem, p) and not leitura and not _e_remoto_em(p, m_remotos)
    })


def lixeiras_externas():
    """[(pasta da lixeira, raiz do disco)]. Só as da própria pessoa."""
    eu, achadas = os.getuid(), []
    for topo in discos_externos():
        for base in (f"{topo}/.Trash-{eu}", f"{topo}/.Trash/{eu}"):
            if os.path.isdir(base) and not os.path.islink(base) and not os.path.islink(os.path.dirname(base)):
                achadas.append((base, topo))
    return achadas


def itens_da_lixeira(base, topo=""):
    montagens = _ler_montagens_ou_none()
    if montagens is None or _e_remoto_em(base, montagens):
        return []
    files_dir = os.path.join(base, "files")
    if _e_remoto_em(files_dir, montagens):
        return []
    achados, usados = [], set()
    for c in dentro(files_dir):
        if _e_remoto_em(c, montagens) or (os.path.isdir(c) and not os.path.islink(c) and _tem_montagem_em(c, montagens)):
            usados.add(os.path.join(base, "info", os.path.basename(c) + ".trashinfo"))
            continue
        info = os.path.join(base, "info", os.path.basename(c) + ".trashinfo")
        usados.add(info)
        if _e_remoto_em(info, montagens):
            continue
        origem = origem_na_lixeira(info)
        if origem and not origem.startswith("/"):
            origem = os.path.join(topo, origem)  # em outro disco, o caminho é relativo a ele
        achados.append(Item(os.path.basename(origem) or os.path.basename(c),
                            f"Estava em {curto(os.path.dirname(origem))}" if origem else "Origem desconhecida",
                            ocupado(c), [c, info]))
    soltos = []
    for sub in ("info", "expunged"):
        sub_dir = os.path.join(base, sub)
        if _e_remoto_em(sub_dir, montagens):
            continue
        soltos += [c for c in dentro(sub_dir) if c not in usados and not _e_remoto_em(c, montagens)]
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
    montagens = _ler_montagens_ou_none()
    if montagens is None:
        return []
    for nome, _, tirar, padroes in EDITAVEIS:
        for p in padroes:
            pai_g = casa(p.split("*", 1)[0].rstrip("/"))
            if "*" in p and _e_remoto_em(pai_g, montagens):
                continue
            for c in glob.glob(casa(p)):
                if _e_remoto_em(c, montagens):
                    continue
                try:
                    texto = _ler(c)
                except (OSError, UnicodeError):
                    continue
                if sobra := len(texto.encode()) - len(tirar(texto).encode()):
                    achados.append(Item(nome, "Só a lista de recentes. O resto das preferências fica", sobra, [c], dados=("editar", nome)))
    for nome, detalhe, padroes in APAGAVEIS:
        cs = []
        for p in padroes:
            pai_g = casa(p.split("*", 1)[0].rstrip("/"))
            if "*" in p and _e_remoto_em(pai_g, montagens):
                continue
            cs += [c for c in glob.glob(casa(p)) if not _e_remoto_em(c, montagens) and os.path.isfile(c)]
        if cs:
            achados.append(Item(nome, detalhe, sum(map(ocupado, cs)), cs, curto(os.path.dirname(cs[0]) if len(cs) > 1 else cs[0])))
    return achados


def rodando(nomes, raiz="/proc"):
    for pid in filter(str.isdigit, os.listdir(raiz)):
        try:
            with open(f"{raiz}/{pid}/comm", encoding="utf-8", errors="replace") as arq:
                if processos.nome_do_processo(arq.read().strip()) in nomes:
                    return True
        except OSError:
            continue
    return False


def editar(nome, caminho):
    """Tira os recentes de dentro das preferências do programa. Aberto, ele gravaria tudo de volta."""
    import tempfile
    _, executaveis, tirar, _ = next(e for e in EDITAVEIS if e[0] == nome)
    if rodando(executaveis) or os.path.islink(caminho) or e_remoto(caminho):
        return False
    novo = ""
    try:
        texto = tirar(_ler(caminho))
        fd, novo = tempfile.mkstemp(prefix=".faxina-", dir=os.path.dirname(caminho))
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as arq:
            arq.write(texto)
        shutil.copymode(caminho, novo)
        os.replace(novo, caminho)
    except (OSError, UnicodeError):
        if novo:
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
    elif cat == "snaps":
        for nome, versao, rev in snaps_antigos():
            c = f"/var/lib/snapd/snaps/{nome}_{rev}.snap"
            achados.append(Item(nome, f"Versão {versao}, revisão {rev}", ocupado(c), onde=c, dados=(nome, rev)))
    elif cat == "flatpaks":
        achados = [Item(nome, f"Versão {ramo}", bytes_, onde=ref.split("/")[0], dados=(onde, ref)) for onde, ref, nome, ramo, bytes_ in flatpaks_sem_uso()]
    elif cat == "recentes":
        lista = os.path.join(pasta_dados(), "recently-used.xbel")
        if not e_remoto(lista):
            docs = documentos_recentes(lista)
            if docs:
                achados = [Item("Lista de documentos recentes", "Só a lista é apagada", ocupado(lista), [lista])]
                achados += [Item(n, "Sai da lista, o arquivo continua", 0, onde=p) for n, p in docs]
    elif cat == "atalhos":
        montagens = _ler_montagens_ou_none()
        apps_dir = os.path.join(pasta_dados(), "applications")
        if montagens is not None and not _e_remoto_em(apps_dir, montagens):
            for c in glob.glob(os.path.join(apps_dir, "*.desktop")):
                if _e_remoto_em(c, montagens):
                    continue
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
        montagens = _ler_montagens_ou_none()
        if montagens is not None:
            achados = [Item(nome, "Terminais abertos podem gravar de novo ao fechar" if "Terminal" in nome else "", ocupado(casa(c)), [casa(c)])
                       for c, nome in HISTORICOS
                       if not _e_remoto_em(casa(c), montagens) and os.path.isfile(casa(c)) and os.path.getsize(casa(c))]
    else:
        for c in alvos(cat):
            nome, detalhe = os.path.basename(c), ""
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
            montagens = _ler_montagens_ou_none()
            var_app = casa(".var/app")
            if montagens is not None and not _e_remoto_em(var_app, montagens):
                for pasta in glob.glob(os.path.join(var_app, "*", "cache")):
                    if _e_remoto_em(pasta, montagens):
                        continue
                    # tmp está em uso enquanto o aplicativo está aberto.
                    partes = [c for c in dentro(pasta) if mantivel(c, montagens) and os.path.basename(c) not in ("tmp", *MODELOS)]
                    if partes:
                        achados.append(Item(pasta.split(os.sep)[-2], "Cache do Flatpak", sum(map(ocupado, partes)), partes, curto(pasta)))
    pastas = [*sempre_protegidas(), *config.protegidas(), *(cache_em_uso() if cat == "cache" else ())]
    if cat not in RAIZ:
        achados = [i for i in achados if not any(e_protegido(c, pastas) for c in i.caminhos)]
    return sorted(achados, key=lambda i: (-i.tamanho, i.nome.casefold()))


# Sistemas de arquivos remotos ou em nuvem que nunca devem ser varridos nem apagados.
REMOTOS = {
    "nfs", "nfs4", "cifs", "smb3", "smbfs", "ncpfs",
    "fuse.rclone", "fuse.sshfs", "sshfs", "fuse.s3fs", "fuse.davfs", "davfs", "davfs2",
    "fuse.gvfsd-fuse", "fuse.curlftpfs", "fuse.gcsfuse", "fuse.webdav", "fuse.onedrive",
    "fuse.kio-fuse", "9p", "ceph", "fuse.ceph", "glusterfs", "fuse.glusterfs",
    "fuse.google-drive-ocamlfuse", "fuse.dropbox",
}


class _Montagens(list):
    """Lista de montagens com cache preguiçoso invalidado em mutações para evitar O(N*M) realpath."""
    def __init__(self, itens):
        super().__init__(itens)
        self._invalidar()

    def _invalidar(self):
        self._resolvidas = None
        self._topo = None
        topo = self._topo_por_ponto()
        self._remotos_lex = tuple(_normalizar_ponto(p) for p, t, _ in self if _tipo_bloqueado(t.casefold(), _normalizar_ponto(p), topo))

    def _topo_por_ponto(self):
        if self._topo is None:
            topo = {}
            for p, t, _ in self:
                topo[_normalizar_ponto(p)] = t.casefold()
            self._topo = topo
        return self._topo

    def append(self, item):
        super().append(item)
        self._invalidar()

    def extend(self, itens):
        super().extend(itens)
        self._invalidar()

    def clear(self):
        super().clear()
        self._invalidar()

    def insert(self, idx, item):
        super().insert(idx, item)
        self._invalidar()

    def pop(self, idx=-1):
        v = super().pop(idx)
        self._invalidar()
        return v

    def __setitem__(self, idx, val):
        super().__setitem__(idx, val)
        self._invalidar()

    def __delitem__(self, idx):
        super().__delitem__(idx)
        self._invalidar()

    def __iadd__(self, itens):
        res = super().__iadd__(itens)
        self._invalidar()
        return res

    def __imul__(self, n):
        res = super().__imul__(n)
        self._invalidar()
        return res

    def reverse(self):
        super().reverse()
        self._invalidar()

    def sort(self, *args, **kwargs):
        super().sort(*args, **kwargs)
        self._invalidar()


def _desescapar_octal(texto):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), texto)


def _normalizar_caminho(caminho):
    p = os.path.normpath(os.path.abspath(caminho))
    return re.sub(r"^/+", "/", p).rstrip("/") or "/"


def _normalizar_ponto(ponto):
    if ".." in ponto.split("/"):
        p = re.sub(r"/+", "/", ponto).rstrip("/") or "/"
        return p
    p = os.path.normpath(ponto)
    return re.sub(r"^/+", "/", p).rstrip("/") or "/"


def _esta_sob_norm(caminho, base_norm):
    return caminho == base_norm or base_norm == "/" or caminho.startswith(base_norm + "/")


def _esta_sob(caminho, base):
    return _esta_sob_norm(caminho, _normalizar_ponto(base))


def _candidatos_ponto(ponto, tipo, remotos_lex=()):
    p = _normalizar_ponto(ponto)
    if p == "/":
        return ("/",)
    tem_dd = ".." in p.split("/")
    pai, nome = os.path.split(p)
    if not tem_dd and any(_esta_sob_norm(p, r) and p != r for r in remotos_lex):
        return (p,)
    if tem_dd:
        try:
            if tipo in REMOTOS:
                if nome != ".." and not (".." in pai.split("/")) and any(_esta_sob_norm(pai, r) for r in remotos_lex):
                    return (p,)
                real_dot = _normalizar_caminho(os.path.normpath(os.path.join(os.path.realpath(pai), nome)))
            else:
                real_dot = _normalizar_caminho(os.path.realpath(p))
            return (p,) if real_dot == p else (p, real_dot)
        except (OSError, ValueError):
            return (p,)
    try:
        if tipo in REMOTOS or tipo == "autofs":
            if any(_esta_sob_norm(pai, r) for r in remotos_lex):
                return (p,)
            real = _normalizar_ponto(os.path.join(os.path.realpath(pai), nome))
        else:
            real = _normalizar_ponto(os.path.realpath(p))
    except (OSError, ValueError):
        return (p,)
    return (p,) if real == p else (p, real)


def _resolvidas_de(montagens):
    if isinstance(montagens, _Montagens) and montagens._resolvidas is not None:
        return montagens._resolvidas
    norm = [(p, t, c) if isinstance(montagens, _Montagens) else (_normalizar_ponto(p), t.casefold(), c)
            for p, t, c in montagens]
    topo = _topo_de(montagens)
    remotos_set = set(montagens._remotos_lex) if isinstance(montagens, _Montagens) else {
        p for p, t, _ in norm if _tipo_bloqueado(t, p, topo)
    }
    por_indice = {}
    remotos_idx = sorted((i for i, (p, t, _) in enumerate(norm) if _tipo_bloqueado(t, p, topo)),
                         key=lambda i: norm[i][0].count("/"))
    for i in remotos_idx:
        p_norm, tipo_cf, _ = norm[i]
        cands = _candidatos_ponto(p_norm, tipo_cf, remotos_set)
        por_indice[i] = cands
        remotos_set.update(cands)
    remotos_tuple = tuple(remotos_set)
    resolvidas = []
    for i, (p_norm, tipo_cf, _) in enumerate(norm):
        cands = por_indice[i] if i in por_indice else _candidatos_ponto(p_norm, tipo_cf, remotos_tuple)
        resolvidas.append((p_norm, tipo_cf, cands))
    if isinstance(montagens, _Montagens):
        montagens._resolvidas = resolvidas
    return resolvidas


def _ler_montagens_ou_none(montados="/proc/self/mounts"):
    """Lista (ponto, tipo, origem) com escapes octais decodificados, ou None se a leitura falhar."""
    achadas = []
    try:
        with open(montados, encoding="utf-8", errors="surrogateescape") as arq:
            for linha in arq:
                linha = linha.strip(" \t\r\n")
                if not linha or linha.startswith("#"):
                    continue
                c = re.split(r"[ \t]+", linha)
                if len(c) < 3 or not c[1]:
                    continue
                ponto = _desescapar_octal(c[1])
                tipo = _desescapar_octal(c[2]).casefold()
                if "\x00" in ponto or "\x00" in tipo or not ponto.startswith("/"):
                    continue
                achadas.append((_normalizar_ponto(ponto), tipo, c[0]))
    except OSError:
        return None
    return _Montagens(achadas)


def ler_montagens(montados="/proc/self/mounts"):
    """Lista (ponto, tipo, origem) com escapes octais decodificados."""
    return _ler_montagens_ou_none(montados) or []


def _tipo_bloqueado(tipo_cf, p_norm, topo):
    """Remoto conhecido ou trigger autofs ocioso (sem fs montado por cima no mesmo ponto)."""
    return tipo_cf in REMOTOS or (tipo_cf == "autofs" and topo.get(p_norm) == "autofs")


def _topo_de(montagens):
    if isinstance(montagens, _Montagens):
        return montagens._topo_por_ponto()
    topo = {}
    for p, t, _ in montagens:
        topo[_normalizar_ponto(p)] = t.casefold()
    return topo


def _montagem_mais_proxima_em(caminho, montagens):
    """(ponto, tipo) mais específico que contém `caminho`. Checa lexical antes de realpath."""
    lex = _normalizar_caminho(caminho)
    eh_m = isinstance(montagens, _Montagens)
    topo = _topo_de(montagens)
    melhor_lex, melhor_lex_len = ("", ""), 0
    for ponto, tipo, _ in montagens:
        p_norm = ponto if eh_m else _normalizar_ponto(ponto)
        tipo_cf = tipo if eh_m else tipo.casefold()
        if _esta_sob_norm(lex, p_norm) and len(p_norm) >= melhor_lex_len:
            bloq = _tipo_bloqueado(tipo_cf, p_norm, topo)
            melhor_bloq = _tipo_bloqueado(melhor_lex[1], melhor_lex[0], topo)
            if len(p_norm) > melhor_lex_len or bloq or not melhor_bloq:
                melhor_lex, melhor_lex_len = (p_norm, tipo_cf), len(p_norm)
    if _tipo_bloqueado(melhor_lex[1], melhor_lex[0], topo):
        return melhor_lex
    try:
        real = _normalizar_caminho(os.path.realpath(caminho))
    except (OSError, ValueError):
        return melhor_lex
    melhor_real, melhor_real_len = ("", ""), 0
    for p_norm, tipo_cf, cands in _resolvidas_de(montagens):
        for cand in cands:
            if not _esta_sob_norm(real, cand):
                continue
            l_cand = len(cand)
            bloq = _tipo_bloqueado(tipo_cf, p_norm, topo)
            melhor_bloq = _tipo_bloqueado(melhor_real[1], melhor_real[0], topo)
            if l_cand > melhor_real_len:
                melhor_real, melhor_real_len = (p_norm, tipo_cf), l_cand
            elif l_cand == melhor_real_len and (bloq or not melhor_bloq):
                melhor_real = (p_norm, tipo_cf)
    if _tipo_bloqueado(melhor_real[1], melhor_real[0], topo):
        return melhor_real
    return melhor_real if melhor_real[1] else melhor_lex


def _montagem_mais_proxima(caminho, montados="/proc/self/mounts"):
    montagens = _ler_montagens_ou_none(montados)
    if montagens is None:
        return None
    return _montagem_mais_proxima_em(caminho, montagens)


def _e_remoto_em(caminho, montagens):
    ponto, tipo = _montagem_mais_proxima_em(caminho, montagens)
    return _tipo_bloqueado(tipo, ponto, _topo_de(montagens))


def _tem_montagem_em(pasta, montagens):
    lex = _normalizar_caminho(pasta)
    eh_m = isinstance(montagens, _Montagens)
    if any(_esta_sob_norm(p if eh_m else _normalizar_ponto(p), lex) for p, _, _ in montagens):
        return True
    try:
        real = _normalizar_caminho(os.path.realpath(pasta))
    except (OSError, ValueError):
        return False
    alvos_ = (lex,) if real == lex else (lex, real)
    for _, _, cands in _resolvidas_de(montagens):
        for cand in cands:
            if any(_esta_sob_norm(cand, a) for a in alvos_):
                return True
    return False


def tipo_do_sistema(caminho, montados="/proc/self/mounts"):
    """Sistema de arquivos do ponto de montagem mais próximo."""
    achado = _montagem_mais_proxima(caminho, montados)
    return "" if achado is None else achado[1]


def ponto_remoto(caminho, montados="/proc/self/mounts"):
    """Ponto de montagem remoto que contém `caminho`, ou string vazia."""
    montagens = _ler_montagens_ou_none(montados)
    if montagens is None:
        return ""
    ponto, tipo = _montagem_mais_proxima_em(caminho, montagens)
    return ponto if _tipo_bloqueado(tipo, ponto, _topo_de(montagens)) else ""


def e_remoto(caminho, montados="/proc/self/mounts"):
    """Verdadeiro quando `caminho` é ou está dentro de uma montagem remota/nuvem (ou falha ao ler montagens)."""
    montagens = _ler_montagens_ou_none(montados)
    if montagens is None:
        return True
    return _e_remoto_em(caminho, montagens)


def tem_montagem(pasta, montados="/proc/self/mounts"):
    """Um pendrive ou uma nuvem montada dentro da pasta seria esvaziada junto com ela."""
    montagens = _ler_montagens_ou_none(montados)
    if montagens is None:
        return True
    return _tem_montagem_em(pasta, montagens)


def _destravar(topo):
    """Pastas somente leitura, como as do Go, só saem depois de liberadas. Nada fora de `topo` muda."""
    topo_norm = os.path.normpath(topo)

    def liberar(_funcao, caminho, _erro):
        for p in (os.path.dirname(caminho), caminho):
            if (p == topo_norm or p.startswith(topo_norm + os.sep)) and os.path.isdir(p) and not os.path.islink(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    return liberar


def apagar(caminho):
    """Apaga um item sem seguir links nem mexer em montagens. Devolve False se sobrou algo."""
    caminho = caminho.rstrip("/") or "/"
    if caminho == "/":
        return False
    if os.path.islink(caminho):
        pai = os.path.dirname(os.path.abspath(caminho))
        if e_remoto(pai):
            return False
        try:
            os.unlink(caminho)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return not os.path.lexists(caminho)
    if e_remoto(caminho):
        return False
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
            for item in escolhidos.get(cat.id, []):
                if item.dados[:1] == ("editar",):
                    restaram += (e_remoto(item.caminhos[0])
                                 or e_protegido(item.caminhos[0], pastas)
                                 or not editar(item.dados[1], item.caminhos[0]))
                    continue
                saiu = (not e_protegido(c, pastas) and apagar(c) for c in item.caminhos)
                # Na lixeira, a anotação de onde o arquivo estava só sai se ele saiu.
                restaram += not all(saiu if cat.id in ("lixeira", "externa") and item.nome != "Restos da lixeira" else list(saiu))
    if falha:
        raise Falha("Os itens do sistema não foram todos limpos. " + falha)
    return restaram
