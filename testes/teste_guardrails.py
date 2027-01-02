# SPDX-License-Identifier: MIT
"""Confere se cada trava pega o erro que promete pegar, em uma cópia do projeto."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import guardrails as g  # noqa: E402


class Travas(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = pasta.name
        for nome in ("faxina", "testes", "docs"):
            shutil.copytree(os.path.join(g.AQUI, nome), os.path.join(self.raiz, nome), ignore=shutil.ignore_patterns("__pycache__"))
        for nome in os.listdir(g.AQUI):
            if nome.endswith((".md", ".py")):
                shutil.copy(os.path.join(g.AQUI, nome), self.raiz)

    def regras(self):
        return {p.regra for p in g.conferir(self.raiz)}

    def juntar(self, nome, texto):
        with open(os.path.join(self.raiz, nome), "a", encoding="utf-8") as arq:
            arq.write("\n" + texto + "\n")

    def trocar(self, nome, antes, depois):
        caminho = os.path.join(self.raiz, nome)
        with open(caminho, encoding="utf-8") as arq:
            texto = arq.read()
        self.assertIn(antes, texto)
        with open(caminho, "w", encoding="utf-8") as arq:
            arq.write(texto.replace(antes, depois, 1))

    def test_o_projeto_como_esta_passa(self):
        self.assertEqual(g.conferir(self.raiz), [])

    def test_o_que_e_barrado_no_codigo(self):
        casos = (
            ("apagar", "espaco.py", "def novo(p):\n    os.remove(p)"),
            ("apagar", "espaco.py", "def novo(p):\n    from shutil import rmtree as tirar_tudo\n    tirar_tudo(p)"),
            ("apagar", "espaco.py", "def novo(p):\n    import pathlib\n    pathlib.Path(p).unlink()"),
            ("apagar", "processos.py", "def novo(p):\n    os.kill(p, 9)"),
            ("perguntar", "tela_repetidos.py", "def novo(p):\n    limpeza.apagar(p)"),
            ("perguntar", "tela_repetidos.py", "def novo(p):\n    from .limpeza import apagar\n    apagar(p)"),
            ("perguntar", "tela_repetidos.py", "def novo(itens):\n    em_segundo_plano(repetidos.apagar, itens)"),
            ("senha", "servicos.py", "def novo():\n    rodar(['pkexec', '/usr/bin/true'])"),
            ("programas", "espaco.py", "def novo():\n    import subprocess\n    subprocess.run(['true'])"),
            ("programas", "espaco.py", "def novo(p):\n    os.system('ls ' + p)"),
            ("programas", "fontes.py", "def novo(p):\n    rodar(p, shell=True)"),
            ("dependencias", "espaco.py", "import requests"),
            ("internet", "espaco.py", "import urllib.request"),
            ("internet", "espaco.py", "from http import client"),
            ("internet", "novaversao.py", "OUTRO = 'https://exemplo-qualquer.com/faxina'"),
            ("camadas", "espaco.py", "from gi.repository import Gtk"),
            ("camadas", "espaco.py", "from .base import esc"),
            ("camadas", "espaco.py", "from . import telas"),
        )
        for regra, nome, texto in casos:
            with self.subTest(regra=regra, texto=texto):
                caminho = os.path.join(self.raiz, "faxina", nome)
                with open(caminho, encoding="utf-8") as arq:
                    antes = arq.read()
                self.juntar("faxina/" + nome, texto)
                self.assertIn(regra, self.regras())
                with open(caminho, "w", encoding="utf-8") as arq:
                    arq.write(antes)

    def test_uma_chamada_a_mais_em_lugar_revisado(self):
        self.trocar("faxina/historico.py", "        os.unlink(arquivo())", "        os.unlink(arquivo())\n        os.unlink(arquivo() + '.bak')")
        self.assertIn("apagar", self.regras())

    def test_texto_com_senha_montado_na_hora(self):
        self.trocar("faxina/fontes.py", '"-c", REMOVER_DEB, "faxina", app.id]', '"-c", f"apt-get remove {app.id}"]')
        self.assertIn("senha", self.regras())

    def test_variavel_do_texto_com_senha_montada_antes(self):
        self.trocar("faxina/instalador.py", '    r = rodar(["pkexec", "/bin/sh", "-c", roteiro,', '    roteiro += "; echo {}".format(a.pacote)\n    r = rodar(["pkexec", "/bin/sh", "-c", roteiro,')
        self.assertIn("senha", self.regras())

    def test_dado_como_argumento_separado_pode(self):
        self.trocar("faxina/fontes.py", '"-c", REMOVER_DEB, "faxina", app.id]', '"-c", REMOVER_DEB, "faxina", f"{app.id}"]')
        self.assertEqual(self.regras(), set())

    def test_categoria_marcada_sozinha(self):
        self.trocar("faxina/limpeza.py", 'tr("Comandos que você já digitou"), False,', 'tr("Comandos que você já digitou"), True,')
        self.assertIn("limpeza", self.regras())

    def test_categoria_nova_em_bloco(self):
        self.trocar("faxina/limpeza.py", 'ATOMICAS = {"falhas",', 'ATOMICAS = {"cache", "falhas",')
        self.assertIn("limpeza", self.regras())

    def test_prefixos_de_jogos_vao_para_a_lixeira(self):
        self.trocar("faxina/limpeza.py", 'VAO_PARA_LIXEIRA = {"jogos_dados"}', "VAO_PARA_LIXEIRA = set()")
        self.assertIn("limpeza", self.regras())

    def test_pacote_essencial_sem_protecao(self):
        self.trocar("faxina/fontes.py", '"systemd", "sudo",', '"sudo",')
        self.assertIn("sistema", self.regras())

    def test_credito_apagado(self):
        self.trocar("faxina/__init__.py", '("v1cferr",', '("outra-pessoa",')
        self.assertIn("creditos", self.regras())

    def test_novidades_fora_do_formato(self):
        self.trocar("NOVIDADES.md", "## 0.25.0", "## Versão 0.25.0")
        self.assertIn("novidades", self.regras())

    def test_arquivos_que_nao_podem_sumir(self):
        for nome, regra in (("NOVIDADES.md", "novidades"), ("AGENTS.md", "guias")):
            os.unlink(os.path.join(self.raiz, nome))
            self.assertIn(regra, self.regras())

    def test_testes_apagados(self):
        self.trocar("testes/teste_fontes.py", "    def test_so_abre_em_sistemas_suportados", "    def antigo_so_abre_em_sistemas_suportados")
        self.assertEqual("testes" in self.regras(), self.quantos() < g.MINIMO_DE_TESTES)

    def quantos(self):
        with open(os.path.join(self.raiz, "testes", "teste_fontes.py"), encoding="utf-8") as arq:
            return sum(linha.startswith("    def test_") for linha in arq)

    def test_guia_que_cita_funcao_inventada(self):
        self.juntar("AGENTS.md", "Use `limpeza.apagar_com_carinho(caminho)`.")
        self.assertIn("guias", self.regras())


if __name__ == "__main__":
    unittest.main()
