# SPDX-License-Identifier: MIT
"""Leitura de processador, memória, disco e rede. Só lê, não altera nada."""

import os
import platform
import re
import shutil


def _ler(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as arq:
            return arq.read()
    except OSError:
        return ""


def tempos_cpu(texto):
    """Devolve (ocupado, total) a partir da primeira linha de /proc/stat."""
    n = [int(x) for x in texto.split("\n", 1)[0].split()[1:9]]
    parado = n[3] + n[4]
    return sum(n) - parado, sum(n)


def memoria(texto):
    """Devolve (usada, total) em bytes a partir de /proc/meminfo."""
    v = {m[1]: int(m[2]) * 1024 for m in re.finditer(r"^(\w+):\s+(\d+) kB", texto, re.M)}
    total = v.get("MemTotal", 0)
    return total - v.get("MemAvailable", 0), total


def ler_memoria():
    return memoria(_ler("/proc/meminfo"))


def trafego(texto, fisica=lambda nome: os.path.exists(f"/sys/class/net/{nome}/device")):
    """Soma (recebidos, enviados) das placas de rede reais em /proc/net/dev."""
    recebidos = enviados = 0
    for linha in texto.splitlines():
        nome, sep, resto = linha.partition(":")
        campos = resto.split()
        if sep and len(campos) >= 9 and fisica(nome.strip()):
            recebidos += int(campos[0])
            enviados += int(campos[8])
    return recebidos, enviados


def processador(texto):
    """Nome curto e número de núcleos físicos a partir de /proc/cpuinfo."""
    m = re.search(r"^model name\s*:\s*(.+)$", texto, re.M)
    # Em placas ARM, como o Raspberry Pi, o nome vem de outro lugar.
    nome = m[1] if m else _ler("/proc/device-tree/model").strip("\0 \n") or f"Processador {platform.machine()}"
    nome = re.sub(r"\((R|TM|tm)\)|\bCPU\b|\d+th Gen|@.*$|\w+-Core Processor|\bProcessor\b", " ", nome)
    nucleos = set(zip(re.findall(r"^physical id\s*:\s*(\d+)", texto, re.M), re.findall(r"^core id\s*:\s*(\d+)", texto, re.M)))
    n = len(nucleos) or os.cpu_count() or 1
    return " ".join(nome.split()), n


def nome_sistema(texto):
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', texto, re.M)
    return m[1] if m else "Linux"


def tempo_ligado(segundos):
    minutos = int(segundos) // 60
    dias, horas, minutos = minutos // 1440, minutos // 60 % 24, minutos % 60
    if dias:
        return f"{dias} d {horas} h"
    return f"{horas} h {minutos} min" if horas else f"{minutos} min"


def porcento(parte, total):
    return min(1.0, max(0.0, parte / total)) if total else 0.0


class Medidor:
    """Guarda a leitura anterior para calcular uso do processador e velocidade da rede."""

    def __init__(self):
        self.lido = False
        self.cpu = tempos_cpu(_ler("/proc/stat"))
        self.rede = trafego(_ler("/proc/net/dev"))
        self.hora = self._uptime()
        self.nome_cpu, self.nucleos = processador(_ler("/proc/cpuinfo"))
        self.sistema = nome_sistema(_ler("/etc/os-release"))
        self.kernel = platform.release()

    @staticmethod
    def _uptime():
        return float((_ler("/proc/uptime") or "0").split()[0])

    def medir(self):
        cpu, rede, hora = tempos_cpu(_ler("/proc/stat")), trafego(_ler("/proc/net/dev")), self._uptime()
        passou = max(0.1, hora - self.hora)
        usada, total = memoria(_ler("/proc/meminfo"))
        disco = shutil.disk_usage("/")
        dados = {
            "cpu": porcento(cpu[0] - self.cpu[0], cpu[1] - self.cpu[1]),
            "memoria": (usada, total),
            "disco": (disco.used, disco.used + disco.free),
            "recebendo": max(0, rede[0] - self.rede[0]) / passou,
            "enviando": max(0, rede[1] - self.rede[1]) / passou,
            "recebido": rede[0], "enviado": rede[1], "ligado": tempo_ligado(hora),
        }
        self.cpu, self.rede, self.hora = cpu, rede, hora
        return dados
