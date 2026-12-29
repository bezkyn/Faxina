# SPDX-License-Identifier: MIT
"""O que o Nix guarda: quanto ninguém usa mais, o que segura espaço e as versões anteriores."""

import threading
import time

from . import fontes, historico, nix
from .base import Adw, Barra, Gdk, GLib, Gtk, coluna, em_segundo_plano, esc, lista, pagina, texto
from .limpeza import curto
from .telas import janela_de_revisao, tamanho

ICONES = {nix.SISTEMA: "ph-desktop-symbolic", nix.CONTA: "ph-package-symbolic", nix.PROJETO: "ph-folder-open-symbolic", nix.ABERTO: "ph-play-circle-symbolic",
          nix.OUTRO: "ph-package-symbolic"}


def mil(n):
    return f"{n:,}".replace(",", ".")


def pacotes(n):
    return "1 pacote" if n == 1 else f"{mil(n)} pacotes"


FICA = [("desktop", "Todas as versões guardadas", "Do sistema e da sua conta, até as antigas"),
        ("folder-open", "Seus projetos", "Com o atalho result ou a pasta .direnv, e o que mais estiver registrado no Nix"),
        ("play-circle", "Programas abertos agora", "E o sistema com que o computador ligou")]
SAI = [("trash", "O que nada disso usa", "Restos de atualizações, de testes e do que você abriu com nix run ou nix develop")]


def botao_do_criterio():
    """O "i" que conta o que o Faxina leva em conta."""
    tudo = coluna(12, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16, width_request=290)
    tudo.append(texto("Como o Faxina decide", "chamada", xalign=0, wrap=True))
    for titulo, cor, itens in (("Fica, com tudo de que precisa", "bom", FICA), ("Pode sair", "atencao", SAI)):
        tudo.append(texto(titulo, "apoio", "forte", xalign=0, margin_top=4))
        for icone, nome, frase in itens:
            linha = Gtk.Box(spacing=12)
            linha.append(Gtk.Image(icon_name=f"ph-{icone}-symbolic", pixel_size=20, valign=Gtk.Align.START, margin_top=2, css_classes=[cor]))
            escrita = coluna(0, hexpand=True)
            escrita.append(texto(nome, "forte", xalign=0, wrap=True))
            escrita.append(texto(frase, "apoio", xalign=0, wrap=True, max_width_chars=32))
            linha.append(escrita)
            tudo.append(linha)
    return Gtk.MenuButton(icon_name="ph-info-symbolic", popover=Gtk.Popover(child=tudo), css_classes=["informacao"], valign=Gtk.Align.CENTER,
                          tooltip_text="Como o Faxina decide o que pode sair")


