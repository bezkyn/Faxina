# SPDX-License-Identifier: MIT
"""O que muda no NixOS, e o que o Nix guarda em /nix/store. Não depende do GTK.

O caminho mais curto para saber o que pode sair seria `nix-store --gc --print-dead`, mas ele não é só leitura: apaga restos
de downloads e atalhos de projetos que não existem mais. Aqui a conta é feita com a lista que o Nix entrega, sem mudar nada.
"""

import collections
import contextlib
import functools
import getpass
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

from . import fontes

LOJA = "/nix/store"
ESTADO = "/nix/var/nix"
PROGRAMAS = "/run/current-system/sw"
LIGADO, ATUAL = "/run/booted-system", "/run/current-system"


@functools.lru_cache(maxsize=1)
def base():
    """É o NixOS? Ter o Nix não basta: ele também se instala no Ubuntu, no Fedora e no Arch, e lá quem manda é o sistema."""
    if os.path.exists("/etc/NIXOS"):
        return True
    try:
        with open("/etc/os-release", encoding="utf-8", errors="replace") as arq:
            return bool(re.search(r'^ID="?nixos"?$', arq.read(), re.M))
    except OSError:
        return False


def da_loja(caminho):
    """Está em /nix/store, direto ou por um atalho? Lá é só leitura, e quem troca é a configuração."""
    # O mkOutOfStoreSymlink do Home Manager passa pela loja e volta para a pasta da pessoa. O atalho continua sendo dele.
    passa = base() and os.path.islink(caminho) and os.readlink(caminho).startswith(LOJA + "/")
    return passa or os.path.realpath(caminho).startswith(LOJA + "/")


def aqui(roteiro):
    """O mesmo roteiro com senha, com os programas onde o NixOS guarda. Lá, /usr/bin não tem quase nada."""
    return f"PATH={PROGRAMAS}/bin\n" + roteiro.replace("/usr/bin/", PROGRAMAS + "/bin/") if base() else roteiro


def perfis():
    """Onde aparecem os programas da configuração do sistema, do Home Manager e do `nix profile`."""
    casa = os.path.expanduser("~")
    return [PROGRAMAS, *glob.glob("/etc/profiles/per-user/*"), casa + "/.nix-profile", casa + "/.local/state/nix/profile", ESTADO + "/profiles/default"]


def falta_reiniciar(ligado=LIGADO, proximo=ESTADO + "/profiles/system"):
    """O computador ligou com um kernel, e o próximo início já usa outro?"""
    for peca in ("kernel", "initrd", "kernel-modules"):
        antes, depois = os.path.join(ligado, peca), os.path.join(proximo, peca)
        if os.path.exists(antes) and os.path.exists(depois) and os.path.realpath(antes) != os.path.realpath(depois):
            return True
    return False


def abre_appimage(registros="/proc/sys/fs/binfmt_misc"):
    """No NixOS, um AppImage só abre se a pessoa ligou isso na configuração."""
    return bool(glob.glob(registros + "/*[aA]pp[iI]mage*"))


def sem_endereco(texto, achar):
    """Troca /nix/store/…/bin/programa por programa nas linhas que abrem um atalho: o endereço muda a cada atualização."""
    return re.sub(r"^((?:Try)?Exec=)" + LOJA + r"/[^/\s]+/bin/([^\s/]+)", lambda m: m[1] + m[2] if achar(m[2]) else m[0], texto, flags=re.M)


def _enderecos(trocar, texto):
    """Passa cada endereço da loja por `trocar`: m[0] é ele inteiro, e m[1] é o que não muda em uma atualização, como /libexec/programa."""
    # O pacote só sai da conta quando há um caminho depois dele. Em um arquivo solto na loja, como …-abrir.sh, o nome é o que resta.
    return re.sub(r"(?<![^\s\"'=:;,])" + LOJA + r"/[^\s\"':;/-]+(?:-[^\s\"':;/]+(?=/))?([^\s\"':;]+)", trocar, texto)


def sem_pacote(texto):
    """O texto sem a parte do endereço que muda a cada atualização. Serve para comparar, não para gravar."""
    return _enderecos(lambda m: LOJA + m[1], sem_endereco(texto, lambda _: True))


def com_endereco_novo(texto, atual):
    """Atualiza os endereços da loja que `atual` também tem. O resto do texto fica, e na dúvida o endereço também."""
    novos = {}
    _enderecos(lambda m: novos.setdefault(m[1], set()).add(m[0]) or m[0], atual)
    return _enderecos(lambda m: min(novos[m[1]]) if len(novos.get(m[1], ())) == 1 else m[0], texto)


