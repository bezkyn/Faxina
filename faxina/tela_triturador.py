# SPDX-License-Identifier: MIT
"""Tela Triturador: apaga arquivos escrevendo por cima antes."""

import os
import time

from . import historico, maquina, registro, triturador
from .animacao import Animacao
from .base import Adw, Barra, Gdk, Gio, GLib, Gtk, coluna, em_segundo_plano, lista, pagina, texto
from .limpeza import curto
from .telas import janela_de_revisao, tamanho

GARANTIA = {triturador.BOA: ("ph-check-circle-fill-symbolic", "bom", "Neste computador, a proteção é muito alta"),
            triturador.MEDIA: ("ph-info-symbolic", "info", "Neste computador, a proteção é alta"),
            triturador.NENHUMA: ("ph-warning-fill-symbolic", "atencao", "Neste computador, não há garantia")}


class Triturador(Adw.Bin):
    __gtype_name__ = "FaxinaTriturador"

    def __init__(self, janela):
        super().__init__()
        self.janela, self.olhado = janela, False
        tudo = coluna(22)
        topo = coluna(6, margin_top=10)
        topo.append(texto("Apagar para sempre", "grande", wrap=True, justify=Gtk.Justification.CENTER))
        topo.append(texto("Para o que ninguém pode recuperar. Não passa pela lixeira e não tem volta.", "apoio", wrap=True,
                          justify=Gtk.Justification.CENTER))
        tudo.append(topo)

        self.zona = coluna(14, css_classes=["zona"])
        self.maquina = Animacao(maquina, maquina.ultima_folha)
        self.zona.append(self.maquina)
        self.convite = texto("Arraste arquivos ou pastas para cá", "chamada", wrap=True, justify=Gtk.Justification.CENTER)
        self.zona.append(self.convite)
        self.botoes = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        for nome, pasta, classes in (("Escolher arquivos", False, ["principal"]), ("Escolher pasta", True, ["acao"])):
            botao = Gtk.Button(label=nome, css_classes=classes)
            botao.connect("clicked", lambda _b, p: self.escolher(p), pasta)
            self.botoes.append(botao)
        self.zona.append(self.botoes)
        self.andando = coluna(10, visible=False)
        self.barra = Barra(12, 0)
        self.passo = texto("", "apoio")
        self.andando.append(self.barra)
        self.andando.append(self.passo)
        self.zona.append(self.andando)
        solta = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        solta.connect("drop", self.ao_soltar)
        self.zona.add_controller(solta)
        tudo.append(self.zona)

        self.lista = lista()
        self.disco = Adw.ActionRow(title="Olhando o seu disco…")
        self.sinal = Gtk.Image(icon_name="ph-info-symbolic", pixel_size=24, css_classes=["apoio"])
        self.disco.add_prefix(self.sinal)
        self.lista.append(self.disco)
        for icone, titulo, detalhe in (
                ("ph-list-symbolic", "Você confere antes", "A lista completa aparece, e só depois você confirma"),
                ("ph-stack-symbolic", "Cópias continuam", "O que estiver em backups, na nuvem ou em outro disco não é tocado")):
            linha = Adw.ActionRow(title=titulo, subtitle=detalhe)
            linha.add_prefix(Gtk.Image(icon_name=icone, pixel_size=24))
            self.lista.append(linha)
        tudo.append(self.lista)
        self.set_child(pagina(tudo, 636))
        self.connect("map", lambda *_: self.olhar_disco())

    def olhar_disco(self):
        if self.olhado:
            return
        self.olhado = True

        def pronto(garantia, erro):
            icone, cor, titulo = GARANTIA[triturador.MEDIA if erro else garantia]
            self.sinal.set_from_icon_name(icone)
            self.sinal.set_css_classes([cor])
            self.disco.set_title(titulo)
            self.disco.set_subtitle(triturador.EXPLICACAO[triturador.MEDIA if erro else garantia])
        em_segundo_plano(lambda: triturador.garantia(os.path.expanduser("~")), pronto)

    def ao_soltar(self, _alvo, valor, _x, _y):
        """Arquivos arrastados passam pela mesma revisão."""
        caminhos = [c for c in (a.get_path() for a in valor.get_files()) if c]
        if not caminhos or self.janela.ocupado:
            return False
        self.planejar(caminhos)
        return True

    def escolher(self, pasta):
        if self.janela.ocupado:
            return

        def pronto(janelinha, resultado):
            try:
                if pasta:
                    escolhidos = [janelinha.select_folder_finish(resultado)]
                else:
                    achados = janelinha.open_multiple_finish(resultado)
                    escolhidos = [achados.get_item(i) for i in range(achados.get_n_items())]
            except GLib.Error:
                return  # fechou sem escolher
            if caminhos := [e.get_path() for e in escolhidos if e and e.get_path()]:
                self.planejar(caminhos)
        janelinha = Gtk.FileDialog(title="Escolha a pasta para triturar" if pasta else "Escolha os arquivos para triturar",
                                   initial_folder=Gio.File.new_for_path(os.path.expanduser("~")))
        (janelinha.select_folder if pasta else janelinha.open_multiple)(self.janela, None, pronto)

    def planejar(self, caminhos):
        self.janela.esperar(True)

        def pronto(plano, erro):
            self.janela.esperar(False)
            if erro:
                self.janela.mostrar_erro("Não dá para triturar", str(erro))
                return
            n = len(plano.arquivos)
            quantos_ = "1 arquivo" if n == 1 else f"{n} arquivos"
            itens = [(os.path.basename(c), curto(c), tamanho(t)) for c, t in sorted(plano.arquivos, key=lambda a: -a[1])]
            janela_de_revisao(self.janela, f"{triturador.EXPLICACAO[plano.garantia]} Cópias em backups ou na nuvem não são tocadas.",
                              [("ph-scissors-symbolic", "Vai ser triturado", quantos_, tamanho(plano.total), itens)],
                              "Não vai para a lixeira e não dá para desfazer.", "Triturar", lambda: self.triturar(plano, quantos_))
        em_segundo_plano(lambda: triturador.planejar(caminhos), pronto)

    def mostrar_andamento(self, fracao):
        self.barra.definir([("#c01c28", fracao), (None, 1 - fracao)])
        self.passo.set_label(f"Triturando… {fracao * 100:.0f}%")
        return GLib.SOURCE_REMOVE

    def triturar(self, plano, quantos_):
        self.janela.trabalhar(True)
        self.set_sensitive(True)  # apagada, a barra ficaria difícil de ler
        self.trabalhando(True)
        self.maquina.ligar()
        self.mostrar_andamento(0)
        ultimo = [0.0]

        def andou(fracao):
            if time.monotonic() - ultimo[0] > 0.2:
                ultimo[0] = time.monotonic()
                GLib.idle_add(self.mostrar_andamento, fracao)

        def terminar(resultado, erro):
            self.janela.trabalhar(False)
            self.trabalhando(False)
            if erro:
                self.janela.mostrar_erro("O triturador parou", str(erro))
                return
            sumiram, ficaram = resultado
            if sumiram or plano.pastas:
                # O histórico não guarda os nomes: isso deixaria um rastro do que a pessoa quis apagar.
                self.janela.registrar(historico.PRIVACIDADE, "Triturou 1 arquivo" if sumiram == 1 else f"Triturou {sumiram} arquivos", tamanho(plano.total))
                self.janela.avisar(quantos_ + (" triturado" if sumiram == 1 else " triturados") if not ficaram else "Parte foi triturada")
            if ficaram:
                registro.aviso("triturador", "triturar_parcial", sumiram=sumiram, ficaram_qtd=len(ficaram))
                self.janela.mostrar_erro("Atenção a estes arquivos", "\n".join(ficaram[:10]))

        def pronto(resultado, erro):
            if not erro:
                self.mostrar_andamento(1)
            self.maquina.desligar(lambda: terminar(resultado, erro))
        em_segundo_plano(lambda: triturador.triturar(plano, andou), pronto)

    def trabalhando(self, sim):
        for peca, visivel in ((self.convite, not sim), (self.botoes, not sim), (self.andando, sim)):
            peca.set_visible(visivel)
