# SPDX-License-Identifier: MIT
"""Este computador: as peças, a temperatura e o que está ligado nele, explicados para quem não entende de hardware."""

from . import fontes, pecas, verificacao
from .base import Adw, Barra, Colunas, Gtk, coluna, em_segundo_plano, esc, linhas, lista, pagina, texto
from .idiomas import tr
from .telas import pilulas, tamanho

ICONES = {"processador": "cpu", "memoria": "memory", "disco": "hard-drive", "video": "graphics-card", "placa": "circuitry", "bateria": "battery-full", "tela": "monitor"}
ICONES_USB = {"teclado": "keyboard", "mouse": "mouse", "teclado-mouse": "keyboard", "controle": "game-controller", "som": "speaker-high", "webcam": "webcam", "celular": "camera",
              "impressora": "printer", "disco": "usb", "cartao": "usb", "bluetooth": "bluetooth", "rede": "network", "outro": "usb"}
CORES = {pecas.NORMAL: "#33d17a", pecas.QUENTE: "#ff9f43", pecas.DEMAIS: "#ff7a70"}
PALAVRAS = {pecas.NORMAL: tr("Normal"), pecas.QUENTE: tr("Quente"), pecas.DEMAIS: tr("Quente demais")}
CLASSES = {pecas.NORMAL: "bom", pecas.QUENTE: "atencao", pecas.DEMAIS: "atencao"}


def icone(nome, lado=20, *classes):
    return Gtk.Image(icon_name=f"ph-{nome}-symbolic", pixel_size=lado, css_classes=list(classes))


def graus(n):
    return f"{n:.0f} °C"


def secao(tudo, nome, nota=""):
    caixa, corpo = coluna(10), lista()
    caixa.append(texto(nome, "secao", xalign=0))
    caixa.append(corpo)
    rodape = texto(nota, "apoio", "menor", xalign=0, wrap=True, visible=bool(nota))
    caixa.append(rodape)
    tudo.append(caixa)
    corpo.caixa, corpo.rodape = caixa, rodape
    return corpo


def linha(desenho, titulo, detalhe="", classe=""):
    r = Adw.ActionRow(title=esc(titulo), subtitle=esc(detalhe), activatable=False)
    r.add_prefix(icone(desenho, 22, *([classe] if classe else [])))
    return r


class QuenteDemais:
    """O que fazer quando o processador esquenta."""

    def __init__(self, janela):
        self.janela, self.visao = janela, janela.telas["visao"]
        self.dialogo = Adw.Dialog(title="Temperatura do processador", content_width=560, content_height=600)
        tela, tudo, topo = Adw.ToolbarView(), coluna(18), coluna(6)
        tela.add_top_bar(Adw.HeaderBar())
        topo.append(icone("thermometer", 44, "atencao"))
        self.numero = texto("", "grande")
        self.frase = texto("", "apoio", wrap=True, justify=Gtk.Justification.CENTER)
        topo.append(self.numero)
        topo.append(self.frase)
        tudo.append(topo)
        escala = Gtk.Box(spacing=6, homogeneous=True)
        self.partes = {}
        for n in (pecas.NORMAL, pecas.QUENTE, pecas.DEMAIS):
            parte, barra = coluna(5), Barra(8, 0)
            nome, faixa = texto(PALAVRAS[n]), texto("", "apoio", "menor")
            for peca in (barra, nome, faixa):
                parte.append(peca)
            escala.append(parte)
            self.partes[n] = barra, nome, faixa
        tudo.append(escala)
        passos = lista()
        for i, (titulo, detalhe) in enumerate((
                ("Feche o que está pesando", "Quanto menos o processador trabalha, menos ele esquenta"),
                ("Deixe o ar passar", "Tire o notebook da cama, do sofá ou do colo. No computador de mesa, afaste da parede"),
                ("Espere uns minutos", "A temperatura costuma cair rápido, e esta janela acompanha"),
                ("Se acontece sempre, pode ser poeira", "Uma limpeza na ventoinha costuma ajudar. Se você não sabe abrir, leve a um técnico")), 1):
            r = Adw.ActionRow(title=titulo, subtitle=detalhe, activatable=False)
            r.add_prefix(texto(str(i), "forte", "info", width_chars=2))
            if i == 1:
                botao = Gtk.Button(label="Ver programas", css_classes=["acao"], valign=Gtk.Align.CENTER)
                botao.connect("clicked", self.ver_programas)
                r.add_suffix(botao)
            passos.append(r)
        tudo.append(passos)
        tela.set_content(pagina(tudo, 512))
        self.dialogo.set_child(tela)
        self.visao.ouvintes.append(self.mostrar)
        self.dialogo.connect("closed", lambda *_: self.visao.ouvintes.remove(self.mostrar))
        self.mostrar()
        self.dialogo.present(janela)

    def ver_programas(self, *_):
        self.dialogo.close()
        self.janela.abrir("processos")

    def mostrar(self):
        calor = self.visao.termometro.calor
        if calor is None:
            self.numero.set_label("Sem leitura")
            self.frase.set_label("O computador parou de informar a temperatura.")
            return
        n = pecas.nivel(calor)
        self.numero.set_label(graus(calor.graus))
        self.frase.set_label({pecas.NORMAL: "Agora está normal. Subir quando ele trabalha e cair depois é o esperado.",
                              pecas.QUENTE: "Está quente, mas ainda longe de fazer mal.",
                              pecas.DEMAIS: "Está perto do limite. Para se proteger, o processador pode ficar mais lento."}[n])
        quente, demais = calor.limite - 15, calor.limite - 5
        for qual, faixa in ((pecas.NORMAL, f"até {quente:.0f} °C"), (pecas.QUENTE, f"{quente:.0f} a {demais:.0f} °C"), (pecas.DEMAIS, f"acima de {demais:.0f} °C")):
            barra, nome, onde = self.partes[qual]
            barra.definir([(CORES[qual] if qual == n else None, 1)])
            nome.set_css_classes(["forte" if qual == n else "apoio"])
            onde.set_label(faixa)


