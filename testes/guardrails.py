# SPDX-License-Identifier: MIT
"""Travas do projeto: lê o código e reclama quando uma regra do Faxina é quebrada. Não executa nem apaga nada.

    python3 testes/guardrails.py

As listas abaixo dizem o que já foi revisado por uma pessoa. O que não está nelas é barrado até alguém olhar.
O que fazer quando uma trava reclama está em GUARDRAILS.md.
"""

import ast
import glob
import os
import re
import sys
from collections import Counter, namedtuple

AQUI = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
Problema = namedtuple("Problema", "arquivo linha regra texto")

# Onde o Faxina apaga ou encerra algo direto, e quantas vezes: (arquivo, função, chamada).
APAGAM = {
    ("appimage.py", "tirar_do_menu", "os.unlink"): 1,
    ("arch.py", "buscar_no_arquivo_morto", "os.unlink"): 1,
    ("backups.py", "criar", "shutil.rmtree"): 1,
    ("backups.py", "criar_rpm", "os.unlink"): 1,
    ("backups.py", "descartar", "shutil.rmtree"): 1,
    ("backups.py", "reinstalar", "os.unlink"): 1,
    ("espaco.py", "desfazer", "os.unlink"): 1,
    ("historico.py", "apagar", "os.unlink"): 1,
    ("inicio.py", "alternar", "os.unlink"): 1,
    ("inicio.py", "gravar", "os.unlink"): 1,
    ("instalador.py", "guardar_appimage", "os.unlink"): 2,
    ("janela.py", "Aplicativo.do_activate", "os.unlink"): 1,
    ("lembrete.py", "definir", "os.unlink"): 1,
    ("limpeza.py", "_apagar_arvore_fd", "os.rmdir"): 1,
    ("limpeza.py", "_apagar_arvore_fd", "os.unlink"): 1,
    ("limpeza.py", "_apagar_dev_cache", "os.rmdir"): 1,
    ("limpeza.py", "_apagar_jogo_cache", "os.rmdir"): 1,
    ("limpeza.py", "_apagar_jogo_cache", "os.unlink"): 1,
    ("limpeza.py", "_tirar_entrada", "os.rmdir"): 1,
    ("limpeza.py", "_tirar_entrada", "os.unlink"): 1,
    ("limpeza.py", "apagar", "os.unlink"): 2,
    ("limpeza.py", "apagar", "shutil.rmtree"): 2,
    ("metadados.py", "limpar", "os.unlink"): 1,
    ("novaversao.py", "trocar_appimage", "os.unlink"): 1,
    ("processos.py", "encerrar", "os.kill"): 1,
    ("registro.py", "_podar_dir", "os.unlink"): 1,
}

# Telas que chamam algo que apaga, remove ou encerra. Todas perguntam antes.
TELAS_QUE_APAGAM = {
    ("tela_espaco.py", "Espaco.apagar", "mapa.tirar"): 1,
    ("tela_historico.py", "Historico.apagar", "historico.apagar"): 1,
    ("tela_nix.py", "Nix.limpar", "nix.limpar"): 1,
    ("tela_orfas.py", "Orfas.tirar", "orfas.tirar"): 1,
    ("tela_privacidade.py", "Privacidade.limpar", "navegadores.limpar"): 1,
    ("tela_repetidos.py", "Repetidos.mandar", "repetidos.apagar"): 1,
    ("tela_triturador.py", "Triturador.triturar", "triturador.triturar"): 1,
    ("telas.py", "Aplicativos.apagar_backup", "backups.descartar"): 1,
    ("telas.py", "Aplicativos.remover", "backups.descartar"): 1,
    ("telas.py", "Aplicativos.remover", "fontes.remover"): 1,
    ("telas.py", "Aplicativos.remover", "sobras.remover"): 1,
    ("telas.py", "Limpeza.limpar", "limpeza.limpar"): 2,
    ("telas_sistema.py", "Processos.encerrar", "processos.encerrar"): 1,
}
DESTROEM = {
    "limpeza.apagar", "limpeza.limpar", "limpeza.tirar_flatpaks", "espaco.para_lixeira", "mapa.tirar", "orfas.tirar", "sobras.remover",
    "repetidos.apagar", "triturador.triturar", "triturador.sumir", "navegadores.limpar", "nix.limpar", "fontes.remover", "backups.descartar",
    "historico.apagar", "processos.encerrar",
}

