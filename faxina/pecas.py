# SPDX-License-Identifier: MIT
"""Descobre as peças do computador, a temperatura e o que está ligado nele. Só lê, sem senha. Não depende do GTK.

Cada computador informa uma coisa diferente. O que não vier fica de fora, em vez de aparecer com um valor inventado.
"""

import glob
import os
import re
from dataclasses import dataclass, field

from . import sistema
from .fontes import tamanho_legivel

NORMAL, QUENTE, DEMAIS = "normal", "quente", "demais"
# Só sensores que se sabe o que medem. O acpitz, por exemplo, costuma repetir um valor fixo.
SENSORES_CPU = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal", "soc_thermal")
SENSORES_DISCO = ("nvme", "drivetemp")
LIMITE_COMUM = 95
SEM_SENTIDO = re.compile(r"to be filled|o\.e\.m|default string|^(system|base ?board|product|type\d)?[ -]*(product|manufacturer|version|name|vendor|board)?[ -]*"
                         r"(name|version|number|id|product name)?$|not (specified|applicable|available)|^(none|unknown|undefined|n/?a|invalid|x+|0+|[-. ]+)$", re.I)
PORTATIL, MESA = (8, 9, 10, 14, 31, 32), (3, 4, 5, 6, 7, 13, 15, 16, 35, 36)
CAPACIDADES = (1, 2, 3, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256, 384, 512)


@dataclass
class Calor:
    graus: float
    limite: float = LIMITE_COMUM
    informado: bool = False  # o próprio processador disse o limite


@dataclass
class Peca:
    id: str
    nome: str  # "Processador"
    titulo: str  # "Intel Core i5-3470"
    detalhe: str = ""
    estado: str = ""  # frase curta
    bom: bool = False


@dataclass
class Aparelho:
    tipo: str  # chave de TIPOS
    titulo: str
    detalhe: str = ""
    codigo: str = ""
    atencao: str = ""


@dataclass
class Retrato:
    portatil: bool = False
    modelo: str = ""
    pecas: list = field(default_factory=list)


def _dentro(pasta, nome):
    return sistema._ler(os.path.join(pasta, nome)).replace("\0", "").strip()


def _numero(texto):
    try:
        return int(texto)
    except ValueError:
        return None


# ---------- temperatura e ventoinha ----------

def _leituras(pasta, tipo):
    """[(valor, rótulo, começo do nome do arquivo)] de um sensor. Um arquivo que não abre é ignorado."""
    achadas = []
    for arquivo in sorted(glob.glob(f"{glob.escape(pasta)}/{tipo}*_input")):
        base = arquivo.removesuffix("_input")
        valor = _numero(sistema._ler(arquivo).strip())
        if valor is not None:
            achadas.append((valor, sistema._ler(base + "_label").strip(), base))
    return achadas


def _sensores(raiz):
    return [(sistema._ler(p + "/name").strip(), p) for p in sorted(glob.glob(raiz + "/hwmon*"))]


def temperatura(raiz="/sys/class/hwmon"):
    """O calor do processador agora, ou None se ele não informa."""
    for nome, pasta in _sensores(raiz):
        if nome not in SENSORES_CPU:
            continue
        lidas = [x for x in _leituras(pasta, "temp") if 0 < x[0] <= 125_000]
        if not lidas:
            continue
        # Em alguns AMD, o Tctl vem com um acréscimo de propósito, e o Tdie é o verdadeiro.
        certo = next((x for x in lidas if x[1] == "Tdie" or x[1].startswith("Package id")), None) \
            or next((x for x in lidas if x[1] == "Tctl"), None) or max(lidas)
        limite = _numero(sistema._ler(certo[2] + "_crit").strip()) or 0
        informado = 70_000 <= limite <= 125_000
        return Calor(certo[0] / 1000, limite / 1000 if informado else LIMITE_COMUM, informado)
    return None


def nivel(calor):
    """Depende do limite de cada processador: 80 °C é tranquilo para uns e perto do fim para outros."""
    if calor.graus >= calor.limite - 5:
        return DEMAIS
    return QUENTE if calor.graus >= calor.limite - 15 else NORMAL


