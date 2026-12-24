# SPDX-License-Identifier: MIT
"""Aba Dados escondidos: mostra o que uma foto ou documento conta e cria uma cópia sem isso."""

import os

from . import historico, metadados
from .base import Adw, Gdk, Gio, GLib, Gtk, coluna, em_segundo_plano, esc, lista, texto
from .limpeza import curto
from .metadados import APARELHO, LUGAR, PESSOA, QUANDO

RESUMO = {LUGAR: "onde foi feita", PESSOA: "quem fez", APARELHO: "qual aparelho", QUANDO: "quando"}


def frase(achados):
    """Uma linha para quem não vai abrir os detalhes."""
    tipos = [RESUMO[t] for t in (LUGAR, PESSOA, APARELHO, QUANDO) if any(a[0] == t for a in achados)]
    if not tipos:
        return "Tem dados de programa"
    return "Conta " + (tipos[0] if len(tipos) == 1 else ", ".join(tipos[:-1]) + " e " + tipos[-1])


class DadosEscondidos(Gtk.Box):
    __gtype_name__ = "FaxinaDadosEscondidos"

    def __init__(self, janela):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        self.janela, self.olhadas, self.feitas = janela, [], {}
        self.append(texto("Vai postar ou enviar uma foto? Ela pode mostrar onde você mora, sem você perceber. "
                          "O Faxina cria uma cópia sem esses dados para você compartilhar. A sua continua como está.", "apoio", wrap=True, justify=Gtk.Justification.CENTER))
        self.zona = coluna(14, css_classes=["zona"])
        self.zona.append(Gtk.Image(icon_name="ph-eye-slash-symbolic", pixel_size=56, css_classes=["cor-privacidade"], margin_top=10))
        self.zona.append(texto("Arraste fotos ou documentos para cá", "chamada", wrap=True, justify=Gtk.Justification.CENTER))
        botoes = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        for nome, pasta, classes in (("Escolher arquivos", False, ["principal"]), ("Escolher pasta", True, ["acao"])):
            botao = Gtk.Button(label=nome, css_classes=classes)
            botao.connect("clicked", lambda _b, p: self.escolher(p), pasta)
            botoes.append(botao)
        self.zona.append(botoes)
        self.zona.append(texto("JPG, PNG, WebP, PDF, Word, Excel, PowerPoint e LibreOffice", "apoio", "menor", wrap=True, justify=Gtk.Justification.CENTER))
        solta = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        solta.connect("drop", self.ao_soltar)
        self.zona.add_controller(solta)
        self.append(self.zona)
        self.estado = texto("", "chamada", wrap=True, justify=Gtk.Justification.CENTER, visible=False)
        self.append(self.estado)
        self.lista = lista(visible=False)
        self.append(self.lista)
        self.acoes = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, visible=False)
        self.limpar = Gtk.Button(label="Criar cópias para compartilhar", css_classes=["principal", "redondo"])
        self.limpar.connect("clicked", lambda *_: self.criar_copias())
        self.outros = Gtk.Button(label="Escolher outros", css_classes=["acao"], valign=Gtk.Align.CENTER)
        self.outros.connect("clicked", lambda *_: self.recomecar())
        self.acoes.append(self.limpar)
        self.acoes.append(self.outros)
        self.append(self.acoes)
        self.append(texto("O nome do arquivo e o que aparece na imagem ou no texto não mudam. Confira se eles também não contam demais.",
                          "apoio", "menor", wrap=True, justify=Gtk.Justification.CENTER))

    def ao_soltar(self, _alvo, valor, _x, _y):
        caminhos = [c for c in (a.get_path() for a in valor.get_files()) if c]
        if not caminhos or self.janela.ocupado:
            return False
        self.olhar(caminhos)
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
                self.olhar(caminhos)
        janelinha = Gtk.FileDialog(title="Escolha a pasta" if pasta else "Escolha fotos ou documentos")
        if not pasta:
            filtro = Gtk.FileFilter(name="Fotos e documentos")
            for ext in metadados.SABE:
                filtro.add_suffix(ext[1:])
            janelinha.set_default_filter(filtro)
        (janelinha.select_folder if pasta else janelinha.open_multiple)(self.janela, None, pronto)

    def olhar(self, caminhos):
        self.janela.esperar(True)

        def tarefa():
            arquivos, fora = metadados.expandir(caminhos)
            return [metadados.olhar(a) for a in arquivos], fora

        def pronto(resultado, erro):
            self.janela.esperar(False)
            if erro:
                self.janela.mostrar_erro("Não deu para ler", str(erro))
                return
            self.olhadas, fora = resultado
            self.feitas = {}
            self.mostrar()
            if not self.olhadas:
                self.janela.avisar("Nenhuma foto ou documento que o Faxina saiba ler")
            elif fora:
                self.janela.avisar("1 arquivo ficou de fora" if fora == 1 else f"{fora} arquivos ficaram de fora")
        em_segundo_plano(tarefa, pronto)

    def recomecar(self):
        self.olhadas, self.feitas = [], {}
        self.mostrar()

    def pendentes(self):
        return [o for o in self.olhadas if o.achados and o.caminho not in self.feitas]

    def mostrar(self):
        tem = bool(self.olhadas)
        self.zona.set_visible(not tem)
        for peca in (self.estado, self.lista, self.acoes):
            peca.set_visible(tem)
        self.lista.remove_all()
        for n, o in enumerate(self.olhadas):
            self.lista.append(self.criar_linha(o, n == 0 and len(self.olhadas) == 1))
        com, faltam = [o for o in self.olhadas if o.achados], len(self.pendentes())
        if self.feitas and not faltam:
            titulo = "1 cópia pronta para compartilhar" if len(self.feitas) == 1 else f"{len(self.feitas)} cópias prontas para compartilhar"
        elif com:
            titulo = "1 arquivo tem dados escondidos" if len(com) == 1 else f"{len(com)} arquivos têm dados escondidos"
        else:
            titulo = "Não achei dados escondidos" if all(not o.erro for o in self.olhadas) else "Nada para limpar"
        self.estado.set_label(titulo)
        self.limpar.set_visible(bool(faltam))
        self.limpar.set_label("Criar cópia para compartilhar" if faltam == 1 else f"Criar {faltam} cópias para compartilhar")

    def criar_linha(self, o, aberta):
        nome, copia = os.path.basename(o.caminho), self.feitas.get(o.caminho)
        if o.erro or not (o.achados or o.avisos):
            linha = Adw.ActionRow(title=esc(nome), subtitle=esc(o.erro or "Nada escondido aqui"))
            linha.add_prefix(self.sinal("ph-warning-fill-symbolic", "atencao") if o.erro else self.sinal("ph-check-circle-fill-symbolic", "bom"))
            return linha
        linha = Adw.ExpanderRow(title=esc(nome), expanded=aberta and not copia)
        if copia:
            linha.set_subtitle(esc(f"Compartilhe esta: {os.path.basename(copia)}"))
            linha.add_prefix(self.sinal("ph-check-circle-fill-symbolic", "bom"))
            abrir = Gtk.Button(icon_name="ph-folder-open-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text="Abrir a pasta")
            abrir.connect("clicked", lambda *_: Gtk.FileLauncher(file=Gio.File.new_for_path(copia)).open_containing_folder(self.janela, None, None))
            linha.add_suffix(abrir)
        elif o.achados:
            lugar = o.achados[0][0] == LUGAR
            linha.set_subtitle(esc(frase(o.achados)))
            linha.add_prefix(self.sinal("ph-warning-fill-symbolic", "atencao") if lugar else self.sinal("ph-info-symbolic", "info"))
        else:
            linha.set_subtitle("Nada na ficha, mas veja o aviso")
            linha.add_prefix(self.sinal("ph-info-symbolic", "info"))
        for tipo, titulo, valor in o.achados:
            item = Adw.ActionRow(title=esc(titulo), subtitle=esc(valor))
            if tipo == LUGAR:
                item.set_title(esc(titulo + ": mostra onde você estava"))
            linha.add_row(item)
        for aviso in o.avisos:
            item = Adw.ActionRow(title="Continua na cópia", subtitle=esc(aviso))
            item.add_prefix(self.sinal("ph-warning-fill-symbolic", "atencao"))
            linha.add_row(item)
        return linha

    @staticmethod
    def sinal(icone, cor):
        return Gtk.Image(icon_name=icone, pixel_size=22, css_classes=[cor])

    def criar_copias(self):
        if self.janela.ocupado:
            return
        pendentes = self.pendentes()
        self.janela.trabalhar(True)

        def tarefa():
            feitas, erros = {}, []
            for o in pendentes:
                try:
                    feitas[o.caminho] = metadados.limpar(o.caminho)
                except (metadados.Falha, OSError, ValueError) as e:
                    erros.append(f"{curto(o.caminho)}: {getattr(e, 'strerror', None) or e}")
            return feitas, erros

        def pronto(resultado, erro):
            self.janela.trabalhar(False)
            if erro:
                self.janela.mostrar_erro("As cópias não foram criadas", str(erro))
                return
            feitas, erros = resultado
            self.feitas.update(feitas)
            self.mostrar()
            if n := len(feitas):
                # Sem os nomes: o histórico não deve contar quais arquivos a pessoa quis limpar.
                self.janela.registrar(historico.PRIVACIDADE, "Criou 1 cópia sem dados escondidos" if n == 1 else f"Criou {n} cópias sem dados escondidos")
                self.janela.avisar("Cópia limpa criada ao lado do original" if n == 1 else "Cópias limpas criadas ao lado dos originais")
            if erros:
                self.janela.mostrar_erro("Alguns arquivos não foram limpos", "\n".join(erros[:10]))
        em_segundo_plano(tarefa, pronto)