# Onde existe um comando que pede a senha, e quantos: (arquivo, função).
COM_SENHA = {
    ("atualizacoes.py", "buscar_de_novo"): 3,
    ("atualizacoes.py", "comando"): 1,
    ("backups.py", "restaurar"): 1,
    ("fontes.py", "comando"): 4,
    ("instalador.py", "instalar"): 1,
    ("instalador.py", "instalar_flatpak"): 1,
    ("instalador.py", "por_apoio"): 1,
    ("limpeza.py", "comando_raiz"): 1,
    ("novaversao.py", "_trocar_pacote"): 1,
    ("repositorios.py", "alternar"): 1,
    ("servicos.py", "alternar"): 1,
}

# Onde um programa é aberto sem passar por fontes.rodar().
ABREM_PROGRAMA = {
    ("fontes.py", "rodar", "subprocess.run"): 1,
    ("fontes.py", "rodar_vivo", "subprocess.Popen"): 1,
    ("instalador.py", "atalho_de_dentro", "subprocess.run"): 1,
    ("instalador.py", "tirar_de_dentro", "subprocess.Popen"): 1,
    ("janela.py", "principal", "subprocess.Popen"): 1,
    ("lembrete.py", "principal", "subprocess.Popen"): 1,
    ("metadados.py", "qpdf", "subprocess.run"): 1,
    ("nix.py", "chamar", "subprocess.Popen"): 1,
    ("repositorios.py", "alternar", "subprocess.run"): 1,
    ("tela_instalar.py", "Instalar.lancar", "subprocess.Popen"): 1,
    ("telas_inicio.py", "reiniciar", "subprocess.Popen"): 1,
}

USAM_INTERNET = {"arch.py", "novaversao.py"}
ENDERECOS = {"api.github.com", "github.com", "archive.archlinux.org", "dl.flathub.org", "discord.com", "schemas.openxmlformats.org", "exemplo.org"}

# Só estes conhecem a janela. Os três últimos precisam do GLib para avisar, registrar ou se ajeitar no AppImage.
INTERFACE = re.compile(r"(janela|base|animacao|fotos|telas\w*|tela_\w+|appimage|lembrete|registro)\.py$")

# O que já vem marcado na Limpeza, e o que é limpo em bloco, sem escolher item por item.
JA_MARCADAS = {"lixeira", "miniaturas", "pacotes"}
EM_BLOCO = {"falhas", "pacotes", "recentes", "registros", "sobras"}
# Sem estes, o computador pode não ligar, não conectar ou não se atualizar.
INTOCAVEIS = {"apt", "dpkg", "dnf5", "rpm", "systemd", "sudo", "pkexec", "polkit", "dbus", "bash", "NetworkManager", "network-manager"}
CREDITOS = {"jesga06", "v1cferr", "meursault03"}
MINIMO_DE_TESTES = 393