def discos_quentes(raiz="/sys/class/hwmon"):
    """[(modelo, graus)] dos discos que informam a temperatura."""
    achados = []
    for nome, pasta in _sensores(raiz):
        if nome in SENSORES_DISCO:
            lidas = [x for x in _leituras(pasta, "temp") if 0 < x[0] <= 125_000]
            if lidas:
                certo = next((x for x in lidas if x[1] == "Composite"), lidas[0])
                achados.append((" ".join(_dentro(pasta, "device/model").split()), certo[0] / 1000))
    return achados


def ventoinhas(raiz="/sys/class/hwmon"):
    """Rotações por minuto das que estão girando. Zero pode ser uma parada ou uma entrada vazia, e não dá para saber qual."""
    return [v for _, p in _sensores(raiz) for v, _, _ in _leituras(p, "fan") if 0 < v < 20_000]


def vezes_que_freou(raiz="/sys/devices/system/cpu"):
    """Quantas vezes o processador diminuiu a velocidade para esfriar desde que ligou. None se ele não conta."""
    return _numero(sistema._ler(raiz + "/cpu0/thermal_throttle/package_throttle_count").strip())


class Termometro:
    """Junta as leituras: guarda as últimas e só reclama do calor que continua."""

    DEMORA = 30  # segundos. Abrir um programa pesado esquenta por um instante, e isso é normal
    CADA = 10  # segundos em cada coluna do gráfico
    COLUNAS = 60

    def __init__(self):
        self.calor, self.historico, self.desde, self.avisado = None, [], None, False
        self._grupo = self._ultima = None

    def anotar(self, calor, agora):
        """Devolve se o aviso de calor deve estar aparecendo."""
        self.calor = calor
        if self._ultima is not None and agora - self._ultima > self.CADA:
            self.desde = None  # a janela ficou parada: não dá para dizer que continuou quente
        self._ultima = agora
        if calor is None:
            self.desde, self.avisado = None, False
            return False
        grupo = int(agora // self.CADA)
        if grupo != self._grupo:
            self._grupo = grupo
            self.historico = [*self.historico, calor.graus][-self.COLUNAS:]
        else:
            self.historico[-1] = max(self.historico[-1], calor.graus)
        n = nivel(calor)
        if n == DEMAIS:
            self.desde = agora if self.desde is None else self.desde
            self.avisado = self.avisado or agora - self.desde >= self.DEMORA
        else:
            self.desde = None
            # Só some quando esfria de verdade, para o aviso não ficar piscando.
            self.avisado = self.avisado and n == QUENTE
        return self.avisado


# ---------- nomes ----------

def nome_valido(texto):
    """O que o fabricante gravou, ou nada se ele deixou o texto de fábrica."""
    texto = " ".join(texto.split()).strip("- ")
    return "" if not texto or SEM_SENTIDO.search(texto) else texto


def tabela(arquivo, querem, pastas=("/usr/share/misc/", "/usr/share/hwdata/", "/run/current-system/sw/share/hwdata/")):
    """{(marca, modelo) ou marca: nome}, só do que interessa. A maioria das distribuições já traz essas listas."""
    marcas, achados, atual = {m for m, _ in querem}, {}, None
    for pasta in pastas:
        texto = sistema._ler(pasta + arquivo)
        if not texto:
            continue
        for linha in texto.splitlines():
            if linha[:1] not in "\t#" and re.match(r"[0-9a-f]{4}  ", linha):
                atual = linha[:4] if linha[:4] in marcas else None
                if atual:
                    achados[atual] = linha[6:].strip()
            elif atual and re.match(r"\t[0-9a-f]{4}  ", linha) and (atual, linha[1:5]) in querem:
                achados[atual, linha[1:5]] = linha[7:].strip()
            elif linha.startswith("C "):
                break
        break
    return achados


def marca_curta(nome):
    nome = re.sub(r"\[.*?\]", "", nome)
    nome = re.split(r",| (?:Inc|Corp|Corporation|Co|Ltd|Limited|Technology|Technologies|Electronics|Semiconductor|International|Systems)\b", nome)[0]
    return nome.strip(" .")


def memoria_instalada(total):
    """O sistema reserva um pedaço: 15,5 GB são 16 GB de pentes. Se a diferença for grande, mostra o que há."""
    gb = total / 1024 ** 3
    cheia = next((c for c in CAPACIDADES if c >= gb), None)
    if cheia and gb >= cheia * .9:
        return f"{cheia} GB"
    return f"{gb:.1f} GB".replace(".", ",")


# ---------- peças ----------

def tamanho_de_venda(n):
    """Como está na etiqueta: 240 GB, 1 TB."""
    return f"{n / 10 ** 12:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " TB" if n >= 950 * 10 ** 9 else f"{n / 10 ** 9:.0f} GB"


def modelo_do_computador(raiz="/sys/class/dmi/id"):
    """(é portátil, modelo). O modelo fica vazio em computadores montados."""
    def v(nome):
        return nome_valido(_dentro(raiz, nome))
    marca, modelo = marca_curta(v("sys_vendor")), v("product_name")
    if marca.casefold() == "lenovo":  # o nome conhecido vem no campo da versão
        modelo = v("product_version") or modelo
    portatil = (_numero(_dentro(raiz, "chassis_type")) or 0) in PORTATIL
    if not modelo or (not portatil and modelo == v("board_name")):
        return portatil, ""
    marca = {"hewlett-packard": "HP", "micro-star": "MSI", "asustek computer": "ASUS"}.get(marca.casefold(), marca.title() if marca.isupper() and len(marca) > 4 else marca)
    return portatil, modelo if modelo.casefold().startswith(marca.casefold()) else f"{marca} {modelo}".strip()


def placa_mae(raiz="/sys/class/dmi/id"):
    marca, modelo = nome_valido(_dentro(raiz, "board_vendor")), nome_valido(_dentro(raiz, "board_name"))
    if not marca and not modelo:
        return None
    data = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", _dentro(raiz, "bios_date"))  # mês, dia e ano
    return Peca("placa", "Placa-mãe", modelo or marca_curta(marca), f"Marca: {marca_curta(marca)}" if marca and modelo else "",
                f"BIOS de {data[2]}/{data[1]}/{data[3]}" if data else "")


def placas_de_video(raiz="/sys/bus/pci/devices", nomes=tabela):
    achadas = []
    for pasta in sorted(glob.glob(raiz + "/*")):
        if _dentro(pasta, "class").startswith("0x03"):
            achadas.append((os.path.basename(pasta), _dentro(pasta, "vendor")[2:], _dentro(pasta, "device")[2:], _numero(_dentro(pasta, "mem_info_vram_total")) or 0))
    if not achadas:
        return []
    conhecidos, pecas = nomes("pci.ids", {(m, d) for _, m, d, _ in achadas}), []
    for lugar, marca, modelo, propria in achadas:
        casa = {"8086": "Intel", "1002": "AMD", "10de": "NVIDIA"}.get(marca)
        # O nome de venda vem entre colchetes. Sem ele, é o nome técnico do chip, que só confunde.
        venda = re.search(r"\[(.+)\]", conhecidos.get((marca, modelo), ""))
        junto = marca == "8086" and lugar.endswith(":00:02.0")
        if not casa:
            titulo = "Vídeo da máquina virtual" if marca in ("1234", "1af4", "15ad", "80ee", "1b36", "1414") else marca_curta(conhecidos.get(marca, "")) or "Placa de vídeo"
        elif venda:
            titulo = f"{casa} {venda[1]}"
        else:
            titulo = f"Vídeo da {casa}"
        detalhe = "Junto do processador" if junto else f"{propria / 1024 ** 3:.0f} GB de memória própria" if propria >= 1024 ** 3 else ""
        pecas.append(Peca("video", "Placa de vídeo", titulo, detalhe, "Usa a memória do computador" if junto else ""))
    return pecas


def telas(raiz="/sys/class/drm"):
    achadas = []
    for pasta in sorted(glob.glob(raiz + "/card*-*")):
        modo = re.match(r"(\d+)x(\d+)", _dentro(pasta, "modes"))
        if _dentro(pasta, "status") != "connected" or not modo:
            continue
        try:
            with open(pasta + "/edid", "rb") as arq:
                edid = arq.read(128)
        except OSError:
            edid = b""
        # Projetores e alguns adaptadores informam zero.
        polegadas = round((edid[21] ** 2 + edid[22] ** 2) ** .5 / 2.54) if len(edid) == 128 and edid[21] and edid[22] else 0
        cabo = re.sub(r"^card\d+-|-\d+$", "", os.path.basename(pasta))
        cabo = {"eDP": "Do próprio notebook", "LVDS": "Do próprio notebook", "HDMI-A": "Ligada por HDMI", "DP": "Ligada por DisplayPort", "VGA": "Ligada por VGA",
                "DVI-D": "Ligada por DVI", "DVI-I": "Ligada por DVI"}.get(cabo, "")
        achadas.append(Peca("tela", "Tela", f"{modo[1]} × {modo[2]}", f"{polegadas} polegadas" if polegadas else "", cabo))
    return achadas


def discos(raiz="/sys/block"):
    achados = []
    for pasta in sorted(glob.glob(raiz + "/*")):
        nome = os.path.basename(pasta)
        tamanho = (_numero(_dentro(pasta, "size")) or 0) * 512
        if not re.match(r"sd|nvme|vd|xvd|hd|mmcblk", nome) or _dentro(pasta, "removable") == "1" or tamanho < 4 * 10 ** 9:
            continue
        if "/usb" in os.path.realpath(pasta):  # aparece em Conectados
            continue
        tipo = "Memória interna" if nome.startswith("mmcblk") else "Disco" if nome.startswith(("vd", "xvd")) \
            else "HD" if _dentro(pasta, "queue/rotational") == "1" else "SSD"
        achados.append((tipo, tamanho, " ".join(_dentro(pasta, "device/model").split())))
    return achados


def bateria(raiz="/sys/class/power_supply"):
    for pasta in sorted(glob.glob(raiz + "/*")):
        if _dentro(pasta, "type") != "Battery" or _dentro(pasta, "scope") == "Device":  # a de um mouse não conta
            continue
        carga = _numero(_dentro(pasta, "capacity"))
        if carga is None:
            continue
        peca = Peca("bateria", "Bateria", f"{carga}%", {"Charging": "Carregando", "Discharging": "Usando a bateria", "Full": "Carregada"}.get(_dentro(pasta, "status"), "Na tomada"))
        for a in ("energy", "charge"):
            cheia, nova = _numero(_dentro(pasta, a + "_full")), _numero(_dentro(pasta, a + "_full_design"))
            if cheia and nova:
                parte = min(100, round(cheia / nova * 100))
                peca.estado, peca.bom = f"Guarda {parte}% do que guardava nova", parte >= 60
                break
        return peca
    return None


def retratar(nome_cpu, nucleos, disco_livre, saude=None):
    """As peças, na ordem da tela. `saude` é o que a Visão geral já sabe do disco: True, False ou None."""
    r = Retrato(*modelo_do_computador())
    maximo = _numero(sistema._ler("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq").strip())
    quantos = "1 núcleo" if nucleos == 1 else f"{nucleos} núcleos"
    r.pecas.append(Peca("processador", "Processador", nome_cpu, quantos + (f", até {maximo / 1e6:.1f} GHz".replace(".", ",") if maximo else "")))
    usada, total = sistema.ler_memoria()
    livre = 1 - sistema.porcento(usada, total)
    r.pecas.append(Peca("memoria", "Memória", memoria_instalada(total), f"{livre * 100:.0f}% livre agora", "Está sobrando" if livre >= .4 else "", livre >= .4))
    achados = discos()
    if achados:
        maior = max(achados, key=lambda d: d[1])
        peca = Peca("disco", "Armazenamento", " + ".join(f"{t} de {tamanho_de_venda(n)}" for t, n, _ in achados[:2]) + (f" e mais {len(achados) - 2}" if len(achados) > 2 else ""),
                    f"{tamanho_legivel(disco_livre)} livres" + (f" · {maior[2]}" if len(achados) == 1 and maior[2] else ""))
        if saude is not None:
            peca.estado, peca.bom = ("Saudável", True) if saude else ("Dá sinais de defeito", False)
        r.pecas.append(peca)
    r.pecas += [p for p in (*placas_de_video(), None if r.portatil else placa_mae(), bateria(), *telas()) if p]
    return r


# ---------- aparelhos USB ----------

TIPOS = {"teclado": "Teclado", "mouse": "Mouse", "teclado-mouse": "Teclado e mouse", "controle": "Controle ou outro acessório", "som": "Aparelho de som", "webcam": "Webcam",
         "celular": "Celular ou câmera", "impressora": "Impressora", "disco": "Pendrive ou disco", "cartao": "Leitor de cartão", "bluetooth": "Bluetooth", "rede": "Adaptador de rede",
         "outro": "Outro aparelho"}
CLASSES = {"01": "som", "06": "celular", "07": "impressora", "08": "disco", "0b": "cartao", "0e": "webcam", "02": "rede"}


def _tipo_usb(partes):
    """O que o aparelho faz, pelo que ele mesmo declara: é o que o sistema usa para ele funcionar."""
    tipos = []
    for p in partes:
        classe, sub, funcao = (_dentro(p, "bInterface" + n) for n in ("Class", "SubClass", "Protocol"))
        if classe == "03":
            tipos.append({"01": "teclado", "02": "mouse"}.get(funcao, "controle"))
        elif classe == "e0":
            tipos.append("bluetooth" if (sub, funcao) == ("01", "01") else "rede")
        elif classe == "ff" and "net" in os.listdir(p):
            tipos.append("rede")
        else:
            tipos.append(CLASSES.get(classe, "outro"))
    for certo in ("webcam", "impressora", "disco", "bluetooth", "rede", "celular"):
        if certo in tipos:
            return certo
    if "som" in tipos:
        return "som"  # fones costumam declarar botões também
    if tipos and tipos[0] == "teclado" and "mouse" in tipos:
        return "teclado-mouse"  # quase sempre um adaptador sem fio, que serve para os dois
    return next((t for t in tipos if t != "outro"), "outro")


def conectados(raiz="/sys/bus/usb/devices", nomes=tabela):
    achados = []
    for pasta in sorted(glob.glob(raiz + "/*")):
        marca, modelo = _dentro(pasta, "idVendor"), _dentro(pasta, "idProduct")
        if not marca or marca == "1d6b" or _dentro(pasta, "bDeviceClass") == "09":  # portas e divisores
            continue
        achados.append((pasta, marca, modelo))
    conhecidos = nomes("usb.ids", {(m, d) for _, m, d in achados}) if achados else {}
    aparelhos = []
    for pasta, marca, modelo in achados:
        partes = sorted(glob.glob(glob.escape(pasta) + "/*:*")) or sorted(glob.glob(glob.escape(pasta) + ":*"))
        tipo = _tipo_usb(partes)
        proprio = " ".join(f"{_dentro(pasta, 'manufacturer')} {_dentro(pasta, 'product')}".split())
        casa = marca_curta(conhecidos.get(marca, ""))
        # Aparelhos baratos usam o código de outra marca. Ela só aparece se o próprio aparelho disser o mesmo nome.
        confia = casa and re.search(rf"\b{re.escape(casa.split()[0])}\b", proprio, re.I)
        a = Aparelho(tipo, TIPOS[tipo] + (f" {casa}" if confia and tipo != "outro" else ""), _dentro(pasta, "product") or conhecidos.get((marca, modelo), ""), f"{marca}:{modelo}")
        if _dentro(pasta, "removable") == "fixed":
            a.detalhe = f"{a.detalhe} · dentro do computador".strip(" ·")
        if partes and tipo == "outro" and not any(os.path.exists(p + "/driver") for p in partes):
            a.atencao = "O Linux não tem um driver ligado a ele. Alguns, como leitores de digital, funcionam por outro programa"
        aparelhos.append(a)
    ordem = list(TIPOS)
    return sorted(aparelhos, key=lambda a: (bool(a.atencao), ordem.index(a.tipo), a.titulo))


# ---------- texto para pedir ajuda ----------

def texto_de_ajuda(retrato, aparelhos, nome_do_sistema, kernel, calor=None):
    """Para colar em um fórum. Fica de fora o que identifica a pessoa, inclusive o nome que cada aparelho USB traz gravado."""
    linhas = [f"Sistema: {nome_do_sistema} (Linux {kernel})"]
    if mesa := os.environ.get("XDG_CURRENT_DESKTOP", ""):
        linhas.append("Área de trabalho: " + mesa.replace(":", ", "))
    if retrato.modelo:
        linhas.append("Modelo: " + retrato.modelo)
    for p in retrato.pecas:
        if p.id != "bateria":
            linhas.append(f"{p.nome}: {p.titulo}" + (f" ({p.detalhe})" if p.detalhe else ""))
        elif p.estado:
            linhas.append(f"Bateria: {p.estado[:1].lower()}{p.estado[1:]}")
    if calor:
        linhas.append(f"Temperatura do processador: {calor.graus:.0f} °C")
    if aparelhos:
        linhas.append("USB: " + ", ".join(f"{TIPOS[a.tipo].lower()} ({a.codigo})" for a in aparelhos))
    return "\n".join(linhas)
