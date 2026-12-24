# SPDX-License-Identifier: MIT
"""Cena da vassoura varrendo, como lista de formas. Não depende do GTK.

Usa as formas de maquina.py e mais uma: ("giro", x, y, graus, [formas]), que gira em volta do ponto.
"""

import math

LARGURA, ALTURA = 400, 230
CHAO = 190
PASSO = 105  # velocidade com que o chão passa
CONTATO = 216  # onde as cerdas encontram a sujeira
VOO = 0.6  # segundos até a sujeira varrida sumir
ESPACO = 39  # distância média entre uma sujeira e outra

CORES = {
    True: {"cabo": "#c89b6d", "cabo_luz": "#e0b98f", "gola": "#26a269", "gola_luz": "#33d17a", "cerda": "#f5c211", "cerda2": "#e0a800", "chao": "#6b6b72",
           "risco": "#4d4d53", "po": "#9a9aa2", "po2": "#7e7e87", "papel": "#eeeef3", "vinco": "#b4b7c6", "titulo": "#5b8def", "brilho": "#ffe36b", "sombra": "#000000"},
    False: {"cabo": "#a9764a", "cabo_luz": "#c99a6e", "gola": "#1f8a58", "gola_luz": "#2ec27e", "cerda": "#f2b800", "cerda2": "#d99a00", "chao": "#b9bbc4",
            "risco": "#d8d9df", "po": "#a3a5b0", "po2": "#8a8c98", "papel": "#d3e0f8", "vinco": "#8ea3cc", "titulo": "#1c71d8", "brilho": "#e5a50a", "sombra": "#000000"},
}


def acaso(n, q=0):
    v = math.sin(n * 127.1 + q * 311.7) * 43758.5453
    return v - math.floor(v)


def ret(x, y, w, h, raio, cor, opaco=1.0):
    return ("ret", x, y, w, h, raio, cor, opaco)


def bola(x, y, r, cor, opaco):
    return ret(x - r, y - r, 2 * r, 2 * r, r, cor, opaco)


def sujeira(n, x, y, giro, escala, opaco, c):
    """Poeira, papel amassado, folhinha ou farelos, conforme o número. (x, y) é onde encosta no chão."""
    tipo, s = (0, 1, 3, 2, 0, 3)[n % 6], escala * (0.85 + 0.35 * acaso(n))
    if tipo == 0:
        formas = [bola(x - 7 * s, y - 6 * s, 6 * s, c["po2"], opaco), bola(x + 6 * s, y - 5 * s, 5 * s, c["po2"], opaco), bola(x, y - 9 * s, 8 * s, c["po"], opaco)]
    elif tipo == 1:
        formas = [ret(x - 9 * s, y - 18 * s, 18 * s, 18 * s, 6 * s, c["papel"], opaco),
                  ("giro", x, y - 9 * s, 35, [ret(x - 6 * s, y - 11 * s, 12 * s, 1.8 * s, 0.8 * s, c["vinco"], opaco), ret(x - 2 * s, y - 6 * s, 9 * s, 1.8 * s, 0.8 * s, c["vinco"], opaco)])]
    elif tipo == 2:
        formas = [ret(x - 11 * s, y - 28 * s, 22 * s, 28 * s, 3 * s, c["papel"], opaco), ret(x - 7 * s, y - 23 * s, 9 * s, 2.4 * s, 1.2 * s, c["titulo"], opaco),
                  *(ret(x - 7 * s, y - (17 - 5 * k) * s, (14 - 3 * (k == 2)) * s, 2 * s, s, c["vinco"], opaco) for k in range(3))]
    else:
        formas = [bola(x + (k - 2) * 6 * s, y - (2 + 3 * acaso(n, k)) * s, (1.4 + 1.4 * acaso(k, n)) * s, c["po" if k % 2 else "po2"], opaco) for k in range(5)]
    return ("giro", x, y - 9 * s, giro, formas)


def lugar(n):
    return CONTATO + 14 + n * ESPACO + 16 * acaso(n, 7)