class PedirAjuda:
    """Mostra o texto antes de copiar, para a pessoa saber o que vai mandar."""

    def __init__(self, janela, conteudo):
        self.janela, self.conteudo = janela, conteudo
        self.dialogo = Adw.Dialog(title="Copiar para pedir ajuda", content_width=600, content_height=620)
        tela, tudo = Adw.ToolbarView(), coluna(16)
        tela.add_top_bar(Adw.HeaderBar())
        tudo.append(texto("Cole este texto em um fórum ou no Discord. Quem for ajudar já vai saber o que você tem.", "apoio", wrap=True, justify=Gtk.Justification.CENTER))
        cartao = coluna(0, css_classes=["cartao"])
        cartao.append(texto(conteudo, xalign=0, wrap=True, selectable=True, can_focus=False))
        tudo.append(cartao)
        fora = secao(tudo, "Ficou de fora, para a sua segurança")
        for titulo, detalhe in (("Seu nome e o nome do computador", ""), ("Endereços da rede", "O IP e a identificação da placa"), ("Números de série", "")):
            fora.append(linha("lock-simple", titulo, detalhe))
        tela.set_content(pagina(tudo, 540))
        copiar = Gtk.Button(label="Copiar texto", css_classes=["principal"], halign=Gtk.Align.CENTER, margin_top=12, margin_bottom=16)
        copiar.connect("clicked", self.copiar)
        tela.add_bottom_bar(copiar)
        self.dialogo.set_child(tela)
        self.dialogo.set_focus(copiar)
        self.dialogo.present(janela)

    def copiar(self, *_):
        self.janela.get_clipboard().set(self.conteudo)
        self.dialogo.close()
        self.janela.avisar("Copiado. Agora é só colar na sua mensagem")