# ---------- conversar com o Nix ----------

def programa(nome):
    """No menu do sistema, o PATH pode não ter o Nix, principalmente fora do NixOS."""
    return shutil.which(nome) or next((c for p in (PROGRAMAS, ESTADO + "/profiles/default", os.path.expanduser("~/.nix-profile"))
                                       if os.access(c := f"{p}/bin/{nome}", os.X_OK)), "")


def disponivel():
    return os.path.isdir(LOJA) and bool(programa("nix-store"))


def explicar(erro):
    """O que o Nix respondeu, em palavras simples quando dá."""
    if re.search(r"daemon-socket|cannot connect to (socket|daemon)", erro, re.I):
        return "O serviço do Nix não respondeu. Veja se o nix-daemon está ligado."
    # Quem fica fora do allowed-users não recebe explicação: o serviço só encerra a conexão.
    if re.search(r"permission denied|not allowed to connect|not privileged|remote store 'daemon'.*connection reset", erro, re.I | re.S):
        return "O Nix não deu permissão para a sua conta."
    linhas = [x.strip() for x in erro.splitlines() if x.strip()]
    return next((x for x in reversed(linhas) if x.startswith("error")), linhas[-1] if linhas else "O Nix parou sem dizer por quê.")


def chamar(args, parar=lambda: False, entrada="", ao_ler=lambda linha: None, tempo=1800, ao_sair=None):
    """Roda um programa do Nix e devolve (código, arquivo com a saída, erro). `ao_ler` recebe cada linha de andamento,
    e `ao_sair`, cada pedaço da saída, em bytes.

    A saída passa de 50 MB em um computador comum, por isso vai para um arquivo. Pedir para parar é seguro em qualquer ponto.
    """
    if not (caminho := programa(args[0])):
        raise fontes.Falha("O Nix não foi encontrado neste computador.")
    saida, limite = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace"), time.monotonic() + tempo
    with tempfile.TemporaryFile("w+", encoding="utf-8") as dentro, tempfile.NamedTemporaryFile("w", encoding="utf-8") as erros, \
            open(erros.name, encoding="utf-8", errors="replace") as leitura:
        dentro.write(entrada)
        dentro.seek(0)
        texto, resto, lidos = [], "", 0
        try:
            p = subprocess.Popen([caminho, *args[1:]], stdin=dentro, stdout=saida, stderr=erros, env=dict(os.environ, LC_ALL="C.UTF-8"))
        except OSError as e:
            saida.close()
            raise fontes.Falha("O Nix não abriu.") from e
        fim = False
        while not fim:
            try:
                p.wait(0.1)
                fim = True
            except subprocess.TimeoutExpired:
                pass
            *linhas, resto = (resto + leitura.read()).split("\n")
            for linha in linhas:
                ao_ler(linha)
            texto = (texto + linhas)[-40:]
            if ao_sair:
                pedaco = os.pread(saida.fileno(), 1 << 24, lidos)  # não muda o lugar em que o Nix escreve
                lidos += len(pedaco)
                ao_sair(pedaco)
            if not fim and (parar() or time.monotonic() > limite):
                p.terminate()
                try:
                    p.wait(20)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                saida.close()
                if parar():
                    raise fontes.Cancelado()
                raise fontes.Falha("O Nix demorou demais para responder. Pode haver outra tarefa dele em andamento.")
    saida.seek(0)
    return p.returncode, saida, "\n".join([*texto, resto])


def ler(args, parar=lambda: False, entrada="", tempo=1800):
    """Como `chamar`, para respostas curtas e em que qualquer erro impede de continuar."""
    codigo, saida, erro = chamar(args, parar, entrada, tempo=tempo)
    with saida:
        if codigo:
            raise fontes.Falha(explicar(erro))
        return saida.read()


