# SPDX-License-Identifier: MIT
"""Idiomas da interface. O português do Brasil está no código; os outros ficam em idiomas/<idioma>/faxina.po.

    from .idiomas import tr, trn
    tr("Remover {nome}?", nome=app.nome)
    trn("1 item", "{n} itens", len(itens))

O texto entre aspas é sempre fixo: é ele que liga a frase à tradução. O que muda vai como argumento.
O idioma é escolhido uma vez, quando o Faxina abre. Sem tradução, vale o inglês, e sem o inglês, o português.
"""

import gettext
import json
import os
import re

PADRAO, RESERVA = "pt_BR", "en"
PASTA = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "idiomas")
CAMPO = re.compile(r"\{(\w*)[^{}]*\}")
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


class Catalogo:
    def __init__(self, textos=None, cabecalho=None):
        self.textos, self.cabecalho = textos or {}, cabecalho or {}
        self.decimal = self.cabecalho.get("X-Faxina-Decimal", ".")
        self.nome = self.cabecalho.get("X-Faxina-Nome", "")
        regra = re.search(r"plural=([^;]+)", self.cabecalho.get("Plural-Forms", ""))
        self.plural = gettext.c2py(regra[1].strip()) if regra else lambda n: int(n != 1)


def ler_po(texto):
    """[(campos, marcas)] de um arquivo .po. `campos` tem msgid, msgid_plural e msgstr[0], msgstr[1]..."""
    entradas, campos, marcas, atual = [], {}, set(), None

    def fechar():
        if "msgid" in campos:
            entradas.append((dict(campos), set(marcas)))
        campos.clear()
        marcas.clear()

    for n, linha in enumerate(texto.splitlines(), 1):
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            if atual and atual.startswith("msgstr"):
                fechar()
            atual = None
            if linha.startswith("#,"):
                marcas.update(m.strip() for m in linha[2:].split(","))
            continue
        m = re.fullmatch(r'(?:(msgctxt|msgid_plural|msgid|msgstr(?:\[\d\])?)\s+)?"((?:[^"\\]|\\.)*)"', linha)
        if not m or not (m[1] or atual):
            raise ValueError(f"linha {n}: não entendi {linha[:60]!r}")
        if m[1]:
            if m[1] == "msgid" and "msgid" in campos:
                fechar()
            atual = "msgstr[0]" if m[1] == "msgstr" else m[1]
            campos[atual] = ""
        campos[atual] += re.sub(r"\\(.)", lambda e: ESCAPES.get(e[1], e[0]), m[2])
    fechar()
    return entradas


def catalogo(texto):
    textos, cabecalho = {}, {}
    for campos, marcas in ler_po(texto):
        formas = [v for k, v in sorted(campos.items()) if k.startswith("msgstr")]
        if not campos["msgid"]:
            cabecalho = dict(x.split(": ", 1) for x in "".join(formas).splitlines() if ": " in x)
        elif "fuzzy" not in marcas and formas and all(formas):  # "fuzzy" é uma tradução que ainda precisa ser conferida
            textos[campos["msgid"]] = formas
    return Catalogo(textos, cabecalho)


def abrir(idioma):
    """O catálogo de um idioma. Um arquivo que não dá para ler não impede o Faxina de abrir."""
    if idioma == PADRAO:
        return Catalogo(cabecalho={"X-Faxina-Decimal": ",", "X-Faxina-Nome": "Português (Brasil)"})
    try:
        with open(os.path.join(PASTA, idioma, "faxina.po"), encoding="utf-8") as arq:
            return catalogo(arq.read())
    except (OSError, ValueError, KeyError):
        return Catalogo()


def existentes():
    """Os idiomas que já têm tradução, com o português na frente."""
    try:
        pastas = sorted(p for p in os.listdir(PASTA) if os.path.isfile(os.path.join(PASTA, p, "faxina.po")))
    except OSError:
        pastas = []
    return [PADRAO, *(p for p in pastas if p != PADRAO)]


def do_computador(ambiente):
    """Os idiomas do computador, do preferido para o menos."""
    principal = ambiente.get("LC_ALL") or ambiente.get("LC_MESSAGES") or ambiente.get("LANG") or ""
    if principal.split(".")[0] in ("", "C", "POSIX"):
        return []
    return [x for x in [*ambiente.get("LANGUAGE", "").split(":"), principal] if x]


def escolher(pedidos, existem):
    """O primeiro idioma pedido que existe. Todo português vira o do Brasil, e o que não existe vira inglês."""
    for pedido in pedidos:
        codigo = re.split(r"[.@]", pedido)[0].replace("-", "_")
        lingua = codigo.split("_")[0].lower()
        if lingua == "pt":
            return PADRAO
        if codigo in existem:
            return codigo
        if lingua in existem:
            return lingua
        if lingua == RESERVA:
            return RESERVA
    return RESERVA


def guardado():
    """O idioma escolhido em Preferências, ou "" para seguir o computador. Lido aqui porque o config.py também usa traduções."""
    pasta = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    try:
        with open(os.path.join(pasta, "faxina", "config.json"), encoding="utf-8") as arq:
            valor = json.load(arq).get("idioma")
    except (OSError, ValueError, AttributeError):
        return ""  # quem avisa que as preferências estão ilegíveis é o config.py
    return valor if isinstance(valor, str) else ""


def usar(idioma):
    """Troca o idioma. Serve para abrir o Faxina e para os testes: as telas já abertas não mudam."""
    global ATUAL, CATALOGOS
    ATUAL = idioma
    CATALOGOS = [abrir(idioma)] if idioma in (PADRAO, RESERVA) else [abrir(idioma), abrir(RESERVA)]


def _formar(modelo, original, valores):
    if not valores:
        return modelo
    try:
        return modelo.format(**valores)
    except (KeyError, IndexError, ValueError):  # uma tradução errada não pode derrubar a tela
        return original.format(**valores)


def tr(texto, **valores):
    """A frase no idioma atual."""
    for c in CATALOGOS:
        if formas := c.textos.get(texto):
            return _formar(formas[0], texto, valores)
    return _formar(texto, texto, valores)


def trn(um, varios, n, **valores):
    """A frase para a quantidade `n`. Cada idioma tem a sua regra de plural."""
    valores["n"] = n
    original = um if n == 1 else varios
    for c in CATALOGOS:
        if formas := c.textos.get(um):
            return _formar(formas[min(c.plural(n), len(formas) - 1)], original, valores)
    return _formar(original, original, valores)


def decimal(numero):
    """'1.5' com o separador do idioma: 1,5 em português."""
    return numero.replace(".", CATALOGOS[0].decimal)


def juntar(nomes):
    """'a, b e c'."""
    nomes = list(nomes)
    if len(nomes) < 2:
        return "".join(nomes)
    return tr("{primeiros} e {ultimo}", primeiros=", ".join(nomes[:-1]), ultimo=nomes[-1])


ATUAL, CATALOGOS = PADRAO, [Catalogo()]
usar(escolher([x for x in (os.environ.get("FAXINA_IDIOMA"), guardado()) if x] or do_computador(os.environ), existentes()))