def desligar(t):
    """(quantas sujeiras ainda entram, quando a última some). O que mal apareceu na borda não conta."""
    n = 0
    while lugar(n) - PASSO * t < LARGURA - 70:
        n += 1
    return n, max(t, (lugar(n - 1) - CONTATO) / PASSO + VOO if n else 0)


def desenhar(t, escuro=True, ligada=True, limite=None):
    c = CORES[escuro]
    if not ligada:
        t, limite = 0.0, 0
    formas = [ret(14, CHAO, LARGURA - 28, 3, 1.5, c["chao"])]
    # Riscos do chão andando dão a sensação de avanço.
    for k in range(6):
        x = (k * 74 - PASSO * t) % (LARGURA + 44) - 30
        formas.append(ret(x, CHAO + 11 + 7 * (k % 2), 26, 2.5, 1.2, c["risco"], borda(x + 13)))
    # Atrás da vassoura, o chão limpo brilha.
    for k in range(4):
        ciclo = t * 0.9 + k * 0.37
        vida, volta = ciclo % 1, int(ciclo)
        if ligada and t > 0.5 + k * 0.2:
            formas += estrela(28 + 92 * acaso(volta, k), CHAO - 14 - 70 * acaso(k, volta), 9 * math.sin(vida * math.pi), c["brilho"])
    primeiro = max(0, int((PASSO * (t - VOO) - 30) / ESPACO) - 1)
    for n in range(primeiro, primeiro + 12):
        if limite is not None and n >= limite:
            break
        x = lugar(n) - PASSO * t
        if x > LARGURA:
            continue
        if x >= CONTATO:
            formas.append(sujeira(n, x, CHAO, 0, 1, borda(x), c))
        elif (tau := (CONTATO - x) / PASSO) < VOO:
            # Varrida: sobe em arco, gira e some.
            resto = 1 - tau / VOO
            formas.append(sujeira(n, CONTATO + (70 + 60 * acaso(n, 3)) * tau, CHAO - (210 + 90 * acaso(n, 5)) * tau + 260 * tau * tau, 420 * tau, 0.4 + 0.6 * resto, resto, c))
    balanco = math.sin(t * 2 * math.pi / 0.8) if ligada else 0.25
    formas.append(vassoura(168, 8, 5 - 11 * balanco, 9 * math.cos(t * 2 * math.pi / 0.8) if ligada else 0, c))
    return formas


def borda(x):
    """Some aos poucos perto das laterais."""
    return max(0.0, min(1.0, (x - 6) / 40, (LARGURA - 6 - x) / 60))


def estrela(x, y, r, cor):
    if r < 0.8:
        return []
    return [ret(x - r * 0.14, y - r, r * 0.28, 2 * r, r * 0.14, cor), ret(x - r, y - r * 0.14, 2 * r, r * 0.28, r * 0.14, cor),
            ("giro", x, y, 45, [ret(x - r * 0.3, y - r * 0.3, r * 0.6, r * 0.6, r * 0.1, cor)])]


def vassoura(x, y, graus, atraso, c):
    """Gira pelo topo do cabo. As cerdas dobram um pouco depois do cabo, como na vida real."""
    gola, cerdas = y + 122, []
    for k in range(-5, 6):
        cor = c["cerda"] if k % 2 == 0 else c["cerda2"]
        cerdas.append(("giro", x + k * 4.2, gola + 8, -k * 3.6 + atraso, [ret(x + k * 4.2 - 3.4, gola + 6, 6.8, 54 - abs(k) * 0.9, 3, cor)]))
    return ("giro", x, y, graus, [
        ret(x - 4.5, y, 9, 126, 4.5, c["cabo"]), ret(x - 2.6, y + 5, 2.6, 114, 1.3, c["cabo_luz"]),
        *cerdas,
        ret(x - 25, gola, 50, 17, 7, c["gola"]), ret(x - 21, gola + 3, 42, 4, 2, c["gola_luz"])])