class Nix(Adw.Bin):
    __gtype_name__ = "FaxinaNix"
    MAIORES = 8

    def __init__(self, janela):
        super().__init__()
        self.janela, self.lendo, self.limpando, self.retrato, self.linhas_de_versao = janela, False, False, None, []
        self.parar = threading.Event()
        tudo = coluna(22)
        topo = coluna(8, margin_top=8)
        self.titulo = texto("…", "total", "numero", wrap=True, justify=Gtk.Justification.CENTER)
        self.frase = texto("", "apoio", wrap=True, justify=Gtk.Justification.CENTER)
        self.barra = Barra(12, 0)
        self.barra.set_visible(False)
        self.info = botao_do_criterio()
        self.info.set_visible(False)
        numero = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        numero.append(self.titulo)
        numero.append(self.info)
        topo.append(numero)
        topo.append(self.frase)
        topo.append(self.barra)
        botoes = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        self.revisar_ = Gtk.Button(label="Ver o que pode sair", css_classes=["principal", "redondo"], visible=False)
        self.revisar_.connect("clicked", lambda *_: self.revisar())
        self.de_novo = Gtk.Button(label="Cancelar", css_classes=["adicionar", "redonda"])
        self.de_novo.connect("clicked", lambda *_: self.cancelar() if self.lendo or self.limpando else self.carregar())
        self.copiar_ = Gtk.Button(label="Copiar a lista", css_classes=["adicionar", "redonda"], visible=False, tooltip_text="Copia o endereço de todos os pacotes que ninguém usa")
        self.copiar_.connect("clicked", lambda *_: self.copiar())
        for b in (self.revisar_, self.de_novo, self.copiar_):
            botoes.append(b)
        topo.append(botoes)
        tudo.append(topo)
        self.maiores = coluna(10, visible=False)
        tudo.append(self.maiores)
        self.guardadas = coluna(10, visible=False)
        tudo.append(self.guardadas)
        self.set_child(pagina(tudo, 636))
        self.connect("map", lambda *_: self.carregar() if self.retrato is None else None)

    # ----- olhar -----

    def carregar(self):
        if self.lendo or self.limpando or self.janela.ocupado:
            return
        self.lendo = True
        self.parar.clear()
        self.titulo.set_label("Olhando…")
        self.frase.set_label("Conferindo cada pacote e quem ainda usa. Pode levar um minuto, e nada é alterado.")
        self.mostrar_barra(True)
        self.botoes(True)
        em_segundo_plano(nix.versoes, self.mostrar_versoes)
        em_segundo_plano(lambda: nix.retratar(self.parar.is_set, (), self.olhou), self.mostrar)

    def olhou(self, feitos, total):
        """Chamado de fora da interface, enquanto o Nix responde."""
        GLib.idle_add(self.mostrar_andamento, feitos, total, f"{pacotes(feitos)} conferidos. Pode levar um minuto.")

    def botoes(self, andando):
        tem = bool(not andando and self.retrato and self.retrato.podem_sair)
        self.revisar_.set_visible(tem)
        self.copiar_.set_visible(tem)
        self.info.set_visible(tem)
        self.de_novo.set_label("Cancelar" if andando else "Olhar de novo")
        self.de_novo.set_sensitive(True)

    def cancelar(self):
        self.parar.set()
        self.de_novo.set_sensitive(False)
        self.frase.set_label("Parando…")

    def mostrar(self, retrato, erro):
        self.lendo = False
        self.retrato = retrato
        self.mostrar_barra(False)
        self.botoes(False)
        self.maiores.set_visible(bool(retrato))
        if erro:
            parou = isinstance(erro, fontes.Cancelado)
            self.titulo.set_label("Parado" if parou else "Não deu para ver")
            self.frase.set_label("Nada foi alterado." if parou else str(erro))
            if not parou:
                self.janela.anotar(erro)
            return
        n = len(retrato.podem_sair)
        self.titulo.set_label(f"{tamanho(sum(retrato.podem_sair.values()))}" if n else "Nada sobrando")
        geral = f"o Nix guarda {pacotes(retrato.quantos)}, que somam {tamanho(retrato.tamanho)}."
        self.frase.set_label(f"É mais ou menos o que dá para liberar: {pacotes(n)} fora de todas as versões guardadas, dos seus projetos e dos programas abertos. "
                             f"No total, {geral}" if n else f"No total, {geral} Todos têm uso.")
        self.mostrar_maiores()
        self.somar_versoes()

    def limpar_caixa(self, caixa, titulo, frase):
        while filho := caixa.get_first_child():
            caixa.remove(filho)
        caixa.append(texto(titulo, "secao", xalign=0))
        caixa.append(texto(frase, "apoio", xalign=0, wrap=True))
        corpo = lista()
        caixa.append(corpo)
        return corpo

    def mostrar_maiores(self):
        raizes = sorted((r for r in self.retrato.raizes if r.so_dela >= 10**6), key=lambda r: -r.so_dela)[:self.MAIORES]
        corpo = self.limpar_caixa(self.maiores, "O que mais segura espaço", "Cada um guarda pacotes que só ele usa. O Faxina não mexe neles: esse espaço só pode ser limpo depois que o projeto ou a versão sair.")
        for r in raizes:
            linha = Adw.ActionRow(title=esc(r.nome), subtitle=esc(curto(r.dono)))
            linha.add_prefix(Gtk.Image(icon_name=ICONES[r.tipo], pixel_size=22))
            linha.add_suffix(texto(tamanho(r.so_dela), "apoio", "numero"))
            corpo.append(linha)
        self.maiores.set_visible(bool(raizes))

    def mostrar_versoes(self, versoes, erro):
        if erro:
            self.janela.anotar(erro)
        self.linhas_de_versao = []
        corpo = self.limpar_caixa(self.guardadas, "Versões guardadas", "Servem para voltar atrás se uma mudança der errado. O Faxina só mostra: quem apaga é você, pelo Nix.")
        perfis = {}
        for v in versoes or []:
            perfis.setdefault(v.perfil, []).append(v)
        for perfil, delas in perfis.items():
            grupo = Adw.ExpanderRow(title=esc(perfil), subtitle="1 versão" if len(delas) == 1 else f"{len(delas)} versões")
            grupo.add_prefix(Gtk.Image(icon_name="ph-clock-counter-clockwise-symbolic", pixel_size=22))
            for v in delas:
                quando = time.strftime("%d/%m/%Y às %H:%M", time.localtime(v.quando))
                linha = Adw.ActionRow(title=f"Versão {v.numero}", subtitle=esc("\n".join(x for x in (quando, v.descricao) if x)))
                for motivo in v.situacao:
                    linha.add_suffix(texto(motivo, "etiqueta", valign=Gtk.Align.CENTER))
                linha.quanto = texto("", "apoio", "numero", tooltip_text="Só esta versão usa")
                linha.add_suffix(linha.quanto)
                self.linhas_de_versao.append((v, linha))
                grupo.add_row(linha)
            corpo.append(grupo)
        self.guardadas.set_visible(bool(versoes))
        self.somar_versoes()

    def somar_versoes(self):
        if self.retrato:
            so_dela = {r.dono: r.so_dela for r in self.retrato.raizes}
            for v, linha in self.linhas_de_versao:
                linha.quanto.set_label(fontes.tamanho_legivel(so_dela.get(v.caminho, 0)))  # sem nada só dela, melhor vazio que "0 MB"

    def copiar(self):
        self.get_clipboard().set_content(Gdk.ContentProvider.new_for_value("\n".join(sorted(self.retrato.podem_sair))))
        self.janela.avisar("Lista copiada")

    # ----- limpar -----

    def revisar(self):
        """Mostra o que vai sair, do maior para o menor, antes de apagar."""
        if self.janela.ocupado or not self.retrato or not self.retrato.podem_sair:
            return None
        vistos, motivos = dict(self.retrato.podem_sair), nix.motivos(self.retrato)
        grupos = []
        for icone, nome, explica, receita in (("ph-package-symbolic", "Programas e peças", "nada mais usa", False),
                                              ("ph-file-text-symbolic", "Receitas", "o passo a passo de como montar cada um", True)):
            itens = sorted(((n, c) for c, n in vistos.items() if c.endswith(".drv") == receita), key=lambda x: (-x[0], x[1]))
            if itens:
                grupos.append((icone, nome, f"{pacotes(len(itens)) if not receita else mil(len(itens))}, {explica}", tamanho(sum(n for n, _ in itens)),
                               [(nix.nome_de(c), "" if receita else motivos[c], fontes.tamanho_legivel(n)) for n, c in itens]))
        soma = tamanho(sum(vistos.values()))
        # O critério vem primeiro: sem ele, parece que as versões anteriores vão embora.
        resumo = "Só sai o que nenhuma versão guardada, projeto ou programa aberto usa. O Nix confere de novo antes de apagar."
        aviso = "Todas as versões guardadas ficam, até as antigas. Não dá para desfazer, mas o Nix baixa ou monta de novo o que você voltar a usar."
        return janela_de_revisao(self.janela, resumo,
                                 grupos, aviso, f"Apagar cerca de {soma}", lambda: self.limpar(vistos), info=botao_do_criterio())

    def mostrar_andamento(self, feitos, total, frase):
        if self.lendo or self.limpando:
            parte = feitos / max(1, total)
            self.barra.definir([("#1c71d8", parte), (None, 1 - parte)])
            if not self.parar.is_set():
                self.frase.set_label(frase)
        return GLib.SOURCE_REMOVE

    def limpar(self, vistos):
        self.limpando = True
        self.parar.clear()
        self.janela.trabalhar(True)
        self.set_sensitive(True)  # para dar para cancelar
        self.titulo.set_label("Limpando…")
        self.frase.set_label("Conferindo de novo o que está em uso. Dá para cancelar a qualquer momento.")
        self.mostrar_barra(True)
        self.botoes(True)
        visto = [0.0]

        def andar(feitos, total):
            if time.monotonic() - visto[0] > 0.1:
                visto[0] = time.monotonic()
                GLib.idle_add(self.mostrar_andamento, feitos, total, f"{mil(feitos)} de {mil(total)} pacotes")

        def pronto(r, erro):
            self.limpando = False
            self.janela.trabalhar(False)
            self.mostrar_barra(False)
            if isinstance(erro, fontes.Cancelado):
                self.janela.avisar("Nada foi apagado")
            elif erro:
                self.janela.mostrar_erro("A limpeza do Nix não terminou", str(erro))
            else:
                self.contar(r)
            self.retrato = None
            self.carregar()
        em_segundo_plano(lambda: nix.limpar(vistos, self.parar.is_set, andar, self.olhou), pronto)

    def mostrar_barra(self, sim):
        self.barra.definir([(None, 1)])
        self.barra.set_visible(sim)

    def contar(self, r):
        livre = tamanho(r.livre) if r.exato else f"cerca de {tamanho(r.livre)}"
        n = len(r.ficaram)
        ficaram = "" if not n else (" 1 pacote ficou." if n == 1 else f" {mil(n)} pacotes ficaram.")
        if r.sairam:
            self.janela.registrar(historico.LIMPEZA, f"Liberou {livre} do Nix", pacotes(len(r.sairam)))
        inicio = "Limpeza interrompida. " if r.parou else ""
        self.janela.avisar(f"{inicio}{livre[0].upper() + livre[1:]} liberados.{ficaram}" if r.sairam else f"{inicio}Nada foi apagado.{ficaram}")
