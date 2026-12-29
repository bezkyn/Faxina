# SPDX-License-Identifier: MIT
"""Preferências em ~/.config/faxina/config.json: pastas protegidas, tema e sites que continuam conectados."""

import json
import os

from . import registro

TEMAS = ("sistema", "claro", "escuro")


def arquivo():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "faxina", "config.json")


def ler():
    """Um arquivo ilegível gera erro, em vez de virar 'nada protegido'."""
    try:
        with open(arquivo(), encoding="utf-8") as arq:
            dados = json.load(arq)
        if not isinstance(dados, dict) or not isinstance(dados.get("protegidas", []), list):
            raise ValueError
    except FileNotFoundError:
        return {}
    except ValueError as e:
        registro.aviso("config", "config_ilegivel", exc_tipo=type(e).__name__)
        raise ValueError(f"As preferências em {arquivo()} estão ilegíveis.") from e
    return dados


def mudar(**valores):
    """Troca só o que foi pedido e mantém o resto."""
    dados, caminho = {**ler(), **valores}, arquivo()
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho + ".novo", "w", encoding="utf-8") as arq:
        json.dump(dados, arq, ensure_ascii=False, indent=1)
    os.replace(caminho + ".novo", caminho)


def tema():
    """'sistema', 'claro' ou 'escuro'."""
    try:
        valor = ler().get("tema")
    except (OSError, ValueError) as e:
        registro.aviso("config", "config_tema_fallback", dedup="config_tema_fallback", exc_tipo=type(e).__name__, errno=getattr(e, "errno", None))
        valor = None
    return valor if valor in TEMAS else "sistema"


def protegidas():
    return [p for p in ler().get("protegidas", []) if isinstance(p, str) and p.startswith("/")]


def cookies_mantidos():
    """Sites cujos cookies nunca são apagados. Um arquivo ilegível gera erro, em vez de virar 'nenhum'."""
    sites = ler().get("cookies_mantidos", [])
    if not isinstance(sites, list):
        registro.aviso("config", "config_ilegivel", campo="cookies_mantidos")
        raise ValueError(f"As preferências em {arquivo()} estão ilegíveis.")
    return [s for s in sites if isinstance(s, str) and s]


def manter_cookies(site, sim):
    atuais = set(cookies_mantidos()) - {site}
    mudar(cookies_mantidos=sorted(atuais | {site} if sim else atuais))


def gravar(lista):
    mudar(protegidas=sorted(set(lista)))


def proteger(pasta):
    pasta = os.path.abspath(pasta)
    if pasta in ("/", os.path.expanduser("~")):
        raise ValueError("Escolha uma pasta mais específica. Assim a limpeza não teria nada para apagar.")
    gravar([*protegidas(), pasta])


def desproteger(pasta):
    gravar([p for p in protegidas() if p != pasta])