def versao():
    """(2, 31, 2). O Lix e o Determinate também terminam a linha com o número do Nix que seguem."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?\S*$", ler(["nix-store", "--version"], tempo=30).split("\n")[0].strip())
    return tuple(int(x or 0) for x in m.groups()) if m else ()


def guarda_tambem():
    """(receitas, resultados): o que a configuração manda guardar junto do que está em uso. Na dúvida, tudo."""
    for args in (["config", "show"], ["show-config"]):
        try:
            texto = ler(["nix", "--extra-experimental-features", "nix-command", *args], tempo=30)
        except fontes.Falha:
            continue
        valores = dict(re.findall(r"^(keep-derivations|keep-outputs) = (\w+)$", texto, re.M))
        if len(valores) == 2:
            return valores["keep-derivations"] == "true", valores["keep-outputs"] == "true"
    return True, True


# ---------- o que está guardado e por quê ----------

SISTEMA, CONTA, PROJETO, ABERTO, OUTRO = "sistema", "conta", "projeto", "aberto", "outro"
CAMINHO = re.compile(re.escape(LOJA) + r"/[0-9a-z]{32}-[0-9a-zA-Z+\-._?=]+")


@dataclass(slots=True)
class Pacote:
    tamanho: int  # lógico, o que o Nix anotou. No disco pode ser menos, porque arquivos iguais podem ser guardados uma vez só
    receita: str
    pede: list


@dataclass
class Raiz:
    """Um atalho que impede o Nix de apagar o que ele aponta."""
    dono: str
    tipo: str
    so_dela: int = 0  # o que só está guardado por causa dela

    @property
    def nome(self):
        """Como a pessoa reconhece quem está segurando o espaço."""
        if self.tipo == ABERTO:
            return "Programas abertos agora"
        if m := re.fullmatch(r"(.+)-(\d+)-link", self.dono):
            if self.tipo in (SISTEMA, CONTA):
                return f"{nome_do_perfil(m[1])}, versão {m[2]}"
        if self.tipo == PROJETO:
            return "Projeto " + os.path.basename(self.dono.split("/.direnv/")[0] if "/.direnv/" in self.dono else os.path.dirname(self.dono))
        return {SISTEMA: "Sistema em uso", CONTA: "Programas da sua conta"}.get(self.tipo, os.path.basename(self.dono))


@dataclass
class Retrato:
    quantos: int
    tamanho: int
    podem_sair: dict  # {caminho: tamanho}
    raizes: list
    sem_acesso: int = 0  # programas de outras contas, que podem estar usando algo
    pacotes: dict = field(default_factory=dict, repr=False)
    junto: tuple = (True, True)


SOMA = re.compile(rb"^(?:sha256:)?[0-9a-f]{64}$", re.M)  # aparece uma vez por pacote


def interpretar_lista(linhas):
    """Lê a saída de `nix-store --dump-db`: caminho, soma, tamanho, receita, quantos pede e quais."""
    pacotes, linhas = {}, iter(linhas)
    try:
        for linha in linhas:
            if not (caminho := linha.rstrip("\n")):
                continue
            next(linhas)
            tamanho, receita, n = int(next(linhas)), next(linhas).rstrip("\n"), int(next(linhas))
            # Os mesmos nomes se repetem milhares de vezes: guardar um só poupa muita memória.
            pacotes[sys.intern(caminho)] = Pacote(tamanho, sys.intern(receita), [sys.intern(next(linhas).rstrip("\n")) for _ in range(n)])
    except (StopIteration, RuntimeError, ValueError) as e:
        raise fontes.Falha("Não deu para entender a lista do Nix. Ele pode ter mudado no meio da leitura, tente de novo.") from e
    return pacotes


def pacote_de(caminho):
    """/nix/store/abc-programa/bin/x vira /nix/store/abc-programa."""
    return "/".join(caminho.split("/")[:4]) if caminho.startswith(LOJA + "/") else ""


def nome_de(caminho):
    """/nix/store/abc-firefox-146.0 vira firefox-146.0."""
    return os.path.basename(caminho).split("-", 1)[-1]


def tipo_do(dono):
    if dono.startswith((LIGADO, ATUAL, ESTADO + "/profiles/system")):
        return SISTEMA
    if re.search(r"/(nix/profiles|\.nix-profile|home-manager/gcroots|profiles/per-user)(/|$)", dono):
        return CONTA
    return OUTRO if dono.startswith((ESTADO, "/run/")) else PROJETO


def atalhos(pastas=None):
    """[(dono, pacote)] a partir das pastas em que o Nix anota o que está em uso. Segue as mesmas regras dele."""
    achados, fila = [], [f"{ESTADO}/gcroots", f"{ESTADO}/profiles"] if pastas is None else list(pastas)
    while fila:
        c = fila.pop()
        try:
            if os.path.islink(c):
                alvo = os.path.join(os.path.dirname(c), os.readlink(c))
                if not pacote_de(alvo) and os.path.islink(alvo):
                    c, alvo = alvo, os.readlink(alvo)  # um atalho para o atalho que a pessoa conhece, como o ./result
                if p := pacote_de(alvo):
                    achados.append((c, p))
            elif os.path.isdir(c):
                fila += [e.path for e in os.scandir(c)]
            elif os.path.isfile(c):
                achados.append((c, f"{LOJA}/{os.path.basename(c)}"))
        except OSError:
            continue
    return achados


def em_execucao(raiz="/proc"):
    """({pacotes}, quantos não deu para ver) dos programas abertos. Um processo de outra conta não se deixa ler."""
    achados, negados = set(), 0
    for pid in filter(str.isdigit, os.listdir(raiz)):
        base = f"{raiz}/{pid}"
        try:
            for c in (f"{base}/exe", f"{base}/cwd", *(f"{base}/fd/{n}" for n in os.listdir(f"{base}/fd"))):
                try:
                    achados.add(pacote_de(os.readlink(c)))
                except OSError:
                    pass
            for nome in ("maps", "environ"):
                with open(f"{base}/{nome}", encoding="utf-8", errors="replace") as arq:
                    achados.update(CAMINHO.findall(arq.read()))
        except FileNotFoundError:
            pass  # terminou durante a leitura
        except OSError:
            negados += 1
    return achados - {""}, negados


def vizinhos(pacotes, junto):
    """O que fica guardado junto com cada pacote: o que ele usa e, conforme a configuração, a receita e os resultados dela."""
    receitas, resultados = junto
    saidas = collections.defaultdict(list)
    if resultados:
        for c, p in pacotes.items():
            if p.receita:
                saidas[p.receita].append(c)

    def de(caminho):
        p = pacotes[caminho]
        return [x for x in (*p.pede, *([p.receita] if receitas else []), *saidas.get(caminho, ())) if x in pacotes]
    return de


def marcar(pacotes, donos, de):
    """{pacote: donos que o seguram}, com um bit por dono. O que não aparece ninguém segura."""
    marcas, fila = {}, collections.deque()
    for i, alvos in enumerate(donos):
        for a in alvos:
            if a in pacotes:
                marcas[a] = marcas.get(a, 0) | 1 << i
                fila.append(a)
    na_fila = set(fila)
    while fila:
        p = fila.popleft()
        na_fila.discard(p)
        m = marcas[p]
        for v in de(p):
            if m & ~marcas.get(v, 0):
                marcas[v] = marcas.get(v, 0) | m
                if v not in na_fila:
                    na_fila.add(v)
                    fila.append(v)
    return marcas


def retratar(parar=lambda: False, tambem=(), ao_olhar=lambda feitos, total: None):
    """O que o Nix guarda, quem segura e o que ninguém usa mais. Só lê. `tambem` são pacotes a contar como em uso.

    Quase todo o tempo é o Nix respondendo, pacote por pacote. O total que vai para `ao_olhar` é aproximado.
    """
    feitos, total = 0, 0
    with contextlib.suppress(OSError):
        total = len(os.listdir(LOJA))

    def chegou(pedaco):
        nonlocal feitos
        feitos += len(SOMA.findall(pedaco))
        ao_olhar(feitos, max(feitos, total))
    codigo, saida, erro = chamar(["nix-store", "--dump-db"], parar, ao_sair=chegou)
    with saida:
        if codigo:
            raise fontes.Falha(explicar(erro))
        pacotes = interpretar_lista(saida)
    junto = guarda_tambem()
    # Depois da lista: o que começou a ser usado enquanto ela saía conta como em uso.
    donos = collections.defaultdict(set)
    for dono, p in atalhos():
        donos[dono].add(p)
    abertos, negados = em_execucao()
    raizes = [Raiz(d, tipo_do(d)) for d in donos] + [Raiz("", ABERTO)]
    marcas = marcar(pacotes, [*donos.values(), abertos | set(tambem)], vizinhos(pacotes, junto))
    if parar():
        raise fontes.Cancelado()
    for p, m in marcas.items():
        if m & (m - 1) == 0:
            raizes[m.bit_length() - 1].so_dela += pacotes[p].tamanho
    return Retrato(len(pacotes), sum(p.tamanho for p in pacotes.values()), {c: p.tamanho for c, p in pacotes.items() if c not in marcas},
                   raizes, negados, pacotes, junto)


def motivos(retrato):
    """Por que cada pacote sem uso está ali: {caminho: frase}. Só olha entre os que podem sair, porque quem tem uso segura os seus."""
    sem_uso, quem_pede = retrato.podem_sair, collections.defaultdict(list)
    for c in sem_uso:
        for p in retrato.pacotes[c].pede if c in retrato.pacotes and not c.endswith(".drv") else ():
            if p != c and p in sem_uso:
                quem_pede[p].append(c)
    frases = {}
    for c in sem_uso:
        # Sobe até o que ninguém pede. Dois pacotes podem pedir um ao outro, por isso não passa duas vezes no mesmo.
        topo, vistos = c, {c}
        while acima := [p for p in quem_pede[topo] if p not in vistos]:
            topo = max(acima, key=lambda p: (sem_uso[p], p))
            vistos.add(topo)
        nome = nome_de(topo)
        if topo == c:
            frases[c] = "Nada mais usa"
        elif m := re.fullmatch(r"nixos-system-(.+)-\d\d\.\d\d.*", nome):
            frases[c] = f"Peça do sistema {m[1]}, fora das versões guardadas"
        elif nome == "home-manager-generation":
            frases[c] = "Peça do Home Manager, fora das versões guardadas"
        else:
            frases[c] = f"Peça de {nome}, que também sobrou"
    return frases


# ---------- versões anteriores ----------

@dataclass
class Versao:
    perfil: str
    numero: int
    caminho: str
    alvo: str
    quando: float
    descricao: str = ""
    situacao: list = field(default_factory=list)  # por que não pode sair; vazio nas antigas


def pastas_de_perfis():
    casa = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return [f"{ESTADO}/profiles", f"{ESTADO}/profiles/system-profiles", f"{ESTADO}/profiles/per-user/{getpass.getuser()}", f"{casa}/nix/profiles"]


def nome_do_perfil(base):
    pasta, nome = os.path.split(base)
    if pasta.startswith(ESTADO) and nome == "system":
        return "Sistema"
    return {"home-manager": "Home Manager", "channels": "Canais do Nix", "profile": "Programas da sua conta", "default": "Programas de todas as contas"}.get(nome, nome)


def descrever(alvo):
    """Versão do NixOS e do kernel, quando é um sistema inteiro."""
    try:
        with open(alvo + "/nixos-version", encoding="utf-8", errors="replace") as arq:
            nixos = arq.read(100).strip()
    except OSError:
        return ""
    m = re.search(r"-linux-(\d[\w.]*)", os.path.realpath(alvo + "/kernel"))
    return f"NixOS {nixos}" + (f", kernel {m[1]}" if m else "")


def versoes(pastas=None):
    """Todas as versões de cada perfil, da mais nova para a mais antiga. Só lê os atalhos."""
    achadas, vistas = [], set()
    em_uso = {os.path.realpath(ATUAL): "Em uso agora", os.path.realpath(LIGADO): "O computador ligou com ela"}
    if os.path.realpath(ATUAL) == os.path.realpath(LIGADO):
        em_uso = {os.path.realpath(ATUAL): "Em uso agora"}
    for pasta in pastas_de_perfis() if pastas is None else pastas:
        for c in glob.glob(glob.escape(pasta) + "/*-link"):
            m = re.fullmatch(r"(.+)-(\d+)-link", os.path.basename(c))
            real = os.path.realpath(c)
            if not m or not os.path.islink(c) or (os.path.realpath(pasta), c.rsplit("/", 1)[1]) in vistas:
                continue
            vistas.add((os.path.realpath(pasta), os.path.basename(c)))
            base = os.path.join(pasta, m[1])
            perfil = nome_do_perfil(base)
            v = Versao(perfil, int(m[2]), c, real, os.lstat(c).st_mtime, descrever(real))
            if perfil == "Sistema" and real in em_uso:
                v.situacao.append(em_uso[real])
            if os.path.islink(base) and os.path.basename(os.readlink(base)) == os.path.basename(c):
                v.situacao.append("Abre no próximo início" if perfil == "Sistema" and not v.situacao else "Em uso agora" if perfil != "Sistema" else "")
            v.situacao = [x for x in v.situacao if x]
            achadas.append(v)
    ordem = {n: i for i, n in enumerate(("Sistema", "Home Manager"))}
    return sorted(achadas, key=lambda v: (ordem.get(v.perfil, 9), v.perfil, -v.numero))


# ---------- limpar ----------

MINIMA = (2, 15)  # antes dela, não dá para entregar uma lista grande ao Nix
VIVO = re.compile(r"annot delete path '(" + re.escape(LOJA) + r"/[^']+)' since it is still alive")


@dataclass
class Faxina:
    sairam: list = field(default_factory=list)
    ficaram: list = field(default_factory=list)  # a pessoa viu, mas passaram a ser usados ou não deu tempo
    livre: int = 0
    exato: bool = True  # foi o Nix quem mediu; senão, é a soma do que ele tinha anotado
    parou: bool = False


def fecho(inicio, de):
    """Tudo o que `inicio` leva junto."""
    vistos, fila = set(), list(inicio)
    while fila:
        if (p := fila.pop()) not in vistos:
            vistos.add(p)
            fila += de(p)
    return vistos


def ainda_podem(vistos, retrato):
    """Do que a pessoa viu, o que continua sem uso. O que surgiu depois fica, com tudo de que precisa."""
    novos = [p for p in retrato.podem_sair if p not in vistos]
    return (set(vistos) & set(retrato.podem_sair)) - fecho(novos, vizinhos(retrato.pacotes, retrato.junto))


def em_uso_pelo_nix(parar=lambda: False):
    """O Nix enxerga os programas de todas as contas. Perguntar limpa atalhos quebrados dele, então só vale na hora de apagar."""
    texto = ler(["nix-store", "--gc", "--print-roots"], parar)
    return {m[1] for m in re.finditer(r" -> \"?(" + CAMINHO.pattern + r")\"?$", texto, re.M)}


def quais_sairam(caminhos):
    texto = ler(["nix-store", "--check-validity", "--print-invalid", "--stdin"], entrada="\n".join(caminhos))
    return set(texto.split()) & set(caminhos)


def liberado(texto):
    m = re.search(r"store paths? deleted, (-?[\d.]+) (B|bytes|[KMGT]iB) freed", texto)
    return max(0, int(float(m[1]) * 1024 ** " KMGT".index(m[2][0].replace("B", " ").replace("b", " ")))) if m else None


def limpar(vistos, parar=lambda: False, ao_andar=lambda feitos, total: None, ao_olhar=lambda feitos, total: None):
    """Apaga da loja só o que está em `vistos`, {caminho: tamanho}, e continua sem uso.

    Não usa a limpeza geral do Nix, que levaria também o que apareceu depois da revisão. Quem apaga é `nix-store --delete`,
    que confere de novo cada pacote e se recusa a tirar o que algo ainda usa. Não precisa de senha.
    """
    if versao() < MINIMA:
        raise fontes.Falha("Este Nix é antigo demais para o Faxina limpar com segurança. Atualize o Nix e tente de novo.")
    retrato = retratar(parar, em_uso_pelo_nix(parar), ao_olhar)
    lista = ainda_podem(vistos, retrato)
    de, r, feitos = vizinhos(retrato.pacotes, retrato.junto), Faxina(), 0
    tentados = set(lista)

    def andar(linha):
        nonlocal feitos
        if linha.startswith("deleting '"):
            feitos += 1
            ao_andar(min(feitos, len(tentados)), len(tentados))
    falha = ""
    for _ in range(50):
        if not lista:
            break
        try:
            codigo, saida, erro = chamar(["nix-store", "--delete", "--stdin"], parar, "\n".join(sorted(lista)), andar, tempo=4 * 3600)
        except fontes.Cancelado:
            r.parou = True
            break
        with saida:
            medido = liberado(saida.read())
        if codigo == 0:
            r.livre, r.exato = r.livre + (medido or 0), r.exato and medido is not None
            break
        r.exato = False
        if not (m := VIVO.search(erro)) or m[1] not in lista:
            falha = explicar(erro)
            break
        # Alguém começou a usar entre a conferência e agora: fica ele e tudo o que ele usa.
        lista -= fecho([m[1]], de)
        lista -= quais_sairam(lista) if lista else set()
    sairam = quais_sairam(tentados) if tentados else set()
    if r.parou and sairam:
        # O Nix tira o pacote da lista dele antes de apagar os arquivos: o que estava no meio termina agora.
        with contextlib.suppress(fontes.Falha):
            chamar(["nix-store", "--delete", "--stdin"], entrada="\n".join(sorted(sairam)))[1].close()
        sairam = quais_sairam(tentados)
    r.sairam, r.ficaram = sorted(sairam), sorted(set(vistos) - sairam)
    if not r.exato or r.parou:
        r.exato, r.livre = False, sum(vistos[c] for c in sairam)
    if falha and not sairam:
        raise fontes.Falha(falha)
    return r
