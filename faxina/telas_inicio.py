# SPDX-License-Identifier: MIT
"""Visão geral e Atualizações."""

import shutil
import subprocess
import time

from . import atualizacoes, fontes, historico, limpeza, pecas, registro, sistema, verificacao
from .base import Adw, Barra, GLib, Gtk, coluna, em_segundo_plano, esc, linhas, lista, pagina, texto
from .idiomas import decimal, tr, trn
from .tela_computador import CLASSES, PALAVRAS, QuenteDemais, graus
from .tela_lentidao import Lentidao
from .tela_novaversao import NovaVersao
from .telas import icone_app, tamanho

ICONES = {verificacao.BOM: ("ph-check-circle-fill-symbolic", "bom"), verificacao.ATENCAO: ("ph-warning-fill-symbolic", "atencao"),
          verificacao.INFO: ("ph-info-symbolic", "info"), verificacao.ESPERA: ("ph-info-symbolic", "apoio")}
ORDEM = {verificacao.ATENCAO: 0, verificacao.ESPERA: 1, verificacao.INFO: 2, verificacao.BOM: 3}

def reiniciar(janela):
    def lancar(cmd):
        try:
            subprocess.Popen(cmd, start_new_session=True)
        except OSError as e:
            registro.erro("inicio", "reiniciar_falhou", cmd=registro.sanitizar_cmd(cmd), exc=e)
            janela.mostrar_erro(tr("Não deu para reiniciar"), tr("Tente reiniciar pelo menu do sistema."), anotar=False)

    if shutil.which("gnome-session-quit"):
        # A própria janela do sistema confirma e avisa sobre programas abertos.
        lancar(["gnome-session-quit", "--reboot"])
    else:
        janela.perguntar(tr("Reiniciar agora?"), tr("Salve o que estiver fazendo antes."), tr("Reiniciar"),
                         lambda: lancar(["systemctl", "reboot"]))


