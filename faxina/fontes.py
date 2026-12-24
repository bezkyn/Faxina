# SPDX-License-Identifier: MIT
"""Encontra e remove aplicativos .deb, Flatpak, Snap e AppImage. Não depende do GTK."""

import collections
import functools
import gettext
import glob
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

DEB, FLATPAK, SNAP, APPIMAGE, LOCAL = "deb", "flatpak", "snap", "appimage", "local"

# Sem estes pacotes o sistema deixa de abrir a área de trabalho, conectar ou se atualizar.
PROTEGIDOS = {
    "apt", "dpkg", "systemd", "sudo", "pkexec", "polkitd", "dbus", "bash", "snapd",
    "gnome-shell", "gnome-session", "gnome-session-bin", "gnome-settings-daemon", "gnome-control-center",
    "gdm3", "lightdm", "mutter", "nautilus", "xorg", "xserver-xorg-core", "xwayland",
    "network-manager", "python3", "python3-gi", "libgtk-4-1", "libadwaita-1-0",
    # Outras áreas de trabalho da família: Mint, KDE, XFCE, MATE, LXQt e Budgie.
    "cinnamon", "cinnamon-session", "cinnamon-control-center", "cinnamon-settings-daemon", "muffin", "nemo", "mintsystem",
    "plasma-desktop", "plasma-workspace", "kwin-x11", "kwin-wayland", "systemsettings", "dolphin", "sddm", "polkit-kde-agent-1",
    "xfce4-session", "xfce4-panel", "xfce4-settings", "xfwm4", "xfdesktop4", "thunar",
    "mate-session-manager", "mate-panel", "mate-control-center", "mate-settings-daemon", "marco", "caja",
    "lxqt-session", "lxqt-panel", "pcmanfm-qt", "budgie-desktop", "budgie-core", "budgie-control-center",
}
# O que a pessoa perde ao remover cada ferramenta que vem com o sistema.
FERRAMENTAS = {
    "update-manager": "O sistema para de avisar quando há atualizações, inclusive as de segurança.",
    "mintupdate": "O sistema para de avisar quando há atualizações, inclusive as de segurança.",
    "gnome-software": "Some a loja de aplicativos deste computador.",
    "mintinstall": "Some a loja de aplicativos deste computador.",
    "plasma-discover": "Some a loja de aplicativos deste computador.",
    "gnome-terminal": "Some o terminal. Se for o único, fica difícil consertar o computador se algo der errado.",
    "konsole": "Some o terminal. Se for o único, fica difícil consertar o computador se algo der errado.",
    "xfce4-terminal": "Some o terminal. Se for o único, fica difícil consertar o computador se algo der errado.",
    "mate-terminal": "Some o terminal. Se for o único, fica difícil consertar o computador se algo der errado.",
    "software-properties-gtk": "Some a janela que escolhe de onde vêm os programas e instala drivers, como o da placa de vídeo.",
    "network-manager-gnome": "Somem as configurações avançadas de rede e, em alguns sistemas, o ícone do Wi-Fi.",
    "yelp": "O botão Ajuda dos programas para de abrir.",
    "gnome-startup-applications": "Some a janela que escolhe o que abre junto com o computador. A tela Inicialização do Faxina continua.",
    "gnome-disk-utility": "Some o programa que formata pendrives e mostra a saúde dos discos.",
    "gnome-system-monitor": "Some o programa que mostra o que está pesando e fecha o que travou.",
    "gnome-logs": "Some a janela que ajuda a descobrir por que algo deu errado.",
    "gnome-power-manager": "Somem os gráficos da bateria. A bateria continua funcionando igual.",
    "gnome-language-selector": "Some a janela que instala idiomas e corretores de texto.",
    "language-selector-gnome": "Some a janela que instala idiomas e corretores de texto.",
    "system-config-printer": "Some a janela que adiciona impressoras e mostra por que uma não imprime.",
    "seahorse": "Some a janela que mostra as senhas guardadas. Elas continuam salvas.",
    "gnome-tweaks": "Some a janela de ajustes extras de aparência. O que você já ajustou continua.",
}
PREFIXOS_SISTEMA = ("zorin-", "ubuntu-desktop", "ubuntu-standard", "ubuntu-minimal", "gnome-core", "mint-meta-", "cinnamon-desktop", "kde-plasma-desktop",
                    "kubuntu-desktop", "xubuntu-desktop", "task-")
