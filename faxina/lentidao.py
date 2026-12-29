# SPDX-License-Identifier: MIT
"""Diz o que está pesando no computador agora, em linguagem simples. Só lê."""

import os
import re
import shutil
import time
from dataclasses import dataclass, field

from . import inicio, pecas, processos, registro, sistema, verificacao
from .fontes import tamanho_legivel
from .verificacao import ATENCAO, INFO, Resultado


@dataclass
class Leitura:
    cpu: float = 0.0
    grupos: list = field(default_factory=list)
    memoria: tuple = (0, 1)  # usada, total
    troca: tuple = (0, 0)  # usada, total
    disco: tuple = (1, 1)  # livre, total
    espera_disco: float = 0.0  # % do tempo em que algo ficou parado esperando o disco
    disco_antigo: bool = False
    ao_iniciar: int = 0
    ligado: float = 0.0
    calor: object = None  # pecas.Calor
    freou: bool = False  # diminuiu a velocidade para esfriar durante a observação


def troca(texto):
    v = {m[1]: int(m[2]) * 1024 for m in re.finditer(r"^(Swap\w+):\s+(\d+) kB", texto, re.M)}
    total = v.get("SwapTotal", 0)
    return total - v.get("SwapFree", 0), total


def pressao(texto):
    m = re.search(r"^some avg10=([\d.]+)", texto, re.M)
    return float(m[1]) if m else 0.0


def gira(caminho="/"):
    """Verdadeiro para HD, falso para SSD ou quando não dá para saber."""
    try:
        n = os.stat(caminho).st_dev
        base = os.path.realpath(f"/sys/dev/block/{os.major(n)}:{os.minor(n)}")
    except OSError:
        return False
    for pasta in (base, os.path.dirname(base)):
        if valor := sistema._ler(pasta + "/queue/rotational").strip():
            return valor == "1"
    return False


def medir(espera=3.0):
    leitor = processos.Leitor()
    leitor.ler()  # a primeira leitura monta a lista de programas, o que gasta processador
    leitor.ler()
    freadas = pecas.vezes_que_freou()
    antes = sistema.tempos_cpu(sistema._ler("/proc/stat"))
    time.sleep(espera)
    depois = sistema.tempos_cpu(sistema._ler("/proc/stat"))
    grupos, disco = leitor.ler(), shutil.disk_usage(os.path.expanduser("~"))
    return Leitura(sistema.porcento(depois[0] - antes[0], depois[1] - antes[1]), grupos, sistema.ler_memoria(),
                   troca(sistema._ler("/proc/meminfo")), (disco.free, disco.used + disco.free), pressao(sistema._ler("/proc/pressure/io")),
                   gira(), sum(i.ativo for i in inicio.listar()), sistema.Medidor._uptime(),
                   pecas.temperatura(), freadas is not None and (pecas.vezes_que_freou() or 0) > freadas)


def avaliar(d):
    achados = []
    livre = 1 - sistema.porcento(*d.memoria)
    maior = max(d.grupos, key=lambda g: g.memoria, default=None)
    na_troca = d.troca[1] and d.troca[0] / d.troca[1] > 0.4
    if livre < 0.1 or (livre < 0.2 and na_troca):
        quem = f"O {maior.nome} é o que mais usa: {tamanho_legivel(maior.memoria)}. " if maior and maior.memoria else ""
        achados.append(Resultado("memoria", ATENCAO, "Falta memória", quem + "Feche o que não estiver usando", "Ver programas", "processos"))
    elif maior and maior.memoria > d.memoria[1] * 0.35:
        achados.append(Resultado("memoria", INFO, f"O {maior.nome} usa bastante memória",
                                 f"São {tamanho_legivel(maior.memoria)}, {maior.memoria / d.memoria[1] * 100:.0f}% do total. Fechar e abrir de novo costuma aliviar",
                                 "Ver programas", "processos"))
    if d.freou:
        achados.append(Resultado("calor", ATENCAO, "O processador ficou mais lento por causa do calor",
                                 (f"Ele está a {d.calor.graus:.0f} °C e " if d.calor else "Ele ") + "diminui a velocidade para se proteger", "Ver o que fazer", "calor"))
    elif d.calor and pecas.nivel(d.calor) == pecas.DEMAIS:
        achados.append(Resultado("calor", ATENCAO, "O processador está quente demais",
                                 f"{d.calor.graus:.0f} °C, perto do limite. Para se proteger, ele pode ficar mais lento", "Ver o que fazer", "calor"))
    pesados = sorted((g for g in d.grupos if g.cpu >= 0.25), key=lambda g: -g.cpu)[:2]
    for g in pesados:
        achados.append(Resultado("cpu-" + g.chave, ATENCAO, f"O {g.nome} está ocupando o processador",
                                 f"{g.cpu * 100:.0f}% neste momento. Se você não pediu nada pesado a ele, feche e abra de novo", "Ver programas", "processos"))
    if d.cpu >= 0.7 and not pesados:
        achados.append(Resultado("sistema", ATENCAO, "O sistema está ocupado por dentro",
                                 "Pode ser uma atualização ou a organização dos arquivos. Espere alguns minutos e veja de novo"))
    if d.espera_disco >= 20:
        achados.append(Resultado("espera", ATENCAO, "O disco não está dando conta",
                                 "Os programas estão esperando por ele. Evite abrir várias coisas ao mesmo tempo"))
    cheio = verificacao.espaco(*d.disco)
    if cheio.estado == ATENCAO:
        achados.append(cheio)
    if d.ao_iniciar >= 6:
        achados.append(Resultado("inicio", INFO, f"{d.ao_iniciar} programas abrem junto com o sistema",
                                 "Desligue os que você não usa sempre", "Escolher", "inicio"))
    if d.ligado >= 14 * 86400:
        achados.append(Resultado("ligado", INFO, f"Ligado há {int(d.ligado // 86400)} dias sem reiniciar", "Reiniciar costuma ajudar",
                                 "Reiniciar", "reiniciar"))
    if d.disco_antigo:
        achados.append(Resultado("hd", INFO, "O disco parece ser um HD comum",
                                 "É o tipo mais lento de disco. Trocar por um SSD é o que mais costuma acelerar um computador"))
    if registro.depurando():
        registro.depurar(
            "lentidao", "avaliar",
            cpu_pct=int(d.cpu * 100),
            mem_livre_pct=int(livre * 100),
            swap_usada_pct=int(d.troca[0] / d.troca[1] * 100) if d.troca[1] else 0,
            espera_disco=round(d.espera_disco, 1),
            disco_antigo=d.disco_antigo,
            ao_iniciar=d.ao_iniciar,
            ligado_dias=int(d.ligado // 86400),
            ids=",".join("cpu" if r.id.startswith("cpu-") else r.id for r in achados),
        )
    return sorted(achados, key=lambda r: r.estado != ATENCAO)


def resumir(achados):
    """(título, frase) do topo da janela."""
    if any(r.estado == ATENCAO for r in achados):
        return "Achei o que está pesando", "Comece pelo primeiro da lista"
    if achados:
        return "Nada grave agora", "Mas isto pode ajudar"
    return "Nada está pesando agora", ("Se ele só fica lento às vezes, volte aqui bem na hora. "
                                       "Se for só em sites, o problema pode ser a internet.")


def examinar():
    return avaliar(medir())