class VisaoGeral(Adw.Bin):
    __gtype_name__ = "FaxinaVisaoGeral"

    def __init__(self, janela):
        super().__init__()
        self.janela, self.medidor = janela, sistema.Medidor()
        self.lendo, self.achados = False, {}
        self.termometro = pecas.Termometro()
        self.ouvintes = []  # quem quer saber a cada medição da temperatura
        tudo = coluna(18)

        self.topo = Gtk.Box(spacing=16, css_classes=["cartao"])
        self.coracao = Gtk.Image(icon_name="ph-heartbeat-duotone-symbolic", pixel_size=44, css_classes=["info"])
        self.topo.append(self.coracao)
        meio = coluna(2, hexpand=True, valign=Gtk.Align.CENTER)
        self.titulo = texto(tr("Verificando…"), "chamada", xalign=0, wrap=True)
        self.frase = texto(tr("Leva só alguns segundos"), "apoio", xalign=0, wrap=True)
        meio.append(self.titulo)
        meio.append(self.frase)
        self.topo.append(meio)
        self.botao = Gtk.Button(label=tr("Verificar de novo"), css_classes=["principal"], valign=Gtk.Align.CENTER)
        self.botao.connect("clicked", lambda *_: self.verificar(True))
        self.topo.append(self.botao)
        tudo.append(self.topo)

        self.lista = lista()
        tudo.append(self.lista)

        self.barras = Gtk.Box(spacing=14, homogeneous=True)
        self.cpu = self.criar_barra("ph-cpu-symbolic", tr("Processador"), "#33d17a")
        self.memoria = self.criar_barra("ph-memory-symbolic", tr("Memória"), "#ff9f43")
        self.disco = self.criar_barra("ph-hard-drive-symbolic", tr("Disco"), "#62a0ea")
        tudo.append(self.barras)

        lento = lista()
        linha = Adw.ActionRow(title=tr("O computador está lento?"), subtitle=tr("Veja o que está pesando agora"))
        linha.add_prefix(Gtk.Image(icon_name="ph-hourglass-medium-symbolic", pixel_size=24, css_classes=["info"]))
        porque = Gtk.Button(label=tr("Descobrir por quê"), css_classes=["acao"], valign=Gtk.Align.CENTER)
        porque.connect("clicked", lambda *_: Lentidao(self.janela).examinar())
        linha.add_suffix(porque)
        lento.append(linha)
        tudo.append(lento)
        self.set_child(pagina(tudo, 756))
        self.medir()
        GLib.timeout_add_seconds(2, self.medir)

    def criar_barra(self, icone, nome, cor):
        cartao = coluna(10, css_classes=["cartao"])
        cima = Gtk.Box(spacing=8)
        cima.append(Gtk.Image(icon_name=icone, pixel_size=18))
        cima.append(texto(nome, "secao", hexpand=True, xalign=0))
        valor = texto("", "forte", "numero")
        cima.append(valor)
        cartao.append(cima)
        barra = Barra(8, 0)
        cartao.append(barra)
        pe = Gtk.Box(spacing=6)
        sinal = Gtk.Image(icon_name="ph-thermometer-symbolic", pixel_size=16, visible=False)
        principal, palavra = texto("", "apoio", "numero"), texto("")
        for peca in (sinal, principal, palavra):
            pe.append(peca)
        cartao.append(pe)
        self.barras.append(cartao)

        def definir(parte, frase="", calor=None):
            sinal.set_visible(bool(calor))
            palavra.set_visible(bool(calor))
            principal.set_css_classes(["forte" if calor else "apoio", "numero"])
            principal.set_label(graus(calor.graus) if calor else frase)
            if calor:
                n = pecas.nivel(calor)
                sinal.set_css_classes([CLASSES[n]])
                palavra.set_css_classes(["apoio" if n == pecas.NORMAL else CLASSES[n]])
                palavra.set_label(PALAVRAS[n])
            valor.set_label(f"{parte * 100:.0f}%")
            barra.definir([(cor, parte), (None, 1 - parte)])
        return definir

    def medir(self):
        if self.medidor.lido and not self.janela.is_active():
            return GLib.SOURCE_CONTINUE
        d = self.medidor.medir()
        self.medidor.lido = True
        self.sentir()
        nucleos = self.medidor.nucleos
        self.cpu(d["cpu"], trn("1 núcleo", "{n} núcleos", nucleos), self.termometro.calor)
        usada, total = d["memoria"]
        gb = decimal(f"{usada / 1024 ** 3:.1f}")
        self.memoria(sistema.porcento(usada, total), tr("{gb} GB em uso", gb=gb))
        self.disco(sistema.porcento(*d["disco"]), tr("{tamanho} livres", tamanho=tamanho(d["disco"][1] - d["disco"][0])))
        if "computador" in self.janela.telas:
            self.janela.telas["computador"].mostrar(d)
        return GLib.SOURCE_CONTINUE

    def sentir(self):
        """Mede o calor e avisa só quando ele continua alto."""
        estava = self.termometro.avisado
        avisar = self.termometro.anotar(pecas.temperatura(), time.monotonic())
        if avisar != estava:
            self.receber("calor", verificacao.calor(self.termometro.calor) if avisar else None)
        for ouvir in list(self.ouvintes):
            ouvir()

    # ----- verificação -----

    def verificar(self, tudo=False):
        """Mostra primeiro o que é rápido; atualizações e limpeza chegam depois."""
        if self.lendo:
            return
        self.lendo = True
        self.botao.set_sensitive(False)
        self.titulo.set_label(tr("Verificando…"))
        self.frase.set_label(tr("Leva só alguns segundos"))
        self.achados["atualizacoes"] = verificacao.Resultado("atualizacoes", verificacao.ESPERA, tr("Procurando atualizações…"), tr("Pode levar um pouco"))

        def pronto(resultados, erro):
            self.lendo = False
            self.botao.set_sensitive(True)
            if erro:
                self.janela.anotar(erro, origem="visao")
                self.titulo.set_label(tr("Não deu para verificar"))
                self.frase.set_label(tr("Tente de novo daqui a pouco"))
                return
            for nome in ("reinicio", "espaco", "disco", "memoria"):
                self.achados.pop(nome, None)
            self.achados.update({r.id: r for r in resultados})
            self.mostrar()
        em_segundo_plano(verificacao.rapidas, pronto)
        self.janela.telas["atualizacoes"].carregar()
        if tudo:
            self.janela.telas["limpeza"].carregar()

    def receber(self, nome, resultado):
        self.achados.pop(nome, None)
        if resultado:
            self.achados[nome] = resultado
        if not self.lendo:
            self.mostrar()

    def mostrar(self):
        resultados = sorted(self.achados.values(), key=lambda r: (ORDEM[r.estado], r.id != "calor"))
        esperando = any(r.estado == verificacao.ESPERA for r in resultados)
        titulo, frase = verificacao.resumir(resultados)
        atencao = any(r.estado == verificacao.ATENCAO for r in resultados)
        if esperando and not atencao:
            titulo, frase = tr("Verificando…"), tr("Falta ver as atualizações")
        self.titulo.set_label(titulo)
        self.frase.set_label(frase)
        self.coracao.set_css_classes(["atencao" if atencao else "info" if esperando else "bom"])
        self.lista.remove_all()
        for r in resultados:
            icone, cor = ICONES[r.estado]
            linha = Adw.ActionRow(title=esc(r.titulo), subtitle=esc(r.detalhe))
            linha.add_prefix(Gtk.Image(icon_name=icone, pixel_size=24, css_classes=[cor]))
            if r.acao:
                botao = Gtk.Button(label=r.acao, css_classes=["acao"], valign=Gtk.Align.CENTER)
                botao.connect("clicked", self.agir, r.destino)
                linha.add_suffix(botao)
            self.lista.append(linha)

    def agir(self, _botao, destino):
        if destino == "reiniciar":
            reiniciar(self.janela)
        elif destino == "calor":
            QuenteDemais(self.janela)
        else:
            self.janela.abrir(destino)

    def mostrar_limpeza(self, tamanhos):
        self.receber("limpeza", verificacao.de_limpeza(sum(tamanhos[c.id] for c in limpeza.categorias() if c.marcada)))

    def estreitar(self, sim):
        direcao = Gtk.Orientation.VERTICAL if sim else Gtk.Orientation.HORIZONTAL
        self.topo.set_orientation(direcao)
        self.barras.set_orientation(direcao)
        self.barras.set_homogeneous(not sim)


