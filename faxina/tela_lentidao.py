# SPDX-License-Identifier: MIT
"""Janela que responde por que o computador está lento."""

from . import lentidao, verificacao
from .base import Adw, Gtk, coluna, em_segundo_plano, esc, lista, pagina, texto

ICONES = {verificacao.ATENCAO: ("ph-warning-fill-symbolic", "atencao"), verificacao.INFO: ("ph-info-symbolic", "info")}


class Lentidao:
    def __init__(self, janela):
        self.janela, self.lendo = janela, False
        self.dialogo = Adw.Dialog(title="Por que está lento?", content_width=560, content_height=520)
        tela = Adw.ToolbarView()
        tela.add_top_bar(Adw.HeaderBar())
        tudo = coluna(20)
        topo = coluna(6, margin_top=8)
        self.girando = Gtk.Spinner(width_request=32, height_request=32, halign=Gtk.Align.CENTER)
        self.titulo = texto("Observando…", "chamada", wrap=True, justify=Gtk.Justification.CENTER)
        self.frase = texto("Leva uns 5 segundos. Deixe abertos os programas que você estava usando.", "apoio", wrap=True,
                           justify=Gtk.Justification.CENTER)
        for peca in (self.girando, self.titulo, self.frase):
            topo.append(peca)
        tudo.append(topo)
        self.lista = lista(visible=False)
        tudo.append(self.lista)
        self.botao = Gtk.Button(label="Olhar de novo", css_classes=["adicionar"], halign=Gtk.Align.CENTER, visible=False)
        self.botao.connect("clicked", lambda *_: self.examinar())
        tudo.append(self.botao)
        tela.set_content(pagina(tudo, 512))
        self.dialogo.set_child(tela)
        self.dialogo.present(janela)

    def examinar(self):
        if self.lendo:
            return
        self.lendo = True
        self.titulo.set_label("Observando…")
        self.frase.set_label("Leva uns 5 segundos. Deixe abertos os programas que você estava usando.")
        self.girando.set_visible(True)
        self.girando.set_spinning(True)
        self.lista.set_visible(False)
        self.botao.set_visible(False)
        em_segundo_plano(lentidao.examinar, self.mostrar)

    def mostrar(self, achados, erro):
        self.lendo = False
        self.girando.set_spinning(False)
        self.girando.set_visible(False)
        self.botao.set_visible(True)
        if erro:
            self.janela.anotar(erro, origem="lentidao")
            self.titulo.set_label("Não deu para olhar")
            self.frase.set_label("Tente de novo daqui a pouco.")
            return
        titulo, frase = lentidao.resumir(achados)
        self.titulo.set_label(titulo)
        self.frase.set_label(frase)
        self.lista.remove_all()
        for r in achados:
            icone, cor = ICONES[r.estado]
            linha = Adw.ActionRow(title=esc(r.titulo), subtitle=esc(r.detalhe))
            linha.add_prefix(Gtk.Image(icon_name=icone, pixel_size=24, css_classes=[cor]))
            if r.acao:
                botao = Gtk.Button(label=r.acao, css_classes=["acao"], valign=Gtk.Align.CENTER)
                botao.connect("clicked", self.agir, r.destino)
                linha.add_suffix(botao)
            self.lista.append(linha)
        self.lista.set_visible(bool(achados))

    def agir(self, _botao, destino):
        self.dialogo.close()
        self.janela.telas["visao"].agir(None, destino)