PREFIXOS_PROTEGIDOS = ("linux-image-", "linux-modules-", "grub-")


class Cancelado(Exception):
    """A pessoa fechou a janela de senha."""


class Falha(Exception):
    """A remoção não deu certo; a mensagem pode ser mostrada na tela."""


SO_DEBIAN = ("O Faxina é feito para Ubuntu, Debian e sistemas baseados neles, como Zorin e Mint. "
             "Neste sistema, ele não conseguiria ver nem atualizar os programas direito, então prefere não abrir.")


def base_debian():
    return bool(shutil.which("apt-get") and shutil.which("dpkg-query"))


@dataclass
class App:
    tipo: str
    id: str
    nome: str
    tamanho: int = 0
    icone: str = ""
    escopo: str = ""  # flatpak: "user" ou "system"
    atalhos: list = field(default_factory=list)  # outros arquivos que saem junto (AppImage e instalados à mão)
    nomes: list = field(default_factory=list)  # nomes exatos que ajudam a achar as sobras


@dataclass
class Previa:
    outros: list = field(default_factory=list)
    bloqueio: str = ""
    de_fabrica: bool = False  # veio com o sistema


def rodar(args, tempo=60, pasta=None):
    env = dict(os.environ, LC_ALL="C.UTF-8")
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", env=env, timeout=tempo, cwd=pasta)
    except (FileNotFoundError, PermissionError):
        return subprocess.CompletedProcess(args, 127, "", f"{args[0]} não está instalado")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"{args[0]} demorou demais para responder")


def rodar_vivo(args, ao_ler):
    """Como `rodar`, mas entrega cada linha assim que ela sai."""
    env, ultimas = dict(os.environ, LC_ALL="C.UTF-8"), collections.deque(maxlen=40)
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as erros:
        try:
            p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=erros, text=True, errors="replace", env=env)
        except (FileNotFoundError, PermissionError):
            return subprocess.CompletedProcess(args, 127, "", f"{args[0]} não está instalado")
        with p.stdout:
            for linha in p.stdout:
                if not ao_ler(linha):
                    ultimas.append(linha)
        codigo = p.wait()
        erros.seek(0)
        return subprocess.CompletedProcess(args, codigo, "".join(ultimas), erros.read()[-8000:])


@functools.lru_cache(maxsize=None)
def catalogo(dominio):
    for pasta in ("/usr/share/locale-langpack", "/usr/share/locale"):
        try:
            return gettext.translation(dominio, pasta, languages=["pt_BR", "pt"])
        except (OSError, UnicodeError, ValueError):
            continue
    return None


def traduzir(dominio, texto):
    """No Ubuntu e no Zorin, a tradução de muitos atalhos fica nos pacotes de idioma."""
    cat = catalogo(dominio) if dominio and texto else None
    return cat.gettext(texto) if cat else texto


def ler_desktop(caminho):
    """Lê o grupo [Desktop Entry], preferindo os textos em português."""
    dados, dentro = {}, False
    try:
        with open(caminho, encoding="utf-8", errors="replace") as arq:
            for linha in arq:
                linha = linha.strip()
                if linha.startswith("["):
                    dentro = linha == "[Desktop Entry]"
                elif dentro and "=" in linha and not linha.startswith("#"):
                    chave, valor = linha.split("=", 1)
                    dados[chave.strip()] = valor.strip()
    except OSError:
        return {}
    dominio = dados.get("X-Ubuntu-Gettext-Domain") or dados.get("X-GNOME-Gettext-Domain") or ""
    for chave in ("Name", "Comment"):
        original = dados.get(chave, "")
        dados[chave] = dados.get(chave + "[pt_BR]") or dados.get(chave + "[pt]") or traduzir(dominio, original)
    return dados


def aparece_no_menu(d):
    if d.get("Type") != "Application" or not d.get("Name"):
        return False
    if "true" in (d.get("NoDisplay", "").lower(), d.get("Hidden", "").lower()):
        return False
    so_em = [x for x in d.get("OnlyShowIn", "").split(";") if x]
    return not so_em or bool({"GNOME", "zorin", "Zorin"} & set(so_em))


