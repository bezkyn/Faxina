# SPDX-License-Identifier: MIT
"""Peça que mostra uma cena animada."""

import time

from .base import Adw, Gdk, GLib, Graphene, Gsk, Gtk


class Animacao(Gtk.Widget):
    """Desenha as formas de uma cena (maquina.py, vassoura.py) e cuida do tempo.

    `ao_desligar(t)` diz (limite para a cena, quando ela acaba).
    """

    __gtype_name__ = "FaxinaAnimacao"

    def __init__(self, cena, ao_desligar):
        super().__init__(halign=Gtk.Align.CENTER)
        self.cena, self.ao_desligar = cena, ao_desligar
        self.ligada, self.t, self.comeco, self.limite, self.relogio, self.tintas = False, 0.0, 0.0, None, 0, {}

    def do_measure(self, orientacao, _outro):
        n = self.cena.LARGURA if orientacao == Gtk.Orientation.HORIZONTAL else self.cena.ALTURA
        return n, n, -1, -1

    def tinta(self, cor, opaco):
        chave = (cor, round(opaco, 2))
        if chave not in self.tintas:
            rgba = Gdk.RGBA()
            rgba.parse(cor)
            rgba.alpha = chave[1]
            self.tintas[chave] = rgba
        return self.tintas[chave]

    def do_snapshot(self, tela):
        self.pintar(tela, self.cena.desenhar(self.t, Adw.StyleManager.get_default().get_dark(), self.ligada, self.limite))

    def pintar(self, tela, formas):
        for forma in formas:
            if forma[0] == "giro":
                _, x, y, graus, dentro = forma
                tela.save()
                tela.translate(Graphene.Point().init(x, y))
                tela.rotate(graus)
                tela.translate(Graphene.Point().init(-x, -y))
                self.pintar(tela, dentro)
                tela.restore()
                continue
            area = Graphene.Rect().init(*forma[1:5])
            if forma[0] == "corte":
                tela.push_clip(area)
                self.pintar(tela, forma[5])
                tela.pop()
            elif forma[5]:
                borda = Gsk.RoundedRect()
                borda.init_from_rect(area, min(forma[5], forma[4] / 2))
                tela.push_rounded_clip(borda)
                tela.append_color(self.tinta(*forma[6:8]), area)
                tela.pop()
            else:
                tela.append_color(self.tinta(*forma[6:8]), area)

    def ligar(self):
        self.ligada, self.t, self.comeco, self.limite = True, 0.0, time.monotonic(), None
        # Quem desligou as animações do sistema vê a cena parada.
        if Gtk.Settings.get_default().get_property("gtk-enable-animations") and not self.relogio:
            self.relogio = GLib.timeout_add(33, self.andar)
        else:
            self.ligada = False
        self.queue_draw()

    def andar(self):
        self.t = time.monotonic() - self.comeco
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def desligar(self, depois):
        """Deixa a cena terminar o que começou, desliga e chama `depois`."""
        espera = 0
        if self.relogio:
            self.t = time.monotonic() - self.comeco
            self.limite, fim = self.ao_desligar(self.t)
            espera = max(0, int((fim - self.t) * 1000))

        def acabou():
            self.parar()
            depois()
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(espera, acabou)

    def soltar_relogio(self):
        if self.relogio:
            GLib.source_remove(self.relogio)
        self.relogio = 0

    def parar(self):
        self.soltar_relogio()
        self.ligada = False
        self.queue_draw()

    def congelar(self, t):
        """Para em um instante da cena, para fotos."""
        self.soltar_relogio()
        self.ligada, self.t, self.limite = True, t, None
        self.queue_draw()
