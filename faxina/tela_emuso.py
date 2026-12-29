# SPDX-License-Identifier: MIT
"""Aba Câmera e microfone: quem está com a câmera, o microfone e a internet."""

import time

from . import emuso
from .base import Adw, GLib, Gtk, coluna, em_segundo_plano, esc, lista, texto
from .emuso import CAMERA, MICROFONE
from .telas import icone_app

PECAS = {CAMERA: ("ph-camera-symbolic", "Câmera", "Desligada. Ninguém está vendo você", "vendo você"),
         MICROFONE: ("ph-microphone-symbolic", "Microfone", "Desligado. Ninguém está ouvindo você", "ouvindo você")}
ENDERECOS = 30  # linhas por programa


def juntar(nomes):
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


class EmUso(Gtk.Box):
    __gtype_name__ = "FaxinaEmUso"

    def __init__(self, janela):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        self.janela, self.lendo, self.atual, self.abertos, self.ultimos = janela, False, None, set(), {}
        self.olheiro = emuso.Olheiro()
        topo = coluna(6)
        topo.append(texto("Tem alguém vendo ou ouvindo você?", "chamada", wrap=True, justify=Gtk.Justification.CENTER))
        topo.append(texto("Aqui você vê, na hora, se algum programa está com a sua câmera ou o seu microfone ligado. Em uma chamada de vídeo é normal. "
                          "Fora dela, vale fechar o programa.", "apoio", wrap=True, justify=Gtk.Justification.CENTER))
        self.append(topo)
        pecas = lista()
        self.linhas = {}
        for tipo, (icone, nome, _, _) in PECAS.items():
            linha = Adw.ActionRow(title=nome, subtitle="Olhando…")
            linha.add_prefix(Gtk.Image(icon_name=icone, pixel_size=26))
            sinal = Gtk.Image(icon_name="ph-info-symbolic", pixel_size=22, css_classes=["apoio"])
            linha.add_suffix(sinal)
            self.linhas[tipo] = (linha, sinal)
            pecas.append(linha)
        self.append(pecas)
        secao = coluna(10)
        topo = Gtk.Box(spacing=10)
        topo.append(Gtk.Image(icon_name="ph-globe-symbolic", pixel_size=22, css_classes=["cor-computador"]))
        topo.append(texto("Programas usando a internet agora", "secao"))
        ver = Gtk.Button(label="Fechar um programa", css_classes=["acao"], hexpand=True, halign=Gtk.Align.END)
        ver.connect("clicked", lambda *_: janela.abrir("processos"))
        topo.append(ver)
        secao.append(topo)
        self.rede = lista(visible=False)
        self.estado = texto("Olhando…", "apoio", margin_top=8)
        secao.append(self.rede)
        secao.append(self.estado)
        self.append(secao)
        self.append(texto("Usar a internet é normal: é assim que chegam as páginas, as mensagens e as atualizações. Estranho é um programa que você não conhece, "
                          "ou que não precisaria dela. O Faxina só mostra, não bloqueia.", "apoio", "menor", wrap=True, justify=Gtk.Justification.CENTER))
        self.connect("map", lambda *_: self.carregar())
        GLib.timeout_add_seconds(3, self.repetir)

    def repetir(self):
        # Continua olhando com outra janela na frente: é quando a chamada de vídeo está aberta.
        if self.get_mapped():
            self.carregar()
        return GLib.SOURCE_CONTINUE

    def carregar(self):
        if self.lendo:
            return
        self.lendo = True
        em_segundo_plano(lambda: self.olheiro.olhar(), self.mostrar)

    def mostrar(self, retrato, erro):
        self.lendo = False
        if erro:
            self.janela.anotar(erro, origem="emuso", dedup="emuso_ler")
            self.estado.set_label("Não deu para olhar agora.")
            self.estado.set_visible(True)
            return
        self.mostrar_peca(CAMERA, retrato.camera)
        self.mostrar_peca(MICROFONE, retrato.microfone)
        if retrato.internet == self.atual:
            return
        self.atual = retrato.internet
        self.rede.remove_all()
        for g in self.atual:
            self.rede.append(self.criar_linha(g))
        self.rede.set_visible(bool(self.atual))
        self.estado.set_visible(not self.atual)
        self.estado.set_label("Nenhum programa seu está usando a internet agora.")

    def mostrar_peca(self, tipo, usos):
        linha, sinal = self.linhas[tipo]
        if usos is None:
            linha.set_subtitle("Não consegui verificar neste computador")
            icone, cor = "ph-info-symbolic", "apoio"
        elif usos:
            nomes = [u.nome for u in usos]
            self.ultimos[tipo] = (juntar(nomes), time.strftime("%H:%M"))
            linha.set_subtitle(esc(juntar(nomes) + (" pode estar " if len(nomes) == 1 else " podem estar ") + PECAS[tipo][3]))
            icone, cor = "ph-warning-fill-symbolic", "atencao"
        else:
            antes = self.ultimos.get(tipo)
            linha.set_subtitle(esc(PECAS[tipo][2] + (f". Último uso: {antes[0]}, às {antes[1]}" if antes else "")))
            icone, cor = "ph-check-circle-fill-symbolic", "bom"
        sinal.set_from_icon_name(icone)
        sinal.set_css_classes([cor])

    def criar_linha(self, g):
        total = len({ip for ip, _, _ in g.enderecos})
        linha = Adw.ExpanderRow(title=esc(g.nome), subtitle="Falando com 1 lugar" if total == 1 else f"Falando com {total} lugares", expanded=g.chave in self.abertos)
        linha.add_prefix(icone_app(self, g.icone, 28))
        linha.connect("notify::expanded", lambda x, _p: (self.abertos.add if x.get_expanded() else self.abertos.discard)(g.chave))
        for ip, porta, _ in g.enderecos[:ENDERECOS]:
            item = Adw.ActionRow(title=esc(emuso.descrever(ip, porta)), subtitle=esc(f"Endereço {ip}"))
            linha.add_row(item)
        if len(g.enderecos) > ENDERECOS:
            linha.add_row(Adw.ActionRow(title=f"E mais {len(g.enderecos) - ENDERECOS}"))
        return linha