def tamanho_em_bytes(texto):
    m = re.search(r"([\d.,]+)\s*([kKMGT]?)(?:i?B|bytes)", texto.replace("\u00a0", " "))
    if not m:
        return 0
    try:
        return int(float(m[1].replace(",", ".")) * 1000 ** " KMGT".index(m[2].upper() or " "))
    except ValueError:
        return 0


def tamanho_legivel(n):
    if n <= 0:
        return ""
    for unidade, divisor in (("GB", 10**9), ("MB", 10**6)):
        if n >= divisor:
            v = n / divisor
            return (f"{v:.1f}" if unidade == "GB" else f"{v:.0f}").replace(".", ",") + " " + unidade
    return f"{max(1, round(n / 1000))} KB"


def protegido(pacote):
    nome = pacote.split(":")[0]
    return nome in PROTEGIDOS or nome.startswith(PREFIXOS_PROTEGIDOS)


def nomes_do_atalho(caminho, d):
    """Nome do arquivo .desktop, do programa e da janela."""
    try:
        partes = shlex.split(d.get("Exec", ""))
    except ValueError:
        partes = []
    while partes and (os.path.basename(partes[0]) == "env" or re.match(r"[A-Za-z_]\w*=", partes[0])):
        partes.pop(0)
    programa = os.path.basename(partes[0]) if partes else ""
    if os.path.splitext(programa)[1].lower() == ".appimage" or re.match(r"(python|bash|sh|perl|node|java)[\d.]*$", programa):
        programa = ""
    return [n for n in (os.path.basename(caminho).removesuffix(".desktop"), programa, d.get("StartupWMClass", "")) if n]


# ---------- listas ----------

def interpretar_donos(saida):
    """Lê o resultado de `dpkg-query -S`: {caminho: pacote}."""
    donos = {}
    for linha in saida.splitlines():
        if linha.startswith("diversion ") or ": " not in linha:
            continue
        pacotes, caminho = linha.split(": ", 1)
        donos[caminho] = pacotes.split(", ")[0]
    return donos


def listar_deb(pasta="/usr/share/applications"):
    arquivos = {c: ler_desktop(c) for c in glob.glob(os.path.join(pasta, "*.desktop"))}
    arquivos = {c: d for c, d in arquivos.items() if aparece_no_menu(d)}
    if not arquivos or not shutil.which("dpkg-query"):
        return []
    donos = interpretar_donos(rodar(["dpkg-query", "-S", *arquivos]).stdout)
    apps = {}
    # Um pacote pode trazer vários atalhos: fica o de nome de arquivo mais curto.
    for caminho in sorted(donos, key=lambda c: (len(c), c)):
        pacote = donos[caminho]
        if caminho in arquivos and pacote in apps:
            apps[pacote].nomes += nomes_do_atalho(caminho, arquivos[caminho])
        if caminho in arquivos and pacote not in apps and not protegido(pacote):
            d = arquivos[caminho]
            apps[pacote] = App(DEB, pacote, d["Name"], icone=d.get("Icon", ""),
                               nomes=[pacote.split(":")[0], *nomes_do_atalho(caminho, d)])
    if apps:
        r = rodar(["dpkg-query", "-W", "-f=${binary:Package}\t${Package}\t${Installed-Size}\n", *apps])
        for linha in r.stdout.splitlines():
            completo, curto, kib = (linha.split("\t") + ["", ""])[:3]
            app = apps.get(completo) or apps.get(curto)
            if app and kib.isdigit():
                app.tamanho = int(kib) * 1024
    return list(apps.values())


def interpretar_flatpak(saida):
    apps = []
    for linha in saida.splitlines():
        p = linha.split("\t")
        if len(p) >= 4 and p[0]:
            escopo = "user" if p[3].strip() == "user" else p[3].strip()
            apps.append(App(FLATPAK, p[0], p[1] or p[0], tamanho_em_bytes(p[2]), p[0], escopo))
    return apps