class Atualizacoes(Adw.Bin):
    __gtype_name__ = "FaxinaAtualizacoes"

    def __init__(self, janela):
        super().__init__()
        self.janela, self.lendo, self.busca, self.versao = janela, False, None, None
        tudo = coluna(20)
        topo = coluna(8, margin_top=8)
        self.titulo = texto(tr("Procurando…"), "grande", wrap=True, justify=Gtk.Justification.CENTER)
        self.frase = texto(tr("Pode levar um pouco"), "apoio", wrap=True, justify=Gtk.Justification.CENTER)
        topo.append(self.titulo)
        topo.append(self.frase)
        self.andando = coluna(10, margin_top=10, visible=False)
        self.barra = Barra(12, 0)
        self.passo = texto("", "apoio", wrap=True, justify=Gtk.Justification.CENTER)
        self.andando.append(self.barra)
        self.andando.append(self.passo)
        topo.append(self.andando)
        botoes = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        self.botao = Gtk.Button(label=tr("Atualizar tudo"), css_classes=["principal", "redondo"], visible=False)
        self.botao.connect("clicked", lambda *_: self.confirmar())
        self.de_novo = Gtk.Button(label=tr("Buscar novidades"), css_classes=["adicionar", "redonda"], sensitive=False)
        self.de_novo.connect("clicked", lambda *_: self.buscar())
        botoes.append(self.botao)
        botoes.append(self.de_novo)
        topo.append(botoes)
        tudo.append(topo)
        self.corpo = coluna(20)
        tudo.append(self.corpo)
        self.versao = NovaVersao(janela, lambda nova: tudo.reorder_child_after(self.versao, topo if nova else self.corpo) if self.versao else None)
        tudo.append(self.versao)
        self.versao.mostrar()
        self.set_child(pagina(tudo, 636))

    def carregar(self):
        if self.lendo:
            return
        self.lendo = True
        apps = [x.app for x in linhas(self.janela.telas["apps"].lista)]

        def pronto(busca, erro):
            self.lendo = False
            self.de_novo.set_sensitive(True)
            if erro:
                self.janela.anotar(erro, origem="atualizacoes")
                busca = atualizacoes.Busca(erros=[str(erro)])
            for e in busca.erros:
                self.janela.anotar(e, origem="atualizacoes")
            self.busca = busca
            self.mostrar()
            self.janela.telas["visao"].receber("atualizacoes", verificacao.de_atualizacoes(busca))
        em_segundo_plano(lambda: atualizacoes.procurar(apps or fontes.listar_sistema()), pronto)

    def mostrar(self):
        b = self.busca
        while filho := self.corpo.get_first_child():
            self.corpo.remove(filho)
        n = len(b.itens)
        self.botao.set_visible(bool(n))
        quando = time.strftime(tr("Última busca em %d/%m às %H:%M."), time.localtime(b.quando)) if b.quando else ""
        if not n and not b.erros and fontes.base_nixos():
            self.titulo.set_label(tr("Nada para atualizar por aqui"))
            self.frase.set_label(tr("O NixOS e os programas dele se atualizam pela sua configuração, fora do Faxina. Aqui aparecem os Flatpaks."))
            return
        if not n:
            self.titulo.set_label(tr("Não deu para ver tudo") if b.erros else tr("Tudo atualizado"))
            self.frase.set_label(tr("Confira a internet e tente de novo.") if b.erros else quando)
            return
        self.titulo.set_label(trn("1 atualização", "{n} atualizações", n))
        baixar = tr("Vai baixar cerca de {tamanho}. ", tamanho=tamanho(b.baixar)) if b.baixar else ""
        self.frase.set_label(tr("{baixar}Você pode continuar usando o computador. {quando}", baixar=baixar, quando=quando))
        seguras = [i for i in b.itens if i.seguranca]
        if seguras:
            linha = Adw.ActionRow(title=trn("1 correção de segurança", "{n} correções de segurança", len(seguras)),
                                  subtitle=esc(tr("Recomendadas: {nomes} e outras", nomes=", ".join(i.nome for i in seguras[:6])) if len(seguras) > 6
                                               else tr("Recomendadas: {nomes}", nomes=", ".join(i.nome for i in seguras))))
            linha.add_prefix(Gtk.Image(icon_name="ph-shield-warning-fill-symbolic", pixel_size=24, css_classes=["atencao"]))
            linha.add_suffix(texto(tamanho(sum(i.tamanho for i in seguras)), "apoio", "numero"))
            self.criar_secao(tr("Segurança"), [linha])
        apps = [i for i in b.itens if i.aplicativo and not i.seguranca]
        if apps:
            self.criar_secao(tr("Aplicativos"), [self.criar(i) for i in apps])
        resto = [i for i in b.itens if not i.aplicativo and not i.seguranca]
        if resto:
            grupo = Adw.ExpanderRow(title=trn("1 parte do sistema", "{n} partes do sistema", len(resto)),
                                    subtitle=tr("Peças que os programas usam por dentro"))
            grupo.add_prefix(Gtk.Image(icon_name="ph-package-symbolic", pixel_size=24))
            for i in resto[:200]:
                grupo.add_row(self.criar(i, False))
            self.criar_secao(tr("Sistema"), [grupo])

    def criar_secao(self, nome, conteudo):
        secao, corpo = coluna(10), lista()
        secao.append(texto(nome, "secao", xalign=0))
        for linha in conteudo:
            corpo.append(linha)
        secao.append(corpo)
        self.corpo.append(secao)

    def criar(self, i, com_icone=True):
        if i.de and i.para and i.de != i.para:
            versao = tr("Da versão {de} para a {para}", de=i.de, para=i.para)
        else:
            versao = tr("Versão {para}", para=i.para) if i.para else tr("Correções internas")
        linha = Adw.ActionRow(title=esc(i.nome), subtitle=esc(versao))
        if com_icone:
            linha.add_prefix(icone_app(self, i.icone, 32))
        linha.add_suffix(texto(fontes.tamanho_legivel(i.tamanho), "apoio", "numero"))
        return linha

    def confirmar(self):
        if self.janela.ocupado or not self.busca:
            return
        self.janela.perguntar(tr("Atualizar tudo?"), tr("Pode levar vários minutos. Não desligue o computador até terminar. Programas abertos usam "
                              "a versão nova depois que você fechar e abrir de novo."), tr("Atualizar"), self.instalar, perigo=False)

    def mostrar_andamento(self, fracao, frase):
        self.titulo.set_label(tr("Atualizando… {parte:.0f}%", parte=fracao * 100))
        self.barra.definir([("#1c71d8", fracao), (None, 1 - fracao)])
        self.passo.set_label(frase)
        return GLib.SOURCE_REMOVE

    def instalar(self):
        itens = list(self.busca.itens)
        self.janela.trabalhar(True)
        self.set_sensitive(True)  # não há o que clicar aqui, e apagada a barra ficaria difícil de ler
        self.botao.set_visible(False)
        self.de_novo.set_visible(False)
        self.andando.set_visible(True)
        self.mostrar_andamento(0, tr("Preparando"))
        self.frase.set_label(tr("Não desligue o computador. Pode levar vários minutos."))

        def pronto(_resultado, erro):
            self.janela.trabalhar(False)
            self.andando.set_visible(False)
            self.de_novo.set_visible(True)
            n = trn("1 item", "{n} itens", len(itens))
            if erro and not isinstance(erro, fontes.Cancelado):
                self.janela.registrar(historico.FALHA, tr("Uma atualização não terminou"), str(erro))
                self.janela.notificar(tr("A atualização não terminou"), tr("Abra o Faxina para ver o motivo."))
            elif not erro:
                self.janela.registrar(historico.ATUALIZACAO, tr("Atualizou {n}", n=n), "", [
                    f"{i.nome}: {i.de} → {i.para}" if i.de and i.para and i.de != i.para else i.nome for i in itens])
                self.janela.notificar(tr("Tudo atualizado"), tr("{n} com a versão nova.", n=n))
            if isinstance(erro, fontes.Cancelado):
                self.janela.avisar(tr("Nada foi atualizado"))
            elif erro:
                self.janela.mostrar_erro(tr("A atualização não terminou"), str(erro))
            else:
                self.janela.avisar(tr("Atualizações instaladas"))
            self.janela.recarregar()
            self.janela.telas["visao"].verificar()
        em_segundo_plano(lambda: atualizacoes.instalar(itens, lambda f, t: GLib.idle_add(self.mostrar_andamento, f, t)), pronto)

    def buscar(self):
        if self.janela.ocupado or self.lendo:
            return
        self.janela.trabalhar(True)
        self.titulo.set_label(tr("Procurando…"))

        def pronto(_resultado, erro):
            self.janela.trabalhar(False)
            if isinstance(erro, fontes.Cancelado):
                self.janela.avisar(tr("Busca cancelada"))
            elif erro:
                self.janela.mostrar_erro(tr("A busca não terminou"), str(erro))
            self.carregar()
        em_segundo_plano(atualizacoes.buscar_de_novo, pronto)
