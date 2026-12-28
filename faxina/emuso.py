# SPDX-License-Identifier: MIT
"""Quem está usando a câmera, o microfone e a internet neste momento. Só olha. Não depende do GTK.

O microfone passa pelo PipeWire (ou pelo PulseAudio), que sabe quem está gravando. A câmera pode ser aberta por ele
ou direto pelo programa, então os dois jeitos são conferidos. As conexões vêm de /proc/net.
"""

import ipaddress
import json
import os
import re
from dataclasses import dataclass, field

from . import registro
from .fontes import rodar
from .processos import Catalogo, Leitor, app_do_cgroup

CAMERA, MICROFONE = "camera", "microfone"
# Repassam a câmera e o som para os outros: não são quem está usando.
REPASSAM = {"pipewire", "wireplumber", "pipewire-pulse", "pulseaudio", "pipewire-media-session"}
PORTAS = {443: "site ou serviço, com a conversa protegida", 80: "site sem proteção", 993: "e-mail", 995: "e-mail", 587: "envio de e-mail", 465: "envio de e-mail",
          143: "e-mail", 22: "outro computador (SSH)", 53: "busca de endereços", 853: "busca de endereços", 5222: "mensagens", 5228: "avisos do Google",
          123: "acerto do relógio", 3478: "chamada de voz ou vídeo", 5349: "chamada de voz ou vídeo", 6881: "torrent", 51413: "torrent"}