def listar_flatpak():
    if not shutil.which("flatpak"):
        return []
    return interpretar_flatpak(
        rodar(["flatpak", "list", "--app", "--columns=application,name,size,installation"]).stdout)


def interpretar_snap(saida, base="/var/lib/snapd"):
    apps = []
    for linha in saida.splitlines()[1:]:
        p = linha.split()
        if len(p) < 4:
            continue
        nome, revisao = p[0], p[2]
        # Só os que têm atalho no menu; bases e temas ficam de fora.
        for caminho in sorted(glob.glob(f"{base}/desktop/applications/{nome}_*.desktop"), key=len):
            d = ler_desktop(caminho)
            if aparece_no_menu(d):
                try:
                    tamanho = os.path.getsize(f"{base}/snaps/{nome}_{revisao}.snap")
                except OSError:
                    tamanho = 0
                apps.append(App(SNAP, nome, d["Name"], tamanho, d.get("Icon", "")))
                break
    return apps


def listar_snap():
    return interpretar_snap(rodar(["snap", "list"]).stdout) if shutil.which("snap") else []


def e_appimage(caminho):
    try:
        with open(caminho, "rb") as arq:
            cabeca = arq.read(11)
    except OSError:
        return False
    return cabeca[:4] == b"\x7fELF" and cabeca[8:11] in (b"AI\x01", b"AI\x02")


def pastas_appimage():
    casa = os.path.expanduser("~")
    nomes = ("AppImages", "Applications", "Aplicativos", "Downloads", ".local/bin", "Área de trabalho", "Desktop")
    return [os.path.join(casa, n) for n in nomes]


def listar_appimage(pastas=None, atalhos=None):
    pastas = pastas_appimage() if pastas is None else pastas
    atalhos = os.path.expanduser("~/.local/share/applications") if atalhos is None else atalhos
    por_alvo = {}
    for caminho in glob.glob(os.path.join(atalhos, "*.desktop")):
        d = ler_desktop(caminho)
        try:
            partes = shlex.split(d.get("Exec", ""))
        except ValueError:
            continue
        for parte in partes:
            if parte.startswith("/"):
                por_alvo.setdefault(os.path.realpath(parte), []).append((caminho, d))
    apps, vistos = [], set()
    for pasta in pastas:
        for caminho in sorted(glob.glob(os.path.join(pasta, "*")) + glob.glob(os.path.join(pasta, "*", "*"))):
            real = os.path.realpath(caminho)
            if real in vistos or not os.path.isfile(real) or not e_appimage(real):
                continue
            vistos.add(real)
            ligados = por_alvo.get(real, [])
            nome = re.sub(r"\.appimage$", "", os.path.basename(real), flags=re.I)
            nome = re.sub(r"[-_.](x86_64|amd64|aarch64|arm64)$", "", nome, flags=re.I)
            icone = ""
            if ligados:
                nome, icone = ligados[0][1]["Name"] or nome, ligados[0][1].get("Icon", "")
            apps.append(App(APPIMAGE, real, nome, os.path.getsize(real), icone, atalhos=[c for c, _ in ligados],
                            nomes=[nome, *(n for c, d in ligados for n in nomes_do_atalho(c, d))]))
    return apps


def listar_local(atalhos=None):
    """Programas instalados à mão, com atalho na conta da pessoa."""
    casa = os.path.expanduser("~")
    atalhos = os.path.join(casa, ".local/share/applications") if atalhos is None else atalhos
    apps = []
    for caminho in sorted(glob.glob(os.path.join(atalhos, "*.desktop"))):
        d = ler_desktop(caminho)
        if os.path.basename(caminho) == "local.faxina.Faxina.desktop" or not aparece_no_menu(d):
            continue
        try:
            partes = shlex.split(d.get("Exec", ""))
        except ValueError:
            continue
        # Só interessa o que chama um arquivo da própria conta, direto ou por um interpretador.
        programa = next((p for p in partes if p.startswith(casa + "/") and os.path.isfile(p)), "")
        if not programa and partes and "/" not in partes[0]:
            c = os.path.join(casa, ".local/bin", partes[0])
            programa = c if os.path.isfile(c) and not shutil.which(partes[0], path="/usr/local/bin:/usr/bin:/bin") else ""
        if not programa or e_appimage(programa):
            continue
        junto = []
        # Fora destas pastas pode ser um projeto da pessoa: sai só o atalho.
        if os.path.dirname(programa) in (os.path.join(casa, ".local/bin"), os.path.join(casa, "bin")):
            junto.append(programa)
        icone = d.get("Icon", "")
        if icone and "/" not in icone:
            junto += glob.glob(os.path.join(casa, ".local/share/icons/*/*/apps", glob.escape(icone) + ".*"))
        tamanho = sum(os.path.getsize(c) for c in (caminho, *junto))
        apps.append(App(LOCAL, caminho, d["Name"], tamanho, icone, atalhos=junto, nomes=nomes_do_atalho(caminho, d)))
    return apps


