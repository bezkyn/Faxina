# SPDX-License-Identifier: MIT
"""Desenho da máquina que tritura papel, como lista de formas. Não depende do GTK, então dá para conferir sem abrir janela.

Formas: ("ret", x, y, largura, altura, raio, cor, opacidade) e ("corte", x, y, largura, altura, [formas]).
"""

import math

LARGURA, ALTURA = 280, 232
CICLO = 1.15  # segundos entre uma folha e outra
PRESSA = 118  # velocidade do papel
FENDA, SAIDA = 106, 140  # onde o papel entra e onde saem as tiras
FOLHA_L, FOLHA_A, TIRAS = 92, 90, 9
COMECO = FENDA - FOLHA_A - 12  # onde a folha aparece
QUEDA = 1.7  # segundos até as tiras de uma folha sumirem
PARADA = 44  # quanto ela já desceu em repouso

CORES = {  # tema escuro
    True: {"folha": "#eeeef3", "dobra": "#c9c9d4", "linha": "#a3a8ba", "titulo": "#5b8def", "corpo": "#5a5a62", "tampa": "#707079", "fenda": "#17171a",
           "faixa": "#c01c28", "sombra": "#000000", "luz": "#33d17a", "luz_parada": "#8a8a92"},
    False: {"folha": "#d3e0f8", "dobra": "#a9bde4", "linha": "#7f94c0", "titulo": "#1c71d8", "corpo": "#6a6d78", "tampa": "#858893", "fenda": "#2b2b30",
            "faixa": "#c01c28", "sombra": "#000000", "luz": "#2ec27e", "luz_parada": "#b9bbc4"},
}
# (posição na folha, começo, fim, cor): o que está "escrito" nela.
ESCRITO = [(13, 12, 48, "titulo"), (28, 12, 80, "linha"), (38, 12, 74, "linha"), (48, 12, 80, "linha"), (58, 12, 60, "linha"), (73, 12, 80, "linha")]


def folha(x, y, c, opaco):
    formas = [("ret", x, y, FOLHA_L, FOLHA_A, 5, c["folha"], opaco), ("ret", x + FOLHA_L - 16, y, 16, 16, 4, c["dobra"], opaco)]
    return formas + [("ret", x + a, y + p, b - a, 4, 2, c[cor], opaco) for p, a, b, cor in ESCRITO]


def tira(n, topo, x, c, t):
    """Uma tira: a mesma folha, cortada, que se afasta das outras e balança ao cair."""
    larga, formas = FOLHA_L / TIRAS, []
    meio = n - (TIRAS - 1) / 2
    passo = 3
    for k in range(0, FOLHA_A, passo):
        y = topo + k
        queda = y - SAIDA
        if queda < -passo or y > ALTURA:
            continue
        queda = max(0, queda)
        desvio = meio * queda * 0.05 + math.sin(queda / 14 + n * 0.55 + t * 4) * min(4.5, queda / 11)
        opaco = max(0.0, min(1.0, (ALTURA - 8 - y) / 34))
        if opaco <= 0:
            continue
        cor = "folha"
        for p, a, b, tinta in ESCRITO:
            if p <= k + 1 < p + 4 and a <= n * larga + larga / 2 <= b:
                cor = tinta
        formas.append(("ret", x + n * larga + 1 + desvio, y, larga - 2.2, passo + 0.5, 0, c[cor], opaco))
    return formas


def ultima_folha(t):
    """Para desligar em `t`: (quantas folhas entram ao todo, quando a última acaba de cair)."""
    folhas = int(t / CICLO) + 1
    return folhas, (folhas - 1) * CICLO + QUEDA


def desenhar(t, escuro=True, ligada=True, folhas=None):
    """Formas do instante `t`. Desligada, a folha espera na fenda. `folhas` é quantas ainda podem entrar."""
    c = CORES[escuro]
    x = (LARGURA - FOLHA_L) / 2
    # Uma folha nova aparece antes de a anterior acabar de cair.
    atual = int(t / CICLO)
    descidas = [(t - n * CICLO) * PRESSA for n in (atual, atual - 1) if n >= 0 and (folhas is None or n < folhas)] if ligada else [PARADA]
    topos = [(COMECO + d, min(1.0, d / 14) if ligada else 1.0) for d in descidas]
    papel = [f for topo, entra in topos if topo < FENDA + 4 for f in folha(x, topo, c, entra)]
    cortando = ligada and any(FENDA - FOLHA_A < topo < FENDA for topo, _ in topos)
    treme = math.sin(t * 55) * 0.7 if cortando else 0
    formas = [("corte", 0, 0, LARGURA, FENDA, papel)]
    if ligada:
        caindo = [f for topo, _ in topos for n in range(TIRAS) for f in tira(n, topo + SAIDA - FENDA, x, c, t)]
        formas.append(("corte", 0, SAIDA - 4, LARGURA, ALTURA - SAIDA + 4, caindo))
    mx, my = 42 + treme, FENDA - 6
    formas += [
        ("ret", mx + 4, my + 5, 188, 42, 13, c["sombra"], 0.22),
        ("ret", mx, my, 196, 42, 13, c["corpo"], 1),
        ("ret", mx, my, 196, 20, 10, c["tampa"], 1),
        ("ret", mx + 40, my + 6, 116, 6, 3, c["fenda"], 1),
        ("ret", mx + 12, my + 27, 172, 5, 2.5, c["faixa"], 1),
        ("ret", mx + 174, my + 6, 7, 7, 3.5, c["luz"] if ligada and (not cortando or int(t * 6) % 2 == 0) else c["luz_parada"], 1),
    ]
    # A parte da folha que ainda não entrou fica na frente da tampa e some na fenda.
    formas.append(("corte", 0, my - 1, LARGURA, FENDA + 4 - my, papel))
    return formas
