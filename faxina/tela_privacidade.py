# SPDX-License-Identifier: MIT
"""Tela Privacidade: rastros dos navegadores, dados escondidos em arquivos e o que está em uso agora."""

from . import config, fontes, historico, navegadores
from .base import Adw, GLib, Gtk, coluna, em_segundo_plano, esc, lista, pagina, texto
from .limpeza import curto
from .navegadores import COOKIES, FORMULARIOS, HISTORICO
from .tela_emuso import EmUso
from .tela_metadados import DadosEscondidos
from .telas import icone_app, janela_de_revisao, pilulas

NOMES = {HISTORICO: ("ph-clock-counter-clockwise-symbolic", "Histórico", "Sites visitados. Os favoritos ficam", "endereço"),
         COOKIES: ("ph-cookie-symbolic", "Cookies", "Desconecta você dos sites", "cookie"),
         FORMULARIOS: ("ph-textbox-symbolic", "Formulários", "O que você digitou em campos e buscas", "registro")}


def quantos(n, nome):
    return f"{n:,}".replace(",", ".") + f" {nome}{'' if n == 1 else 's'}"


class Privacidade(Adw.Bin):
    __gtype_name__ = "FaxinaPrivacidade"

    def __init__(self, janela):
        super().__init__()
        self.janela, self.lendo, self.marcados, self.atuais, self.mantidos = janela, False, set(), [], []
        fora = coluna(22)
        self.filtros = pilulas([("Navegadores", "navegadores"), ("Antes de postar", "dados"), ("Câmera e microfone", "uso")], self.trocar)
        fora.append(self.filtros)
        tudo = coluna(22)
        self.dados, self.uso = DadosEscondidos(janela), EmUso(janela)
        self.abas = {"navegadores": tudo, "dados": self.dados, "uso": self.uso}
        for chave, aba in self.abas.items():
            aba.set_visible(chave == "navegadores")
            fora.append(aba)
        self.corpo = coluna(22)
        self.estado = texto("Procurando navegadores…", "apoio", margin_top=28)
        tudo.append(self.estado)
        self.manter = lista(visible=False)
        self.linha_manter = Adw.ActionRow(title="Sites que continuam conectados")
        self.linha_manter.add_prefix(Gtk.Image(icon_name="ph-star-symbolic", pixel_size=22, css_classes=["cor-limpeza"]))
        escolher = Gtk.Button(label="Escolher", css_classes=["acao"], valign=Gtk.Align.CENTER)
        escolher.connect("clicked", lambda *_: self.abrir_sites())
        self.linha_manter.add_suffix(escolher)
        self.manter.append(self.linha_manter)
        tudo.append(self.manter)
        tudo.append(self.corpo)
        self.botao = Gtk.Button(label="Apagar selecionados", css_classes=["principal", "redondo"], halign=Gtk.Align.CENTER,
                                sensitive=False, visible=False)
        self.botao.connect("clicked", lambda *_: self.preparar())
        tudo.append(self.botao)
        tudo.append(texto("Senhas, favoritos, cartões, endereços e abas abertas nunca são apagados.", "apoio", "menor",
                          wrap=True, justify=Gtk.Justification.CENTER))
        self.set_child(pagina(fora, 636))
        self.connect("map", lambda *_: self.carregar())
        # Ao voltar para o Faxina depois de fechar um navegador, a tela se atualiza.
        janela.connect("notify::is-active", lambda j, _p: self.carregar() if j.is_active() and self.corpo.get_mapped() else None)

        GLib.timeout_add_seconds(2, self.repetir)

    def abrir_aba(self, chave):
        """Aperta o filtro como a pessoa faria."""
        fila = self.filtros.get_child()
        fila = fila.get_child() if isinstance(fila, Gtk.Viewport) else fila
        botao = fila.get_first_child()
        for _ in range(list(self.abas).index(chave)):
            botao = botao.get_next_sibling()
        botao.set_active(True)

    def trocar(self, aba):
        for chave, peca in self.abas.items():
            peca.set_visible(chave == aba)

    def repetir(self):
        if self.corpo.get_mapped() and self.janela.is_active():  # em segundo plano, não gasta processador
            self.carregar()
        return GLib.SOURCE_CONTINUE

    def carregar(self):
        if self.lendo or self.janela.ocupado:
            return
        self.lendo = True

        def ler():
            mantidos = config.cookies_mantidos()
            return mantidos, [(n, navegadores.aberto(n), navegadores.contar(n, mantidos)) for n in navegadores.listar()]
        em_segundo_plano(ler, self.mostrar)

    def mostrar(self, resultado, erro):
        self.lendo = False
        mantidos, achados = resultado or ([], [])
        if erro:
            self.janela.anotar(erro, origem="privacidade", dedup="privacidade_ler")
            self.estado.set_label("Não foi possível ler os navegadores.")
            return
        if (mantidos, achados) == (self.mantidos, self.atuais) and self.corpo.get_first_child():
            return
        self.mantidos, self.atuais = mantidos, achados
        self.manter.set_visible(bool(achados))
        self.linha_manter.set_subtitle(esc(self.resumo_dos_sites()))
        while filho := self.corpo.get_first_child():
            self.corpo.remove(filho)
        self.estado.set_label("Nenhum navegador encontrado.")
        self.estado.set_visible(not achados)
        self.botao.set_visible(bool(achados))
        validos = {(n.base, t) for n, _, c in achados for t in c if c[t]}
        self.marcados &= validos
        for nav, em_uso, contagem in achados:
            self.corpo.append(self.criar_secao(nav, em_uso, contagem))
        self.somar()

    def criar_secao(self, nav, em_uso, contagem):
        secao = coluna(10)
        topo = Gtk.Box(spacing=10)
        tema = Gtk.IconTheme.get_for_display(self.get_display())
        topo.append(icone_app(self, next((i for i in nav.icones if tema.has_icon(i)), ""), 28))
        topo.append(texto(nav.nome, "secao"))
        if em_uso:
            topo.append(texto("Aberto agora", "apoio", hexpand=True, xalign=1))
        secao.append(topo)
        corpo = lista()
        for tipo, (icone, nome, descricao, unidade) in NOMES.items():
            n, chave = contagem[tipo], (nav.base, tipo)
            if tipo == COOKIES and self.mantidos:
                descricao = "Menos os dos sites que você escolheu"
            linha = Adw.ActionRow(title=nome, subtitle=descricao)
            linha.add_prefix(Gtk.Image(icon_name=icone, pixel_size=22))
            linha.add_suffix(texto(quantos(n, unidade) if n else "Vazio", "apoio", "numero"))
            caixa = Gtk.CheckButton(active=chave in self.marcados, valign=Gtk.Align.CENTER, sensitive=bool(n))
            caixa.connect("toggled", self.ao_marcar, chave)
            linha.add_suffix(caixa)
            linha.set_activatable_widget(caixa)
            corpo.append(linha)
        secao.append(corpo)
        return secao

    def ao_marcar(self, caixa, chave):
        (self.marcados.add if caixa.get_active() else self.marcados.discard)(chave)
        self.somar()

    def somar(self):
        self.botao.set_sensitive(bool(self.marcados))

    def preparar(self):
        if self.janela.ocupado:
            return
        escolhas = [(nav, [t for t in NOMES if (nav.base, t) in self.marcados]) for nav, _, _ in self.atuais]
        escolhas = [(nav, tipos) for nav, tipos in escolhas if tipos]
        mantidos = list(self.mantidos)
        self.janela.esperar(True)
        em_segundo_plano(lambda: [(nav, t, navegadores.detalhes(nav, t, mantidos)) for nav, tipos in escolhas for t in tipos],
                         lambda dados, erro: self.revisar(escolhas, dados, erro, mantidos))

    def revisar(self, escolhas, dados, erro, mantidos):
        self.janela.esperar(False)
        if erro:
            self.janela.mostrar_erro("Não deu para ler os dados", str(erro))
            return
        grupos = []
        for nav, tipo, itens in dados:
            icone, nome, _, unidade = NOMES[tipo]
            onde = "\n".join(curto(navegadores.banco(nav, p, tipo)) for p in nav.perfis)
            grupos.append((icone, f"{nav.nome}: {nome.lower()}", onde, quantos(sum(n for _, n in itens), unidade),
                           [(s, "", quantos(n, unidade)) for s, n in itens]))
        aviso = "Não dá para desfazer."
        if any(t == COOKIES for _, t, _ in dados):
            aviso += f" Você continua conectado em: {', '.join(mantidos[:6])}{' e outros' if len(mantidos) > 6 else ''}." if mantidos \
                else " Você vai precisar entrar de novo nos sites."
        janela_de_revisao(self.janela, "Abra cada grupo para ver os sites.", grupos, aviso, "Apagar",
                          lambda: self.avisar_fechamento(escolhas, mantidos), abrir=False)

    def avisar_fechamento(self, escolhas, mantidos):
        """Com o navegador aberto, avisa que ele será fechado antes de apagar."""
        em_uso = [nav.nome for nav, _ in escolhas if navegadores.aberto(nav)]
        if not em_uso:
            self.limpar(escolhas, (), mantidos)
            return
        nomes = " e o ".join(em_uso)
        verbo = "vai ser fechado" if len(em_uso) == 1 else "vão ser fechados"
        self.janela.perguntar(f"O {nomes} {verbo}",
                              "Não dá para apagar os dados com o navegador aberto. Downloads em andamento param, e o que você "
                              "digitou e não enviou pode se perder. Salve o que precisar antes de continuar.",
                              "Fechar e apagar", lambda: self.limpar(escolhas, em_uso, mantidos))

    def limpar(self, escolhas, fechar, mantidos):
        self.janela.trabalhar(True)

        def tarefa():
            # Fecha só os que foram avisados. Se um não fechar, nada é apagado.
            for nav, _ in escolhas:
                if nav.nome in fechar and not navegadores.fechar(nav):
                    raise fontes.Falha(f"O {nav.nome} não fechou, e nada foi apagado. Feche pela janela dele e tente de novo.")
            for nav, tipos in escolhas:
                navegadores.limpar(nav, tipos, mantidos)

        def pronto(_resultado, erro):
            self.janela.trabalhar(False)
            if erro:
                self.janela.mostrar_erro("A limpeza não terminou", str(erro))
            else:
                self.marcados.clear()
                self.janela.avisar("Rastros apagados")
                for nav, tipos in escolhas:
                    self.janela.registrar(historico.PRIVACIDADE, f"Apagou rastros do {nav.nome}", ", ".join(NOMES[t][1] for t in tipos))
            self.carregar()
        em_segundo_plano(tarefa, pronto)

    # ----- sites que continuam conectados -----

    def resumo_dos_sites(self):
        m = self.mantidos
        if not m:
            return "Nenhum escolhido. Apagar os cookies desconecta você de todos"
        return ", ".join(m[:3]) + (f" e mais {len(m) - 3}" if len(m) > 3 else "")

    def abrir_sites(self):
        if self.janela.ocupado:
            return
        dialogo = Adw.Dialog(title="Sites que continuam conectados", content_width=480, content_height=600)
        tela = Adw.ToolbarView()
        tela.add_top_bar(Adw.HeaderBar())
        tudo = coluna(14)
        tudo.append(texto("Os cookies destes sites nunca são apagados pelo Faxina. Alguns sites entram pela conta de outro, como o Google: "
                          "nesse caso, marque os dois.", "apoio", wrap=True, xalign=0))
        busca = Gtk.SearchEntry(placeholder_text="Buscar site", css_classes=["busca"])
        tudo.append(busca)
        corpo = lista(visible=False)
        estado = texto("Procurando sites…", "apoio", margin_top=20)
        corpo.set_filter_func(lambda linha: busca.get_text().strip().casefold() in linha.site)
        busca.connect("search-changed", lambda *_: corpo.invalidate_filter())
        tudo.append(corpo)
        tudo.append(estado)
        tela.set_content(pagina(tudo, 440))
        dialogo.set_child(tela)

        def mostrar(sites, erro):
            if erro:
                self.janela.anotar(erro, origem="privacidade")
                estado.set_label("Não deu para ler os sites.")
                return
            for site, visitas in sites:
                linha = Adw.ActionRow(title=esc(site), subtitle="1 página visitada" if visitas == 1 else f"{visitas} páginas visitadas" if visitas else "")
                linha.site = site
                caixa = Gtk.CheckButton(active=site in self.mantidos, valign=Gtk.Align.CENTER)
                caixa.connect("toggled", self.ao_manter, site)
                linha.add_suffix(caixa)
                linha.set_activatable_widget(caixa)
                corpo.append(linha)
            corpo.set_visible(bool(sites))
            estado.set_visible(not sites)
            estado.set_label("Nenhum site com cookies.")

        def ler():
            achados = navegadores.sites_com_cookies([n for n, _, _ in self.atuais])
            vistos, mantidos = dict(achados), set(self.mantidos)
            # Os escolhidos primeiro, mesmo os que não têm cookies agora.
            return [(s, vistos.get(s, 0)) for s in sorted(mantidos)] + [(s, n) for s, n in achados if s not in mantidos][:300]
        em_segundo_plano(ler, mostrar)
        dialogo.present(self.janela)
        return dialogo

    def ao_manter(self, caixa, site):
        try:
            config.manter_cookies(site, caixa.get_active())
        except (OSError, ValueError) as e:
            self.janela.mostrar_erro("Não deu para guardar a escolha", str(e))
        self.carregar()