def listar_tudo():
    """Devolve (aplicativos, erros). Uma fonte com problema não derruba as outras."""
    apps, erros = [], []
    for nome, funcao in ((".deb", listar_deb), ("Flatpak", listar_flatpak),
                         ("Snap", listar_snap), ("AppImage", listar_appimage), ("Locais", listar_local)):
        try:
            apps += funcao()
        except Exception as e:  # noqa: BLE001
            erros.append(f"{nome}: {e}")
    return sorted(apps, key=lambda a: a.nome.casefold()), erros


# ---------- remoção ----------

def interpretar_simulacao(saida):
    return re.findall(r"^Remv (\S+)", saida, flags=re.M)


def essenciais(saida):
    achados = []
    for linha in saida.splitlines():
        nome, essencial, prot, prioridade = (linha.split("\t") + [""] * 4)[:4]
        if essencial == "yes" or prot == "yes" or prioridade == "required" or protegido(nome):
            achados.append(nome)
    return achados


def prever(app):
    """Antes de remover um .deb, pergunta ao apt o que mais sairia junto. Não altera nada."""
    if app.tipo != DEB:
        return Previa()
    r = rodar(["apt-get", "-s", "remove", "--", app.id])
    if r.returncode != 0:
        return Previa(bloqueio="O sistema não conseguiu preparar a remoção. " + resumo_erro(r))
    saem = interpretar_simulacao(r.stdout)
    if not saem:
        return Previa(bloqueio="Este aplicativo já não está instalado.")
    r = rodar(["dpkg-query", "-W", "-f=${binary:Package}\t${Essential}\t${Protected}\t${Priority}\n", *saem])
    ruins = essenciais(r.stdout)
    if ruins or r.returncode != 0:
        return Previa(bloqueio="A remoção levaria junto partes essenciais do sistema"
                               + (f": {', '.join(ruins[:4])}." if ruins else "."))
    r = rodar(["dpkg-query", "-W", "-f=${binary:Package}\t${Depends}, ${Recommends}\n"])
    return Previa(outros=[p for p in saem if p.split(":")[0] != app.id.split(":")[0]],
                  de_fabrica=app.id.split(":")[0] in vieram_com_o_sistema(r.stdout))


def vieram_com_o_sistema(texto):
    """Nomes que os pacotes-lista da distribuição pedem, como o zorin-os-desktop."""
    nomes = set()
    for linha in texto.splitlines():
        pacote, _, pedidos = linha.partition("\t")
        if pacote.startswith(PREFIXOS_SISTEMA):
            nomes |= {re.split(r"[ :(]", p.strip(), maxsplit=1)[0] for p in re.split(r"[,|]", pedidos)}
    return nomes - {""}


def consequencias(app, outros=()):
    """O que deixa de funcionar, em frases simples. Vazio para um programa comum."""
    if app.tipo != DEB:
        return []
    eu, *resto = [p.split(":")[0] for p in (app.id, *outros)]
    frases = [FERRAMENTAS[n] for n in (eu, *resto) if n in FERRAMENTAS]
    if eu.startswith(PREFIXOS_SISTEMA):
        frases.append("Ele faz parte do próprio sistema. Alguma configuração ou parte da aparência pode parar de funcionar.")
    if lista := next((n for n in resto if n.startswith(PREFIXOS_SISTEMA)), ""):
        frases.append(f"Sai junto o {lista}, que mantém o sistema completo. Nas próximas atualizações grandes, peças novas podem não chegar.")
    return list(dict.fromkeys(frases))