EM_CASA = [ipaddress.ip_network(r) for r in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")]


@dataclass
class Uso:
    chave: str
    nome: str
    icone: str = ""


@dataclass
class Conectado(Uso):
    enderecos: list = field(default_factory=list)  # (endereço, porta, quantas conexões)


@dataclass
class Retrato:
    camera: list = field(default_factory=list)  # None: não deu para saber
    microfone: list = field(default_factory=list)
    internet: list = field(default_factory=list)


def _ler(caminho):
    with open(caminho, encoding="utf-8", errors="replace") as arq:
        return arq.read()


class Olheiro:
    def __init__(self, raiz="/proc", catalogo=None):
        self.raiz, self.catalogo = raiz, catalogo
        self.leitor = Leitor(raiz, catalogo)

    def quem(self, pid=None, ident="", nome=""):
        """O nome e o ícone que a pessoa conhece, a partir do que o sistema informou."""
        if pid:
            base = f"{self.raiz}/{pid}"
            try:
                comm = _ler(base + "/comm").strip()
                nome = self.leitor.nome_de(str(pid), comm)
                ident = Leitor.flatpak(base) or app_do_cgroup(_ler(base + "/cgroup")) or ident
            except OSError:
                pass  # terminou, ou o número é de dentro de um Flatpak
        achado = self.catalogo.achar(ident, nome)
        d = self.catalogo.por_id.get(achado, {})
        return Uso(achado or nome or ident, d.get("Name") or nome or ident or "Um programa", d.get("Icon", "") or nome)

    def arquivos_abertos(self):
        """{pid: {destinos}} dos processos da pessoa. Os de outras contas não podem ser lidos."""
        abertos, meu = {}, os.getuid()
        for pid in filter(str.isdigit, os.listdir(self.raiz)):
            pasta = f"{self.raiz}/{pid}/fd"
            try:
                if os.stat(f"{self.raiz}/{pid}").st_uid != meu:
                    continue
                alvos = set()
                for fd in os.listdir(pasta):
                    try:
                        alvos.add(os.readlink(f"{pasta}/{fd}"))
                    except OSError:
                        pass
                abertos[int(pid)] = alvos
            except OSError:
                continue
        return abertos

    def olhar(self):
        self.catalogo = self.catalogo or Catalogo()
        abertos = self.arquivos_abertos()
        pw = pipewire()
        cameras = self.usos(dict(pid=p) for p, alvos in abertos.items() if any(a.startswith("/dev/video") for a in alvos))
        if pw is None:
            som = pulse()
            if som is None:
                registro.registrar(registro.DEPURAR, "emuso", "audio_indisponivel", dedup="audio_indisponivel")
            mic = None if som is None else self.usos(som)
        else:
            cameras = self.usos_unicos(cameras + self.usos(pw[CAMERA]))
            mic = self.usos(pw[MICROFONE])
        return Retrato(cameras, mic, self.conexoes(abertos))

    def usos(self, achados):
        return self.usos_unicos([u for a in achados if (u := self.quem(**a)).nome not in REPASSAM and u.chave not in REPASSAM])

    @staticmethod
    def usos_unicos(usos):
        return list({u.chave: u for u in usos}.values())

    def conexoes(self, abertos):
        por_tomada = {}
        for arquivo in ("tcp", "tcp6", "udp", "udp6"):
            try:
                por_tomada.update(interpretar_rede(_ler(f"{self.raiz}/net/{arquivo}")))
            except OSError:
                pass
        grupos = {}
        for pid, alvos in abertos.items():
            destinos = [por_tomada[m[1]] for a in alvos if (m := re.match(r"socket:\[(\d+)\]", a)) and m[1] in por_tomada]
            if not destinos:
                continue
            u = self.quem(pid)
            g = grupos.setdefault(u.chave, (Conectado(u.chave, u.nome, u.icone), {}))
            for d in destinos:
                g[1][d] = g[1].get(d, 0) + 1
        for g, contagem in grupos.values():
            g.enderecos = sorted(((e, p, n) for (e, p), n in contagem.items()), key=lambda x: (-x[2], x[0], x[1]))
        return sorted((g for g, _ in grupos.values()), key=lambda g: g.nome.casefold())


def endereco(texto):
    """'0100007F:1F90' → ('127.0.0.1', 8080). O kernel escreve cada grupo de 4 bytes ao contrário."""
    ip, porta = texto.split(":")
    bruto = bytes.fromhex(ip)
    bruto = b"".join(bruto[i:i + 4][::-1] for i in range(0, len(bruto), 4))
    a = ipaddress.ip_address(bruto)
    return getattr(a, "ipv4_mapped", None) or a, int(porta, 16)


def interpretar_rede(texto):
    """{número da tomada: (endereço, porta)} do que está ligado a algum lugar fora deste computador."""
    achados = {}
    for linha in texto.splitlines()[1:]:
        c = linha.split()
        try:
            ip, porta = endereco(c[2])
            if c[3] != "01" or ip.is_loopback or ip.is_unspecified or ip.is_multicast:
                continue
            achados[c[9]] = (str(ip), porta)
        except (ValueError, IndexError):
            continue
    return achados


def descrever(ip, porta):
    a = ipaddress.ip_address(ip)
    if any(a in rede for rede in EM_CASA if rede.version == a.version):
        return "Aparelho da sua rede" + (f", {PORTAS[porta]}" if porta in PORTAS else "")
    nome = PORTAS.get(porta, f"serviço desconhecido (porta {porta})")
    return nome[0].upper() + nome[1:]


def interpretar_pipewire(objetos):
    """Quem está gravando som e quem está recebendo a câmera, pelo desenho das ligações do PipeWire."""
    clientes, nos, ligacoes = {}, {}, []
    for o in objetos:
        info = o.get("info") or {}
        props = info.get("props") or {}
        tipo = str(o.get("type", "")).rsplit(":", 1)[-1]
        if tipo == "Client":
            clientes[o.get("id")] = props
        elif tipo == "Node":
            nos[o.get("id")] = (props, info.get("state"))
        elif tipo == "Link":
            ligacoes.append((info.get("output-node-id"), info.get("input-node-id")))
    achados = {CAMERA: [], MICROFONE: []}
    for ident, (props, estado) in nos.items():
        classe = props.get("media.class", "")
        if classe not in ("Stream/Input/Audio", "Stream/Input/Video") or estado != "running":
            continue
        fontes = [nos[s][0] for s, e in ligacoes if e == ident and s in nos]
        if classe.endswith("Audio"):
            # Medidores de volume e gravação do que toca nas caixas não ouvem a pessoa.
            monitor = any(str(props.get(k, "")).lower() == "true" for k in ("stream.monitor", "stream.capture.sink"))
            if monitor or not any(f.get("media.class", "").startswith(("Audio/Source", "Audio/Duplex")) for f in fontes):
                continue
            tipo = MICROFONE
        else:
            # Compartilhar a tela usa o mesmo caminho: só conta se a origem for mesmo uma câmera.
            if not any(f.get("media.role") == "Camera" or f.get("device.api") in ("v4l2", "libcamera") for f in fontes):
                continue
            tipo = CAMERA
        cliente = clientes.get(props.get("client.id"), {})
        pega = lambda k: props.get(k) or cliente.get(k) or ""  # noqa: E731
        ident_app = pega("pipewire.access.portal.app_id") or pega("application.id")
        pid = pega("application.process.id")
        binario = os.path.basename(str(pega("application.process.binary")))
        # Em um Flatpak, o número do processo é o de dentro dele e apontaria para outro programa.
        fora = binario and pid and str(pid).isdigit() and not pega("pipewire.access.portal.app_id")
        achados[tipo].append(dict(pid=int(pid) if fora and _confere(pid, binario) else None, ident=ident_app, nome=binario or pega("application.name")))
    return achados


def _confere(pid, binario):
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe")).split(" ")[0] == binario
    except OSError:
        return False


def pipewire():
    r = rodar(["pw-dump"], tempo=8, ok=(0, 127))
    if r.returncode:
        return None
    try:
        return interpretar_pipewire(json.loads(r.stdout))
    except (ValueError, AttributeError, TypeError) as e:
        registro.aviso("emuso", "pipewire_json_invalido", dedup="pipewire_json_invalido", erro=type(e).__name__)
        return None


def interpretar_pulse(gravacoes, origens):
    monitores = {o.get("index") for o in origens if (o.get("properties") or {}).get("device.class") == "monitor" or str(o.get("name", "")).endswith(".monitor")}
    achados = []
    for g in gravacoes:
        p = g.get("properties") or {}
        if g.get("source") in monitores or g.get("corked"):
            continue
        binario = os.path.basename(p.get("application.process.binary", ""))
        pid = str(p.get("application.process.id", ""))
        achados.append(dict(pid=int(pid) if pid.isdigit() and _confere(pid, binario) else None, ident=p.get("application.id", ""), nome=binario or p.get("application.name", "")))
    return achados


def pulse():
    a, b = (rodar(["pactl", "-f", "json", "list", x], tempo=8) for x in ("source-outputs", "sources"))
    if a.returncode or b.returncode:
        return None
    try:
        return interpretar_pulse(json.loads(a.stdout or "[]"), json.loads(b.stdout or "[]"))
    except (ValueError, AttributeError, TypeError) as e:
        registro.aviso("emuso", "pulse_json_invalido", dedup="pulse_json_invalido", erro=type(e).__name__)
        return None