class Computador(Adw.Bin):
    __gtype_name__ = "FaxinaComputador"

    def __init__(self, janela):
        super().__init__()
        self.janela, self.lendo, self.aba = janela, False, "resumo"
        self.visao = janela.telas["visao"]
        self.retrato, self.aparelhos, self.dados = None, [], None
        tudo = coluna(18)
        # Sem sensor, como em uma máquina virtual, a aba de temperatura não teria o que mostrar.
        abas = [("Resumo", "resumo"), ("Temperatura", "calor"), ("Conectados", "usb"), ("Rede", "rede")]
        tudo.append(pilulas([a for a in abas if a[1] != "calor" or self.visao.termometro.calor], self.trocar))
        self.pilha = Gtk.Stack(vhomogeneous=False, hhomogeneous=False, transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        for nome, montar in (("resumo", self.montar_resumo), ("calor", self.montar_calor), ("usb", self.montar_usb), ("rede", self.montar_rede)):
            parte = coluna(18)
            montar(parte)
            self.pilha.add_named(parte, nome)
        tudo.append(self.pilha)
        self.set_child(pagina(tudo, 780))
        self.visao.ouvintes.append(self.mostrar_calor)
        self.connect("map", lambda *_: self.carregar())

    # ----- montagem -----

    def montar_resumo(self, parte):
        topo = Gtk.Box(spacing=16, css_classes=["cartao"])
        self.desenho = icone("desktop-duotone", 44, "info")
        topo.append(self.desenho)
        meio = coluna(2, hexpand=True, valign=Gtk.Align.CENTER)
        self.titulo = texto("Olhando as peças…", "chamada", xalign=0, wrap=True)
        self.frase = texto("", "apoio", xalign=0, wrap=True)
        meio.append(self.titulo)
        meio.append(self.frase)
        topo.append(meio)
        self.ajuda = Gtk.Button(label="Copiar para pedir ajuda", css_classes=["principal"], valign=Gtk.Align.CENTER, sensitive=False)
        self.ajuda.connect("clicked", self.pedir_ajuda)
        topo.append(self.ajuda)
        self.topo = topo
        parte.append(topo)
        self.cartoes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=1, max_children_per_line=2,
                                   column_spacing=14, row_spacing=14, css_classes=["cartoes"])
        parte.append(self.cartoes)

    def montar_calor(self, parte):
        self.agora = secao(parte, "Agora", "Só aparece o que este computador informa.")
        cartao, cima = coluna(12, css_classes=["cartao"]), Gtk.Box(spacing=8)
        cima.append(texto("Processador, últimos minutos", "secao", xalign=0, hexpand=True, wrap=True))
        self.variou = texto("", "apoio", "numero")
        cima.append(self.variou)
        cartao.append(cima)
        self.grafico = Colunas(130, pecas.Termometro.COLUNAS)
        cartao.append(self.grafico)
        cartao.append(texto("Só conta enquanto a janela do Faxina está em uso.", "apoio", "menor", xalign=0, wrap=True))
        parte.append(cartao)
        quer_dizer = secao(parte, "O que isso quer dizer")
        self.explica = linha("info", "", "", "info")
        quer_dizer.append(self.explica)
        self.quando = linha("warning-fill", "Quando se preocupar", "", "atencao")
        botao = Gtk.Button(label="Ver o que fazer", css_classes=["acao"], valign=Gtk.Align.CENTER)
        botao.connect("clicked", lambda *_: QuenteDemais(self.janela))
        self.quando.add_suffix(botao)
        quer_dizer.append(self.quando)

    def montar_usb(self, parte):
        self.ligados = secao(parte, "Ligados por USB", "Aqui entram também peças de dentro do notebook que usam USB, como a webcam.")
        self.duvidas = secao(parte, "Não foram reconhecidos")
        self.duvidas.caixa.set_visible(False)

    def montar_rede(self, parte):
        rede = secao(parte, "Internet e rede")
        self.recebendo = self.criar_rede(rede, "ph-arrow-down-symbolic", "Recebendo")
        self.enviando = self.criar_rede(rede, "ph-arrow-up-symbolic", "Enviando")

    def criar_rede(self, corpo, desenho, nome):
        r = Adw.ActionRow(title=nome, activatable=False)
        r.add_prefix(Gtk.Image(icon_name=desenho, pixel_size=20))
        valor = texto("", "forte", "numero")
        r.add_suffix(valor)
        corpo.append(r)

        def definir(por_segundo, total):
            valor.set_label((fontes.tamanho_legivel(por_segundo) or "0 KB") + "/s")
            r.set_subtitle(f"{tamanho(total)} desde que ligou")
        return definir

    def cartao(self, peca):
        caixa = Gtk.Box(spacing=14, css_classes=["cartao"])
        desenho = icone(ICONES[peca.id], 26)
        desenho.set_valign(Gtk.Align.START)
        desenho.set_margin_top(2)
        caixa.append(desenho)
        lado = coluna(3, hexpand=True)
        lado.append(texto(peca.nome, "apoio", "menor", xalign=0))
        lado.append(texto(peca.titulo, "forte", xalign=0, wrap=True))
        if peca.detalhe:
            lado.append(texto(peca.detalhe, "apoio", xalign=0, wrap=True))
        estado = Gtk.Box(spacing=6, visible=bool(peca.estado))
        sinal, frase = icone("check-circle-fill" if peca.bom else "info", 16, "bom" if peca.bom else "info"), texto(peca.estado, "apoio", "menor", xalign=0, wrap=True)
        estado.append(sinal)
        estado.append(frase)
        lado.append(estado)
        caixa.append(lado)
        if peca.id == "processador":
            self.calor_no_cartao = estado, sinal, frase
        return Gtk.FlowBoxChild(child=caixa, focusable=False)

    # ----- leitura -----

    def trocar(self, aba):
        self.aba = aba
        self.pilha.set_visible_child_name(aba)
        if aba == "usb":
            self.carregar()

    def carregar(self):
        if self.lendo:
            return
        self.lendo = True
        medidor, dados = self.visao.medidor, self.dados
        achado = self.visao.achados.get("disco")
        saude = {verificacao.BOM: True, verificacao.ATENCAO: False}.get(achado.estado) if achado else None
        livre = dados["disco"][1] - dados["disco"][0] if dados else 0

        def pronto(lido, erro):
            self.lendo = False
            if erro:
                self.janela.anotar(erro)
                self.titulo.set_label("Não deu para olhar as peças")
                return
            self.retrato, self.aparelhos = lido
            self.mostrar_pecas()
        em_segundo_plano(lambda: (pecas.retratar(medidor.nome_cpu, medidor.nucleos, livre, saude), pecas.conectados()), pronto)

    def mostrar_pecas(self):
        r, m = self.retrato, self.visao.medidor
        self.desenho.set_from_icon_name("ph-laptop-symbolic" if r.portatil else "ph-desktop-duotone-symbolic")
        self.titulo.set_label(r.modelo or ("Notebook" if r.portatil else "Este computador"))
        self.ajuda.set_sensitive(True)
        self.calor_no_cartao = None
        self.cartoes.remove_all()
        for p in r.pecas:
            self.cartoes.append(self.cartao(p))
        self.frase.set_label(f"{m.sistema} · Linux {m.kernel}" + (f" · ligado há {self.dados['ligado']}" if self.dados else ""))
        for corpo, entram in ((self.ligados, [a for a in self.aparelhos if not a.atencao]), (self.duvidas, [a for a in self.aparelhos if a.atencao])):
            corpo.remove_all()
            for a in entram:
                q = linha(ICONES_USB[a.tipo], a.titulo, "\n".join(x for x in (a.detalhe, a.atencao) if x))
                q.add_suffix(texto(a.codigo if a.atencao else "Reconhecido", "apoio"))
                q.set_tooltip_text(f"Código {a.codigo}")
                corpo.append(q)
        if not next(linhas(self.ligados), None):
            self.ligados.append(linha("usb", "Nenhum aparelho", "O que você ligar aparece aqui"))
        self.duvidas.caixa.set_visible(any(a.atencao for a in self.aparelhos))
        self.mostrar_calor()

    def mostrar(self, d):
        """Chamada a cada medição da Visão geral."""
        self.dados = d
        self.recebendo(d["recebendo"], d["recebido"])
        self.enviando(d["enviando"], d["enviado"])

    def mostrar_calor(self):
        termometro = self.visao.termometro
        calor = termometro.calor
        if calor is None:
            return
        n = pecas.nivel(calor)
        if getattr(self, "calor_no_cartao", None):
            estado, sinal, frase = self.calor_no_cartao
            sinal.set_from_icon_name("ph-thermometer-symbolic")
            sinal.set_css_classes([CLASSES[n]])
            frase.set_label(f"{graus(calor.graus)}, {PALAVRAS[n].lower()}")
            estado.set_visible(True)
        if not self.get_mapped() or self.aba != "calor":
            return
        self.agora.remove_all()
        limite = f"Longe do limite dele, que é {graus(calor.limite)}" if n == pecas.NORMAL else f"O limite dele é {graus(calor.limite)}"
        r = linha("cpu", "Processador", limite if calor.informado else "")
        r.add_suffix(texto(PALAVRAS[n], CLASSES[n]))
        r.add_suffix(texto(graus(calor.graus), "forte", "numero", width_chars=7, xalign=1))
        self.agora.append(r)
        # Só com esta aba aberta: perguntar a toda hora pode impedir um HD de descansar.
        for modelo, valor in pecas.discos_quentes():
            r = linha("hard-drive", "Disco", modelo)
            r.add_suffix(texto(graus(valor), "forte", "numero"))
            self.agora.append(r)
        girando = pecas.ventoinhas()
        for i, voltas in enumerate(girando, 1):
            r = linha("fan", "Ventoinha" if len(girando) == 1 else f"Ventoinha {i}", "Girando")
            r.add_suffix(texto(f"{voltas:,} voltas por minuto".replace(",", "."), "forte", "numero"))
            self.agora.append(r)
        antigos = termometro.historico
        self.variou.set_label(f"de {min(antigos):.0f} a {max(antigos):.0f} °C")
        self.grafico.definir([(CORES[pecas.nivel(pecas.Calor(v, calor.limite))], max(.06, (v - 20) / (calor.limite - 20))) for v in antigos])
        self.explica.set_title(esc(f"{graus(calor.graus)} " + ("parece muito, mas é normal" if n == pecas.NORMAL else "é quente, mas ele aguenta" if n == pecas.QUENTE
                                                              else "é perto do limite")))
        self.explica.set_subtitle("Processadores aguentam bem mais calor que a gente. Subir quando ele trabalha e cair depois é o esperado.")
        self.quando.set_subtitle(esc(f"Se passar de {graus(calor.limite - 5)} e continuar assim, o Faxina avisa na Visão geral."))

    def pedir_ajuda(self, *_):
        m = self.visao.medidor
        PedirAjuda(self.janela, pecas.texto_de_ajuda(self.retrato, self.aparelhos, m.sistema, m.kernel, self.visao.termometro.calor))

    def estreitar(self, sim):
        self.cartoes.set_max_children_per_line(1 if sim else 2)
        self.topo.set_orientation(Gtk.Orientation.VERTICAL if sim else Gtk.Orientation.HORIZONTAL)