# Texto fixo: $1 é o pacote. Se o Faxina sumir no meio, o apt continua até o fim em vez de parar pela metade.
REMOVER_DEB = """trap '' PIPE; export DEBIAN_FRONTEND=noninteractive
exec /usr/bin/apt-get -o DPkg::Lock::Timeout=30 remove -y -- "$1"
"""


def comando(app, apagar_dados=False):
    if app.tipo == DEB:
        return ["pkexec", "/bin/sh", "-c", REMOVER_DEB, "faxina", app.id]
    if app.tipo == FLATPAK:
        escopo = f"--{app.escopo}" if app.escopo in ("user", "system") else f"--installation={app.escopo}"
        return ["flatpak", "uninstall", "-y", "--noninteractive", escopo,
                *(["--delete-data"] if apagar_dados else []), app.id]
    if app.tipo == SNAP:
        return ["pkexec", shutil.which("snap") or "/usr/bin/snap", "remove",
                *(["--purge"] if apagar_dados else []), app.id]
    return ["gio", "trash", "--", app.id, *app.atalhos]


def ainda_instalado(app):
    if app.tipo == DEB:
        r = rodar(["dpkg-query", "-W", "-f=${db:Status-Status}", app.id])
        return r.returncode == 0 and r.stdout.strip() == "installed"
    if app.tipo == FLATPAK:
        escopo = f"--{app.escopo}" if app.escopo in ("user", "system") else f"--installation={app.escopo}"
        return rodar(["flatpak", "info", escopo, app.id]).returncode == 0
    if app.tipo == SNAP:
        return rodar(["snap", "list", app.id]).returncode == 0
    return os.path.exists(app.id)


# Os avisos mais comuns do apt, do flatpak, do snap e do pkexec, do mais específico para o mais geral.
CONHECIDOS = [
    (r"Not authorized|authentication failed|incorrect password", "A senha não foi aceita."),
    (r"Could not get lock|Unable to acquire the dpkg|is another process using it|has .+ change in progress",
     "Outro programa está instalando ou atualizando algo agora. Espere ele terminar e tente de novo."),
    (r"dpkg was interrupted", "Uma instalação antiga ficou pela metade. Abra o Terminal e rode: sudo dpkg --configure -a"),
    (r"enough free space|No space left on device|not enough disk space", "Falta espaço no disco."),
    (r"Unmet dependencies|held broken packages|unmet dependencies", "Há pacotes com problema neste sistema. Abra o Terminal e rode: sudo apt --fix-broken install"),
    (r"NO_PUBKEY|is not signed|signatures couldn't be verified", "Um dos repositórios não pôde ser confirmado como verdadeiro. Veja em Avançado, Repositórios."),
    (r"Temporary failure resolving|Could not resolve|Could not connect|Failed to fetch|Connection timed out|Network is unreachable",
     "Não deu para baixar. Confira a internet e tente de novo."),
]


def resumo_erro(r):
    ditos = "\n".join(x for x in (r.stderr or r.stdout).splitlines() if not x.startswith("W: "))
    for padrao, frase in CONHECIDOS:
        if re.search(padrao, ditos):
            return frase
    linhas = [x.strip() for x in (r.stderr or r.stdout).splitlines() if x.strip()]
    return linhas[-1][:300] if linhas else f"Código de saída {r.returncode}."


def remover(app, apagar_dados=False, esperados=None):
    """Remove e confere o resultado. `esperados` é a lista que a pessoa viu na confirmação."""
    if app.tipo == DEB:
        agora = prever(app)
        if agora.bloqueio:
            raise Falha(agora.bloqueio)
        if set(agora.outros) - set(esperados or []):
            raise Falha("Os pacotes mudaram desde a confirmação. Tente de novo.")
    r = rodar(comando(app, apagar_dados), tempo=None)
    if app.tipo in (DEB, SNAP) and r.returncode == 126:
        raise Cancelado()
    if r.returncode != 0:
        raise Falha(resumo_erro(r))
    if ainda_instalado(app):
        raise Falha("O comando terminou, mas o aplicativo continua instalado.")