PERIGOSAS = {"os.unlink", "os.remove", "os.rmdir", "os.removedirs", "os.truncate", "os.kill", "os.killpg", "shutil.rmtree"}
DE_REDE = {"socket", "ssl", "http", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc"}


class Arquivo:
    def __init__(self, caminho, raiz):
        self.nome = os.path.relpath(caminho, raiz)
        self.curto = os.path.basename(caminho)
        with open(caminho, encoding="utf-8") as arq:
            self.arvore = ast.parse(arq.read(), caminho)
        self.todos = list(ast.walk(self.arvore))
        self.definidos = {getattr(n, "name", None) or getattr(n, "id", None) for n in self.todos}
        self.pais = {filho: no for no in self.todos for filho in ast.iter_child_nodes(no)}
        self.apelidos = {}  # nome usado no arquivo: nome de verdade
        for no in self.todos:
            if isinstance(no, ast.Import):
                for a in no.names:
                    self.apelidos[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(no, ast.ImportFrom):
                for a in no.names:
                    self.apelidos[a.asname or a.name] = f"{no.module}.{a.name}" if no.module else a.name

    def nos(self, *tipos):
        return [no for no in self.todos if isinstance(no, tipos)]

    def funcao(self, no):
        """A função de fora, com a classe. O que está dentro de uma função pertence a ela."""
        nomes = []
        while no in self.pais:
            no = self.pais[no]
            if isinstance(no, (ast.FunctionDef, ast.ClassDef)):
                nomes.append((no.name, isinstance(no, ast.ClassDef)))
        nomes.reverse()
        corte = next((i for i, (_, classe) in enumerate(nomes) if not classe), len(nomes))
        return ".".join(n for n, _ in nomes[:corte + 1])

    def chamada(self, no):
        """`rm(x)` vira `os.remove` quando veio de `from os import remove as rm`."""
        partes = []
        while isinstance(no, ast.Attribute):
            partes.append(no.attr)
            no = no.value
        if not isinstance(no, ast.Name):
            return ""
        return ".".join([self.apelidos.get(no.id, no.id), *reversed(partes)]).removeprefix("faxina.")


def fora_da_lista(arq, achados, lista, regra, texto):
    """`achados` é [(chave, nó)]. Reclama do que passa da quantidade revisada."""
    contados = Counter()
    for chave, no in achados:
        contados[chave] += 1
        if contados[chave] > lista.get(chave, 0):
            yield Problema(arq.nome, no.lineno, regra, texto.format(chave[-1]))


def apagar(arq):
    achados = [((arq.curto, arq.funcao(n), arq.chamada(n.func)), n) for n in arq.nos(ast.Call) if arq.chamada(n.func) in PERIGOSAS]
    yield from fora_da_lista(arq, achados, APAGAM, "apagar",
                             "{} em um lugar que ninguém revisou. Use limpeza.apagar() ou espaco.para_lixeira(), que já têm as travas.")
    for n in arq.nos(ast.Call):
        if isinstance(n.func, ast.Attribute) and n.func.attr in ("unlink", "rmdir") and arq.chamada(n.func) not in PERIGOSAS:
            yield Problema(arq.nome, n.lineno, "apagar", f".{n.func.attr}() apaga sem passar pelas travas. Use limpeza.apagar() ou espaco.para_lixeira().")


def perguntar(arq):
    if not INTERFACE.match(arq.curto):
        return
    achados = [((arq.curto, arq.funcao(n), arq.chamada(n)), n) for n in arq.nos(ast.Attribute, ast.Name) if arq.chamada(n) in DESTROEM]
    yield from fora_da_lista(arq, achados, TELAS_QUE_APAGAM, "perguntar",
                             "{} chamado de um lugar novo. Confira se a pessoa vê a lista e confirma antes, e então acrescente em TELAS_QUE_APAGAM.")


def montado(no):
    """Texto montado com algo de fora: f-string, format, % ou replace."""
    for n in ast.walk(no):
        if isinstance(n, ast.JoinedStr) or isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("format", "format_map", "replace") \
                and not all(isinstance(a, ast.Constant) for a in n.args):  # trocar um texto fixo por outro não traz nada de fora
            return True
    return False


def senha(arq):
    listas = [n for n in arq.nos(ast.List, ast.Tuple) if n.elts and isinstance(n.elts[0], ast.Constant) and n.elts[0].value == "pkexec"]
    achados = [((arq.curto, arq.funcao(n)), n) for n in listas]
    yield from fora_da_lista(arq, achados, COM_SENHA, "senha",
                             "Comando com senha em um lugar novo ({}). Precisa de revisão, e então entra em COM_SENHA.")
    for lista in listas:
        roteiro = next((lista.elts[i + 1] for i, e in enumerate(lista.elts[:-1]) if isinstance(e, ast.Constant) and e.value == "-c"), None)
        if roteiro is None:
            continue
        # As variáveis que formam o roteiro, na mesma função ou no arquivo, também precisam ser texto fixo.
        nomes, vistos, partes = {n.id for n in ast.walk(roteiro) if isinstance(n, ast.Name)}, set(), [roteiro]
        while nomes - vistos:
            nome = (nomes - vistos).pop()
            vistos.add(nome)
            for n in arq.nos(ast.Assign, ast.AugAssign):
                alvos = n.targets if isinstance(n, ast.Assign) else [n.target]
                if any(isinstance(a, ast.Name) and a.id == nome for a in alvos) and arq.funcao(n) in ("", arq.funcao(lista)):
                    partes.append(n.value)
            for n in arq.nos(ast.Call):
                if isinstance(n.func, ast.Attribute) and n.func.attr in ("append", "extend", "insert") and isinstance(n.func.value, ast.Name) \
                        and n.func.value.id == nome and arq.funcao(n) == arq.funcao(lista):
                    partes.extend(n.args)
        for p in partes:
            if montado(p):
                yield Problema(arq.nome, p.lineno, "senha", "O texto de um comando com senha está sendo montado na hora. "
                               "Deixe o texto fixo e passe o dado como argumento separado (\"$1\").")


def programas(arq):
    chamadas = [(arq.chamada(n.func), n) for n in arq.nos(ast.Call)]
    achados = [((arq.curto, arq.funcao(n), q), n) for q, n in chamadas if q in {f"subprocess.{x}" for x in ("run", "Popen", "call", "check_call", "check_output", "getoutput")}]
    yield from fora_da_lista(arq, achados, ABREM_PROGRAMA, "programas", "{} direto. Use fontes.rodar() ou fontes.rodar_vivo(), que cuidam do idioma, do tempo e do registro.")
    for q, n in chamadas:
        if q in ("os.system", "os.popen", "eval", "exec") or q.startswith(("os.exec", "os.spawn")):
            yield Problema(arq.nome, n.lineno, "programas", f"{q}() não é usado no Faxina: um texto de fora poderia virar comando.")
        if any(k.arg == "shell" and not (isinstance(k.value, ast.Constant) and not k.value.value) for k in n.keywords):
            yield Problema(arq.nome, n.lineno, "programas", "shell=True deixa um nome de arquivo virar comando. Passe uma lista de argumentos.")


def importados(arq):
    for n in arq.nos(ast.Import):
        yield from ((a.name, n) for a in n.names)
    for n in arq.nos(ast.ImportFrom):
        if not n.level:
            yield from ((f"{n.module}.{a.name}", n) for a in n.names)


def dependencias(arq):
    for nome, n in importados(arq):
        if nome.split(".")[0] not in sys.stdlib_module_names | {"gi", "faxina"}:
            yield Problema(arq.nome, n.lineno, "dependencias", f"{nome.split('.')[0]} não vem com o Python. Dependência nova precisa ser combinada antes.")


def internet(arq):
    if arq.curto not in USAM_INTERNET:
        for nome, n in importados(arq):
            if nome.split(".")[0] in DE_REDE or nome.startswith("urllib.request") or nome == "urllib":
                yield Problema(arq.nome, n.lineno, "internet", f"{nome} usa a internet. O Faxina promete não enviar nada, então isso precisa ser combinado antes.")
    for n in arq.nos(ast.Constant):
        if isinstance(n.value, str):
            for casa in re.findall(r"https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,})", n.value):
                if casa not in ENDERECOS:
                    yield Problema(arq.nome, n.lineno, "internet", f"Endereço novo: {casa}. Se estiver certo, acrescente em ENDERECOS.")


def camadas(arq):
    if INTERFACE.match(arq.curto) or arq.curto == "faxina.py":
        return
    for n in arq.nos(ast.Import, ast.ImportFrom):
        modulo = getattr(n, "module", "") or ""
        nomes = [modulo.split(".")[0], *(a.name.split(".")[0] for a in n.names)] if getattr(n, "level", 0) or modulo else [a.name.split(".")[0] for a in n.names]
        achou = next((x for x in nomes if x == "gi" or x in ("base", "janela") and getattr(n, "level", 0) or x.startswith("tela") and getattr(n, "level", 0)), "")
        if achou:
            yield Problema(arq.nome, n.lineno, "camadas", f"A lógica não conhece a janela, mas aqui ela importa {achou}. Leve essa parte para um arquivo tela_*.py.")


def constante(arq, nome):
    """O valor de uma constante do arquivo, com a linha."""
    for n in arq.arvore.body:
        if isinstance(n, ast.Assign) and any(isinstance(a, ast.Name) and a.id == nome for a in n.targets):
            return n.value, n.lineno
    return None, 1


def conjunto(arq, nome):
    valor, linha = constante(arq, nome)
    try:
        return set(ast.literal_eval(valor)), linha
    except (ValueError, TypeError):
        return None, linha


def limpeza_segura(arquivos):
    arq = arquivos["limpeza.py"]
    bloco, linha = conjunto(arq, "ATOMICAS")
    if bloco is None or not bloco <= EM_BLOCO:
        yield Problema(arq.nome, linha, "limpeza", "Categoria nova limpa em bloco. A pessoa precisa poder escolher item por item.")
    lixeira, linha = conjunto(arq, "VAO_PARA_LIXEIRA")
    if lixeira is None or "jogos_dados" not in lixeira:
        yield Problema(arq.nome, linha, "limpeza", "Os prefixos de jogos podem ter progresso salvo, então precisam ir para a lixeira.")
    categorias, linha = constante(arq, "CATEGORIAS")
    if not isinstance(categorias, ast.List):
        yield Problema(arq.nome, linha, "limpeza", "Não encontrei a lista CATEGORIAS para conferir.")
        return
    for c in categorias.elts:
        dados = [a.value if isinstance(a, ast.Constant) else None for a in c.args]
        if len(dados) < 5 or dados[4] is not False and dados[0] not in JA_MARCADAS:
            yield Problema(arq.nome, c.lineno, "limpeza", f"A categoria {dados[0]} já viria marcada. Só marque sozinho o que não faz falta para ninguém.")


def sistema_seguro(arquivos):
    arq = arquivos["fontes.py"]
    protegidos, linha = conjunto(arq, "PROTEGIDOS")
    faltam = INTOCAVEIS - (protegidos or set())
    if faltam:
        yield Problema(arq.nome, linha, "sistema", f"Sem proteção: {', '.join(sorted(faltam))}. Remover um deles pode quebrar o computador da pessoa.")


def ler(raiz, nome):
    try:
        with open(os.path.join(raiz, nome), encoding="utf-8") as arq:
            return arq.read()
    except OSError:
        return ""


def creditos(raiz, arquivos):
    arq = arquivos["__init__.py"]
    valor, linha = constante(arq, "CONTRIBUIDORES")
    pessoas = {p[0] for p in ast.literal_eval(valor)} if valor else set()
    leiame = ler(raiz, "README.md")
    for p in sorted(CREDITOS - pessoas):
        yield Problema(arq.nome, linha, "creditos", f"O crédito de @{p} sumiu.")
    for p in sorted(pessoas | CREDITOS):
        if f"https://github.com/{p})" not in leiame:
            yield Problema("README.md", 1, "creditos", f"@{p} não aparece em Quem faz.")


def novidades(raiz):
    """A publicação procura o título `## 0.25.0` para montar o texto do lançamento."""
    linhas = ler(raiz, "NOVIDADES.md").splitlines()
    versoes = []
    for i, linha in enumerate(linhas, 1):
        if linha.startswith("## "):
            m = re.fullmatch(r"## (\d+)\.(\d+)\.(\d+)", linha)
            if not m:
                yield Problema("NOVIDADES.md", i, "novidades", f"Título fora do formato: {linha!r}. Use só o número, como em ## 0.25.0.")
                continue
            versoes.append(tuple(map(int, m.groups())))
            if len(versoes) > 1 and versoes[-1] >= versoes[-2]:
                yield Problema("NOVIDADES.md", i, "novidades", "A versão mais nova fica em cima, sem repetir.")
    if not versoes:
        yield Problema("NOVIDADES.md", 1, "novidades", "Não encontrei nenhuma versão. A publicação precisa deste arquivo.")


def testes(raiz):
    quantos = len(re.findall(r"^    def test_", ler(raiz, "testes/teste_fontes.py"), re.M))
    if quantos < MINIMO_DE_TESTES:
        yield Problema("testes/teste_fontes.py", 1, "testes", f"Há {quantos} testes, e antes eram {MINIMO_DE_TESTES}. Teste não se apaga para o resto passar.")


def guias(raiz, arquivos):
    """Um guia que cita uma função que não existe mais ensina a IA a inventar."""
    for guia in ("AGENTS.md", "GUARDRAILS.md"):
        texto = ler(raiz, guia)
        if not texto:
            yield Problema(guia, 1, "guias", "Este arquivo sumiu.")
        for i, linha in enumerate(texto.splitlines(), 1):
            for modulo, nome in re.findall(r"`(\w+)\.([A-Za-z_]+)(?=[(`])", linha):
                arq = arquivos.get(modulo + ".py")
                if arq and nome != "py" and nome not in arq.definidos:
                    yield Problema(guia, i, "guias", f"{modulo}.{nome} não existe mais no código.")
            for destino in re.findall(r"\]\((?!https?://)([^)#]+)", linha):
                if not os.path.exists(os.path.join(raiz, destino)):
                    yield Problema(guia, i, "guias", f"O link para {destino} não leva a lugar nenhum.")


def conferir(raiz=AQUI):
    caminhos = [os.path.join(raiz, "faxina.py"), *sorted(glob.glob(os.path.join(raiz, "faxina", "**", "*.py"), recursive=True))]
    arquivos = {os.path.basename(c): Arquivo(c, raiz) for c in caminhos}
    achados = []
    for arq in arquivos.values():
        for regra in (apagar, perguntar, senha, programas, dependencias, internet, camadas):
            achados.extend(regra(arq))
    for grupo in (limpeza_segura(arquivos), sistema_seguro(arquivos), creditos(raiz, arquivos), novidades(raiz), testes(raiz), guias(raiz, arquivos)):
        achados.extend(grupo)
    return sorted(set(achados))


def principal():
    achados = conferir()
    for p in achados:
        print(f"{p.arquivo}:{p.linha}  [{p.regra}] {p.texto}")
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error file={p.arquivo},line={p.linha},title=Trava: {p.regra}::{p.texto}")
    print(f"\n{len(achados)} problema(s). O que fazer está em GUARDRAILS.md." if achados else "Todas as travas do Faxina estão de pé.")
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(principal())
