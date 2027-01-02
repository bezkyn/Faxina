#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cuida dos arquivos de tradução em idiomas/. Não precisa instalar nada.

    python3 ferramentas/idiomas.py              # junta as frases novas do código em todos os idiomas
    python3 ferramentas/idiomas.py --novo es    # começa um idioma
    python3 ferramentas/idiomas.py --conferir   # só confere, sem mudar nada
"""

import ast
import glob
import os
import re
import string
import sys
from collections import namedtuple

RAIZ = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, RAIZ)
from faxina import idiomas  # noqa: E402

Frase = namedtuple("Frase", "um varios arquivos cuidado")
# Quem chama estas mostra a frase antes de apagar, remover ou pedir a senha.
DELICADAS = {"perguntar", "janela_de_revisao", "frases_da_revisao"}
LIVRES = {("janela.py", "o_que")}  # o que cada pessoa trouxe, de faxina/__init__.py


def fixo(no):
    return no.value if isinstance(no, ast.Constant) and isinstance(no.value, str) else None


def do_codigo(raiz=RAIZ):
    """([Frase], [problema]) com tudo o que o código manda traduzir."""
    achadas, problemas = {}, []

    def anotar(um, varios, arquivo, cuidado):
        antes = achadas.get(um)
        if antes and antes.varios and varios and antes.varios != varios:
            problemas.append(f"{arquivo}: {um!r} tem dois plurais diferentes no código.")
        achadas[um] = Frase(um, varios or (antes.varios if antes else None), sorted({*(antes.arquivos if antes else ()), arquivo}),
                            cuidado or bool(antes and antes.cuidado))

    for caminho in sorted(glob.glob(os.path.join(raiz, "faxina", "*.py"))):
        nome = os.path.basename(caminho)
        with open(caminho, encoding="utf-8") as arq:
            arvore = ast.parse(arq.read(), caminho)
        pais = {f: n for n in ast.walk(arvore) for f in ast.iter_child_nodes(n)}
        for n in ast.walk(arvore):
            if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Name) or n.func.id not in ("tr", "trn"):
                continue
            quantos = 2 if n.func.id == "trn" else 1
            textos = [fixo(a) for a in n.args[:quantos]]
            if None in textos or len(textos) < quantos:
                if (nome, ast.unparse(n.args[0]) if n.args else "") not in LIVRES:
                    problemas.append(f"{nome}:{n.lineno}: {n.func.id}() precisa do texto entre aspas, sem f na frente e sem variável.")
                continue
            dados = {k.arg for k in n.keywords} | ({"n"} if quantos == 2 else set())
            for t in textos:
                if dados and campos(t) - dados:
                    problemas.append(f"{nome}:{n.lineno}: falta passar {', '.join(sorted(campos(t) - dados))} para {t!r}.")
            cuidado, no = False, n
            while no in pais:
                no = pais[no]
                alvo = getattr(no, "func", None) if isinstance(no, ast.Call) else no if isinstance(no, ast.FunctionDef) else None
                cuidado |= (getattr(alvo, "attr", "") or getattr(alvo, "id", "") or getattr(alvo, "name", "")) in DELICADAS
            anotar(textos[0], textos[1] if quantos == 2 else None, nome, cuidado)
    from faxina import CONTRIBUIDORES
    for _, o_que in CONTRIBUIDORES:
        anotar(o_que, None, "__init__.py", False)
    return sorted(achadas.values(), key=lambda f: (f.arquivos[0], f.um)), problemas


def campos(texto):
    try:
        return {nome for _, nome, _, _ in string.Formatter().parse(texto) if nome is not None}
    except ValueError:
        return {"?"}


def conferir(frase, formas, quantas):
    """O que está errado em uma tradução. Lista vazia quando está tudo bem."""
    erros, originais = [], [frase.um, frase.varios or frase.um]
    if len(formas) != (quantas if frase.varios else 1):
        erros.append(f"tem {len(formas)} formas, e este idioma usa {quantas if frase.varios else 1}")
    precisa = campos(originais[1])
    for i, forma in enumerate(formas):
        tem = campos(forma)
        opcionais = {"n"} if frase.varios and i == 0 else set()  # "1 item" não precisa repetir a quantidade
        if tem - precisa or precisa - tem - opcionais:
            erros.append(f"os trechos entre chaves precisam ser os mesmos: {', '.join(sorted(precisa)) or 'nenhum'}")
        original = originais[min(i, 1)]
        if (original[:1] == " ") != (forma[:1] == " ") or (original[-1:] == " ") != (forma[-1:] == " "):
            erros.append("o espaço no começo ou no fim precisa ser igual ao do original")
        if original.count("\n") != forma.count("\n"):
            erros.append("as quebras de linha precisam ser as mesmas")
        if not frase.varios and set(re.findall(r"\d+", original)) != set(re.findall(r"\d+", forma)):
            erros.append("os números precisam ser os mesmos")
        if "%" in original and re.search(r"%[a-zA-Z]", original) and not set(re.findall(r"%[a-zA-Z]", forma)) >= {"%d", "%m"}:
            erros.append("a data precisa ter o dia (%d) e o mês (%m)")
    return list(dict.fromkeys(erros))


def aspas(texto):
    limpo = texto.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{limpo}"'


def escrever(idioma, frases, antes, cabecalho, topo=""):
    """O texto do .po, com as frases na ordem do código."""
    L = [f"# {x}".rstrip() for x in topo.strip().splitlines()]
    L += ['msgid ""', 'msgstr ""', *(aspas(f"{k}: {v}\n") for k, v in cabecalho.items())]
    formas = quantas_formas(cabecalho)
    for f in frases:
        tem, marcas = antes.get(f.um, ([], set()))
        if idioma == idiomas.PADRAO:
            tem, marcas = [f.um, f.varios] if f.varios else [f.um], set()
        L.append("")
        if f.cuidado:
            L.append("#. CUIDADO: aparece antes de apagar ou mudar algo. Precisa dizer exatamente o mesmo que o original.")
        L.append("#: " + " ".join(f.arquivos))
        tipo = {m for m in marcas if m == "fuzzy"} | ({"python-brace-format"} if campos(f.varios or f.um) else set())
        if tipo:
            L.append("#, " + ", ".join(sorted(tipo)))
        L.append("msgid " + aspas(f.um))
        if f.varios:
            L.append("msgid_plural " + aspas(f.varios))
            L += [f"msgstr[{i}] " + aspas(tem[i] if i < len(tem) else "") for i in range(formas)]
        else:
            L.append("msgstr " + aspas(tem[0] if tem else ""))
    return "\n".join(L) + "\n"


def quantas_formas(cabecalho):
    m = re.search(r"nplurals=(\d+)", cabecalho.get("Plural-Forms", ""))
    return int(m[1]) if m else 2


def carregar(idioma):
    """({msgid: (formas, marcas)}, cabeçalho) do arquivo de um idioma."""
    with open(os.path.join(idiomas.PASTA, idioma, "faxina.po"), encoding="utf-8") as arq:
        texto = arq.read()
    entradas = {}
    for c, marcas in idiomas.ler_po(texto):
        entradas[c["msgid"]] = ([v for k, v in sorted(c.items()) if k.startswith("msgstr")], marcas)
    return entradas, idiomas.catalogo(texto).cabecalho


TOPO = """Faxina em {nome}.
Como traduzir: idiomas/COMO-TRADUZIR.md"""
TOPO_PADRAO = """O original do Faxina, em português do Brasil. Serve de modelo para os outros idiomas.
Este arquivo é feito sozinho: para mudar uma frase em português, mude no código e rode ferramentas/idiomas.py."""


def cabecalho_novo(idioma, nome, decimal=".", plural="nplurals=2; plural=(n != 1);"):
    return {"Project-Id-Version": "Faxina", "Language": idioma, "MIME-Version": "1.0", "Content-Type": "text/plain; charset=UTF-8",
            "Content-Transfer-Encoding": "8bit", "Plural-Forms": plural, "X-Faxina-Nome": nome, "X-Faxina-Decimal": decimal}


def montar(idioma, frases):
    if idioma == idiomas.PADRAO:
        return escrever(idioma, frases, {}, cabecalho_novo(idioma, "Português (Brasil)", ","), TOPO_PADRAO)
    antes, cabecalho = carregar(idioma)
    return escrever(idioma, frases, antes, cabecalho, TOPO.format(nome=cabecalho.get("X-Faxina-Nome") or idioma))


def problemas_de(idioma, frases):
    """(erros, quantas faltam) no arquivo de um idioma."""
    tem, cabecalho = carregar(idioma)
    por_texto, erros, faltam = {f.um: f for f in frases}, [], 0
    if not cabecalho.get("X-Faxina-Nome"):
        erros.append("falta o nome do idioma em X-Faxina-Nome, no começo do arquivo")
    for um, f in por_texto.items():
        formas, marcas = tem.get(um, ([], set()))
        if not any(formas) or "fuzzy" in marcas:
            faltam += 1
        else:
            erros += [f"{um[:70]!r}: {e}" for e in conferir(f, formas, quantas_formas(cabecalho))]
    return erros, faltam


def principal(argumentos):
    frases, erros = do_codigo()
    if "--novo" in argumentos:
        idioma = argumentos[argumentos.index("--novo") + 1:][:1]
        if not idioma or not re.fullmatch(r"[a-z]{2,3}(_[A-Z]{2})?", idioma[0]):
            print("Diga o código do idioma, como em --novo es")
            return 1
        pasta = os.path.join(idiomas.PASTA, idioma[0])
        if os.path.exists(os.path.join(pasta, "faxina.po")):
            print("Este idioma já existe.")
            return 1
        os.makedirs(pasta, exist_ok=True)
        with open(os.path.join(pasta, "faxina.po"), "w", encoding="utf-8") as arq:
            arq.write(escrever(idioma[0], frases, {}, cabecalho_novo(idioma[0], ""), TOPO.format(nome=idioma[0])))
        print(f"Pronto: idiomas/{idioma[0]}/faxina.po. Escreva o nome do idioma em X-Faxina-Nome, no começo do arquivo.")
        return 0
    for idioma in idiomas.existentes():
        caminho = os.path.join(idiomas.PASTA, idioma, "faxina.po")
        if "--conferir" not in argumentos:
            novo = montar(idioma, frases)
            os.makedirs(os.path.dirname(caminho), exist_ok=True)
            with open(caminho, "w", encoding="utf-8") as arq:
                arq.write(novo)
        problemas, faltam = problemas_de(idioma, frases)
        erros += [f"idiomas/{idioma}: {e}" for e in problemas]
        print(f"{idioma}: {len(frases) - faltam} de {len(frases)} frases")
    for e in erros:
        print("  " + e)
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
