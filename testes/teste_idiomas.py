# SPDX-License-Identifier: MIT
"""Testes dos idiomas: a escolha, a leitura das traduções e as travas para uma tradução errada não entrar."""

import ast
import glob
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [RAIZ, os.path.join(RAIZ, "ferramentas")]
import idiomas as ferramenta  # noqa: E402
from faxina import historico, idiomas, orfas  # noqa: E402

PO = '''msgid ""
msgstr ""
"Plural-Forms: nplurals=3; plural=(n==1 ? 0 : n<5 ? 1 : 2);\\n"
"X-Faxina-Nome: Teste\\n"
"X-Faxina-Decimal: .\\n"

#. CUIDADO
#: faxina/telas.py
msgid "Remover {nome}?"
msgstr "Zap "
"{nome}?"

msgid "Cancelar"
msgstr ""

msgid "Abrir"
msgstr "Diz \\"oi\\"\\n"

#, fuzzy
msgid "Apagar"
msgstr "Errado"

msgid "1 item"
msgid_plural "{n} itens"
msgstr[0] "um"
msgstr[1] "poucos {n}"
msgstr[2] "muitos {n}"

msgid "Libera {tamanho}"
msgstr "Zap {nada}"
'''


class Idiomas(unittest.TestCase):
    def setUp(self):
        self.addCleanup(idiomas.usar, idiomas.ATUAL)

    def em(self, **arquivos):
        """Usa uma pasta de idiomas só do teste."""
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        for idioma, texto in arquivos.items():
            os.mkdir(os.path.join(pasta.name, idioma))
            with open(os.path.join(pasta.name, idioma, "faxina.po"), "w", encoding="utf-8") as arq:
                arq.write(texto)
        troca = mock.patch.object(idiomas, "PASTA", pasta.name)
        troca.start()
        self.addCleanup(troca.stop)

    def test_idioma_do_computador(self):
        existem = ["pt_BR", "en", "es", "zh_TW"]
        for ambiente, certo in (
            ({"LANG": "pt_BR.UTF-8"}, "pt_BR"), ({"LANG": "pt_PT.UTF-8"}, "pt_BR"), ({"LANG": "pt_AO.UTF-8"}, "pt_BR"),
            ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "es_AR.UTF-8"}, "es"), ({"LANG": "de_DE.UTF-8"}, "en"), ({"LANG": "zh_TW.UTF-8"}, "zh_TW"),
            ({"LANG": "ca_ES.UTF-8@valencia"}, "en"), ({}, "en"), ({"LANG": "C.UTF-8"}, "en"), ({"LANG": "POSIX"}, "en"),
            ({"LANG": "de_DE.UTF-8", "LANGUAGE": "de:es:en"}, "es"), ({"LANG": "en_US.UTF-8", "LANGUAGE": "en_US:pt_BR"}, "en"),
            ({"LANG": "en_US.UTF-8", "LC_ALL": "pt_BR.UTF-8"}, "pt_BR"), ({"LANG": "pt_BR.UTF-8", "LC_MESSAGES": "en_US.UTF-8"}, "en"),
            ({"LANG": "C", "LANGUAGE": "pt_BR"}, "en"),
        ):
            with self.subTest(ambiente):
                self.assertEqual(idiomas.escolher(idiomas.do_computador(ambiente), existem), certo)

    def test_preferencia_guardada(self):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.dict(os.environ, XDG_CONFIG_HOME=pasta):
            self.assertEqual(idiomas.guardado(), "")
            os.mkdir(os.path.join(pasta, "faxina"))
            for conteudo, certo in ((json.dumps({"idioma": "en"}), "en"), ("{quebrado", ""), ("[]", ""), ('{"idioma": 3}', "")):
                with open(os.path.join(pasta, "faxina", "config.json"), "w", encoding="utf-8") as arq:
                    arq.write(conteudo)
                self.assertEqual(idiomas.guardado(), certo)

    def test_le_a_traducao(self):
        self.em(xx=PO, en='msgid "Cancelar"\nmsgstr "Cancel"\n')
        self.assertEqual(idiomas.existentes(), ["pt_BR", "en", "xx"])
        idiomas.usar("xx")
        self.assertEqual(idiomas.tr("Remover {nome}?", nome="{VLC}"), "Zap {VLC}?")
        self.assertEqual(idiomas.tr("Abrir"), 'Diz "oi"\n')
        self.assertEqual([idiomas.trn("1 item", "{n} itens", n) for n in (1, 3, 9)], ["um", "poucos 3", "muitos 9"])
        self.assertEqual(idiomas.decimal("1.5"), "1.5")
        self.assertEqual(idiomas.tr("Cancelar"), "Cancel")  # falta neste idioma: vale o inglês
        self.assertEqual(idiomas.tr("Apagar"), "Apagar")  # marcada para conferir: ainda não vale
        idiomas.usar("pt_BR")
        self.assertEqual((idiomas.tr("Cancelar"), idiomas.decimal("1.5")), ("Cancelar", "1,5"))

    def test_traducao_com_defeito_nao_derruba(self):
        self.em(xx=PO, yy="isto não é um .po", en="")
        idiomas.usar("xx")
        self.assertEqual(idiomas.tr("Libera {tamanho}", tamanho="2 MB"), "Libera 2 MB")
        for idioma in ("yy", "nao_existe"):
            idiomas.usar(idioma)
            self.assertEqual(idiomas.tr("Remover {nome}?", nome="VLC"), "Remover VLC?")

    def test_recusa_traducao_errada(self):
        for original, traducao, ruim in (
            ("Remover {nome}?", "Remove {nome}?", False), ("Remover {nome}?", "Remove?", True), ("Remover {nome}?", "Remove {name}?", True),
            ("Mais de 1 GB", "More than 1 GB", False), ("Mais de 1 GB", "More than 10 GB", True), ("Nada mudou. ", "Nothing changed.", True),
            ("%d/%m", "%m/%d", False), ("%d/%m", "%d", True),
        ):
            with self.subTest(traducao):
                frase = mock.Mock(um=original, varios=None)
                self.assertEqual(bool(ferramenta.conferir(frase, [traducao], 2)), ruim)

    def test_os_arquivos_estao_em_dia_e_sem_erro(self):
        frases, erros = ferramenta.do_codigo()
        self.assertEqual(erros, [])
        for idioma in idiomas.existentes():
            with self.subTest(idioma):
                self.assertEqual(ferramenta.problemas_de(idioma, frases)[0], [])
                with open(os.path.join(RAIZ, "idiomas", idioma, "faxina.po"), encoding="utf-8") as arq:
                    texto = arq.read()
                self.assertTrue(texto == ferramenta.montar(idioma, frases), "o texto do código mudou. Rode: python3 ferramentas/idiomas.py")

    def test_comando_com_senha_nao_e_traduzido(self):
        for caminho in glob.glob(os.path.join(RAIZ, "faxina", "*.py")):
            with open(caminho, encoding="utf-8") as arq:
                arvore = ast.parse(arq.read())
            for no in ast.walk(arvore):
                if isinstance(no, ast.List) and any(isinstance(x, ast.Constant) and x.value in ("pkexec", "bash", "sh") for x in no.elts):
                    nomes = {x.func.id for x in ast.walk(no) if isinstance(x, ast.Call) and isinstance(x.func, ast.Name)}
                    self.assertFalse(nomes & {"tr", "trn"}, f"{caminho}:{no.lineno}")

    def test_o_historico_vale_em_outro_idioma(self):
        """A tela Sobras sabe o que o Faxina removeu, mesmo que o título esteja em outro idioma."""
        entradas = [historico.Entrada(2, historico.REMOCAO, "Removed VLC", app="VLC"), historico.Entrada(1, historico.REMOCAO, "Removeu GIMP")]
        with mock.patch.object(historico, "ler", return_value=entradas):
            self.assertEqual(set(orfas.removidos_faxina()), {"VLC", "GIMP"})


if __name__ == "__main__":
    unittest.main()
