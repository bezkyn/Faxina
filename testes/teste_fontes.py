# SPDX-License-Identifier: MIT
"""Testes da lógica. Nenhum deles remove nada do sistema."""

import hashlib
import http.server
import json
import os
import random
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import shlex
import threading
import time
import unittest
import zipfile
import zlib
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from faxina import appimage, arch, atualizacoes, backups, config, emuso, espaco, fontes as f, historico, inicio, instalador, lembrete, lentidao, limpeza, mapa, maquina, metadados, navegadores, nix, novaversao, orfas, processos, repetidos, repositorios, servicos, sistema, sobras, triturador, vassoura, verificacao, vistos  # noqa: E402


def resposta(codigo=0, saida="", erro=""):
    return subprocess.CompletedProcess([], codigo, saida, erro)


def gravar(caminho, conteudo):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "wb") as arq:
        arq.write(conteudo if isinstance(conteudo, bytes) else conteudo.encode())


e_nixos = nix.base
arch.base = nix.base = lambda: False  # os testes imitam outros sistemas, e também rodam dentro de um Arch e de um NixOS


class Leitura(unittest.TestCase):
    def test_so_abre_em_sistemas_suportados(self):
        for faltam, certo in (((), True), (("apt-get",), False), (("dpkg-query",), False)):
            with mock.patch.object(f.shutil, "which", side_effect=lambda n, faltam=faltam: None if n in faltam else "/usr/bin/" + n):
                self.assertEqual(f.base_debian(), certo)
        for faltam, certo in (((), True), (("dnf5",), False), (("rpm",), False)):
            with mock.patch.object(f.shutil, "which", side_effect=lambda n, faltam=faltam: None if n in faltam else "/usr/bin/" + n):
                self.assertEqual(f.base_fedora(), certo)
        with mock.patch.object(f, "base_debian", return_value=False), mock.patch.object(f, "base_fedora", return_value=True):
            self.assertTrue(f.suportado())
        with mock.patch.object(f, "base_debian", return_value=False), mock.patch.object(f, "base_fedora", return_value=False):
            self.assertFalse(f.suportado())

    def test_nao_abre_em_sistema_atomico(self):
        """O Bazzite tem dnf5 e rpm, mas nada pode ser removido da base dele."""
        with tempfile.TemporaryDirectory() as pasta:
            marca = os.path.join(pasta, "ostree-booted")
            with mock.patch.object(f, "MARCA_ATOMICO", marca), mock.patch.object(f, "base_debian", return_value=False), \
                    mock.patch.object(f, "base_fedora", return_value=True):
                self.assertTrue(f.suportado())
                self.assertEqual(f.motivo_da_recusa(), f.NAO_SUPORTADO)
                open(marca, "w").close()
                self.assertFalse(f.suportado())
                self.assertEqual(f.motivo_da_recusa(), f.ATOMICO)

    def test_tamanhos(self):
        self.assertEqual(f.tamanho_em_bytes("412.5\u00a0MB"), 412_500_000)
        self.assertEqual(f.tamanho_em_bytes("1.1 GB"), 1_100_000_000)
        self.assertEqual(f.tamanho_em_bytes("900 kB"), 900_000)
        self.assertEqual(f.tamanho_em_bytes("512 bytes"), 512)
        self.assertEqual(f.tamanho_em_bytes("?"), 0)
        self.assertEqual(f.tamanho_legivel(1_100_000_000), "1,1 GB")
        self.assertEqual(f.tamanho_legivel(94_300_000), "94 MB")
        self.assertEqual(f.tamanho_legivel(0), "")

    def test_desktop_em_portugues_e_so_primeiro_grupo(self):
        with tempfile.TemporaryDirectory() as t:
            c = t + "/a.desktop"
            gravar(c, "[Desktop Entry]\nType=Application\nName=Files\nName[pt_BR]=Arquivos\n"
                      "[Desktop Action x]\nName=Outro\n")
            d = f.ler_desktop(c)
            self.assertEqual(d["Name"], "Arquivos")
            self.assertTrue(f.aparece_no_menu(d))
            self.assertFalse(f.aparece_no_menu({**d, "NoDisplay": "true"}))
            with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
                self.assertFalse(f.aparece_no_menu({**d, "OnlyShowIn": "KDE;"}))
            with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "ubuntu:KDE"}):
                self.assertTrue(f.aparece_no_menu({**d, "OnlyShowIn": "KDE;"}))
            with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"}):
                self.assertFalse(f.aparece_no_menu({**d, "OnlyShowIn": "GNOME;"}))
                self.assertFalse(f.aparece_no_menu({**d, "NotShowIn": " KDE ;"}))
                self.assertTrue(f.aparece_no_menu({**d, "OnlyShowIn": " KDE ; "}))

    def test_traducao_do_pacote_de_idioma(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/c.desktop", "[Desktop Entry]\nName=Calculator\nX-Ubuntu-Gettext-Domain=calc\n")
            with mock.patch.object(f, "catalogo", return_value=mock.Mock(gettext=lambda x: "Calculadora")):
                self.assertEqual(f.ler_desktop(t + "/c.desktop")["Name"], "Calculadora")
            self.assertEqual(f.ler_desktop(t + "/c.desktop")["Name"], "Calculator")

    def test_donos(self):
        saida = "vlc-bin, vlc: /usr/share/applications/vlc.desktop\ndiversion by x from: /y\n"
        self.assertEqual(f.interpretar_donos(saida), {"/usr/share/applications/vlc.desktop": "vlc-bin"})

    def test_donos_rpm(self):
        caminhos = ["/usr/share/applications/vlc.desktop", "/usr/share/applications/manual.desktop"]
        saida = "vlc\nfile /usr/share/applications/manual.desktop is not owned by any package\n"
        self.assertEqual(f.interpretar_donos_rpm(caminhos, saida), {"/usr/share/applications/vlc.desktop": "vlc"})
        exato = (
            "/usr/share/applications/kde.desktop\x1fkdeconnectd\x1e"
            "/usr/share/applications/kde.desktop\x1fkde-connect\x1e"
            "/usr/share/applications/vlc.desktop\x1fvlc\x1e"
            "/usr/share/applications/fora.desktop\x1foutro\x1e"
        )
        self.assertEqual(
            f.interpretar_donos_rpm(["/usr/share/applications/kde.desktop", "/usr/share/applications/vlc.desktop"], exato),
            {"/usr/share/applications/kde.desktop": "kdeconnectd", "/usr/share/applications/vlc.desktop": "vlc"},
        )
        # Linha a linha desalinhado nunca pode trocar donos de lugar.
        self.assertEqual(f.interpretar_donos_rpm(caminhos, "a\nb\nc\n"), {})

    def test_flatpak(self):
        apps = f.interpretar_flatpak("org.gimp.GIMP\tGIMP\t412.5 MB\tsystem\norg.x.Y\tY\t1.0 GB\tuser\n")
        self.assertEqual([(a.id, a.nome, a.escopo) for a in apps],
                         [("org.gimp.GIMP", "GIMP", "system"), ("org.x.Y", "Y", "user")])

    def test_snap_so_com_atalho(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/desktop/applications/blender_blender.desktop",
                   "[Desktop Entry]\nType=Application\nName=Blender\n")
            gravar(t + "/snaps/blender_10.snap", b"x" * 50)
            saida = ("Name Version Rev Tracking Publisher Notes\nblender 4 10 latest x classic\n"
                     "core22 1 9 latest x base\n")
            apps = f.interpretar_snap(saida, t)
            self.assertEqual([(a.id, a.tamanho) for a in apps], [("blender", 50)])

    def test_appimage_com_atalho_e_sem_extensao(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            magia = b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\0" * 20
            gravar(t + "/apps/Meu App-x86_64.AppImage", magia)
            gravar(t + "/apps/sub/outro", magia)
            gravar(t + "/apps/normal", b"\x7fELF" + b"\0" * 30)
            gravar(t + "/menu/m.desktop",
                   f'[Desktop Entry]\nType=Application\nName=Meu\nExec=env A=1 "{t}/apps/Meu App-x86_64.AppImage" %U\n')
            apps = f.listar_appimage([t + "/apps"], t + "/menu")
            self.assertEqual({a.nome for a in apps}, {"Meu", "outro"})
            meu = next(a for a in apps if a.nome == "Meu")
            self.assertEqual(meu.atalhos, [t + "/menu/m.desktop"])
            self.assertGreater(meu.instalado_em, 0)

    def test_ordenacao_e_datas(self):
        self.assertEqual(f.data_legivel(0), "")
        self.assertEqual(f.data_legivel(-1), "")
        ts = time.mktime((2026, 5, 10, 12, 0, 0, 0, 0, -1))
        self.assertEqual(f.data_legivel(ts), "10/05/2026")

        apps = [
            f.App(f.DEB, "z", "Zeta", tamanho=100, instalado_em=1000.0),
            f.App(f.DEB, "a", "Alfa", tamanho=500, instalado_em=0.0),
            f.App(f.DEB, "b", "Beta", tamanho=500, instalado_em=2000.0),
            f.App(f.DEB, "c", "gama", tamanho=200, instalado_em=2000.0),
        ]
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "nome")], ["Alfa", "Beta", "gama", "Zeta"])
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "nome", reverso=True)], ["Zeta", "gama", "Beta", "Alfa"])
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "tamanho")], ["Alfa", "Beta", "gama", "Zeta"])
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "tamanho", reverso=True)], ["Zeta", "gama", "Alfa", "Beta"])
        # Na data: mais recentes primeiro, desempate por nome, sem data sempre no final.
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "data")], ["Beta", "gama", "Zeta", "Alfa"])
        self.assertEqual([a.nome for a in f.ordenar_apps(apps, "data", reverso=True)], ["Zeta", "Beta", "gama", "Alfa"])
        com_acento = [f.App(f.DEB, n, n) for n in ("Discos", "Contatos", "Câmera", "Calendário", "Ícones", "Imagens", "ação")]
        self.assertEqual([a.nome for a in f.ordenar_apps(com_acento)], ["ação", "Calendário", "Câmera", "Contatos", "Discos", "Ícones", "Imagens"])
        self.assertLess(f.comparar_apps(com_acento[2], com_acento[1], "nome"), 0)
        # comparar_apps deve coincidir com ordenar_apps em todos os modos.
        self.assertLess(f.comparar_apps(apps[1], apps[0], "nome"), 0)
        self.assertGreater(f.comparar_apps(apps[1], apps[0], "nome", True), 0)
        self.assertLess(f.comparar_apps(apps[1], apps[0], "tamanho"), 0)
        self.assertGreater(f.comparar_apps(apps[1], apps[0], "tamanho", True), 0)
        self.assertGreater(f.comparar_apps(apps[1], apps[0], "data"), 0)
        self.assertGreater(f.comparar_apps(apps[1], apps[0], "data", True), 0)

    def test_data_instalacao_fontes(self):
        with tempfile.TemporaryDirectory() as t:
            arq = t + "/app.bin"
            gravar(arq, b"x")
            os.utime(arq, (1700000000, 1700000000))
            self.assertEqual(f.data_instalacao_arquivo(arq), 1700000000.0)
            self.assertEqual(f.data_instalacao_arquivo(t + "/nao-existe"), 0.0)

            deb_dir = t + "/dpkg-info"
            gravar(deb_dir + "/vlc.list", "/usr/bin/vlc\n")
            os.utime(deb_dir + "/vlc.list", (1710000000, 1710000000))
            self.assertEqual(f.data_instalacao_deb("vlc:amd64", deb_dir), 1710000000.0)
            self.assertEqual(f.data_instalacao_deb("outro:amd64", deb_dir), 0.0)

            fp_user = t + "/flatpak-user"
            fp_sys = t + "/flatpak-sys"
            os.makedirs(fp_user + "/app/org.a.App")
            os.makedirs(fp_sys + "/app/org.b.App")
            os.utime(fp_user + "/app/org.a.App", (1720000000, 1720000000))
            os.utime(fp_sys + "/app/org.b.App", (1730000000, 1730000000))
            with mock.patch.dict(os.environ, {"FLATPAK_USER_DIR": fp_user, "FLATPAK_SYSTEM_DIR": fp_sys}):
                self.assertEqual(f.data_instalacao_flatpak("org.a.App", "user"), 1720000000.0)
                self.assertEqual(f.data_instalacao_flatpak("org.b.App", "system"), 1730000000.0)
                self.assertEqual(f.data_instalacao_flatpak("org.c.App", "custom"), 0.0)

            snap_base = t + "/snap"
            gravar(snap_base + "/desktop/applications/gimp_gimp.desktop",
                   "[Desktop Entry]\nType=Application\nName=GIMP\n")
            gravar(snap_base + "/snaps/gimp_5.snap", b"x" * 10)
            os.utime(snap_base + "/snaps/gimp_5.snap", (1740000000, 1740000000))
            snap_apps = f.interpretar_snap("Name Version Rev Tracking\ngimp 3 5 stable\n", snap_base)
            self.assertEqual(snap_apps[0].instalado_em, 1740000000.0)

            local_dir = t + "/local-apps"
            casa = t + "/casa"
            gravar(casa + "/.local/bin/meucli", "#!/bin/sh\n")
            desktop = local_dir + "/meucli.desktop"
            gravar(desktop, f"[Desktop Entry]\nType=Application\nName=MeuCLI\nExec={casa}/.local/bin/meucli\n")
            os.utime(desktop, (1750000000, 1750000000))
            with mock.patch.object(f.os.path, "expanduser", return_value=casa):
                local_apps = f.listar_local(local_dir)
            self.assertEqual(local_apps[0].instalado_em, 1750000000.0)

    def test_listar_rpm_tamanho_e_data(self):
        with tempfile.TemporaryDirectory() as t:
            desk = t + "/vlc.desktop"
            gravar(desk, "[Desktop Entry]\nType=Application\nName=VLC\nIcon=vlc\n")
            with mock.patch.object(f.shutil, "which", return_value="/usr/bin/rpm"), \
                    mock.patch.object(f, "rodar", side_effect=[
                        resposta(saida=f"{desk}\x1fvlc\x1e"),
                        resposta(saida="vlc\t1000\t1700000000\nvlc\t2048\t1705000000\n"),
                    ]):
                apps = f.listar_rpm(t)
            self.assertEqual(len(apps), 1)
            self.assertEqual((apps[0].id, apps[0].tamanho, apps[0].instalado_em), ("vlc", 2048, 1705000000.0))


class Remocao(unittest.TestCase):
    deb = f.App(f.DEB, "vlc", "VLC")

    def test_previa_mostra_outros(self):
        with mock.patch.object(f, "rodar", side_effect=[
                resposta(saida="Remv vlc [3]\nRemv vlc-plugin [3]\n"),
                resposta(saida="vlc\tno\tno\toptional\nvlc-plugin\tno\t\toptional\n"),
                resposta(saida="zorin-os-desktop\tapt, vlc\n")]):
            p = f.prever(self.deb)
        self.assertEqual((p.outros, p.bloqueio, p.de_fabrica), (["vlc-plugin"], "", True))

    def test_bloqueia_essenciais(self):
        for linha in ("coreutils\tyes\tno\trequired", "gnome-shell\tno\tno\toptional", "linux-image-6\tno\tno\toptional"):
            with self.subTest(linha), mock.patch.object(f, "rodar", side_effect=[
                    resposta(saida="Remv vlc [3]\nRemv outro [1]\n"), resposta(saida=linha + "\n")]):
                self.assertIn("essenciais", f.prever(self.deb).bloqueio)

    def test_nao_remove_mais_do_que_foi_confirmado(self):
        with mock.patch.object(f, "prever", return_value=f.Previa(outros=["novo"])), \
                mock.patch.object(f, "rodar") as rodar:
            with self.assertRaises(f.Falha):
                f.remover(self.deb, esperados=[])
            rodar.assert_not_called()

    def test_senha_cancelada_e_falha(self):
        with mock.patch.object(f, "prever", return_value=f.Previa()):
            with mock.patch.object(f, "rodar", return_value=resposta(126)):
                self.assertRaises(f.Cancelado, f.remover, self.deb)
            with mock.patch.object(f, "rodar", return_value=resposta(100, erro="E: erro\n")):
                self.assertRaisesRegex(f.Falha, "E: erro", f.remover, self.deb)

    def test_confere_se_saiu_mesmo(self):
        app = f.App(f.FLATPAK, "org.x.Y", "Y", escopo="user")
        with mock.patch.object(f, "rodar", return_value=resposta(0)):
            self.assertRaisesRegex(f.Falha, "continua instalado", f.remover, app)

    def test_avisa_sobre_ferramentas_do_sistema(self):
        self.assertIn("atualizações", f.consequencias(f.App(f.DEB, "update-manager:amd64", ""))[0])
        self.assertIn("zorin-os-desktop", f.consequencias(self.deb, ["zorin-os-desktop:amd64"])[0])
        self.assertEqual(len(f.consequencias(self.deb, ["yelp", "gnome-tweaks", "zorin-os-desktop"])), 3)
        self.assertEqual(f.consequencias(self.deb, ["vlc-plugin"]), [])
        self.assertEqual(f.consequencias(f.App(f.DEB, "zorin-os-upgrader", "")), [f.FERRAMENTAS["zorin-os-upgrader"]])
        self.assertIn("próprio sistema", f.consequencias(f.App(f.DEB, "zorin-qualquer", ""))[0])
        self.assertEqual(f.consequencias(f.App(f.FLATPAK, "yelp", "")), [])
        self.assertFalse(set(f.FERRAMENTAS) & f.PROTEGIDOS)

    def test_pacote_quebrado_diz_o_comando_de_cada_sistema(self):
        self.assertIn("apt --fix-broken", f.resumo_erro(resposta(100, erro="E: Unmet dependencies. Try apt --fix-broken install\n")))
        self.assertIn("dnf5", f.resumo_erro(resposta(1, erro="package x has broken dependencies\n")))

    def test_ultima_busca_nao_confunde_com_instalacao(self):
        horas = {"/var/lib/apt/periodic/update-success-stamp": 100, "/var/cache/apt/pkgcache.bin": 900, "/var/cache/libdnf5": 50, "/var/cache/libdnf5/x": 70}

        def olhar(c):
            if c not in horas:
                raise OSError
            return mock.Mock(st_mtime=horas[c])
        for debian, certo in ((True, 100), (False, 70)):
            with mock.patch.object(f, "base_debian", return_value=debian), mock.patch.object(atualizacoes.os, "stat", side_effect=olhar), \
                    mock.patch.object(atualizacoes.glob, "glob", return_value=["/var/cache/libdnf5/x"]):
                self.assertEqual(atualizacoes.ultima_busca(), certo)

    def test_sabe_o_que_veio_com_o_sistema(self):
        lista = "zorin-os-desktop\tapt (>= 2), gnome-calculator, evince | okular:any, \nvlc\tvlc-bin, \ntask-x\t, totem\n"
        self.assertEqual(f.vieram_com_o_sistema(lista), {"apt", "gnome-calculator", "evince", "okular", "totem"})

    def test_comandos(self):
        app = f.App(f.FLATPAK, "org.x.Y", "Y", escopo="user")
        self.assertIn("--user", f.comando(app))
        self.assertNotIn("--delete-data", f.comando(app))
        self.assertIn("--delete-data", f.comando(app, True))
        self.assertEqual(f.comando(f.App(f.APPIMAGE, "/a", "A", atalhos=["/b"])), ["gio", "trash", "--", "/a", "/b"])
        rpm = f.App(f.RPM, "vlc", "VLC")
        self.assertEqual(f.comando(rpm)[:2], ["pkexec", "/bin/sh"])
        self.assertIn("dnf5 remove -y", f.comando(rpm)[3])

    def test_previa_e_bloqueio_rpm(self):
        rpm = f.App(f.RPM, "fzf", "fzf")
        saida = (
            "Package  Arch    Version          Repository  Size\n"
            "Removing:\n"
            " fzf     x86_64  0:0.75.0-2.fc45  updates     5.7 MiB\n"
            "Removing unused dependencies:\n"
            " dep-a   x86_64  0:1.0-1.fc45     fedora      1.0 MiB\n"
            "\nTransaction Summary:\n"
            "Operation aborted by the user.\n"
        )
        with mock.patch.object(f, "rodar", return_value=resposta(1, saida)):
            p = f.prever(rpm)
        self.assertEqual((p.outros, p.bloqueio), (["dep-a"], ""))
        with mock.patch.object(f, "rodar", return_value=resposta(1, "Removing:\n dnf5  x86_64  0:5.4-1  fedora  1 MiB\nOperation aborted by the user.\n")):
            self.assertIn("essenciais", f.prever(rpm).bloqueio)
        dep = (
            "Removing:\n fzf x86_64 0:0.75.0-2.fc45 updates 5.7 MiB\n"
            "Removing dependent packages:\n NetworkManager x86_64 1:1.50-1 fedora 1 MiB\n"
            "Operation aborted by the user.\n"
        )
        with mock.patch.object(f, "rodar", return_value=resposta(1, dep)):
            self.assertIn("essenciais", f.prever(rpm).bloqueio)
        grp = (
            "Removing:\n fzf x86_64 0:0.75.0-2.fc45 updates 5.7 MiB\n"
            "Removing groups:\n extra-pkg\n"
            "Operation aborted by the user.\n"
        )
        with mock.patch.object(f, "rodar", return_value=resposta(1, grp)):
            self.assertIn("extra-pkg", f.prever(rpm).outros)
        self.assertIn("terminal", f.consequencias(f.App(f.RPM, "konsole", ""))[0])


class Sistema(unittest.TestCase):
    def test_leituras(self):
        self.assertEqual(sistema.tempos_cpu("cpu  10 0 10 70 10 0 0 0 0 0\ncpu0"), (20, 100))
        self.assertEqual(sistema.memoria("MemTotal: 100 kB\nMemFree: 1 kB\nMemAvailable: 40 kB\n"), (60 * 1024, 100 * 1024))
        rede = "  lo: 5 0 0 0 0 0 0 0 5 0\n wlp3s0: 100 1 0 0 0 0 0 0 30 0\n"
        self.assertEqual(sistema.trafego(rede, lambda n: n != "lo"), (100, 30))
        cpu = "model name\t: Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz\nphysical id\t: 0\ncore id\t\t: 0\n"
        self.assertEqual(sistema.processador(cpu * 2), ("Intel Core i5-8250U", 1))
        with mock.patch.object(sistema, "_ler", return_value="Raspberry Pi 5 Model B\0"):
            self.assertEqual(sistema.processador("BogoMIPS : 108\n")[0], "Raspberry Pi 5 Model B")
        self.assertEqual(sistema.tempo_ligado(11520), "3 h 12 min")
        self.assertEqual(set(sistema.Medidor().medir()) >= {"cpu", "memoria", "disco"}, True)


class Limpeza(unittest.TestCase):
    def test_apaga_so_o_escolhido_e_nao_segue_links(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/fora/importante.txt", "x")
            gravar(t + "/cache/thumbnails/a.png", "x" * 9000)
            gravar(t + "/cache/app/b", "x")
            gravar(t + "/cache/huggingface/modelo", "x")
            gravar(t + "/dados/Trash/files/velho/c", "x")
            os.symlink(t + "/fora", t + "/cache/link")
            os.symlink(t + "/fora", t + "/cache/app/link")
            with mock.patch.dict(os.environ, XDG_CACHE_HOME=t + "/cache", XDG_DATA_HOME=t + "/dados"), \
                    mock.patch.object(limpeza, "rodar") as rodar:
                self.assertGreater(sum(map(limpeza.ocupado, limpeza.alvos("miniaturas"))), 8000)
                self.assertEqual(limpeza.limpar({"miniaturas": limpeza.itens("miniaturas")}), 0)
                self.assertEqual(os.listdir(t + "/cache/thumbnails"), [])
                self.assertTrue(os.path.exists(t + "/cache/app/b"))
                self.assertTrue(os.path.exists(t + "/dados/Trash/files/velho/c"))
                gravar(t + "/dados/Trash/info/velho.trashinfo", "[Trash Info]\nPath=/casa/Minhas%20fotos/velho\n")
                revisados = {c: limpeza.itens(c) for c in ("cache", "lixeira")}
                self.assertEqual([(i.nome, i.detalhe) for i in revisados["lixeira"]], [("velho", "Estava em /casa/Minhas fotos")])
                self.assertEqual(revisados["lixeira"][0].local, t + "/dados/Trash/files/velho")
                self.assertIn(t + "/cache/app", [i.local for i in revisados["cache"]])
                gravar(t + "/dados/Trash/files/chegou depois", "x")
                self.assertEqual(limpeza.limpar(revisados), 0)
                rodar.assert_not_called()
            self.assertEqual(sorted(os.listdir(t + "/cache")), ["huggingface", "thumbnails"])
            self.assertEqual(os.listdir(t + "/dados/Trash/files"), ["chegou depois"])
            self.assertEqual(os.listdir(t + "/dados/Trash/info"), [])
            self.assertTrue(os.path.exists(t + "/fora/importante.txt"))

    def test_senha_cancelada_nao_apaga_nada(self):
        with mock.patch.object(limpeza, "rodar", return_value=resposta(126)), \
                mock.patch.object(limpeza, "apagar") as apagar:
            self.assertRaises(f.Cancelado, limpeza.limpar, {"pacotes": [], "lixeira": [limpeza.Item("a", "", 1, ["/nada"])]})
            apagar.assert_not_called()

    def test_sem_autorizacao_nao_apaga_nada(self):
        """O pkexec sai com 127 sem rodar nada: senha errada, nenhuma janela para pedir ou nem ele instalado."""
        lixo = {"falhas": [], "lixeira": [limpeza.Item("a", "", 1, ["/nada"])], "flatpaks": [limpeza.Item("b", "", 1, dados=("user", "org.x.Y"))]}
        for erro, frase in (("Error executing command as another user: Not authorized\n\nThis incident has been reported.\n", "A senha não foi aceita"),
                            ("Error creating textual authentication agent: Error opening current controlling terminal for the process (`/dev/tty'): "
                             "No such device or address\n", "não abriu a janela da senha.*Sair da conta e entrar de novo"),
                            ("Error executing command as another user: No authentication agent found.\n", "não abriu a janela da senha"),
                            ("pkexec não está instalado", "pkexec não está instalado")):
            with mock.patch.object(limpeza, "rodar", return_value=resposta(127, erro=erro)) as rodar, \
                    mock.patch.object(limpeza, "tirar_flatpaks") as flatpaks, mock.patch.object(limpeza, "apagar") as apagar:
                self.assertRaisesRegex(limpeza.NadaApagado, f"{frase}.*Nada foi apagado", limpeza.limpar, lixo)
                self.assertEqual(rodar.call_count, 1)
                flatpaks.assert_not_called()
                apagar.assert_not_called()

    def test_flatpak_sem_autorizacao_tambem_para(self):
        """O Flatpak pede a própria autorização para o que é do sistema."""
        lixo = {"lixeira": [limpeza.Item("a", "", 1, ["/nada"])], "flatpaks": [limpeza.Item("b", "", 1, dados=("system", "org.x.Y"))]}
        nao = resposta(1, erro="error: Flatpak system operation Uninstall not allowed for user\n")
        sem_uso = mock.patch.object(limpeza, "flatpaks_sem_uso", return_value=[("system", "org.x.Y")])
        with sem_uso, mock.patch.object(limpeza, "rodar", return_value=nao), mock.patch.object(limpeza, "apagar") as apagar:
            self.assertRaisesRegex(limpeza.NadaApagado, "Peças do Flatpak.*Nada foi apagado", limpeza.limpar, lixo)
            apagar.assert_not_called()
        with sem_uso, mock.patch.object(limpeza, "rodar", side_effect=[resposta(0), nao]), mock.patch.object(limpeza, "apagar") as apagar:
            with self.assertRaisesRegex(f.Falha, "Peças do Flatpak.*ficou como estava") as preso:
                limpeza.limpar({**lixo, "falhas": []})
            self.assertNotIsInstance(preso.exception, limpeza.NadaApagado)
            apagar.assert_not_called()

    def test_falha_depois_da_senha_conta_o_que_saiu(self):
        with mock.patch.object(limpeza, "rodar", return_value=resposta(1, erro="find: ruim\n")), mock.patch.object(limpeza, "apagar", return_value=True) as apagar:
            with self.assertRaisesRegex(f.Falha, "find: ruim") as preso:
                limpeza.limpar({"falhas": [], "lixeira": [limpeza.Item("a", "", 1, ["/nada"])]})
            self.assertNotIsInstance(preso.exception, limpeza.NadaApagado)
            apagar.assert_called_once()
        cats = {c.id: c for c in limpeza.CATEGORIAS}
        grupos = [(cats["lixeira"], [limpeza.Item("a", "", 700)]), (cats["falhas"], [limpeza.Item("b", "", 300)])]
        self.assertEqual(limpeza.o_que_saiu(grupos, {"lixeira": 0, "falhas": 300}), (700, ["Lixeira"]))
        self.assertEqual(limpeza.o_que_saiu(grupos, {"lixeira": 900, "falhas": 300}), (0, []))

    def test_um_pedido_de_senha_so(self):
        c = limpeza.comando_raiz({"pacotes", "falhas", "lixeira"})
        self.assertEqual(c[:3], ["pkexec", "/bin/sh", "-c"])
        self.assertIn("clean", c[3])
        self.assertNotIn("journalctl", c[3])
        self.assertEqual(subprocess.run(["sh", "-n", "-c", c[3]]).returncode, 0)
        self.assertEqual(limpeza.comando_raiz({"lixeira"}), [])

    def test_registros_saem_so_os_da_lista(self):
        """O journalctl conta a idade pelo começo do arquivo, e levaria um que ainda tem anotações de ontem.

        Aqui o comando só é lido, nunca rodado: ele apaga de verdade."""
        for tabela in (limpeza.COMANDOS_RAIZ, limpeza.COMANDOS_RAIZ_NIXOS):
            self.assertNotIn("journalctl", tabela["registros"])
            self.assertIn("find /var/log/journal -xdev -mindepth 2 -maxdepth 2 -type f -name '*@*.journal*' -mtime +6 -delete", tabela["registros"])

    def test_protegidas_ficam(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            for c in ("app/sub/a", "outro/b", "ollama/modelo", "tracker3/files/meta.db"):
                gravar(f"{t}/cache/{c}", "x")
            gravar(t + "/.var/app/org.x.Y/cache/c", "x")
            gravar(t + "/.var/app/org.x.Y/cache/tmp/uso", "x")
            os.makedirs(t + "/lado")
            os.symlink(t + "/cache/app", t + "/lado/atalho")
            with mock.patch.dict(os.environ, HOME=t, XDG_CACHE_HOME=t + "/cache", XDG_CONFIG_HOME=t + "/conf"):
                antes = limpeza.itens("cache")
                self.assertEqual({i.nome for i in antes}, {"app", "outro", "org.x.Y"})
                config.proteger(t + "/lado/atalho/sub")  # por um link, e dentro do item
                self.assertEqual({i.nome for i in limpeza.itens("cache")}, {"outro", "org.x.Y"})
                self.assertEqual(limpeza.limpar({"cache": antes}), 1)
                self.assertTrue(os.path.exists(t + "/cache/app/sub/a"))
                self.assertEqual(os.listdir(t + "/.var/app/org.x.Y/cache"), ["tmp"])
                self.assertRaises(ValueError, config.proteger, t)
                config.desproteger(t + "/lado/atalho/sub")
                self.assertEqual(config.protegidas(), [])
                gravar(config.arquivo(), "{estragado")
                self.assertRaises(ValueError, limpeza.limpar, {"cache": antes})

    def test_tema_e_pastas_convivem(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, HOME=t, XDG_CONFIG_HOME=t + "/conf"):
            self.assertEqual(config.tema(), "sistema")
            config.proteger(t + "/a")
            config.mudar(tema="escuro")
            config.proteger(t + "/b")
            self.assertEqual((config.tema(), config.protegidas()), ("escuro", [t + "/a", t + "/b"]))
            config.mudar(tema="roxo")
            self.assertEqual(config.tema(), "sistema")
            gravar(config.arquivo(), "[]")
            self.assertEqual(config.tema(), "sistema")
            self.assertRaises(ValueError, config.protegidas)

    def test_atalhos_quebrados(self):
        base = {"Type": "Application"}
        for exec_, esperado in (("sh -c x", False), ("/nao/existe %U", True), ('env A=1 "/nao existe/x"', True),
                                ("programa-que-nao-existe", True), ("/media/pendrive/x", False), ("/bin/sh", False)):
            self.assertEqual(limpeza.quebrado({**base, "Exec": exec_}), esperado, exec_)
        self.assertFalse(limpeza.quebrado({"Type": "Link", "Exec": "/nao/existe"}))

    def test_recentes_nao_apaga_documentos(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/doc um.txt", "x")
            gravar(t + "/recently-used.xbel", f'<xbel><bookmark href="file://{t}/doc%20um.txt"/></xbel>')
            with mock.patch.dict(os.environ, XDG_DATA_HOME=t, XDG_CONFIG_HOME=t + "/conf"):
                itens = limpeza.itens("recentes")
                self.assertEqual(sorted(i.nome for i in itens), ["Lista de documentos recentes", "doc um.txt"])
                self.assertEqual(limpeza.limpar({"recentes": itens}), 0)
            self.assertEqual(os.listdir(t), ["doc um.txt"])

    def test_sobras_e_snaps(self):
        self.assertEqual(limpeza.perigosos("linux-image-6.1-generic\tno\tno\toptional\n", "7.0-generic"), [])
        self.assertTrue(limpeza.perigosos("linux-image-7.0-generic\tno\tno\toptional\n", "7.0-generic"))
        self.assertTrue(limpeza.perigosos("libx\tno\tno\toptional\ngnome-shell\tno\tno\toptional\n", "7"))
        saida = "Name Version Rev Tracking Publisher Notes\ncore22 1 9 latest/stable c base,disabled\ncore22 2 10 latest/stable c base\n"
        self.assertEqual(limpeza.interpretar_snaps(saida), [("core22", "1", "9")])
        c = limpeza.comando_raiz({"snaps", "sobras"}, [("core22", "9")])
        self.assertEqual(c[-3:], ["faxina", "core22", "9"])
        self.assertEqual(subprocess.run(["sh", "-n", "-c", c[3]]).returncode, 0)
        with mock.patch.object(limpeza, "sobras", return_value={"a": ("1", 1), "novo": ("1", 1)}), \
                mock.patch.object(limpeza, "rodar") as rodar:
            self.assertRaisesRegex(f.Falha, "mudou", limpeza.limpar, {"sobras": [limpeza.Item("a", "", 1)]})
            rodar.assert_not_called()

    def test_limpeza_fedora(self):
        with mock.patch.object(f, "base_fedora", return_value=True), \
                mock.patch.object(f, "base_debian", return_value=False):
            c = limpeza.comando_raiz({"pacotes", "sobras", "falhas"})
            self.assertIn("dnf5 clean packages", c[3])
            self.assertIn("dnf5 autoremove -y", c[3])
            self.assertIn("/var/lib/systemd/coredump", c[3])
            self.assertNotIn("DEBIAN_FRONTEND", c[3])
            self.assertEqual(subprocess.run(["sh", "-n", "-c", c[3]]).returncode, 0)
        sim = "Removing:\n sobra  x86_64  0:1.0-1.fc45  fedora  1.0 MiB\nOperation aborted by the user.\n"
        with mock.patch.object(limpeza.shutil, "which", return_value="/usr/bin/dnf5"), \
                mock.patch.object(limpeza, "rodar", side_effect=[resposta(1, sim), resposta(0, "sobra\t1.0-1.fc45\t2048\nsobra\t1.0-1.fc45\t1024\n")]):
            self.assertEqual(limpeza.sobras_dnf(), {"sobra": ("1.0-1.fc45", 3072)})
        with mock.patch.object(limpeza.shutil, "which", return_value="/usr/bin/dnf5"), \
                mock.patch.object(limpeza, "rodar", return_value=resposta(1, erro="cache error")):
            self.assertRaises(f.Falha, limpeza.sobras_dnf, True)
        with mock.patch.object(f, "base_fedora", return_value=True), \
                mock.patch.object(f, "base_debian", return_value=False), \
                mock.patch.object(limpeza, "alvos", return_value=["/var/cache/libdnf5/r/packages/foo-1.0-1.rpm"]):
            item, = limpeza.itens("pacotes")
            self.assertEqual((item.nome, item.detalhe), ("foo", "Versão 1.0-1"))


class Inicio(unittest.TestCase):
    def test_desliga_copia_do_sistema_sem_mexer_no_original(self):
        with tempfile.TemporaryDirectory() as t:
            original = "[Desktop Entry]\nType=Application\nName=App\nExec=app\n\n[Desktop Action n]\nName=Novo\n"
            gravar(t + "/sis/app.desktop", original)
            gravar(t + "/sis/oculto.desktop", "[Desktop Entry]\nType=Application\nName=O\nNoDisplay=true\n")
            os.makedirs(t + "/meu")
            item, = inicio.listar(t + "/meu", t + "/sis")
            self.assertTrue(item.ativo)
            inicio.alternar(item, False, t + "/meu")
            item, = inicio.listar(t + "/meu", t + "/sis")
            self.assertFalse(item.ativo)
            inicio.alternar(item, True, t + "/meu")
            self.assertTrue(inicio.listar(t + "/meu", t + "/sis")[0].ativo)
            with open(t + "/sis/app.desktop") as a, open(t + "/meu/app.desktop") as b:
                self.assertEqual(a.read(), original)
                novo = b.read()
            self.assertEqual(novo.count(inicio.CHAVE), 1)
            self.assertLess(novo.index(inicio.CHAVE), novo.index("[Desktop Action"))
            self.assertEqual(os.listdir(t + "/meu"), ["app.desktop"])

    def test_hidden_conta_como_desligado(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/meu/a.desktop", "[Desktop Entry]\nType=Application\nName=A\nHidden=true\n")
            self.assertFalse(inicio.listar(t + "/meu", t + "/nada")[0].ativo)

    def test_desligado_vale_em_qualquer_area_de_trabalho(self):
        """Só o GNOME lê a chave dele. O systemd, que abre estes itens no KDE, no Hyprland e em outros, só entende Hidden."""
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/sis/a.desktop", "[Desktop Entry]\nType=Application\nName=A\nExec=a\n")
            for ativo, certo in ((False, ("false", "true")), (True, ("true", "false"))):
                inicio.alternar(inicio.listar(t + "/meu", t + "/sis")[0], ativo, t + "/meu")
                d = f.ler_desktop(t + "/meu/a.desktop")
                self.assertEqual((d[inicio.CHAVE], d["Hidden"]), certo)
                self.assertEqual(inicio.listar(t + "/meu", t + "/sis")[0].ativo, ativo)


SNAPS, FLATPAKS = orfas.snaps_instalados, orfas.flatpaks_instalados  # os de verdade, antes de serem imitados


class FlatpakDeArquivo(unittest.TestCase):
    """Sem terminal, o Flatpak não pede a senha: só recusa. O .flatpak de um site parava em "Nada foi instalado"."""
    CABECA = (b"flatpak\0\x01\0\x89\xe5\0u\x08\0ref\0\0\0\0\0app/ai.exemplo.artcraft-launcher/%s/stable\0\0s\x04\0\0metadata\0\0\0"
              b"[Application]\nname=ai.exemplo.artcraft-launcher\n\n[Context]\nfilesystems=%s\n\n[Session Bus Policy]\n%s\n\0\0s\t\0appdata")

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.arquivo = t.name + "/artcraft-0.21-linux-x86_64.flatpak"

    def olhar(self, maquina=None, pastas=b"xdg-download;", fala=b"org.kde.StatusNotifierWatcher=talk"):
        with open(self.arquivo, "wb") as arq:
            arq.write(self.CABECA % (maquina or os.uname().machine.encode(), pastas, fala))
        with mock.patch.object(instalador, "tem_apoio", return_value=True):
            return instalador.olhar(self.arquivo)

    def test_le_nome_e_o_que_pede(self):
        a = self.olhar()
        self.assertEqual((a.nome, a.pacote, a.solto, a.impede), ("Artcraft launcher", "ai.exemplo.artcraft-launcher", False, ""))
        self.assertTrue(self.olhar(pastas=b"home;").solto)
        self.assertTrue(self.olhar(pastas=b"xdg-music;host:rw;").solto)
        self.assertTrue(self.olhar(fala=b"org.freedesktop.Flatpak=talk").solto)
        self.assertFalse(self.olhar(pastas=b"home:ro;").solto)
        self.assertIn("processador", self.olhar(maquina=b"riscv64").impede)

    def instalar(self, *respostas):
        a, chamadas, fila = self.olhar(), [], list(respostas)
        app = f.App(f.FLATPAK, a.pacote, "ArtCraft")

        def rodar(args, **_):
            chamadas.append(args)
            return fila.pop(0)
        with mock.patch.object(instalador, "rodar", side_effect=rodar), mock.patch.object(instalador.fontes, "listar_flatpak", side_effect=[[], [app]]):
            try:
                return instalador.instalar_flatpak(a), chamadas
            except (f.Falha, f.Cancelado) as e:
                return e, chamadas

    def test_a_senha_e_pedida_pelo_sistema(self):
        app, chamadas = self.instalar(resposta())
        self.assertEqual(app.nome, "ArtCraft")
        self.assertEqual([c[0] for c in chamadas], ["pkexec"])
        self.assertIn("--bundle", chamadas[0][3])
        self.assertIsInstance(self.instalar(resposta(126))[0], f.Cancelado)
        self.assertRegex(str(self.instalar(resposta(1, erro="error: x already installed"))[0]), "já tem este programa")

    def test_arquivo_novo_atualiza(self):
        with mock.patch.object(instalador, "rodar", return_value=resposta()):
            self.assertEqual(instalador.simular(self.olhar()).mudam, ["Artcraft launcher"])

    def test_backup_guarda_o_programa_inteiro(self):
        app, chamadas = f.App(f.FLATPAK, "ai.exemplo.Arte", "Arte", escopo="system"), []

        def rodar(args, **_):
            chamadas.append(args)
            return resposta(saida={"--show-ref": "app/ai.exemplo.Arte/x86_64/stable\n", "--show-origin": self.origem + "\n"}.get(args[3] if len(args) > 3 else "", "")
                            or "flathub\thttps://dl.flathub.org/repo/\narte-origin\t\n")
        with mock.patch.object(backups, "rodar", side_effect=rodar), mock.patch.object(backups, "conferir_espaco"):
            self.origem = "flathub"
            self.assertNotIn("arquivo", backups.criar_flatpak(app, "/p", False))
            self.origem = "arte-origin"
            self.assertEqual(backups.criar_flatpak(app, "/p", False)["arquivo"], backups.SOLTO)
        self.assertEqual(chamadas[-1][-4:], ["/var/lib/flatpak/repo", "/p/" + backups.SOLTO, "ai.exemplo.Arte", "stable"])
        guardado = backups.Backup("/p", app, 0, "", 0, {"ref": "x", "origem": "arte-origin", "arquivo": backups.SOLTO, "somas": {backups.SOLTO: "s0"}})
        with mock.patch.object(backups, "executar") as executar, mock.patch.object(backups.fontes, "ainda_instalado", return_value=True):
            backups.reinstalar(guardado, ["pkexec"])
        comando, com_senha = executar.call_args[0]
        self.assertEqual((comando[0], comando[-2:], com_senha), ("pkexec", ["/p/" + backups.SOLTO, "s0"], True))

    def test_snap_de_arquivo_nao_promete_backup(self):
        with mock.patch.object(backups, "rodar", return_value=resposta(saida="Name Version Rev Tracking Publisher Notes\nx 1 x1 - - -\n")):
            self.assertRaisesRegex(f.Falha, "veio de um arquivo", backups.criar_snap, f.App(f.SNAP, "x", "X"), "/p")


class CacheEmUso(unittest.TestCase):
    """O Orca mora em ~/.cache/orca, e só um link em ~/.local/bin conta isso. A Limpeza apagava, e ele parava de abrir."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        p = mock.patch.dict(os.environ, {"HOME": self.t})
        p.start()
        self.addCleanup(p.stop)
        for v in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
            os.environ.pop(v, None)
        for nome in ("orca/appimage/AppRun", "comum/a", "outro/b"):
            gravar(f"{self.t}/.cache/{nome}", "x" * 5000)
        os.makedirs(self.t + "/.local/bin")
        os.makedirs(self.t + "/vazio")

    def em_uso(self):
        return {os.path.basename(c): quem for c, quem in limpeza.cache_em_uso(self.t + "/vazio").items()}

    def test_link_protege_o_programa(self):
        self.assertEqual(self.em_uso(), {})
        os.symlink(self.t + "/.cache/orca/appimage/AppRun", self.t + "/.local/bin/orca-ide")
        self.assertEqual(self.em_uso(), {"orca": "orca-ide"})
        self.assertEqual({i.nome for i in limpeza.itens("cache")}, {"comum", "outro"})
        fica, = limpeza.cache_que_fica()
        self.assertIn("orca-ide", fica.detalhe)

    def test_link_relativo_e_link_de_link(self):
        os.makedirs(self.t + "/opt")
        os.symlink("../.cache/orca/appimage", self.t + "/opt/orca")
        os.symlink("../../opt/orca/AppRun", self.t + "/.local/bin/orca")
        self.assertIn("orca", self.em_uso())
        os.symlink("volta", self.t + "/.local/bin/volta")  # um link que aponta para si mesmo não pode travar
        self.assertEqual(set(self.em_uso()), {"orca"})

    def test_atalho_e_roteiro(self):
        for texto in ('exec "$HOME/.cache/orca/appimage/AppRun" "$@"', 'exec "${XDG_CACHE_HOME:-$HOME/.cache}/orca/appimage/AppRun"', 'D="$XDG_CACHE_HOME/orca"',
                      "~/.cache/orca/x", f"{self.t}/.cache/orca/x", '"$HOME/.cache"/orca/x', "ExecStart=%h/.cache/orca/x"):
            gravar(self.t + "/.local/bin/abrir", texto)
            self.assertEqual(self.em_uso(), {"orca": "abrir"}, texto)
        os.remove(self.t + "/.local/bin/abrir")
        gravar(self.t + "/.local/share/applications/o.desktop", f"[Desktop Entry]\nType=Application\nName=Orca\nExec={self.t}/.cache/orca/appimage/AppRun %U\n")
        self.assertEqual(self.em_uso(), {"orca": "Orca"})
        gravar(self.t + "/.local/bin/abrir", "ls ~/.cache/../ ; ls ~/.cache/nao-existe")
        self.assertEqual(self.em_uso(), {"orca": "Orca"})

    def test_programa_aberto(self):
        os.makedirs(self.t + "/vazio/123")
        os.symlink(self.t + "/.cache/outro/b", self.t + "/vazio/123/exe")
        self.assertEqual(self.em_uso(), {"outro": "b"})

    def test_limpar_confere_de_novo(self):
        vistos = limpeza.itens("cache")
        self.assertEqual(len(vistos), 3)
        os.symlink(self.t + "/.cache/orca/appimage/AppRun", self.t + "/.local/bin/orca-ide")  # chegou com a revisão aberta
        self.assertEqual(limpeza.limpar({"cache": vistos}), 1)
        self.assertEqual(os.listdir(self.t + "/.cache"), ["orca"])


class Orfas(unittest.TestCase):
    ANTIGO = 1_700_000_000

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        self.pacotes, self.removidos, self.apps, self.erros = {"bash", "gimp-data"}, {}, [], []
        self.flats, self.snaps = {"org.gimp.GIMP", "org.gnome.Platform"}, {"core22"}
        for alvo, nome, troca in ((orfas.fontes, "listar_tudo", lambda: (self.apps, self.erros)), (orfas, "flatpaks_instalados", lambda: self.flats),
                                  (orfas, "snaps_instalados", lambda: self.snaps), (orfas, "do_gerenciador", lambda: (self.removidos, self.pacotes)),
                                  (orfas.shutil, "which", lambda *_, **__: None)):
            p = mock.patch.object(alvo, nome, side_effect=troca)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"HOME": self.t})
        p.start()
        self.addCleanup(p.stop)
        for v in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
            os.environ.pop(v, None)

    def test_flatpak_desligado(self):
        """Sem o comando, os programas do Flatpak continuam no disco e voltam quando ele for instalado de novo."""
        os.makedirs(self.t + "/.local/share/flatpak/app/org.gimp.GIMP")
        for c in ("org.gimp.GIMP", "org.exemplo.Saiu"):
            gravar(f"{self.t}/.var/app/{c}/config/a", "x")
        self.assertEqual([o.id for o in orfas.de_flatpak([], FLATPAKS())], ["org.exemplo.Saiu"])

    def pasta(self, caminho, quando=ANTIGO):
        c = f"{self.t}/{caminho}/a"
        gravar(c, "x" * 5000)
        os.utime(c, (quando, quando))

    def nomes(self):
        return {o.id for o in orfas.procurar()}

    def test_flatpak_e_snap_que_ja_sairam(self):
        for c in (".var/app/org.gimp.GIMP/config", ".var/app/com.valvesoftware.Steam/data", ".var/app/org.gnome.Platform/x", ".var/app/meu backup/x",
                  "snap/core22/common", "snap/spotify/common", "snap/spotify/12", "snap/minha-pasta/fotos"):
            self.pasta(c)
        os.symlink(self.t, self.t + "/.var/app/org.link.Fora")
        achadas = {o.id: o for o in orfas.procurar()}
        self.assertEqual(set(achadas), {"com.valvesoftware.Steam", "spotify"})
        self.assertIn("partidas", achadas["com.valvesoftware.Steam"].alerta)
        self.assertEqual(achadas["spotify"].alerta, "")

    def test_sem_resposta_nada_e_sobra(self):
        self.pasta(".var/app/com.valvesoftware.Steam/data")
        self.pasta("snap/spotify/common")
        self.pasta(".config/vlc")
        self.removidos = {"vlc": self.ANTIGO + 9}
        self.assertEqual(self.nomes(), {"com.valvesoftware.Steam", "spotify", "vlc"})
        self.flats = None
        self.assertEqual(self.nomes(), {"spotify"})
        self.snaps = None
        self.assertEqual(self.nomes(), set())
        self.flats, self.snaps, self.erros = set(), set(), ["Flatpak: x"]
        self.assertNotIn("vlc", self.nomes())

    def test_programa_do_sistema_so_com_prova(self):
        for c in (".config/vlc", ".cache/vlc", ".config/gimp", ".config/semregistro", ".config/fonts", ".config/usado", ".local/share/telegram"):
            self.pasta(c)
        self.pasta(".config/mexido", self.ANTIGO + 5 * 86400)
        saiu = self.ANTIGO + 100
        self.removidos = dict.fromkeys(("vlc", "gimp", "fonts", "usado", "mexido", "libx", "telegram"), saiu)
        self.apps = [f.App(f.APPIMAGE, "/x/Usado.AppImage", "Usado", nomes=["Usado"])]
        self.flats = {"org.telegram.desktop"}
        vlc, = orfas.procurar()  # gimp-data ainda está instalado, e o Telegram virou Flatpak
        self.assertEqual((vlc.id, vlc.removido, sorted(map(os.path.basename, map(os.path.dirname, vlc.pastas)))), ("vlc", saiu, [".cache", ".config"]))
        with mock.patch.object(orfas.config, "protegidas", return_value=[self.t + "/.config/vlc"]):
            self.assertEqual([o.pastas for o in orfas.procurar()], [[self.t + "/.cache/vlc"]])

    def test_programa_que_ainda_abre_nao_e_sobra(self):
        self.pasta(".config/vlc")
        self.removidos = {"vlc": self.ANTIGO + 9}
        with mock.patch.object(orfas.shutil, "which", side_effect=lambda n, **_: "/usr/local/bin/vlc" if n == "vlc" else None):
            self.assertEqual(self.nomes(), set())

    def test_tirar_confere_de_novo(self):
        self.pasta(".var/app/com.a.Um/data")
        self.pasta(".var/app/com.a.Dois/data")
        lista = orfas.procurar()
        self.flats = {"com.a.Um"}  # voltou enquanto a lista estava na tela
        with mock.patch.object(orfas.espaco, "para_lixeira", side_effect=lambda c: ("n", c)) as lixeira:
            sairam, voltas, ficaram = orfas.tirar(lista)
        dois = self.t + "/.var/app/com.a.Dois"
        self.assertEqual((sairam, voltas, len(ficaram)), ([dois], [("n", dois)], 1))
        lixeira.assert_called_once_with(dois)

    def test_registros_dos_tres_sistemas(self):
        gravar(self.t + "/dpkg.log", "2026-12-01 10:00:00 remove vlc:amd64 3.0 <none>\n2026-12-01 10:00:00 status installed gimp:amd64 1\n")
        with orfas.gzip.open(self.t + "/dpkg.log.2.gz", "wt") as arq:
            arq.write("2025-01-01 10:00:00 purge audacity:amd64 1 <none>\n")
        with mock.patch.object(orfas, "rodar", return_value=resposta(saida="ii \tbash\nrc \tantigo\n")), \
                mock.patch.object(orfas.fontes, "data_instalacao_deb", return_value=7.0):
            achados = orfas.removidos_deb(self.t + "/dpkg.log*")
        self.assertEqual(set(achados), {"vlc", "audacity", "antigo"})
        self.assertEqual(achados["antigo"], 7.0)
        gravar(self.t + "/pacman.log", "[2026-12-20T10:00:00-0300] [ALPM] removed vlc (3.0-1)\n[2026-12-20T10:00:00-0300] [ALPM] installed gimp (3-1)\n"
               "[2019-01-01 10:00] [ALPM] removed velho (1-1)\n")
        achados = orfas.removidos_pacman(self.t + "/pacman.log")
        self.assertEqual(set(achados), {"vlc", "velho"})
        self.assertTrue(all(achados.values()))
        banco = sqlite3.connect(self.t + "/h.sqlite")
        banco.executescript("CREATE TABLE trans(id, dt_begin); CREATE TABLE trans_item(id, trans_id, item_id, action_id); CREATE TABLE rpm(item_id, name_id);"
                            "CREATE TABLE pkg_name(id, name); CREATE TABLE trans_item_action(id, name);"
                            "INSERT INTO trans VALUES (1, 50), (2, 90); INSERT INTO pkg_name VALUES (1, 'nano'), (2, 'tree');"
                            "INSERT INTO rpm VALUES (10, 1), (11, 2); INSERT INTO trans_item_action VALUES (1, 'Install'), (5, 'Remove');"
                            "INSERT INTO trans_item VALUES (1, 1, 10, 1), (2, 1, 11, 1), (3, 2, 10, 5);")
        banco.close()
        self.assertEqual(orfas.removidos_dnf(self.t + "/h.sqlite"), {"nano": 90.0})
        gravar(self.t + "/ruim.sqlite", "nada")
        self.assertEqual(orfas.removidos_dnf(self.t + "/ruim.sqlite"), {})

    def test_snap_parado_nao_trava(self):
        gravar(self.t + "/snaps/spotify_12.snap", "")
        gravar(self.t + "/snaps/um_dois_3.snap", "")
        with mock.patch.object(orfas.shutil, "which", side_effect=None, return_value="/usr/bin/snap"), mock.patch.object(orfas, "rodar") as rodar:
            self.assertEqual(SNAPS(self.t + "/nada", self.t + "/snaps"), {"spotify", "um_dois"})
            self.assertEqual(SNAPS(self.t + "/nada", self.t + "/nenhum"), set())
            rodar.assert_not_called()
            rodar.return_value = resposta(1)
            self.assertIsNone(SNAPS(self.t))  # ligado, mas sem resposta

    def test_nomes(self):
        for ident, nome in (("org.telegram.desktop", "Telegram"), ("com.spotify.Client", "Spotify"), ("org.gimp.GIMP", "GIMP"), ("obs-studio", "Obs studio")):
            self.assertEqual(orfas.nome_bonito(ident), nome)
        self.assertTrue(orfas.alerta("org.mozilla.firefox"))
        self.assertFalse(orfas.alerta("org.gnome.Calculator"))

    LISTA = ("org.gnome.Platform/x86_64/51\t1.1\u00a0GB\tsystem\tGNOME\norg.a.GL/x86_64/26-extra\t470.0\u00a0MB\tsystem\tMesa\n"
             "org.a.Dupla/x86_64/1\t1 MB\tsystem\tD\norg.a.Dupla/i386/1\t1 MB\tsystem\tD\norg.a.Usada/x86_64/1\t1 MB\tsystem\tU\n")
    SEM_USO = ("\n\n 1.\t   \torg.a.GL\t26-extra\tr\n 2.\t   \torg.gnome.Platform\t51\tr\n 3.\t   \torg.a.Dupla\t1\tr\n\n"
               "Proceed with these changes to the system installation? [Y/n]: n\n")

    def test_pecas_do_flatpak_sem_uso(self):
        chamadas = []

        def rodar(args, **_):
            chamadas.append(args)
            return resposta(saida=self.LISTA) if args[1] == "list" else resposta(1, self.SEM_USO) if "--unused" in args else resposta()
        with mock.patch.object(limpeza.shutil, "which", side_effect=None, return_value="/usr/bin/flatpak"), mock.patch.object(limpeza, "rodar", side_effect=rodar):
            itens = limpeza.itens("flatpaks")
            self.assertEqual([(i.nome, i.tamanho, i.dados) for i in itens], [("GNOME", 1_100_000_000, ("system", "org.gnome.Platform/x86_64/51")),
                                                                             ("Mesa", 470_000_000, ("system", "org.a.GL/x86_64/26-extra"))])
            self.assertFalse(any("-y" in c for c in chamadas))  # olhar nunca pode remover
            self.assertEqual(limpeza.limpar({"flatpaks": itens[:1]}), 0)
            self.assertEqual(chamadas[-1], ["flatpak", "uninstall", "-y", "--noninteractive", "--system", "runtime/org.gnome.Platform/x86_64/51"])
            antes = len([c for c in chamadas if "-y" in c])
            usada = limpeza.Item("U", "", 1, dados=("system", "org.a.Usada/x86_64/1"))
            self.assertRaisesRegex(f.Falha, "voltaram a ser usadas", limpeza.limpar, {"flatpaks": [usada]})
            self.assertEqual(len([c for c in chamadas if "-y" in c]), antes)


class Demonstracao(unittest.TestCase):
    def test_exemplos_completos_e_sem_dados_reais(self):
        # Em outro processo, para não trocar as leituras dos demais testes.
        codigo = """
from faxina import demonstracao as d, espaco, fontes, limpeza, atualizacoes, navegadores, processos, sistema, verificacao
fontes.shutil.which = lambda *_, **__: None  # um computador que o Faxina recusaria
d.ativar()
assert fontes.suportado()
assert set(limpeza.medir()) == {c.id for c in limpeza.CATEGORIAS}
r = espaco.retratar()
assert sum(n for _, n in r.partes) == r.total - r.livre
b = atualizacoes.procurar()
assert verificacao.de_atualizacoes(b).estado == verificacao.ATENCAO
assert len(fontes.listar_tudo()[0]) == len(d.APPS) and len(processos.Leitor().ler()) == 8
assert sistema.Medidor().medir()['cpu'] == .18
assert all(navegadores.contar(n) for n in navegadores.listar())
assert all(s.explicado for s in d._servicos()) and d._repositorios() and d._inicio()
"""
        r = subprocess.run([sys.executable, "-B", "-c", codigo], cwd=os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class Processos(unittest.TestCase):
    def test_stat_com_nome_estranho(self):
        texto = "42 (a) b) S 1 1 1 0 -1 0 0 0 0 0 7 5 0 0 20 0 1 0 999 0 0"
        self.assertEqual(processos.interpretar_stat(texto), ("a) b", "S", 12, 999))

    def test_app_pelo_cgroup(self):
        base = "0::/user.slice/user@1000.service/app.slice/"
        casos = {"app-gnome-firefox-1234.scope": "firefox", "app-flatpak-org.gimp.GIMP-77.scope": "org.gimp.GIMP",
                 r"app-gnome-brave\x2dbrowser-9.scope": "brave-browser", "snap.blender.blender-abc.scope": "blender_blender",
                 r"app-gnome\x2dsom@autostart.service": "gnome-som", "vte-spawn-1.scope": ""}
        for fim, esperado in casos.items():
            self.assertEqual(processos.app_do_cgroup(base + fim + "\n"), esperado)

    def test_processos_da_sessao_do_hyprland(self):
        for nome in ("Hyprland", "start-hyprland", "hyprpolkitagent", "sway", "niri", "river", "greetd"):
            self.assertTrue(processos.protegido(nome), nome)

    def test_encerra_o_certo_e_ignora_pid_reaproveitado(self):
        p = subprocess.Popen(["sleep", "60"])
        self.addCleanup(p.kill)
        with open(f"/proc/{p.pid}/stat") as arq:
            inicio = processos.interpretar_stat(arq.read())[3]
        self.assertEqual(processos.encerrar([(p.pid, inicio + 1)], espera=0.2), [])
        self.assertIsNone(p.poll())
        self.assertTrue(any((p.pid, inicio) in g.pids for g in processos.Leitor().ler()))
        self.assertEqual(processos.encerrar([(p.pid, inicio)]), [])
        self.assertIsNotNone(p.wait(2))

    def test_nome_do_menu(self):
        with tempfile.TemporaryDirectory() as t:
            base = "[Desktop Entry]\nType=Application\n"
            gravar(t + "/org.gnome.Nautilus.desktop", base + "Name=Arquivos\nExec=nautilus --new-window %U\n")
            gravar(t + "/org.gnome.Terminal.desktop", base + "Name=Terminal\nExec=env A=1 gnome-terminal\n")
            gravar(t + "/io.x.rewaita.desktop", base + "Name=Rewaita\nExec=/usr/bin/flatpak run io.x.rewaita\n")
            c = processos.Catalogo([t])
            for ident, nome, esperado in (("", "nautilus", "org.gnome.Nautilus"), ("", "gnome-terminal-server", "org.gnome.Terminal"),
                                          ("", "rewaita", "io.x.rewaita"), ("io.x.rewaita", "python3", "io.x.rewaita"),
                                          ("", "flatpak", ""), ("", "outro", "")):
                self.assertEqual(c.achar(ident, nome), esperado)

    def test_protege_a_sessao(self):
        for nome in ("gnome-shell", "gsd-media-keys", "pipewire", "Xwayland"):
            self.assertTrue(processos.protegido(nome))
        self.assertFalse(processos.protegido("firefox"))


class Servicos(unittest.TestCase):
    def test_leitura(self):
        saida = "cups.service enabled enabled\ngetty@.service enabled enabled\nx.service static -\nssh.service disabled enabled\n"
        self.assertEqual(servicos.interpretar_arquivos(saida), ["cups.service", "ssh.service"])
        det = ("Id=cups.service\nDescription=CUPS\nLoadState=loaded\nActiveState=active\nUnitFileState=enabled\n\n"
               "Id=gdm.service\nDescription=GDM\nLoadState=loaded\nActiveState=inactive\nUnitFileState=disabled\n")
        cups, gdm = servicos.interpretar_detalhes(det)
        self.assertEqual((cups.ativado, cups.rodando, cups.essencial), (True, True, False))
        self.assertEqual((gdm.ativado, gdm.rodando, gdm.essencial), (False, False, True))

    def test_essencial_nao_muda(self):
        with mock.patch.object(servicos, "rodar") as rodar:
            s = servicos.Servico("systemd-logind.service", "", True, True, True)
            self.assertRaises(f.Falha, servicos.alternar, s, False)
            rodar.assert_not_called()


class Auditoria(unittest.TestCase):
    """Cada teste repete um problema achado na revisão da 0.12."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        m = mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=self.t + "/.cache", XDG_DATA_HOME=self.t + "/dados", XDG_CONFIG_HOME=self.t + "/conf")
        m.start()
        self.addCleanup(m.stop)

    def test_outras_areas_de_trabalho_nao_saem(self):
        for nome in ("cinnamon", "nemo", "plasma-workspace", "xfce4-session", "thunar", "mate-panel"):
            self.assertTrue(f.protegido(nome), nome)
        for nome in ("cinnamon", "cinnamon-session", "plasmashell", "kwin_wayland", "xfwm4", "csd-power"):
            self.assertTrue(processos.protegido(nome), nome)
        self.assertTrue(servicos.essencial("sddm.service"))

    def test_espelhos_do_sistema_sao_oficiais(self):
        texto = ("deb http://ubuntu.c3sl.ufpr.br/ubuntu noble main restricted universe\ndeb http://packages.linuxmint.com zena main upstream\n"
                 "deb https://download.virtualbox.org/virtualbox/debian noble contrib\ndeb https://repository.spotify.com stable non-free\n")
        self.assertEqual([r.oficial for r in repositorios.interpretar_list(texto, "/etc/apt/sources.list")], [True, True, False, False])
        bloco = "Types: deb\nURIs: http://espelho.br/ubuntu\nSuites: noble\nComponents: main universe\n"
        self.assertTrue(repositorios.interpretar_sources(bloco, "/x/a.sources")[0].oficial)

    def test_cache_que_nao_volta_fica(self):
        for nome in ("rclone/vfs/a", "ms-playwright/b", "gpt4all/c", "comum/d"):
            gravar(f"{self.t}/.cache/{nome}", "x")
        self.assertEqual([i.nome for i in limpeza.itens("cache")], ["comum"])

    def test_pasta_somente_leitura_sai(self):
        gravar(self.t + "/a/b/c.txt", "x")
        os.chmod(self.t + "/a/b", 0o555)
        self.assertTrue(limpeza.apagar(self.t + "/a"))

    def test_nao_entra_em_disco_montado(self):
        gravar(self.t + "/m a/x/foto.jpg", "x")
        gravar(self.t + "/mounts", f"/dev/sdb1 {self.t}/m\\040a/x ext4 rw 0 0\n")
        self.assertTrue(limpeza.tem_montagem(self.t + "/m a", self.t + "/mounts"))
        self.assertFalse(limpeza.tem_montagem(self.t + "/m", self.t + "/mounts"))
        with mock.patch.object(limpeza, "tem_montagem", return_value=True):
            self.assertFalse(limpeza.apagar(self.t + "/m a"))
        self.assertTrue(os.path.exists(self.t + "/m a/x/foto.jpg"))

    def test_falha_com_senha_nao_pula_o_resto(self):
        gravar(self.t + "/.cache/thumbnails/a", "x")
        with mock.patch.object(limpeza, "rodar", return_value=resposta(1, erro="E: Could not get lock /var/lib/dpkg/lock")):
            self.assertRaisesRegex(f.Falha, "Outro programa", limpeza.limpar, {"pacotes": [], "miniaturas": limpeza.itens("miniaturas")})
        self.assertFalse(os.path.exists(self.t + "/.cache/thumbnails/a"))

    def test_apt_nao_cai_se_o_faxina_fechar(self):
        for c in (f.comando(f.App(f.DEB, "vlc", "VLC")), limpeza.comando_raiz({"sobras"}), atualizacoes.comando({f.DEB}), ["", "", "", backups.INSTALAR_DEB]):
            self.assertIn("trap '' PIPE", c[3])
        marca = self.t + "/fim"
        subprocess.run(["/bin/sh", "-c", f"(trap '' PIPE; for i in 1 2 3; do echo x; sleep 0.1; done; echo ok > '{marca}') 2>/dev/null | true"], check=False)
        self.assertTrue(espera(lambda: os.path.exists(marca)))

    def test_erros_em_portugues(self):
        for erro, trecho in (("Error executing command as another user: Not authorized", "senha"), ("E: You don't have enough free space in /var", "espaço"),
                             ("E: Failed to fetch http://x  Temporary failure resolving 'x'", "internet"), ("E: coisa nova", "E: coisa nova"),
                             ("W: Failed to fetch http://x\nE: coisa nova", "coisa nova")):
            self.assertIn(trecho, f.resumo_erro(resposta(100, erro=erro)))

    def test_deb_mais_novo_que_o_instalado_nao_e_esquecido(self):
        def rodar(args, **_):
            if args[0] == "dpkg-deb":
                return resposta(saida="Package: vlc\nVersion: 3.1\n")
            return resposta(saida="installed 3.0\n") if args[0] == "dpkg-query" else resposta(0 if args[2] >= args[4] else 1)
        with mock.patch.object(espaco, "rodar", side_effect=rodar):
            self.assertFalse(espaco.deb_instalado("/x.deb"))

    def test_pasta_pessoal_vizinha(self):
        os.makedirs(self.t + "/ana")
        gravar(self.t + "/anabela/a.txt", "x")
        with mock.patch.dict(os.environ, HOME=self.t + "/ana"):
            self.assertRaisesRegex(f.Falha, "sua pasta pessoal", espaco.para_lixeira, self.t + "/anabela/a.txt")

    def test_triturador_pula_trechos_vazios(self):
        c = self.t + "/disco.img"
        with open(c, "wb") as arq:
            arq.write(b"segredo" * 1000)
            arq.truncate(80 * 2**20)
        vistos, cortar = [], os.ftruncate

        def olhar(fd, n):
            with open(c, "rb") as arq:
                vistos.append((os.fstat(fd).st_blocks * 512, arq.read(7000)))
            cortar(fd, n)
        with mock.patch.object(triturador.os, "ftruncate", side_effect=olhar):
            andou = []
            triturador.sobrescrever(c, andou.append)
        self.assertLess(vistos[0][0], 4 * 2**20)
        self.assertNotIn(b"segredo", vistos[0][1])
        self.assertEqual(sum(andou), 80 * 2**20)


class AppImage(unittest.TestCase):
    def test_programas_do_sistema_nao_herdam_as_bibliotecas(self):
        from faxina import appimage
        dentro = {"FAXINA_APPIMAGE": "1", "APPIMAGE": "/home/ana/Faxina.AppImage", "LD_LIBRARY_PATH": "/tmp/.mount/lib", "FAXINA_ANTES_LD_LIBRARY_PATH": "",
                  "PYTHONHOME": "/tmp/.mount/usr", "XDG_DATA_DIRS": "/tmp/.mount/share:/usr/share", "FAXINA_ANTES_XDG_DATA_DIRS": "/usr/share"}
        with mock.patch.dict(os.environ, dentro):
            appimage.antes()
            appimage.devolver(appimage.DEPOIS_DO_GTK)
            self.assertFalse({"LD_LIBRARY_PATH", "PYTHONHOME"} & set(os.environ))
            self.assertEqual(os.environ["XDG_DATA_DIRS"], "/usr/share")
            self.assertEqual(lembrete.programa(), ["/home/ana/Faxina.AppImage"])
            self.assertIn("ConditionPathExists=/home/ana/Faxina.AppImage", lembrete.unidades("mes")[".service"])

    def test_fora_dele_nada_muda(self):
        from faxina import appimage
        with mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/opt/x", "APPIMAGE": "/outro.AppImage"}):
            os.environ.pop("FAXINA_APPIMAGE", None)
            appimage.antes()
            self.assertEqual((os.environ["LD_LIBRARY_PATH"], appimage.caminho()), ("/opt/x", ""))


def foto_com_gps(miolo=b"", orientacao=6):
    """Um JPEG de mentira, com a estrutura certa e um Exif de celular."""
    def pasta(itens, onde, proxima=0):
        corpo, extra, fim = b"", b"", onde + 2 + 12 * len(itens) + 4
        for marca, tipo, n, valor in itens:
            if len(valor) > 4:
                corpo += struct.pack("<HHII", marca, tipo, n, fim + len(extra))
                extra += valor + b"\0" * (len(valor) % 2)
            else:
                corpo += struct.pack("<HHI", marca, tipo, n) + valor.ljust(4, b"\0")
        return struct.pack("<H", len(itens)) + corpo + struct.pack("<I", proxima) + extra
    graus = lambda a, b, c: struct.pack("<6I", a, 1, b, 1, c, 1)  # noqa: E731
    gps = [(1, 2, 2, b"S\0"), (2, 5, 3, graus(23, 33, 0)), (3, 2, 2, b"W\0"), (4, 5, 3, graus(46, 38, 0))]
    base = [(0x110, 2, 7, b"edge50\0"), (0x112, 3, 1, struct.pack("<H", orientacao)), (0x13B, 2, 10, b"Ana Souza\0"), (0x8825, 4, 1, b"")]
    onde = 8 + len(pasta(base, 8))
    base[3] = (0x8825, 4, 1, struct.pack("<I", onde))
    exif = b"Exif\0\0II*\0\x08\0\0\0" + pasta(base, 8) + pasta(gps, onde)
    bloco = lambda m, c: b"\xff" + bytes([m]) + struct.pack(">H", len(c) + 2) + c  # noqa: E731
    return (b"\xff\xd8" + bloco(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0") + bloco(0xE1, exif) + bloco(0xE2, b"ICC_PROFILE\0cor") + bloco(0xFE, b"feito por Ana")
            + bloco(0xDB, b"\0" * 65) + bloco(0xDA, b"\1\1\0\0\x3f\0") + b"\x12\xff\x00\x34\xff\xd0\x56" + miolo + b"\xff\xd9")


class DadosEscondidos(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)

    def por(self, nome, dados):
        with open(f"{self.t}/{nome}", "wb") as arq:
            arq.write(dados)
        return f"{self.t}/{nome}"

    def lido(self, caminho):
        with open(caminho, "rb") as arq:
            return arq.read()

    def test_foto_perde_o_lugar_e_mantem_a_imagem(self):
        original = foto_com_gps() + b"video escondido" * 10
        c = self.por("praia.jpg", original)
        o = metadados.olhar(c)
        self.assertEqual(o.achados[0], (metadados.LUGAR, "Lugar da foto", "-23.55000, -46.63333"))
        self.assertIn((metadados.PESSOA, "Nome de quem fez", "Ana Souza"), o.achados)
        self.assertIn("Conteúdo depois da foto", [a[1] for a in o.achados])
        copia = metadados.limpar(c)
        limpo = self.lido(copia)
        self.assertEqual((os.path.basename(copia), self.lido(c)), ("praia (sem dados).jpg", original))
        for resto in (b"Ana", b"edge50", b"video", b"feito"):
            self.assertNotIn(resto, limpo)
        self.assertIn(b"ICC_PROFILE\0cor", limpo)
        self.assertTrue(limpo.endswith(b"\x12\xff\x00\x34\xff\xd0\x56\xff\xd9"))
        self.assertEqual(metadados.Exif(limpo[limpo.index(b"II*"):]).orientacao, 6)  # a foto continua em pé
        self.assertEqual(metadados.olhar(copia).achados, [])

    def test_nao_escreve_por_cima_de_nada(self):
        c = self.por("a.jpg", foto_com_gps())
        self.por("a (sem dados).jpg", b"outro")
        self.assertEqual(os.path.basename(metadados.limpar(c)), "a (sem dados 2).jpg")
        self.assertEqual(self.lido(self.t + "/a (sem dados).jpg"), b"outro")
        self.assertFalse([n for n in os.listdir(self.t) if n.startswith(".faxina")])

    def test_arquivo_estragado_nao_vira_copia(self):
        for nome, dados in (("a.jpg", foto_com_gps()[:-9]), ("b.jpg", b"oi"), ("c.png", b"\x89PNG\r\n\x1a\n123"), ("d.webp", b"RIFF"), ("e.docx", b"PK"), ("f.txt", b"x")):
            c = self.por(nome, dados)
            self.assertTrue(metadados.olhar(c).erro, nome)
            self.assertRaises(Exception, metadados.limpar, c)
        self.assertEqual(len(os.listdir(self.t)), 6)

    def test_bytes_trocados_nunca_derrubam(self):
        sorte, base = random.Random(7), foto_com_gps()
        for _ in range(400):
            d = bytearray(base)
            for _ in range(4):
                d[sorte.randrange(len(d))] = sorte.randrange(256)
            metadados.olhar(self.por("x.jpg", bytes(d)))

    def test_png(self):
        def bloco(n, c):
            return struct.pack(">I", len(c)) + n + c + struct.pack(">I", zlib.crc32(n + c))
        dados = b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", b"0" * 13) + bloco(b"tEXt", b"Author\0Ana") + bloco(b"caBX", b"selo") + bloco(b"IDAT", b"pontos") + bloco(b"IEND", b"")
        c = self.por("a.png", dados)
        self.assertEqual([a[1] for a in metadados.olhar(c).achados], ["Nome de quem fez", "Selo de origem"])
        limpo = self.lido(metadados.limpar(c))
        self.assertEqual(limpo, b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", b"0" * 13) + bloco(b"IDAT", b"pontos") + bloco(b"IEND", b""))

    def zip(self, nome, partes):
        with zipfile.ZipFile(f"{self.t}/{nome}", "w") as z:
            for n, c in partes.items():
                z.writestr(n, c)
        return f"{self.t}/{nome}"

    def test_word(self):
        ficha = '<cp:coreProperties xmlns:cp="c" xmlns:dc="d"><dc:creator>Ana Souza</dc:creator><cp:lastModifiedBy>Beto</cp:lastModifiedBy></cp:coreProperties>'
        c = self.zip("a.docx", {"[Content_Types].xml": "<x/>", "docProps/core.xml": ficha, "word/document.xml": '<w:p>texto<w:ins w:author="Caio">novo</w:ins></w:p>',
                                "word/media/foto.jpg": foto_com_gps()})
        o = metadados.olhar(c)
        self.assertEqual([a[2] for a in o.achados if a[0] == metadados.PESSOA], ["Ana Souza", "Beto", "Ana Souza"])
        self.assertIn("(em uma imagem do documento)", o.achados[0][1])
        self.assertIn("alterações marcadas", o.avisos[0])
        with zipfile.ZipFile(metadados.limpar(c)) as z:
            self.assertNotIn(b"Ana", b"".join(z.read(n) for n in z.namelist()))
            self.assertIn(b"texto", z.read("word/document.xml"))

    def test_libreoffice(self):
        c = self.zip("a.odt", {"mimetype": "application/vnd.oasis.opendocument.text", "META-INF/manifest.xml": "<m/>", "content.xml": "<c/>",
                               "meta.xml": '<m xmlns:meta="m"><meta:initial-creator>Ana</meta:initial-creator></m>',
                               "settings.xml": '<s><config:config-item config:name="PrinterName" config:type="string">HP da Ana</config:config-item></s>'})
        self.assertEqual([a[2] for a in metadados.olhar(c).achados], ["Ana", "HP da Ana"])
        with zipfile.ZipFile(metadados.limpar(c)) as z:
            self.assertEqual((z.namelist()[0], z.infolist()[0].compress_type), ("mimetype", zipfile.ZIP_STORED))
        for parte, trecho in (({"META-INF/manifest.xml": "<manifest:encryption-data/>"}, "senha"), ({"META-INF/manifest.xml": "", "META-INF/documentsignatures.xml": ""}, "assinatura")):
            self.assertIn(trecho, metadados.olhar(self.zip("b.odt", parte)).erro)

    @unittest.skipUnless(shutil.which("qpdf"), "sem qpdf")
    def test_pdf(self):
        xmp = b"<x><dc:creator><rdf:Seq><rdf:li>Beto</rdf:li></rdf:Seq></dc:creator></x>"
        partes = [b"<</Type/Catalog/Pages 2 0 R/Metadata 5 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 9 9]>>",
                  b"<</Author(Ana Souza)/CreationDate(D:20261201140300)>>", b"<</Type/Metadata/Subtype/XML/Length %d>>stream\n%s\nendstream" % (len(xmp), xmp)]
        d, lugares = b"%PDF-1.5\n", []
        for n, p in enumerate(partes, 1):
            lugares.append(len(d))
            d += b"%d 0 obj\n%s\nendobj\n" % (n, p)
        tabela = len(d)
        d += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % x for x in lugares)
        d += b"trailer\n<</Size 6/Root 1 0 R/Info 4 0 R>>\nstartxref\n%d\n%%%%EOF\n" % tabela
        c = self.por("a.pdf", d)
        self.assertEqual({a[2] for a in metadados.olhar(c).achados}, {"Ana Souza", "Beto", "01/12/2026 às 14:03"})
        limpo = self.lido(metadados.limpar(c))
        self.assertNotIn(b"Ana", limpo)
        self.assertNotIn(b"Beto", limpo)


class EmUso(unittest.TestCase):
    def test_enderecos_do_kernel(self):
        texto = ("  sl  local rem st\n 0: 0100007F:1F90 0100007F:C350 01 0:0 0:0 0 1000 0 11\n 1: 0201A8C0:9999 0E0200C0:01BB 01 0:0 0:0 0 1000 0 22\n"
                 " 2: 0201A8C0:9999 0E0200C0:01BB 06 0:0 0:0 0 1000 0 33\n 3: 00000000:0016 00000000:0000 0A 0:0 0:0 0 0 0 44\n")
        self.assertEqual(emuso.interpretar_rede(texto), {"22": ("192.0.2.14", 443)})
        self.assertEqual(emuso.interpretar_rede("x\n 0: 0:1 0000000000000000FFFF00000E0200C0:01BB 01 a b 0 0 0 5"), {"5": ("192.0.2.14", 443)})
        self.assertEqual(emuso.descrever("192.168.0.9", 631), "Aparelho da sua rede")
        for ip in ("8.8.8.8", "203.0.113.20", "2606:4700::1111"):
            self.assertEqual(emuso.descrever(ip, 443), "Site ou serviço, com a conversa protegida")

    def test_quem_grava_no_pipewire(self):
        def no(i, classe, estado="running", **props):
            return {"id": i, "type": "PipeWire:Interface:Node", "info": {"state": estado, "props": {"media.class": classe, **{k.replace("_", "."): v for k, v in props.items()}}}}

        def liga(a, b):
            return {"id": 100 + a * b, "type": "PipeWire:Interface:Link", "info": {"output-node-id": a, "input-node-id": b}}
        objetos = [no(1, "Audio/Source"), no(2, "Audio/Sink"), no(3, "Video/Source", media_role="Camera"), no(4, "Stream/Output/Video"),
                   no(10, "Stream/Input/Audio", application_name="Zoom"), liga(1, 10),
                   no(11, "Stream/Input/Audio", "suspended", application_name="Parado"), liga(1, 11),
                   no(12, "Stream/Input/Audio", application_name="Medidor", stream_monitor="true"), liga(1, 12),
                   no(13, "Stream/Input/Audio", application_name="Grava o que toca"), liga(2, 13),
                   no(14, "Stream/Input/Video", application_name="Cheese"), liga(3, 14),
                   no(15, "Stream/Input/Video", application_name="Compartilha a tela"), liga(4, 15)]
        achado = emuso.interpretar_pipewire(objetos)
        self.assertEqual([a["nome"] for a in achado[emuso.MICROFONE]], ["Zoom"])
        self.assertEqual([a["nome"] for a in achado[emuso.CAMERA]], ["Cheese"])

    def test_camera_aberta_direto_e_sem_pipewire(self):
        with tempfile.TemporaryDirectory() as t:
            for pid, nome, alvo in (("50", "cheese", "/dev/video0"), ("51", "pipewire", "/dev/video0"), ("52", "bloco", "/tmp/x")):
                os.makedirs(f"{t}/{pid}/fd")
                os.symlink(alvo, f"{t}/{pid}/fd/3")
                for arq, texto in (("comm", nome), ("cmdline", f"/usr/bin/{nome}\0"), ("cgroup", "0::/")):
                    gravar(f"{t}/{pid}/{arq}", texto)
            with mock.patch.object(emuso, "rodar", return_value=resposta(127)):
                r = emuso.Olheiro(t, processos.Catalogo([])).olhar()
        self.assertEqual([u.nome for u in r.camera], ["cheese"])
        self.assertIsNone(r.microfone)  # não saber é diferente de ninguém estar usando

    def test_pulse_ignora_o_que_toca_nas_caixas(self):
        p = {"application.name": "Zoom"}
        achados = emuso.interpretar_pulse([{"source": 1, "properties": p}, {"source": 2, "properties": p}, {"source": 1, "corked": True, "properties": p}],
                                          [{"index": 1, "name": "mic"}, {"index": 2, "name": "caixa.monitor"}])
        self.assertEqual(len(achados), 1)


def espera(feito, limite=5):
    fim = time.monotonic() + limite
    while not feito() and time.monotonic() < fim:
        time.sleep(0.05)
    return feito()


class Backups(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        m = mock.patch.dict(os.environ, HOME=self.t, XDG_DATA_HOME=self.t + "/dados")
        m.start()
        self.addCleanup(m.stop)

    def test_appimage_vai_e_volta(self):
        gravar(self.t + "/AppImages/a.AppImage", "programa")
        gravar(self.t + "/menu/a.desktop", "atalho")
        app = f.App(f.APPIMAGE, self.t + "/AppImages/a.AppImage", "A", 8, atalhos=[self.t + "/menu/a.desktop"])
        b = backups.criar(app)
        self.assertRaisesRegex(f.Falha, "já está instalado", backups.restaurar, b)
        os.unlink(app.id)
        os.unlink(app.atalhos[0])
        backups.restaurar(backups.listar()[0])
        with open(app.id) as arq:
            self.assertEqual(arq.read(), "programa")
        self.assertTrue(os.path.exists(app.atalhos[0]))
        self.assertEqual((backups.listar(), os.path.exists(b.pasta)), ([], False))  # já cumpriu o papel dele

    def test_restauracao_que_falha_mantem_o_backup(self):
        gravar(self.t + "/a.AppImage", "programa")
        b = backups.criar(f.App(f.APPIMAGE, self.t + "/a.AppImage", "A", 8))
        os.unlink(self.t + "/a.AppImage")
        with mock.patch.object(backups, "devolver_sobras", side_effect=OSError("disco cheio")):
            self.assertRaisesRegex(f.Falha, "voltou, mas as configurações", backups.restaurar, b)
        self.assertEqual([x.pasta for x in backups.listar()], [b.pasta])

    def test_segunda_tentativa_devolve_o_que_faltou(self):
        cfg = self.t + "/.config/a"
        gravar(self.t + "/a.AppImage", "programa")
        gravar(cfg + "/c", "minhas")
        b = backups.criar(f.App(f.APPIMAGE, self.t + "/a.AppImage", "A", 8), sobras=[sobras.Sobra(sobras.CONFIGURACOES, cfg, 6)])
        os.unlink(self.t + "/a.AppImage")
        shutil.rmtree(cfg)
        with mock.patch.object(backups, "devolver_sobras", side_effect=OSError("disco cheio")):
            self.assertRaises(f.Falha, backups.restaurar, b)
        backups.restaurar(b)
        with open(cfg + "/c") as arq:
            self.assertEqual(arq.read(), "minhas")
        self.assertEqual(backups.listar(), [])

    def test_flatpak_devolve_dados_sem_perder_os_novos(self):
        dados = self.t + "/.var/app/org.x.Y"
        gravar(dados + "/config/a", "antigo")
        gravar(dados + "/cache/b", "x")
        app = f.App(f.FLATPAK, "org.x.Y", "Y", escopo="user")
        with mock.patch.object(backups, "rodar", side_effect=[resposta(saida="app/org.x.Y/x86_64/stable\n"), resposta(saida="flathub\n"),
                                                               resposta(saida="flathub\thttps://dl.flathub.org/repo/\n")]):
            b = backups.criar(app, apagar_dados=True)
        gravar(dados + "/config/a", "novo")
        with mock.patch.object(backups, "rodar", return_value=resposta()) as rodar, \
                mock.patch.object(f, "ainda_instalado", side_effect=[False, True]):
            backups.restaurar(b)
        self.assertEqual(rodar.call_args[0][0][-2:], ["flathub", "app/org.x.Y/x86_64/stable"])
        with open(dados + "/config/a") as arq:
            self.assertEqual(arq.read(), "antigo")
        self.assertFalse(os.path.exists(dados + "/cache"))
        self.assertEqual(len(os.listdir(self.t + "/.var/app")), 2)

    def test_sem_copia_nao_sobra_pasta(self):
        with mock.patch.object(backups, "rodar", side_effect=[resposta(saida="avulso\t1.0\tall\n"), resposta(100)]), \
                mock.patch.object(backups.shutil, "which", return_value=None):
            self.assertRaisesRegex(f.Falha, "avulso", backups.criar, f.App(f.DEB, "avulso", "Avulso"))
        self.assertEqual(os.listdir(backups.raiz()), [])

    def test_recusa_backup_alterado(self):
        gravar(self.t + "/a.AppImage", "programa")
        b = backups.criar(f.App(f.APPIMAGE, self.t + "/a.AppImage", "A", 8))
        os.unlink(self.t + "/a.AppImage")
        gravar(b.pasta + "/0-a.AppImage", "outro")
        self.assertRaisesRegex(f.Falha, "alterado", backups.restaurar, b)

    def test_rpm_cache_e_reinstalacao(self):
        cache = self.t + "/cache/updates/packages"
        out = self.t + "/out"
        os.makedirs(out, exist_ok=True)
        gravar(cache + "/vlc-3.0.21-1.fc45.x86_64.rpm", "rpm")
        app = f.App(f.RPM, "vlc", "VLC")
        with mock.patch.object(backups, "rodar", return_value=resposta(saida="vlc\t0\t3.0.21\t1.fc45\tx86_64\n")) as q:
            dados = backups.criar_rpm(app, [], out, cache=self.t + "/cache")
        self.assertIn("--", q.call_args[0][0])
        self.assertEqual(dados, {"versao": "3.0.21-1.fc45"})
        self.assertTrue(os.path.isfile(out + "/vlc-3.0.21-1.fc45.x86_64.rpm"))
        with mock.patch.object(backups, "rodar", return_value=resposta(saida="vlc\t2\t3.0.21\t1.fc45\tx86_64\n")):
            self.assertEqual(backups.criar_rpm(app, [], out, cache=self.t + "/cache"), {"versao": "2:3.0.21-1.fc45"})
        self.assertRaises(f.Falha, backups.criar_rpm, f.App(f.RPM, "--eval=1", "Bad"), [], out, self.t + "/cache")
        with mock.patch.object(backups, "rodar", side_effect=[resposta(saida="avulso\t0\t1.0\t1.fc45\tnoarch\n"), resposta(1)]):
            self.assertRaisesRegex(f.Falha, "avulso", backups.criar_rpm, f.App(f.RPM, "avulso", "Avulso"), [], self.t, self.t + "/nada")
        # Falha com arquivo parcial (.part) precisa ser rejeitada e limpa.
        parcial_dir = self.t + "/parcial"
        os.makedirs(parcial_dir, exist_ok=True)
        def fake_dl(args, tempo=None):
            if args[0] == "dnf5":
                gravar(parcial_dir + "/avulso-1.0-1.fc45.noarch.rpm.part", "meio")
                return resposta(1, erro="rede caiu")
            return resposta(saida="avulso\t0\t1.0\t1.fc45\tnoarch\n")
        with mock.patch.object(backups, "rodar", side_effect=fake_dl):
            self.assertRaises(f.Falha, backups.criar_rpm, f.App(f.RPM, "avulso", "Avulso"), [], parcial_dir, self.t + "/nada")
        self.assertEqual(os.listdir(parcial_dir), [])
        # Symlink no cache não pode ser copiado.
        sym_dir = self.t + "/sym_out"
        os.makedirs(sym_dir, exist_ok=True)
        alvo_sec = self.t + "/segredo"
        gravar(alvo_sec, "SECRET")
        os.symlink(alvo_sec, cache + "/sym-1.0-1.fc45.x86_64.rpm")
        with mock.patch.object(backups, "rodar", side_effect=[resposta(saida="sym\t0\t1.0\t1.fc45\tx86_64\n"), resposta(1)]):
            self.assertRaises(f.Falha, backups.criar_rpm, f.App(f.RPM, "sym", "Sym"), [], sym_dir, self.t + "/cache")
        self.assertEqual(os.listdir(sym_dir), [])
        b_vazio = backups.Backup(self.t, app, 0, "3.0.21-1.fc45", 0, {"versao": "3.0.21-1.fc45", "somas": {}})
        self.assertRaisesRegex(f.Falha, "nenhum pacote", backups.reinstalar, b_vazio, ("pkexec",))
        b = backups.Backup(self.t, app, 0, "3.0.21-1.fc45", 3, {"versao": "3.0.21-1.fc45", "somas": {"vlc-3.0.21-1.fc45.x86_64.rpm": ""}})
        with mock.patch.object(backups, "rodar", return_value=resposta()) as rodar, \
                mock.patch.object(f, "ainda_instalado", return_value=True):
            backups.reinstalar(b, ("pkexec",))
        self.assertIn("dnf5 install -y", rodar.call_args[0][0][3])


class Sobras(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        m = mock.patch.dict(os.environ, {**ambiente, "HOME": self.t}, clear=True)
        m.start()
        self.addCleanup(m.stop)

    def test_so_nome_identico(self):
        for c in (".config/Code/a", ".config/opencode/a", ".config/code-oss/a", ".cache/code/a", ".vscode/a", ".local/share/barcode/a",
                  ".config/user/a"):
            gravar(f"{self.t}/{c}", "x")
        code = f.App(f.DEB, "code", "VS Code", nomes=["code", "code", "Code", "user"])
        self.assertEqual([os.path.relpath(s.caminho, self.t) for s in sobras.procurar(code)], [".config/Code", ".vscode", ".cache/code"])
        outro = f.App(f.LOCAL, "/x", "Outro", nomes=["code"])
        self.assertEqual(sobras.procurar(code, [code, outro]), [])
        config.proteger(self.t + "/.config/Code")
        self.assertEqual([s.tipo for s in sobras.procurar(code)], ["Dados", "Cache"])

    def test_programa_local_vai_e_volta_com_as_sobras(self):
        gravar(self.t + "/.local/bin/rotulo", "programa")
        gravar(self.t + "/.local/share/icons/hicolor/scalable/apps/local.rotulo.Rotulo.svg", "x")
        gravar(self.t + "/.local/share/applications/local.rotulo.Rotulo.desktop",
               f'[Desktop Entry]\nType=Application\nName=Rótulo\nExec="{self.t}/.local/bin/rotulo" %F\nIcon=local.rotulo.Rotulo\n')
        gravar(self.t + "/Projeto/p.py", "meu")
        gravar(self.t + "/.local/share/applications/p.desktop",
               f"[Desktop Entry]\nType=Application\nName=P\nExec=python3 {self.t}/Projeto/p.py\n")
        gravar(self.t + "/.config/rotulo/conf", "minhas")
        gravar(self.t + "/.cache/rotulo/c", "x")
        gravar(self.t + "/.config/systemd/user/vigia.service", f"[Service]\nExecStart={self.t}/.local/bin/rotulo --vigia\n")
        apps = {a.nome: a for a in f.listar_local()}
        self.assertEqual(apps["P"].atalhos, [])  # projeto da pessoa: só o atalho sai
        app = apps["Rótulo"]
        self.assertEqual(len(app.atalhos), 2)
        restos = sobras.procurar(app, list(apps.values()))
        self.assertEqual([s.tipo for s in restos], ["Configurações", "Cache", "Serviço"])

        def falso(args, **_):
            if args[:2] == ["gio", "trash"]:
                for c in args[3:]:
                    limpeza.apagar(c)
            return resposta()
        with mock.patch.object(f, "rodar", falso), mock.patch.object(sobras, "rodar", falso), mock.patch.object(backups, "rodar", falso):
            b = backups.criar(app, sobras=restos)
            f.remover(app)
            self.assertEqual(sobras.remover(restos), [])
            self.assertFalse(os.path.exists(self.t + "/.config/rotulo"))
            backups.restaurar(b)
        with open(self.t + "/.config/rotulo/conf") as arq:
            self.assertEqual(arq.read(), "minhas")
        for c in (".local/bin/rotulo", ".config/systemd/user/vigia.service", "Projeto/p.py"):
            self.assertTrue(os.path.exists(f"{self.t}/{c}"), c)
        self.assertFalse(os.path.exists(self.t + "/.cache/rotulo"))


class Instalador(unittest.TestCase):
    """Instalar de verdade é testado no GitHub, em cada sistema, por ferramentas/testar-instalador.py."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.t = os.path.realpath(pasta.name)
        limpo = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        for troca in (mock.patch.dict(os.environ, {**limpo, "HOME": self.t}, clear=True), mock.patch.object(instalador, "do_sistema", return_value=f.DEB)):
            troca.start()
            self.addCleanup(troca.stop)

    def arq(self, nome, conteudo):
        gravar(f"{self.t}/{nome}", conteudo)
        return f"{self.t}/{nome}"

    def test_reconhece_pelo_conteudo(self):
        deb, elf = b"!<arch>\ndebian-binary   ", b"\x7fELF\2\1\1\0AI\2" + b"\0" * 5 + b"\2\0\x3e\0"
        for nome, conteudo, certo in (("a.deb", deb, f.DEB), ("foto.jpg", deb, f.DEB), ("a.rpm", b"\xed\xab\xee\xdb", f.RPM), ("x", elf, f.APPIMAGE),
                                      ("a.deb", b"MZ\x90", instalador.WINDOWS), ("a.run", b"\x7fELF", instalador.ROTEIRO), ("a.txt", b"#!/bin/sh", instalador.ROTEIRO),
                                      ("a-1-1-any.pkg.tar.zst", b"\x28\xb5\x2f\xfd", f.PACMAN), ("a.pkg.tar.zst", b"nada", instalador.OUTRO), ("a.zip", b"PK\3\4", instalador.COMPACTADO),
                                      ("a.flatpakref", b"[Flatpak Ref]\nName=a.b.c", f.FLATPAK), ("a.deb", b"<html>", instalador.OUTRO), ("a.snap", b"hsqs", f.SNAP)):
            self.assertEqual(instalador.identificar(self.arq(nome, conteudo)), certo, nome)
        self.assertEqual(instalador.maquina_do_elf(self.arq("x", elf)), "x86_64")

    def test_de_outro_sistema_nao_instala(self):
        a = instalador.olhar(self.arq("a.rpm", b"\xed\xab\xee\xdb"))
        self.assertIn("Fedora", a.impede)
        with mock.patch.object(instalador, "rodar") as r:
            self.assertRaisesRegex(f.Falha, "Fedora", instalador.instalar, a, instalador.simular(a))
        r.assert_not_called()
        self.assertFalse(instalador.mesma_maquina("arm64", "x86_64"))
        self.assertTrue(instalador.mesma_maquina("amd64", "x86_64") and instalador.mesma_maquina("all", "x86_64"))

    def test_zip_escolhe_o_melhor_e_nao_escapa_da_pasta(self):
        with zipfile.ZipFile(self.t + "/p.zip", "w") as z:
            z.writestr("x/a.pkg.tar.zst", b"1")
            z.writestr("B.AppImage", b"22")
            z.writestr("../../../fora/c.deb", b"!<arch>\ndebian-binary   ")
            z.writestr("__MACOSX/._c.deb", b"3")
        dentro, _ = instalador.olhar_dentro(self.t + "/p.zip")
        self.assertEqual([(d.nome, d.serve) for d in dentro], [("../../../fora/c.deb", True), ("B.AppImage", True), ("x/a.pkg.tar.zst", False)])
        with mock.patch.object(instalador, "olhar", side_effect=lambda c, **_: c):
            c = instalador.tirar_de_dentro(self.t + "/p.zip", dentro[0])
        self.assertTrue(c.startswith(self.t + "/.cache/faxina/instalar-") and c.endswith("/c.deb"), c)
        dentro[1].tamanho = 1  # diz que é menor do que é
        self.assertRaisesRegex(f.Falha, "defeito", instalador.tirar_de_dentro, self.t + "/p.zip", dentro[1])

    def test_explica_o_que_nao_e_instalador(self):
        for nomes, certo in ((["p/configure", "p/a.c"], instalador.CODIGO), (["setup.exe"], instalador.WINDOWS), (["app/bin/app", "app/lib/x.so"], instalador.PRONTO), (["foto.jpg"], instalador.OUTRO)):
            with zipfile.ZipFile(self.t + "/p.zip", "w") as z:
                for n in nomes:
                    z.writestr(n, "x")
            self.assertEqual(instalador.olhar_dentro(self.t + "/p.zip"), ([], certo))
        self.assertEqual(instalador.olhar_dentro(self.arq("ruim.zip", b"PK\3\4lixo")), ([], instalador.FECHADO))

    def test_le_as_simulacoes(self):
        self.assertEqual(instalador.interpretar_apt("Inst libum (1.0 Ubuntu)\nInst libtres [1.0] (2.0 Ubuntu)\nRemv antigo [1.0]\nInst ola (2.0 local)\nConf ola (2.0)\n"),
                         (["libum", "ola"], ["libtres"], ["antigo"]))
        dnf = ("Package  Arch  Version  Repository  Size\nInstalling:\n ola  noarch  2.0-1  @commandline  1 KiB\nInstalling dependencies:\n libum  x86_64  1-1  fedora  1 KiB\n"
               "Upgrading:\n libtres  x86_64  2-1  updates  1 KiB\n   replacing libtres  x86_64  1-1  fedora  1 KiB\nRemoving:\n antigo  x86_64  1-1  fedora  1 KiB\n\nTransaction Summary:\n Installing: 2 packages\n")
        self.assertEqual(instalador.interpretar_dnf(dnf), (["ola", "libum"], ["libtres"], ["antigo"]))

    def pronto(self, **mais):
        c = self.arq("a.deb", b"!<arch>\ndebian-binary   ")
        return instalador.Arquivo(c, f.DEB, "Olá", pacote="ola", versao="2.0", soma=instalador.somar(c), **mais)

    def test_bloqueia_o_que_quebraria(self):
        a = self.pronto()
        for saida, frase in (("Inst ola (2.0 x)\nRemv gnome-shell [1]\n", "essenciais"), ("", "não aceitou")):
            with mock.patch.object(instalador, "versao_instalada", return_value=""), mock.patch.object(instalador, "rodar", return_value=resposta(saida=saida)):
                self.assertIn(frase, instalador.simular(a).bloqueio)
        with mock.patch.object(instalador, "versao_instalada", return_value="3.0"), mock.patch.object(instalador, "comparar", return_value=-1):
            self.assertIn("mais nova", instalador.simular(a).bloqueio)
        with mock.patch.object(instalador, "versao_instalada", return_value="2.0"):
            self.assertIn("mesma versão", instalador.simular(a).bloqueio)
        self.assertIn("peças que o seu sistema não tem", instalador.motivo_da_falha("The following packages have unmet dependencies:", resposta(1)))

    def test_so_instala_o_que_a_pessoa_viu(self):
        a, visto = self.pronto(), instalador.Plano(["ola"])
        with mock.patch.object(instalador, "simular", return_value=instalador.Plano(["ola"], saem=["vlc"])), mock.patch.object(instalador, "rodar") as r:
            self.assertRaisesRegex(f.Falha, "mudou desde", instalador.instalar, a, visto)
        r.assert_not_called()
        with mock.patch.object(instalador, "simular", return_value=visto), mock.patch.object(instalador, "rodar", return_value=resposta(126)) as r:
            self.assertRaises(f.Cancelado, instalador.instalar, a, visto)
        self.assertIn("--no-remove", r.call_args[0][0][3])
        self.assertEqual(r.call_args[0][0][-2:], [a.caminho, a.soma])
        gravar(a.caminho, b"!<arch>\ndebian-binary   outro")
        self.assertRaisesRegex(f.Falha, "mudou depois que você conferiu", instalador.instalar, a, visto)

    def test_appimage_vai_para_o_lugar_e_para_o_menu(self):
        """Um programa de mentira que sabe extrair, como os de verdade."""
        origem = self.arq("Downloads/Meu $App (1).AppImage", b"x")
        a = instalador.Arquivo(origem, f.APPIMAGE, "Meu App", soma=instalador.somar(origem), tamanho=1)

        def extrair(comando, tempo=0, pasta=None, **_):
            raiz = pasta + "/squashfs-root/"
            gravar(raiz + "meu.desktop", "[Desktop Entry]\nType=Application\nName=Meu Programa\nExec=meu --x %F\nIcon=meu\nCategories=Audio;\n")
            gravar(raiz + "meu.svg", "<svg/>")
            return resposta()
        with mock.patch.object(instalador, "rodar", side_effect=extrair), mock.patch.object(f, "e_appimage", return_value=True):
            plano = instalador.simular(a)
            app = instalador.instalar(a, plano)
            self.assertFalse(os.path.exists(origem))
            self.assertEqual((app.nome, app.id), ("Meu Programa", self.t + "/AppImages/Meu _App (1).AppImage"))
            self.assertTrue(os.access(app.id, os.X_OK))
            self.assertEqual(len(app.atalhos), 2)  # o atalho e o ícone, para os dois saírem juntos
            d = f.ler_desktop(app.atalhos[0])
            self.assertEqual(shlex.split(d["Exec"])[0], app.id)
            self.assertTrue(d["Exec"].endswith(" %U") and "--x" not in d["Exec"])
            igual = instalador.Arquivo(self.arq("Downloads/Meu $App (1).AppImage", b"x"), f.APPIMAGE, "Meu App", soma=a.soma)
            self.assertIn("igualzinho", instalador.simular(igual).bloqueio)

    def test_oferece_o_flatpak(self):
        c = self.arq("a.flatpakref", "[Flatpak Ref]\nName=com.github.johnfactotum.Foliate\nTitle=com.github.johnfactotum.Foliate from flathub\n")
        with mock.patch.object(instalador.shutil, "which", return_value=None):
            a = instalador.olhar(c)
            self.assertTrue(a.impede and instalador.falta_apoio(a))
            self.assertNotIn("Flatpak", instalador.procure_por())
            with mock.patch.object(instalador, "rodar", return_value=resposta(126)):
                self.assertRaises(f.Cancelado, instalador.por_apoio, f.FLATPAK)
            with mock.patch.object(instalador, "do_sistema", return_value=f.PACMAN), \
                    mock.patch.object(instalador, "rodar", return_value=resposta(1, erro="error: failed retrieving file 'x' : The requested URL returned error: 404")):
                self.assertRaisesRegex(f.Falha, "tela Atualizações", instalador.por_apoio, f.FLATPAK)
        self.assertNotIn("-Sy", instalador.APOIO[f.FLATPAK][2][f.PACMAN])
        with mock.patch.object(instalador.shutil, "which", return_value="/usr/bin/flatpak"):
            a = instalador.olhar(c)
            self.assertFalse(a.impede or instalador.falta_apoio(a))
            self.assertEqual((a.pacote, a.nome), ("com.github.johnfactotum.Foliate", "Foliate"))

    def test_snap(self):
        c = self.arq("nano.snap", b"hsqs")
        with mock.patch.object(instalador.shutil, "which", return_value=None):
            self.assertTrue(instalador.falta_apoio(instalador.olhar(c)))
            with mock.patch.object(instalador, "do_sistema", return_value=f.PACMAN):
                a = instalador.olhar(c)
                self.assertIn("Arch", a.impede)
                self.assertFalse(instalador.falta_apoio(a))
            with mock.patch.object(instalador, "BLOQUEIO_DO_MINT", c), mock.patch.object(instalador, "rodar") as r:  # existe: é o Mint
                self.assertIn("Mint bloqueia", instalador.olhar(c).impede)
                self.assertRaisesRegex(f.Falha, "Mint", instalador.por_apoio, f.SNAP)
            r.assert_not_called()
        info = 'path:       "x"\nname:       nano\nsummary:    Small, friendly text editor\nversion:    9.4 classic\nnotes:\n  private:     false\n  confinement: classic\n'
        with mock.patch.object(instalador.shutil, "which", return_value="/usr/bin/snap"), mock.patch.object(instalador, "rodar", return_value=resposta(saida=info)):
            a = instalador.olhar(c)
        self.assertEqual((a.nome, a.versao, a.descricao, a.solto), ("nano", "9.4", "Small, friendly text editor", True))
        self.assertIn("--dangerous --classic", instalador.INSTALAR_SOLTO)
        self.assertNotIn("--classic", instalador.INSTALAR[f.SNAP])

    def test_downloads(self):
        os.makedirs(self.t + "/Downloads")
        self.arq("Downloads/a.rpm", b"\xed\xab\xee\xdb")
        self.arq("Downloads/b.deb", b"!<arch>\ndebian-binary   ")
        self.arq("Downloads/pagina.deb", b"<html>")
        self.arq("Downloads/foto.jpg", b"x")
        with mock.patch.object(espaco, "pacote_instalado", return_value=False):
            self.assertEqual({os.path.basename(c): e for c, _, e in instalador.em_downloads()}, {"a.rpm": instalador.POR_QUE, "b.deb": instalador.VER})


class Arch(unittest.TestCase):
    """O pacman de verdade é testado no GitHub, em ferramentas/testar-arch.py."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.t = pasta.name
        for troca in (mock.patch.object(f, "base_arch", return_value=True), mock.patch.object(arch, "banco_do_pacman", return_value=self.t),
                      mock.patch.object(arch, "metodos_de_limpeza", return_value={"KeepInstalled"})):
            troca.start()
            self.addCleanup(troca.stop)
        os.makedirs(self.t + "/pkg")

    def pacote(self, nome, versao="1.0-1", tamanho=1000, motivo=0, pede=()):
        gravar(f"{self.t}/local/{nome}-{versao}/desc", f"%NAME%\n{nome}\n\n%VERSION%\n{versao}\n\n%ARCH%\nx86_64\n\n%INSTALLDATE%\n1700000000\n\n%SIZE%\n{tamanho}\n\n"
               + ("%REASON%\n1\n\n" if motivo else "") + ("%DEPENDS%\n" + "\n".join(pede) + "\n\n" if pede else ""))

    def test_familias_nao_se_misturam(self):
        with mock.patch.object(f.shutil, "which", return_value="/usr/bin/x"):
            self.assertFalse(f.base_debian())  # dá para instalar o apt no Arch
            self.assertFalse(f.base_fedora())
            self.assertTrue(f.suportado())

    def test_le_o_registro(self):
        self.pacote("vlc", "3:3.0.21-9", 5000, 1, ("glibc>=2.40", "a52dec"))
        p = arch.instalados()["vlc"]
        self.assertEqual((p.versao, p.tamanho, p.quando, p.automatico, p.pede), ("3:3.0.21-9", 5000, 1700000000.0, True, ["glibc", "a52dec"]))
        self.assertEqual(arch.nome_do_arquivo(p), "vlc-3:3.0.21-9-x86_64")
        self.assertEqual(arch.partes_do_arquivo("/x/vlc-plugin-a-3:3.0.21-9-x86_64.pkg.tar.zst"), ("vlc-plugin-a", "3:3.0.21-9"))
        self.assertIsNone(arch.partes_do_arquivo("/x/foto.zip"))

    def test_lista_com_aur(self):
        self.pacote("vlc")
        self.pacote("spotify")
        self.pacote("glibc")
        for n in ("vlc", "spotify", "glibc"):
            gravar(f"{self.t}/apps/{n}.desktop", f"[Desktop Entry]\nType=Application\nName={n.title()}\nExec={n}\n")
        donos = "".join(f"{self.t}/apps/{n}.desktop is owned by {n} 1.0-1\n" for n in ("vlc", "spotify", "glibc"))
        with mock.patch.object(f, "rodar", side_effect=lambda c, **_: resposta(saida=donos if "-Qo" in c else "spotify\n")):
            apps = {a.id: a for a in arch.listar(self.t + "/apps")}
        self.assertEqual({k: a.escopo for k, a in apps.items()}, {"vlc": "", "spotify": "aur"})
        self.assertEqual(apps["vlc"].instalado_em, 1700000000.0)

    def test_prever_protege_e_nao_deixa_orfaos(self):
        self.pacote("kcalc", motivo=1)
        self.pacote("okular", motivo=1)
        self.pacote("ark")
        self.pacote("kde-graphics-meta", tamanho=0, pede=("kcalc", "okular", "ark"))
        app = f.App(f.PACMAN, "kcalc", "KCalc")
        with mock.patch.object(f, "rodar", return_value=resposta(saida="kde-graphics-meta\nkcalc\n")) as r:
            p = f.prever(app)
        self.assertNotIn("-Rcs", r.call_args[0][0])  # com o s, tirar uma calculadora levaria a área de trabalho
        self.assertEqual((p.outros, p.manter, p.bloqueio), (["kde-graphics-meta"], ["okular"], ""))
        c = f.comando(app, manter=p.manter)
        self.assertEqual(c[:3] + c[4:], ["pkexec", "/bin/sh", "-c", "faxina", "kcalc", "okular"])
        self.pacote("plasma-desktop")
        with mock.patch.object(f, "rodar", return_value=resposta(saida="plasma-desktop\nkcalc\n")):
            self.assertIn("essenciais", f.prever(app).bloqueio)
        with mock.patch.object(f, "rodar", return_value=resposta(1, erro="error: target not found: kcalc\n")):
            self.assertIn("não conseguiu", f.prever(app).bloqueio)
        self.assertIn("já não está", f.prever(f.App(f.PACMAN, "nada", "Nada")).bloqueio)

    def test_explica_as_ferramentas_do_xfce(self):
        for pacote, frase in (("xfce4-notifyd", "avisos"), ("xfce4-screensaver", "bloquear"), ("nm-connection-editor", "rede")):
            self.assertIn(frase, " ".join(f.consequencias(f.App(f.PACMAN, pacote, pacote))))
        self.assertEqual(f.consequencias(f.App(f.PACMAN, "mousepad", "Mousepad")), [])

    def test_sobras_e_pacotes_velhos(self):
        self.pacote("solto", "2.0-1", 3000, 1)
        self.pacote("linux", "6.1-1", 3000, 1)
        self.pacote("com-icone", motivo=1)

        def sobrou(orfaos, saem):
            def rodar(c, **_):
                if "-Rs" in c:
                    self.assertNotIn("com-icone", c)
                return resposta(saida="com-icone\n" if "-Qoq" in c else orfaos if "-Qdtq" in c else saem)
            with mock.patch.object(f, "rodar", side_effect=rodar), mock.patch.object(arch.glob, "glob", side_effect=lambda p, g=arch.glob.glob: ["/x.desktop"] if p.startswith("/usr") else g(p)):
                return limpeza.sobras()
        self.assertEqual(sobrou("solto\ncom-icone\n", "solto\n"), {"solto": ("2.0-1", 3000)})
        self.assertEqual(sobrou("com-icone\n", ""), {})
        self.assertEqual(sobrou("solto\n", "solto\nlinux\n"), {})
        for n in ("solto-2.0-1-x86_64.pkg.tar.zst", "solto-1.0-1-x86_64.pkg.tar.zst", "solto-1.0-1-x86_64.pkg.tar.zst.sig"):
            gravar(f"{self.t}/pkg/{n}", "x")
        with mock.patch.object(f, "rodar", return_value=resposta(saida=self.t + "/pkg")):
            self.assertEqual([(i.nome, i.detalhe) for i in limpeza.itens("pacotes")], [("solto", "Versão 1.0-1")])
        c = limpeza.comando_raiz({"pacotes", "sobras"})[3]
        self.assertIn("pacman -Sc --noconfirm", c)
        self.assertNotIn("apt-get", c)

    def test_cache_do_pacman_em_varias_pastas(self):
        self.pacote("solto", "2.0-1", 3000)
        outra = self.t + "/disco[2]"
        velho = "/solto-1.0-1-x86_64.pkg.tar.zst"
        atual = "/solto-2.0-1-x86_64.pkg.tar.zst"
        gravar(self.t + "/pkg" + velho, "x")
        gravar(outra + velho, "x")
        gravar(outra + atual, "x")
        conf = f"{self.t}/pkg/\n{outra}/\n{outra}\n"
        with mock.patch.object(f, "rodar", return_value=resposta(saida=conf)):
            self.assertCountEqual(arch.baixados_velhos(), [self.t + "/pkg" + velho, outra + velho])
            os.mkdir(self.t + "/copia")
            with mock.patch.object(arch, "baixar", side_effect=AssertionError):
                arch.guardar(f.App(f.PACMAN, "solto", "Solto"), [], self.t + "/copia")
            self.assertTrue(os.path.isfile(self.t + "/copia" + atual))

    def test_banco_fora_do_padrao(self):
        self.pacote("editor")
        with mock.patch.object(arch, "banco_do_pacman", return_value=""):
            self.assertEqual(arch.instalados(), {})
        with mock.patch.object(arch, "banco_do_pacman", return_value=self.t + "/[banco]"):
            os.mkdir(self.t + "/[banco]")
            os.rename(self.t + "/local", self.t + "/[banco]/local")
            self.assertIn("editor", arch.instalados())

    def test_metodos_de_limpeza(self):
        self.pacote("editor")
        pasta = self.t + "/pkg"
        for v in ("0.5", "1.0", "2.0"):
            gravar(f"{pasta}/editor-{v}-1-x86_64.pkg.tar.zst", "x")
        with mock.patch.object(arch, "pastas_do_pacman", return_value=[pasta]):
            arch.metodos_de_limpeza.return_value = {"KeepCurrent"}
            self.assertEqual(arch.baixados_velhos(), [])
            arch.metodos_de_limpeza.return_value.add("KeepInstalled")
            with mock.patch.object(f, "rodar", return_value=resposta(saida="extra editor 2.0-1 [installed: 1.0-1]")):
                self.assertEqual(arch.baixados_velhos(), [pasta + "/editor-0.5-1-x86_64.pkg.tar.zst"])
            with mock.patch.object(f, "rodar", return_value=resposta(1)):
                self.assertEqual(arch.baixados_velhos(), [])

    def test_cache_da_aur_fica_para_o_backup(self):
        self.pacote("editor")
        with mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=self.t + "/cache"):
            pacote = self.t + "/cache/paru/clone/editor/editor-1.0-1-x86_64.pkg.tar.zst"
            gravar(pacote, "x")
            gravar(self.t + "/cache/outro/dado", "ok")
            self.assertEqual(arch.achar_guardado(arch.instalados()["editor"], []), pacote)
            self.assertEqual([i.nome for i in limpeza.itens("cache")], ["outro"])

    def test_cache_mudou_ou_nao_deu_para_conferir(self):
        self.pacote("editor")
        pasta = self.t + "/pkg"
        gravar(pasta + "/solto-1.0-1-any.pkg.tar.zst", "x")
        with mock.patch.object(f, "rodar", return_value=resposta(saida=pasta)):
            vistos = limpeza.itens("pacotes")
        self.assertEqual(len(vistos), 1)
        gravar(pasta + "/outro-1.0-1-any.pkg.tar.zst", "x")
        for r in (resposta(saida=pasta), resposta(1), resposta(saida=pasta + "\n" + self.t + "/ausente")):
            with mock.patch.object(f, "rodar", return_value=r), mock.patch.object(limpeza, "rodar") as executar:
                self.assertRaises(limpeza.NadaApagado, limpeza.limpar, {"pacotes": vistos})
                executar.assert_not_called()

    def test_backup_acha_o_do_yay_e_recusa_sem_copia(self):
        self.pacote("spotify")
        app = f.App(f.PACMAN, "spotify", "Spotify", escopo="aur")
        os.makedirs(self.t + "/copia")
        with mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=""), mock.patch.object(arch, "baixar", side_effect=OSError), \
                mock.patch.object(arch, "pastas_do_pacman", return_value=[]):
            self.assertRaisesRegex(f.Falha, "Não achei uma cópia de: spotify", arch.guardar, app, [], self.t + "/copia")
            self.assertEqual(os.listdir(self.t + "/copia"), [])
            gravar(self.t + "/.cache/yay/spotify/spotify-1.0-1-x86_64.pkg.tar.zst", "x")
            self.assertEqual(arch.guardar(app, [], self.t + "/copia"), {"versao": "1.0-1", "automaticos": []})
        self.assertEqual(os.listdir(self.t + "/copia"), ["spotify-1.0-1-x86_64.pkg.tar.zst"])

    def test_atualiza_tudo_ou_nada(self):
        self.assertEqual(arch.interpretar_novidades("linux 6.1-1 -> 6.2-1\n:: aviso\n", "linux\t900\n"), [("linux", "6.1-1", "6.2-1", 900)])
        self.assertIn("pacman -Su --noconfirm", atualizacoes.comando({f.PACMAN})[3])
        with mock.patch.object(atualizacoes.shutil, "which", return_value="/usr/bin/checkupdates"), mock.patch.object(atualizacoes, "rodar") as r:
            atualizacoes.buscar_de_novo()
        r.assert_not_called()  # baixar a lista sem atualizar em seguida quebra o Arch
        itens = [atualizacoes.Atualizacao(f.PACMAN, n, n.title(), "1", "2") for n in ("vlc", "gimp")]
        a = atualizacoes.Andamento(itens)
        vistos = []
        for linha in ("faxina:baixar", " vlc-3:3.0-1-x86_64 downloading...", " gimp-3.0-1-any downloading...", "upgrading vlc...", "(2/2) upgrading gimp..."):
            self.assertTrue(a.ler(linha), linha)
            vistos.append((a.frase, a.fracao))
        self.assertEqual([x for x, _ in vistos], ["Preparando", "Baixando 1 de 2", "Baixando 2 de 2", "Instalando Vlc", "Instalando Gimp"])
        self.assertEqual(vistos, sorted(vistos, key=lambda v: v[1]))

    def test_erros_em_portugues(self):
        for erro, frase in (("error: failed to init transaction (unable to lock database)", "Outro programa"),
                            ("error: foo: signature from \"X\" is unknown trust", "chaves"),
                            ("foo: /usr/bin/x exists in filesystem", "archlinux.org"),
                            (":: installing icu (76-1) breaks dependency 'libicu.so=75-64' required by foo", "AUR"),
                            ("error: failed retrieving file 'core.db' from x", "internet")):
            self.assertIn(frase, f.resumo_erro(resposta(1, erro=erro)))

    def test_hora_da_busca_e_a_de_agora(self):
        gravar(self.t + "/sync/core.db", "x")
        os.utime(self.t + "/sync/core.db", (1000, 1000))  # a data do servidor
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=self.t + "/cache"), mock.patch.object(arch.shutil, "which", return_value="/usr/bin/checkupdates"), \
                mock.patch.object(f, "rodar", return_value=resposta(2)):
            self.assertEqual(arch.ultima_busca(), 1000)
            self.assertEqual(arch.novidades(), [])
            self.assertLess(abs(time.time() - arch.ultima_busca()), 5)

    def test_pecas_do_xfce(self):
        gravar(self.t + "/auto/xfsettingsd.desktop", "[Desktop Entry]\nType=Application\nName=Daemon de configurações\nExec=x\n")
        gravar(self.t + "/auto/notas.desktop", "[Desktop Entry]\nType=Application\nName=Notas\nExec=x\n")
        self.assertEqual([(i.nome, bool(i.perde)) for i in inicio.listar(self.t + "/nada", self.t + "/auto")], [("Aparência e teclado", True), ("Notas", False)])
        for nome in ("wrapper-2.0", "nm-applet", "glycin-image-rs", "gpg-agent"):
            self.assertTrue(processos.protegido(nome), nome)

    def test_reiniciar_depois_do_kernel(self):
        os.makedirs(self.t + "/modulos/9.9.9-arch1-1")
        self.assertTrue(arch.falta_reiniciar(self.t + "/modulos"))
        os.makedirs(f"{self.t}/modulos/{os.uname().release}")
        self.assertFalse(arch.falta_reiniciar(self.t + "/modulos"))
        self.assertFalse(arch.falta_reiniciar(self.t + "/nada"))

    def test_repositorios(self):
        conf = ("[options]\nHoldPkg = pacman\n#[repo-name]\n#Server = ServerName\n#Include = IncludePath\n\n"
                "#[core-testing]\n#Include = /etc/pacman.d/mirrorlist\n\n[core]\nInclude = /etc/pacman.d/mirrorlist\n\n"
                "[chaotic-aur]\n# comentário\nSigLevel = Never\nServer = https://cdn.exemplo.com/$arch\n\n#[custom]\n#Server = file:///home/x\n")
        gravar(self.t + "/pacman.conf", conf)
        with mock.patch.object(arch, "CONFIGURACAO", self.t + "/pacman.conf"):
            lidos = {r.nome: r for r in repositorios.listar()}
            self.assertEqual({k: (r.ativo, r.oficial) for k, r in lidos.items()}, {"core": (True, True), "core-testing": (False, True), "chaotic-aur": (True, False)})
            desligado = repositorios.novo_texto(lidos["chaotic-aur"], False)
            self.assertIn("#[chaotic-aur]\n# comentário\n#SigLevel = Never\n#Server = https://cdn", desligado)
            self.assertIn("\n[core]\nInclude", desligado)
            gravar(self.t + "/pacman.conf", desligado)
            de_fora = next(r for r in repositorios.listar() if r.nome == "chaotic-aur")
            self.assertFalse(de_fora.ativo)
            self.assertEqual(repositorios.novo_texto(de_fora, True), conf)
            self.assertEqual([(r.nome, r.oficial) for r in repositorios.listar_agrupado()], [("chaotic-aur", False), ("Arch Linux", True)])

    def test_o_proprio_faxina(self):
        with mock.patch.object(novaversao, "RAIZ", "/usr/share/faxina"), mock.patch.object(novaversao.appimage, "caminho", return_value=""):
            self.assertEqual(novaversao.forma(), novaversao.PACMAN)
            self.assertTrue(novaversao.sou_eu(f.App(f.PACMAN, "faxina", "Faxina")))
            self.pacote("faxina", "0.20.0-1")
            self.assertEqual(novaversao.versao_do_pacote(), "0.20.0")


class Mapa(unittest.TestCase):
    """As travas da tela Espaço. Cada uma existe para a pessoa não perder nada sem querer."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.t = os.path.realpath(pasta.name)
        limpo = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        for troca in (mock.patch.dict(os.environ, {**limpo, "HOME": self.t}, clear=True), mock.patch.object(espaco, "rodar", side_effect=self.rodar)):
            troca.start()
            self.addCleanup(troca.stop)

    def rodar(self, comando, **_):
        """Faz o papel do `gio trash`."""
        self.assertEqual(comando[:2], ["gio", "trash"])
        c, base = comando[-1], self.t + "/.local/share/Trash"
        for p in ("files", "info"):
            os.makedirs(f"{base}/{p}", exist_ok=True)
        nome = os.path.basename(c)
        gravar(f"{base}/info/{nome}.trashinfo", f"[Trash Info]\nPath={quote(c)}\nDeletionDate=2026-12-25T10:00:00\n")
        os.rename(c, f"{base}/files/{nome}")
        return resposta()

    def copia(self, onde="Vídeos", fim="mp4"):
        dados = os.urandom(300_000)
        a, b = f"{self.t}/{onde}/Férias.{fim}", f"{self.t}/{onde}/Férias (cópia).{fim}"
        gravar(a, dados)
        gravar(b, dados)
        return a, b, mapa.certezas_dos_repetidos(repetidos.procurar())

    def test_nao_mexa_esta_travado_na_logica(self):
        appimage = self.t + "/Downloads/app.AppImage"
        gravar(appimage, b"\x7fELF" + b"\0" * 4 + b"AI\x02" + b"\0" * 50)
        for c in ("/etc/passwd", "/bin/sh", self.t + "/.config/app/conta.db", self.t + "/snap/app/x.txt", self.t + "/Documentos/.oculto", appimage):
            if c.startswith(self.t) and c != appimage:
                gravar(c, "x")
            self.assertEqual(mapa.avaliar(c, False)[0], mapa.NAO, c)
            self.assertRaises(f.Falha, mapa.tirar, c)
            self.assertTrue(os.path.exists(c), c)
        config.proteger(self.t + "/Fotos")
        gravar(self.t + "/Fotos/a.jpg", "x")
        self.assertRaisesRegex(f.Falha, "protegeu", mapa.tirar, self.t + "/Fotos/a.jpg")
        self.assertEqual(mapa.avaliar(self.t + "/Fotos", True, protegidas=config.protegidas())[0], mapa.NAO)
        self.assertEqual({i.aviso for i in mapa.olhar_sistema(10**13)}, {mapa.NAO})

    def test_atalho_nao_leva_para_fora(self):
        os.symlink("/etc", self.t + "/atalho")
        self.assertRaisesRegex(f.Falha, "pasta pessoal", mapa.tirar, self.t + "/atalho/passwd")
        self.assertRaisesRegex(f.Falha, "arquivo por arquivo", mapa.tirar, self.t + "/atalho")
        self.assertTrue(os.path.exists("/etc/passwd"))

    def test_na_duvida_nunca_e_verde(self):
        for nome in ("linux.iso", "fotos.zip", "programa.deb", "senhas.kdbx", "video.mp4", "sem_final"):
            self.assertEqual(mapa.avaliar(f"{self.t}/Downloads/{nome}", False)[0], mapa.CONFIRA, nome)
        self.assertEqual(self.copia("Jogos/dados", "png")[2], {})  # fora das pastas pessoais pode ser peça de um jogo
        a, b = self.t + "/Downloads/a.dll", self.t + "/Downloads/a (1).dll"
        gravar(a, "x" * 9)
        gravar(b, "x" * 9)
        self.assertIsNone(mapa.certeza_de_copia(b, a, 9))

    def test_copia_e_desfazer(self):
        a, b, certezas = self.copia()
        self.assertEqual(list(certezas), [b])
        self.assertIn("igualzinho a “Férias.mp4”, que continua na mesma pasta", certezas[b].motivo)
        itens = mapa.olhar(self.t + "/Vídeos", certezas)
        self.assertEqual({i.nome: i.aviso for i in itens}, {"Férias.mp4": mapa.CONFIRA, "Férias (cópia).mp4": mapa.PODE})
        self.assertEqual([i.caminho for i in mapa.pode_sair(certezas)], [b])
        volta = mapa.tirar(b, certezas[b])
        self.assertFalse(os.path.exists(b))
        self.assertTrue(os.path.exists(a))
        self.assertEqual(mapa.pode_sair(certezas), [])
        espaco.desfazer(volta)
        self.assertTrue(os.path.exists(b))
        self.assertEqual(os.listdir(self.t + "/.local/share/Trash/info"), [])
        self.assertRaisesRegex(f.Falha, "não está mais na lixeira", espaco.desfazer, volta)

    def test_desfazer_nao_passa_por_cima(self):
        _, b, certezas = self.copia()
        volta = mapa.tirar(b, certezas[b])
        gravar(b, "outro")
        self.assertRaisesRegex(f.Falha, "Já existe", espaco.desfazer, volta)
        with open(b, encoding="utf-8") as arq:
            self.assertEqual(arq.read(), "outro")

    def test_confere_de_novo_na_hora(self):
        a, b, certezas = self.copia()
        gravar(b, os.urandom(300_000))
        self.assertRaisesRegex(f.Falha, "mudou depois da busca", mapa.tirar, b, certezas[b])
        self.assertEqual(mapa.pode_sair(certezas), [])
        a, b, certezas = self.copia("Imagens", "jpg")
        os.unlink(a)
        self.assertRaisesRegex(f.Falha, "outra cópia", mapa.tirar, b, certezas[b])
        self.assertTrue(os.path.exists(b))
        gravar(a, "x")
        vista = mapa.marca(a)
        gravar(a, "xy")
        self.assertRaisesRegex(f.Falha, "depois que você abriu", mapa.tirar, a, None, vista)

    def test_sempre_sobra_uma(self):
        dados = os.urandom(300_000)
        nomes = [f"{self.t}/{p}" for p in ("Downloads/f.jpg", "Downloads/f (1).jpg", "Imagens/f.jpg")]
        for c in nomes:
            gravar(c, dados)
        cruzadas = {nomes[0]: mapa.certeza_de_copia(nomes[0], nomes[1], 300_000), nomes[1]: mapa.certeza_de_copia(nomes[1], nomes[0], 300_000),
                    nomes[2]: mapa.certeza_de_copia(nomes[2], nomes[0], 300_000)}
        for c, certeza in cruzadas.items():
            try:
                mapa.tirar(c, certeza)
            except f.Falha:
                pass
        self.assertTrue(any(os.path.exists(c) for c in nomes))
        juntas = mapa.somar_certezas({nomes[1]: cruzadas[nomes[1]]}, {nomes[0]: cruzadas[nomes[0]]})
        self.assertEqual(list(juntas), [nomes[0]])
        self.assertEqual(mapa.sem_ele(juntas, nomes[1]), {})

    def test_instalador_de_programa_que_saiu(self):
        c = self.t + "/Downloads/x.deb"
        gravar(c, "x")
        r = espaco.Retrato(esquecidos=[espaco.Arquivo(c, 1, "", instalado=True)])
        certezas = mapa.certezas_do_retrato(r)
        self.assertEqual(mapa.avaliar(c, False, certezas)[0], mapa.PODE)
        with mock.patch.object(espaco, "deb_instalado", return_value=False):
            self.assertRaisesRegex(f.Falha, "não está mais no computador", mapa.tirar, c, certezas[c])
        with mock.patch.object(espaco, "deb_instalado", return_value=True):
            mapa.tirar(c, certezas[c])
        self.assertFalse(os.path.exists(c))

    def test_pasta_inteira_nunca(self):
        gravar(self.t + "/Vídeos/Filmes/a.mkv", "x")
        self.assertRaisesRegex(f.Falha, "nunca uma pasta inteira", mapa.tirar, self.t + "/Vídeos/Filmes")

    def test_olhar_junta_os_menores_e_esconde_os_dados_dos_programas(self):
        for n in range(20):
            gravar(f"{self.t}/Vídeos/{n:02}.mp4", b"x" * (400_000 if n < 5 else 5000))
        itens = mapa.olhar(self.t + "/Vídeos")
        self.assertLessEqual(len(itens), mapa.MAXIMO + 1)
        menores = next(i for i in itens if i.nome == "Itens menores")
        self.assertTrue(menores.pasta)
        gravar(self.t + "/.config/x", b"x" * 9000)
        gravar(self.t + "/solto.txt", b"x" * 9000)
        casa = mapa.abrir_parte(mapa.SEUS, 0)
        self.assertEqual({i.nome: i.aviso for i in casa}, {"solto.txt": mapa.CONFIRA, "Dados dos programas": mapa.NAO})

    def test_lembra_so_os_totais(self):
        self.assertIsNone(mapa.lembrar())
        mapa.guardar(espaco.Retrato(100, 40, [("Vídeos", 60)], grandes=[espaco.Arquivo("/x/segredo.mp4", 1, "")]))
        r, quando = mapa.lembrar()
        self.assertEqual((r.total, r.livre, r.partes), (100, 40, [("Vídeos", 60)]))
        self.assertLess(time.time() - quando, 5)
        with open(mapa.arquivo(), encoding="utf-8") as arq:
            self.assertNotIn("segredo", arq.read())
        gravar(mapa.arquivo(), '{"total": 1}')
        self.assertIsNone(mapa.lembrar())

    def test_blocos_cobrem_tudo_sem_sair_da_tela(self):
        tamanhos = [48, 44, 17, 14, 12, 9, 0.001]
        caixas = mapa.repartir(tamanhos, 800, 400)
        self.assertAlmostEqual(sum(w * h for _, _, w, h in caixas), 800 * 400, places=3)
        for (x, y, w, h), t in zip(caixas, tamanhos):
            self.assertAlmostEqual(w * h, t * 320000 / sum(tamanhos), places=3)
            self.assertTrue(x >= 0 and y >= 0 and x + w <= 800.01 and y + h <= 400.01)
        self.assertEqual(mapa.repartir([1, 2], 0, 100), [(0, 0, 0, 0)] * 2)


class Confirmacao(unittest.TestCase):
    def test_toda_tela_que_apaga_pergunta_antes(self):
        """A função que apaga só pode ser chamada de dentro de um `perguntar` ou da revisão, que lista item por item."""
        raiz = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "faxina")

        def ler(nome):
            with open(os.path.join(raiz, nome), encoding="utf-8") as arq:
                return arq.read()
        for nome, chamada, guarda in (("tela_espaco.py", "self.apagar(itens, depois)", "self.janela.perguntar("), ("tela_instalar.py", "self.instalar(a, plano)", "self.cabeca("), ("tela_repetidos.py", "self.mandar(escolhidas)", "self.janela.perguntar("),
                                      ("tela_triturador.py", "self.triturar(plano, quantos_)", "janela_de_revisao("), ("telas.py", "self.limpar(grupos, soma)", "janela_de_revisao("),
                                      ("telas.py", "self.apagar_backup(b)", "self.janela.perguntar(")):
            s = ler(nome)
            self.assertEqual(s.count(chamada), 1, chamada)
            antes = s[:s.index(chamada)]
            self.assertIn(guarda, antes[antes.rindex("    def "):], chamada)
        for nome in os.listdir(raiz):
            if nome.startswith("tela") and nome.endswith(".py"):
                self.assertNotIn("para_lixeira(", ler(nome), nome)


class Espaco(unittest.TestCase):
    def test_discos_locais_sem_varrer_ou_repetir_subvolumes(self):
        montados = [("/dev/sda", "/mnt/dados", False), ("/dev/sda", "/mnt/dados/fotos", False),
                    ("/dev/sdb", "/media/dvd", True), ("servidor:/p", "/mnt/rede", False), ("/dev/sdc", "/", False)]
        with mock.patch.object(limpeza, "montagens", return_value=montados), mock.patch.object(os, "stat") as stat, \
                mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(total=100, used=40, free=60)), \
                mock.patch.object(os, "scandir", side_effect=AssertionError):
            stat.return_value.st_dev = 5
            self.assertCountEqual(espaco.discos(), [espaco.Disco("/mnt/dados", 5, False, 100, 40, 60),
                                                     espaco.Disco("/media/dvd", 5, True, 100, 40, 60)])

    def test_analise_de_disco_isolada(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/Jogos/jogo", os.urandom(32768))
            gravar(t + "/.oculta/dado", os.urandom(4096))
            gravar(t + "/Jogos/rede/midia", os.urandom(4096))
            os.symlink(t, t + "/Jogos/link")
            os.link(t + "/Jogos/jogo", t + "/Jogos/hardlink")
            disco = espaco.Disco(t, os.stat(t).st_dev, True, 100000, 40000, 60000)
            montadas = [("/dev/sda", t, True), ("servidor:/p", t + "/Jogos/rede", True)]
            with mock.patch.object(limpeza, "montagens", return_value=montadas), mock.patch.object(espaco, "GRANDE", 1):
                r = espaco.analisar_disco(disco)
                self.assertEqual(len(r.grandes), 1)
                self.assertTrue(os.path.samefile(r.grandes[0].caminho, t + "/Jogos/jogo"))
                self.assertEqual([p[0] for p in r.pastas], ["Jogos"])
                self.assertRaises(InterruptedError, espaco.analisar_disco, disco, lambda: True)
                montadas.clear()
                self.assertRaises(OSError, espaco.analisar_disco, disco)

    def test_retrato_e_esquecidos(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            with mock.patch.dict(os.environ, HOME=t, XDG_CONFIG_HOME=t + "/.config"), mock.patch.object(espaco, "GRANDE", 2 * 10**6):
                gravar(t + "/.config/user-dirs.dirs", 'XDG_VIDEOS_DIR="$HOME/Filmes"\n')
                gravar(t + "/Filmes/a.mp4", os.urandom(3 * 10**6))
                gravar(t + "/.oculta/grande.bin", os.urandom(3 * 10**6))
                igual = os.urandom(2 * 10**6)
                gravar(t + "/Downloads/foto.zip", igual)
                gravar(t + "/Downloads/foto (1).zip", igual)
                gravar(t + "/Downloads/outra.zip", os.urandom(2 * 10**6))
                os.symlink("/usr", t + "/atalho")
                r = espaco.retratar()
                self.assertEqual(os.path.basename(r.grandes[0].caminho), "a.mp4")
                self.assertFalse([a for a in r.grandes if ".oculta" in a.caminho])
                self.assertGreater(dict(r.partes)["Vídeos"], 2.9 * 10**6)
                self.assertEqual([(os.path.basename(a.caminho), a.detalhe) for a in r.esquecidos], [("foto (1).zip", "Cópia idêntica de foto.zip")])
                velhos = espaco.esquecidos(t + "/Downloads", agora=time.time() + 400 * 86400)
                self.assertEqual(len(velhos), 3)
                self.assertIn("Baixado há 13 meses", [a.detalhe for a in velhos])
                self.assertRaises(f.Falha, espaco.para_lixeira, "/etc/hosts")
                config.proteger(t + "/Filmes")
                self.assertRaisesRegex(f.Falha, "protegida", espaco.para_lixeira, t + "/Filmes/a.mp4")

    def test_rpm_instalado_e_comparacao(self):
        self.assertEqual(espaco.comparar_evr("1:1.0-1", "0:9.9-9"), 1)
        self.assertEqual(espaco.comparar_evr("1.0~rc1-1", "1.0-1"), -1)
        self.assertEqual(espaco.comparar_evr("1.0^git1-1", "1.0-1"), 1)
        self.assertEqual(espaco.comparar_evr("1.10-1.fc45", "1.2-1.fc45"), 1)
        with mock.patch.object(espaco, "rodar", return_value=resposta(saida="--version\t1.0-1\n")) as r:
            self.assertFalse(espaco.rpm_instalado("/tmp/x.rpm"))
            self.assertEqual(r.call_count, 1)
            self.assertIn("--", r.call_args[0][0])
        with mock.patch.object(espaco.shutil, "which", return_value=None), \
                mock.patch.object(espaco, "rodar", side_effect=[resposta(saida="foo\t1.0-1\n"), resposta(saida="1.2-1\n")]):
            self.assertTrue(espaco.rpm_instalado("/tmp/foo.rpm"))


class Atualizacoes(unittest.TestCase):
    def test_leitura(self):
        sim = ("Inst vlc [3.0.21] (3.0.22 Ubuntu:24.04/noble-security [amd64])\nInst novo (1:2.0 Ubuntu:24.04/noble [amd64])\n"
               "Inst libc6:i386 [1] (2 Ubuntu:24.04/noble-updates [i386]) []\nConf vlc (3.0.22 x [amd64])\n")
        uris = "Lendo...\n'http://a/vlc_3.0.22_amd64.deb' vlc_3.0.22_amd64.deb 4200 SHA256:x\n"
        a = atualizacoes.interpretar_apt(sim, uris)
        self.assertEqual([(i.nome, i.de, i.para, i.tamanho, i.seguranca) for i in a],
                         [("vlc", "3.0.21", "3.0.22", 4200, True), ("novo", "", "1:2.0", 0, False), ("libc6", "1", "2", 0, False)])
        p = atualizacoes.interpretar_flatpak("org.x.Y\tY\t2\t10.0 MB\norg.Plataforma\tP\t\t1 MB\n", {"org.x.Y": ("Ypsilon", "1")})
        self.assertEqual([(i.nome, i.de, i.para, i.aplicativo) for i in p], [("Ypsilon", "1", "2", True), ("P", "", "", False)])
        self.assertEqual(atualizacoes.interpretar_snap("All snaps up to date.\n"), [])
        s, = atualizacoes.interpretar_snap("Name Version Rev Size Publisher Notes\nblender 4.3 9 350MB x classic\n")
        self.assertEqual((s.nome, s.para, s.tamanho), ("blender", "4.3", 350_000_000))
        dnf = ("Repositories loaded.\nUpgrades\n"
               "firefox.x86_64  162.0.2-1.fc45  updates\n"
               "mesa-libGL.x86_64 25.0-1.fc45 updates\n"
               "mesa-libGL.i686 25.0-1.fc45 updates\n"
               "mirrors.fedoraproject.org timed out during refresh\n"
               "Obsoleting packages\nfoo.x86_64 1 fedora\n")
        itens_dnf = atualizacoes.interpretar_dnf(dnf)
        self.assertEqual([(d.id, d.tipo, d.nome, d.para) for d in itens_dnf],
                         [("firefox:x86_64", f.RPM, "firefox", "162.0.2-1.fc45"),
                          ("mesa-libGL:x86_64", f.RPM, "mesa-libGL", "25.0-1.fc45"),
                          ("mesa-libGL:i686", f.RPM, "mesa-libGL", "25.0-1.fc45")])

    def test_comando_fixo_e_cancelamento(self):
        c = atualizacoes.comando({f.DEB, f.SNAP})
        self.assertEqual(subprocess.run(["sh", "-n", "-c", c[3]]).returncode, 0)
        self.assertIn("dnf5 upgrade -y", atualizacoes.comando({f.RPM})[3])
        self.assertEqual(atualizacoes.comando({f.FLATPAK}), [])
        novo = atualizacoes.Atualizacao
        itens = [novo(f.DEB, "vlc", "VLC", "1", "2"), novo(f.FLATPAK, "org.x.Y", "Ypsilon", "1", "2")]
        with mock.patch.object(atualizacoes, "rodar_vivo", return_value=resposta(126)) as rodar:
            self.assertRaises(f.Cancelado, atualizacoes.instalar, itens)
            self.assertEqual(rodar.call_count, 1)

    def test_sem_autorizacao_nao_atualiza_nem_o_flatpak(self):
        novo = atualizacoes.Atualizacao
        itens = [novo(f.DEB, "vlc", "VLC", "1", "2"), novo(f.FLATPAK, "org.x.Y", "Ypsilon", "1", "2")]
        with mock.patch.object(atualizacoes, "rodar_vivo", return_value=resposta(127, erro="Error executing command as another user: Not authorized\n")) as rodar:
            self.assertRaisesRegex(f.Falha, "A senha não foi aceita. Nada foi atualizado", atualizacoes.instalar, itens)
            self.assertEqual(rodar.call_count, 1)

    def test_andamento_so_vai_para_frente(self):
        novo = atualizacoes.Atualizacao
        a = atualizacoes.Andamento([novo(f.DEB, "vlc:amd64", "VLC", "1", "2"), novo(f.FLATPAK, "org.x.Y", "Ypsilon", "1", "2"),
                                    novo(f.FLATPAK, "org.base", "base", "", "")])
        visto = []
        for linha in ("faxina:baixar", "dlstatus:1:50.0000:Retrieving file 3 of 9 (2s remaining)", "Get:3 http://a vlc",
                      "pmstatus:dpkg-exec:0.0:Running dpkg", "Installing new version of config file /etc/x ...", "pmstatus:vlc:40,5:Unpacking vlc",
                      "pmstatus:libc6:i386:90.0:Installed libc6"):
            a.ler(linha)
            visto.append((round(a.fracao, 2), a.frase))
        self.assertEqual([v[1] for v in visto], ["Preparando", "Baixando 3 de 9", "Baixando 3 de 9", "Instalando", "Instalando", "Instalando VLC", "Instalando"])
        self.assertEqual(visto, sorted(visto, key=lambda v: v[0]))
        a.ir("flatpak", 0, "")
        antes = a.fracao
        a.ler("Updating app/org.x.Y/x86_64/stable")
        self.assertEqual(a.frase, "Atualizando Ypsilon")
        a.ler("Updating runtime/org.base/x86_64/1")
        self.assertGreater(a.fracao, antes)
        self.assertLess(a.fracao, 1)
        self.assertFalse(a.ler("qualquer outra coisa"))
        ad = atualizacoes.Andamento([novo(f.RPM, "firefox", "Firefox", "", "162.0")])
        self.assertTrue(ad.ler("[1/2] Downloading firefox-162.0-1.fc45.x86_64"))
        self.assertEqual(ad.frase, "Baixando 1 de 2")
        self.assertTrue(ad.ler("[2/2] Upgrading firefox-162.0-1.fc45.x86_64"))
        self.assertIn("Instalando", ad.frase)
        self.assertTrue(ad.ler("[2/2] Replacing firefox-161.0-1.fc45.x86_64"))
        self.assertTrue(ad.ler("[1/2] firefox-162.0 100% | 10.0 MiB/s | 5.0 MiB"))
        self.assertFalse(ad.ler("[" + "9" * 5000 + "/2] Downloading x"))

    def test_rodar_vivo(self):
        linhas = []
        r = f.rodar_vivo(["sh", "-c", "echo a; echo b; echo ruim >&2; exit 3"], lambda x: linhas.append(x.strip()) or x == "a\n")
        self.assertEqual((linhas, r.returncode, r.stdout, f.resumo_erro(r)), (["a", "b"], 3, "b\n", "ruim"))
        self.assertEqual(f.rodar_vivo(["nao-existe-isto"], print).returncode, 127)


class Verificacao(unittest.TestCase):
    def test_estados(self):
        v = verificacao
        self.assertEqual(v.espaco(75 * 10**9, 223 * 10**9).estado, v.BOM)
        self.assertEqual(v.espaco(20 * 10**9, 223 * 10**9).titulo, "O espaço está acabando")
        self.assertEqual(v.espaco(4 * 10**9, 223 * 10**9).titulo, "O disco está quase cheio")
        self.assertEqual(v.memoria(95, 100).estado, v.ATENCAO)
        self.assertIsNone(v.reinicio("/nao/existe"))
        with mock.patch.object(f, "base_fedora", return_value=True), \
                mock.patch.object(v, "rodar", return_value=resposta(1, "Reboot is required to fully utilize these updates.")):
            self.assertEqual(v.reinicio().estado, v.ATENCAO)
        with mock.patch.object(f, "base_fedora", return_value=True), \
                mock.patch.object(v, "rodar", return_value=resposta(1, "Download failed")):
            self.assertIsNone(v.reinicio())
        vazia = atualizacoes.Busca()
        self.assertEqual(v.de_atualizacoes(vazia).estado, v.BOM)
        self.assertEqual(v.de_atualizacoes(atualizacoes.Busca(erros=["x"])).estado, v.INFO)
        self.assertEqual(v.resumir([v.espaco(75 * 10**9, 100 * 10**9), v.memoria(95, 100)])[1], "1 ponto pede a sua atenção")

    def test_discos(self):
        def objetos(**ata):
            corpo = {k: {"type": "b", "data": d} for k, d in ata.items()}
            return json.dumps({"data": [{"/d": {"org.freedesktop.UDisks2.Drive.Ata": corpo}}]})
        self.assertEqual(verificacao.interpretar_discos(objetos(SmartUpdated=5, SmartFailing=False)), "bom")
        self.assertEqual(verificacao.interpretar_discos(objetos(SmartUpdated=5, SmartFailing=True)), "ruim")
        self.assertEqual(verificacao.interpretar_discos(objetos(SmartUpdated=0)), "sem dados")
        self.assertEqual(verificacao.interpretar_discos("erro"), "sem dados")


class Navegadores(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        m = mock.patch.dict(os.environ, HOME=self.t, XDG_CONFIG_HOME=self.t + "/conf")
        m.start()
        self.addCleanup(m.stop)

    def banco(self, caminho, sql):
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        con = sqlite3.connect(caminho)
        con.executescript(sql)
        con.close()
        return caminho

    def navegador(self):
        """Ignora os navegadores de verdade que estejam abertos no computador."""
        nav, = navegadores.listar()
        nav.processos = ()
        return nav

    def ler(self, caminho, sql):
        con = sqlite3.connect(caminho)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def test_firefox_preserva_favoritos_e_senhas(self):
        p = self.t + "/.mozilla/firefox/abc.default"
        places = self.banco(p + "/places.sqlite", """
            create table moz_origins (id integer primary key, host text);
            create table moz_places (id integer primary key, url text, visit_count int, last_visit_date int, frecency int, origin_id int, recalc_frecency int);
            create table moz_bookmarks (id integer primary key, fk int);
            create table moz_historyvisits (id integer primary key, place_id int);
            create table moz_places_metadata (id integer primary key, place_id int not null references moz_places(id) on delete cascade);
            insert into moz_origins values (1,'fav.com'),(2,'visto.com');
            insert into moz_places values (1,'https://fav.com/',3,9,50,1,0),(2,'https://www.visto.com/a',1,9,50,2,0),(3,'https://visto.com/b',1,9,50,2,0);
            insert into moz_bookmarks values (1,1),(2,null); insert into moz_historyvisits values (1,1),(2,2);
            insert into moz_places_metadata values (1,2);""")
        self.banco(p + "/cookies.sqlite", "create table moz_cookies (host text); insert into moz_cookies values ('.a.com'),('a.com');")
        gravar(p + "/logins.json", "senhas")
        nav = self.navegador()
        self.assertEqual(navegadores.contar(nav), {"historico": 3, "cookies": 2, "formularios": 0})
        self.assertEqual(navegadores.detalhes(nav, "historico"), [("visto.com", 2), ("fav.com", 1)])
        navegadores.limpar(nav, ["historico"])
        self.assertEqual(self.ler(places, "select url, visit_count from moz_places"), [("https://fav.com/", 0)])
        self.assertEqual(self.ler(places, "select host from moz_origins"), [("fav.com",)])
        self.assertEqual(self.ler(places, "select * from moz_places_metadata"), [])
        self.assertEqual(navegadores.contar(nav)["cookies"], 2)
        navegadores.limpar(nav, ["cookies"])
        self.assertFalse(os.path.exists(p + "/cookies.sqlite"))
        self.assertTrue(os.path.exists(p + "/logins.json"))

    def test_icones_dos_sites_visitados_saem(self):
        """Eles guardam o endereço completo de cada página."""
        ff, ch = self.t + "/.mozilla/firefox/abc.default", self.t + "/.config/google-chrome/Default"
        self.banco(ff + "/places.sqlite", """
            create table moz_places (id integer primary key, url text, visit_count int, last_visit_date int, frecency int);
            create table moz_bookmarks (id integer primary key, fk int); create table moz_historyvisits (id integer primary key);
            insert into moz_places values (1,'https://fav.com/a',1,1,1),(2,'https://visto.com/x',1,1,1); insert into moz_bookmarks values (1,1);""")
        self.banco(ff + "/favicons.sqlite", """
            create table moz_icons (id integer primary key, icon_url text); create table moz_pages_w_icons (id integer primary key, page_url text);
            create table moz_icons_to_pages (page_id int, icon_id int);
            insert into moz_icons values (1,'https://cdn.net/f.png'),(2,'https://visto.com/v.png'),(3,'https://fav.com/favicon.ico'),(4,'https://visto.com/favicon.ico');
            insert into moz_pages_w_icons values (1,'https://fav.com/a'),(2,'https://visto.com/x'); insert into moz_icons_to_pages values (1,1),(2,2);""")
        self.banco(ch + "/History", "create table urls (url text); insert into urls values ('https://visto.com/x');")
        self.banco(ch + "/Favicons", """
            create table icon_mapping (id integer primary key, page_url text, icon_id int); create table favicons (id integer primary key, url text);
            create table favicon_bitmaps (id integer primary key, icon_id int);
            insert into icon_mapping values (1,'https://fav.com/a',1),(2,'https://visto.com/x',2);
            insert into favicons values (1,'f'),(2,'v'); insert into favicon_bitmaps values (1,1),(2,2);""")
        gravar(ch + "/Bookmarks", '{"roots": {"bookmark_bar": {"children": [{"type": "url", "url": "https://fav.com/a"}]}}}')
        for nav in navegadores.listar():
            nav.processos = ()
            navegadores.limpar(nav, ["historico"], [])
        self.assertEqual(self.ler(ff + "/favicons.sqlite", "select page_url from moz_pages_w_icons"), [("https://fav.com/a",)])
        self.assertEqual(self.ler(ff + "/favicons.sqlite", "select id from moz_icons order by id"), [(1,), (3,)])
        self.assertEqual(self.ler(ch + "/Favicons", "select page_url from icon_mapping"), [("https://fav.com/a",)])
        self.assertEqual(self.ler(ch + "/Favicons", "select id from favicon_bitmaps"), [(1,)])
        with open(ff + "/favicons.sqlite", "rb") as arq:
            self.assertNotIn(b"visto.com", arq.read())

    def test_icones_em_formato_desconhecido_avisa(self):
        p = self.t + "/.config/google-chrome/Default"
        self.banco(p + "/History", "create table urls (url text);")
        self.banco(p + "/Favicons", "create table outra (a int);")
        self.assertRaisesRegex(f.Falha, "ícones dos sites ficaram", navegadores.limpar, self.navegador(), ["historico"], [])

    def test_zen_e_librewolf_nas_pastas_novas(self):
        for pasta in (".zen/a", ".config/zen/b", ".librewolf/c", ".config/librewolf/librewolf/d"):
            self.banco(f"{self.t}/{pasta}/places.sqlite", "create table moz_places (id integer primary key, url text);")
        self.assertEqual([(n.nome, os.path.relpath(n.base, self.t)) for n in navegadores.listar()],
                         [("LibreWolf", ".librewolf"), ("LibreWolf", ".config/librewolf/librewolf"), ("Zen", ".zen"), ("Zen", ".config/zen")])

    def test_brave_preserva_cartoes_e_favoritos(self):
        p = self.t + "/.config/BraveSoftware/Brave-Browser/Default"
        self.banco(p + "/History", "create table urls (url text); insert into urls values ('https://x.com/');")
        web = self.banco(p + "/Web Data", "create table autofill (name text); create table credit_cards (n text);"
                         "insert into autofill values ('email'); insert into credit_cards values ('c');")
        gravar(p + "/Bookmarks", "favoritos")
        nav = self.navegador()
        self.assertEqual(nav.nome, "Brave")
        navegadores.limpar(nav, ["historico", "formularios"])
        self.assertEqual(navegadores.contar(nav), {"historico": 0, "cookies": 0, "formularios": 0})
        self.assertEqual(self.ler(web, "select n from credit_cards"), [("c",)])
        self.assertEqual(sorted(os.listdir(p)), ["Bookmarks", "Web Data"])

    def test_dominio(self):
        for host, certo in ((".accounts.google.com", "google.com"), ("www.uol.com.br", "uol.com.br"), ("a.b.gov.br", "b.gov.br"), ("globo.com", "globo.com"),
                            ("192.168.0.1", "192.168.0.1"), ("localhost", "localhost"), ("x.y.de", "y.de"), ("", "")):
            self.assertEqual(navegadores.dominio(host), certo)

    def test_mantem_os_sites_escolhidos(self):
        a = self.t + "/.mozilla/firefox/abc/cookies.sqlite"
        b = self.t + "/.config/BraveSoftware/Brave-Browser/Default"
        self.banco(a, "create table moz_cookies (id integer primary key, host text); insert into moz_cookies (host) values "
                      "('.google.com'),('accounts.google.com'),('naogoogle.com'),('.ads.net'),(null);")
        self.banco(b + "/History", "create table urls (url text); insert into urls values ('https://github.com/a'),('https://ads.net/');")
        self.banco(b + "/Network/Cookies", "create table cookies (host_key text, value text); insert into cookies values ('.github.com','x'),('ads.net','y');")
        navs = navegadores.listar()
        for n in navs:
            n.processos = ()
        fire, brave = navs
        self.assertEqual(navegadores.sites_com_cookies(navs), [("ads.net", 1), ("github.com", 1), ("google.com", 0), ("naogoogle.com", 0)])
        config.manter_cookies("google.com", True)
        config.manter_cookies("github.com", True)
        self.assertEqual(config.cookies_mantidos(), ["github.com", "google.com"])
        self.assertEqual(navegadores.contar(fire, config.cookies_mantidos())["cookies"], 3)
        for n in navs:
            navegadores.limpar(n, ["cookies"])
        self.assertEqual(self.ler(a, "select host from moz_cookies"), [(".google.com",), ("accounts.google.com",)])
        self.assertEqual(self.ler(b + "/Network/Cookies", "select * from cookies"), [(".github.com", "x")])
        config.manter_cookies("google.com", False)
        config.manter_cookies("github.com", False)
        navegadores.limpar(fire, ["cookies"])
        self.assertFalse(os.path.exists(a))

    def test_preferencia_estragada_nao_apaga_cookies(self):
        c = self.banco(self.t + "/.mozilla/firefox/abc/cookies.sqlite", "create table moz_cookies (host text); insert into moz_cookies values ('a.com');")
        gravar(config.arquivo(), '{"cookies_mantidos": "google.com"}')
        self.assertRaises(ValueError, navegadores.limpar, self.navegador(), ["cookies"])
        self.assertTrue(os.path.exists(c))

    def test_recusa_aberto_protegido_e_desconhecido(self):
        p = self.t + "/.mozilla/firefox/abc"
        c = self.banco(p + "/places.sqlite", "create table outra (x); insert into outra values (1);")
        nav = self.navegador()
        self.assertRaisesRegex(f.Falha, "não conhece", navegadores.limpar, nav, ["historico"])
        config.proteger(self.t + "/.mozilla")
        self.assertRaisesRegex(f.Falha, "protegida", navegadores.limpar, nav, ["historico"])
        with open(c, "rb") as arq:
            dono = subprocess.Popen(["sleep", "30"], stdin=arq)
        self.addCleanup(dono.wait)
        self.addCleanup(dono.kill)
        self.assertRaisesRegex(f.Falha, "está aberto", navegadores.limpar, nav, ["historico"])

    def test_reconhece_pelo_nome_do_processo(self):
        self.banco(self.t + "/.mozilla/firefox/abc/places.sqlite", "create table t (x);")
        nav = self.navegador()
        self.assertFalse(navegadores.aberto(nav))
        dono = subprocess.Popen(["sleep", "30"])
        self.addCleanup(dono.wait)
        self.addCleanup(dono.kill)
        nav.processos = ("sleep",)
        self.assertIn(dono.pid, [p for p, _ in navegadores.donos(nav)])

    def test_fecha_quem_usa_os_dados(self):
        c = self.banco(self.t + "/.mozilla/firefox/abc/places.sqlite", "create table t (x);")
        nav = self.navegador()
        with open(c, "rb") as arq:
            dono = subprocess.Popen(["sleep", "30"], stdin=arq)
        self.addCleanup(dono.kill)
        self.assertEqual([p for p, _ in navegadores.donos(nav)], [dono.pid])
        self.assertTrue(navegadores.fechar(nav))
        self.assertIsNotNone(dono.wait(2))


class Repositorios(unittest.TestCase):
    LIST = "# comentário\ndeb [arch=amd64 signed-by=/k] https://u:segredo@dl.exemplo.com/deb stable main\n# deb-src http://x y z\n"
    SOURCES = ("# nota\nTypes: deb\nURIs: https://ppa.launchpadcontent.net/fulano/app/ubuntu/\nSuites: noble\nSigned-By:\n CHAVE\n .\n FIM\n"
               "\nTypes: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: noble\nEnabled: no\n")

    def test_list(self):
        r, = repositorios.interpretar_list(self.LIST, "/a/exemplo.list")
        self.assertEqual((r.nome, r.endereco, r.detalhe, r.ativo, r.oficial), ("Exemplo", "dl.exemplo.com", "stable", True, False))
        desligado = repositorios.novo_texto(r, False)
        r2, = repositorios.interpretar_list(desligado, r.arquivo)
        self.assertFalse(r2.ativo)
        self.assertEqual(repositorios.novo_texto(r2, True), self.LIST)

    def test_sources(self):
        ppa, ubuntu = repositorios.interpretar_sources(self.SOURCES, "/a/b.sources")
        self.assertEqual((ppa.nome, ppa.ativo, ppa.oficial), ("PPA fulano/app", True, False))
        self.assertEqual((ubuntu.ativo, ubuntu.oficial), (False, True))
        novo = repositorios.novo_texto(ppa, False)
        self.assertEqual([x.ativo for x in repositorios.interpretar_sources(novo, "/a/b.sources")], [False, False])
        self.assertIn("Signed-By:\n CHAVE\n .\n FIM\n", novo)
        self.assertFalse(repositorios.apresentar("http://ubuntu.com.golpe.net/x", "/a/x.list")[2])

    def test_junta_os_oficiais(self):
        with tempfile.TemporaryDirectory() as t:
            gravar(t + "/sources.list", "# deb cdrom:[Zorin-OS 18.1 _Core_ - x]/ noble main\n"
                   "deb http://br.archive.ubuntu.com/ubuntu noble main\ndeb http://br.archive.ubuntu.com/ubuntu noble universe\n"
                   "# deb http://br.archive.ubuntu.com/ubuntu noble-backports main\n")
            gravar(t + "/sources.list.d/zorin.list", "deb https://packages.zorinos.com/stable noble main\n")
            gravar(t + "/sources.list.d/mega.list", "deb https://mega.nz/x ./\n")
            r = {x.nome: x for x in repositorios.listar_agrupado(t)}
            self.assertEqual(list(r), ["Mega", "Disco de instalação", "Ubuntu", "Zorin OS"])
            self.assertEqual((r["Ubuntu"].endereco, r["Ubuntu"].detalhe), ("br.archive.ubuntu.com", "noble · 1 parte desligada"))
            self.assertEqual((r["Disco de instalação"].ativo, r["Disco de instalação"].oficial), (False, True))

    def test_troca_o_arquivo_com_copia_e_recusa_se_mudou(self):
        with tempfile.TemporaryDirectory() as t:
            c = t + "/sources.list.d/meu app.list"
            gravar(c, self.LIST)
            r, = repositorios.listar(t)
            repositorios.alternar(r, False, executar=())
            self.assertFalse(repositorios.listar(t)[0].ativo)
            with open(c + ".save") as arq:
                self.assertEqual(arq.read(), self.LIST)
            self.assertRaises(f.Falha, repositorios.alternar, r, True, ())  # r é da leitura antiga
            self.assertEqual(sorted(os.listdir(t + "/sources.list.d")), ["meu app.list", "meu app.list.save"])

    def test_repo_fedora(self):
        texto = ("[fedora]\nname=Fedora 45 - x86_64\nmetalink=https://mirrors.fedoraproject.org/metalink?repo=f45\nenabled=1\n"
                 "\n# terceiro\n[copr:exemplo]\nname=Copr exemplo\nbaseurl=https://download.copr.fedorainfracloud.org/results/a/b\nenabled=1\n")
        fedora, copr = repositorios.interpretar_repo(texto, "/etc/yum.repos.d/teste.repo")
        self.assertEqual((fedora.oficial, fedora.ativo, copr.oficial, copr.ativo), (True, True, False, True))
        desligado = repositorios.novo_texto(copr, False)
        self.assertIn("# terceiro", desligado)
        f2, c2 = repositorios.interpretar_repo(desligado, "/etc/yum.repos.d/teste.repo")
        self.assertEqual((f2.ativo, c2.ativo), (True, False))
        # Casos extremos: BOM, comentário inline, enabled duplicado, linha única sem \n, CRLF e spoof.
        bom = "\ufeff[thirdparty] # cmt\nname=TP\nbaseurl=https://example.com\nenabled=0 # off\nenabled=1\n"
        tp, = repositorios.interpretar_repo(bom, "/etc/yum.repos.d/tp.repo")
        self.assertTrue(tp.ativo)
        self.assertFalse(repositorios.interpretar_repo(repositorios.novo_texto(tp, False), "/etc/yum.repos.d/tp.repo")[0].ativo)
        uma, = repositorios.interpretar_repo("[thirdparty]", "/etc/yum.repos.d/uma.repo")
        self.assertFalse(repositorios.interpretar_repo(repositorios.novo_texto(uma, False), "/etc/yum.repos.d/uma.repo")[0].ativo)
        crlf, = repositorios.interpretar_repo("[tp]\r\nname=TP\r\nbaseurl=https://example.com\r\n", "/etc/yum.repos.d/c.repo")
        self.assertNotIn("\r\n\n", repositorios.novo_texto(crlf, False).replace("\r\n", "\r\n"))
        self.assertIn("enabled=0\r\n", repositorios.novo_texto(crlf, False))
        falso, = repositorios.interpretar_repo("[fedora]\nbaseurl=https://evil.example.com/rpm\n", "/etc/yum.repos.d/f.repo")
        self.assertFalse(falso.oficial)
        copr_maiusc, = repositorios.interpretar_repo("[COPR:USER:PKG]\nbaseurl=https://copr-be.cloud.fedoraproject.org/x\n", "/etc/yum.repos.d/c.repo")
        self.assertFalse(copr_maiusc.oficial)
        self.assertEqual(repositorios.familia(repositorios.Repositorio("/x.repo", 0, "RPM Fusion for Fedora 41", "rpmfusion.org", "a", True, True, "")), "RPM Fusion")
        self.assertEqual(repositorios.familia(repositorios.Repositorio("/x.repo", 0, "Google Chrome (Fedora)", "dl.google.com", "a", True, True, "")), "Google Chrome")
        self.assertEqual(repositorios.familia(repositorios.Repositorio("/x.repo", 0, "Terra for Fedora 41", "terrapkg.com", "a", True, True, "")), "Terra")
        with tempfile.TemporaryDirectory() as t:
            etc, dnf5 = t + "/etc", t + "/dnf5"
            gravar(etc + "/fedora.repo", "[updates]\nname=Updates\nbaseurl=https://mirrors.fedoraproject.org/u\n")
            gravar(dnf5 + "/fedora.repo", "[fedora]\nname=Fedora\nbaseurl=https://mirrors.fedoraproject.org/f\n[updates]\nname=Updates\n")
            with mock.patch.object(repositorios, "PASTA_FEDORA", etc), \
                    mock.patch.object(repositorios, "PASTA_DNF5", dnf5), \
                    mock.patch.object(repositorios, "pasta_padrao", return_value=etc), \
                    mock.patch.object(f, "base_fedora", return_value=True):
                ids = [r.detalhe for r in repositorios.listar()]
            self.assertEqual(sorted(ids), ["fedora", "updates"])


class ComPastaPropria(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        m = mock.patch.dict(os.environ, HOME=self.t)
        m.start()
        self.addCleanup(m.stop)
        for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
            os.environ.pop(v, None)


class Historico(ComPastaPropria):
    def test_anota_lista_e_apaga(self):
        self.assertEqual(historico.listar(), [])
        self.assertIsNone(historico.registrar(historico.REMOCAO, "Removeu X", "Com backup", backup="b1"))
        historico.registrar(historico.ATUALIZACAO, "Atualizou 2 itens", itens=["a: 1 → 2", "b"])
        with open(historico.arquivo(), "a", encoding="utf-8") as arq:
            arq.write("linha estragada\n[1]\n")
        self.assertEqual(os.stat(historico.arquivo()).st_mode & 0o777, 0o600)
        copia = lambda pasta, nome: backups.Backup(pasta, f.App(f.DEB, nome, nome), 5.0, "", 0, {})
        guardados = [copia("/x/b1", "X"), copia("/x/antigo", "Antigo")]
        e = {x.titulo: x.estado for x in historico.listar(guardados)}
        self.assertEqual(e, {"Atualizou 2 itens": "", "Removeu X": "guardado", "Removeu Antigo": "guardado"})
        self.assertEqual({x.titulo: x.estado for x in historico.listar()}["Removeu X"], "")  # o backup foi apagado
        historico.registrar(historico.RESTAURACAO, "Restaurou X", backup="b1")
        self.assertEqual({x.titulo: x.estado for x in historico.listar(guardados)}["Removeu X"], "restaurado")
        historico.apagar()
        historico.apagar()
        self.assertEqual(historico.ler(), [])

    def test_nao_cresce_sem_fim_e_nao_derruba_a_tarefa(self):
        for n in range(historico.MAXIMO + 101):
            historico.registrar(historico.LIMPEZA, str(n))
        self.assertEqual(len(historico.ler()), historico.MAXIMO)
        with mock.patch.object(historico, "arquivo", return_value="/proc/nao/pode"):
            self.assertIsInstance(historico.registrar(historico.LIMPEZA, "x"), OSError)

    def test_dias(self):
        agora = time.mktime((2027, 1, 1, 0, 5, 0, 0, 0, -1))
        self.assertEqual([historico.nome_do_dia(agora - s, agora) for s in (60, 600, 90000)], ["Hoje", "Ontem", "30 de dezembro de 2026"])


class Repetidos(ComPastaPropria):
    def setUp(self):
        super().setUp()
        self.foto = os.urandom(300_000)
        gravar(self.t + "/Imagens/praia.jpg", self.foto)
        gravar(self.t + "/Downloads/praia.jpg", self.foto)
        gravar(self.t + "/Downloads/praia (1).jpg", self.foto)

    def test_compara_conteudo_e_ignora_o_que_nao_e_pessoal(self):
        gravar(self.t + "/Imagens/outra.jpg", self.foto[:-1] + bytes([self.foto[-1] ^ 1]))  # mesmo tamanho, final diferente
        meio = bytearray(self.foto)
        meio[150_000] ^= 1
        gravar(self.t + "/Imagens/meio.jpg", bytes(meio))  # começo e fim iguais
        for c in ("/.cache/a.jpg", "/projeto/a.jpg", "/protegida/a.jpg", "/Imagens/a.so"):
            gravar(self.t + c, self.foto)
        os.makedirs(self.t + "/projeto/.git")
        os.link(self.t + "/Imagens/praia.jpg", self.t + "/Imagens/mesmo-arquivo.jpg")
        os.symlink(self.t + "/Imagens/praia.jpg", self.t + "/Imagens/link.jpg")
        config.proteger(self.t + "/protegida")
        passos = []
        g, = repetidos.procurar(andar=passos.append)
        self.assertEqual(len(g.copias), 3)
        self.assertIn("/Imagens/", g.copias[0].caminho)
        self.assertIn("(1)", g.copias[-1].caminho)
        self.assertEqual((g.sobra, passos[-1]), (600_000, 1.0))
        self.assertEqual(repetidos.procurar(parar=lambda: True), [])

    def test_nunca_apaga_a_ultima_nem_o_que_mudou(self):
        g, = repetidos.procurar()
        todos = [c.caminho for c in g.copias]
        with mock.patch.object(espaco, "para_lixeira", side_effect=os.unlink):
            self.assertEqual(repetidos.apagar([(g, todos)])[0], [])
            gravar(todos[1], self.foto[:-1] + bytes([self.foto[-1] ^ 1]))
            apagados, ficaram = repetidos.apagar([(g, todos[1:])])
            self.assertEqual((apagados, len(ficaram)), ([todos[2]], 1))
            os.unlink(todos[0])
            gravar(todos[2], self.foto)
            self.assertEqual(repetidos.apagar([(repetidos.Grupo(1, [g.copias[0], g.copias[2]]), [todos[2]])])[0], [])
        self.assertTrue(os.path.exists(todos[2]))


class Rastros(ComPastaPropria):
    def test_lixeira_do_pendrive(self):
        topo = self.t + "/pen drive"
        base = f"{topo}/.Trash-{os.getuid()}"
        gravar(base + "/files/aula.mp4", b"x" * 9000)
        gravar(base + "/info/aula.mp4.trashinfo", "[Trash Info]\nPath=Curso/Aula%201.mp4\n")
        gravar(topo + "/.Trash-99999/files/de-outra-pessoa", "y")
        with mock.patch.object(limpeza, "discos_externos", return_value=[topo]):
            i, = limpeza.itens("externa")
            self.assertEqual((i.nome, i.detalhe), ("Aula 1.mp4", "Estava em ~/pen drive/Curso"))
            self.assertEqual(limpeza.limpar({"externa": [i]}), 0)
            self.assertEqual(limpeza.itens("externa"), [])
        self.assertTrue(os.path.exists(topo + "/.Trash-99999/files/de-outra-pessoa"))

    def test_discos_externos(self):
        gravar(self.t + "/mounts", "/dev/sdb1 /media/ana/MEU\\040PEN vfat rw,nosuid 0 0\n/dev/sdc1 /media/ana/dvd iso9660 ro 0 0\n"
                                   "/dev/sda2 / ext4 rw 0 0\nservidor:/x /mnt/rede nfs rw 0 0\n/dev/sdd1 /mnt/disco ext4 rw 0 0\n")
        self.assertEqual(limpeza.discos_externos(self.t + "/mounts"), ["/media/ana/MEU PEN", "/mnt/disco"])

    def test_recentes_dos_programas(self):
        vlc = self.t + "/.config/vlc/vlc-qt-interface.conf"
        lo = self.t + "/.config/libreoffice/4/user/registrymodifications.xcu"
        gravar(vlc, "[MainWindow]\nvolume=80\n\n[RecentsMRL]\nlist=file:///a.mp4, file:///b.mp4\ntimes=1, 2\n\n[filedialog]\npath=/x\n")
        antes = '<?xml version="1.0"?>\n<oor:items>\n<item oor:path="/org.openoffice.Setup/L10N"><prop oor:name="x"><value>pt</value></prop></item>\n'
        gravar(lo, antes + '<item oor:path="/org.openoffice.Office.Histories/Histories/a"><node oor:name="f"><prop><value>segredo.odt</value></prop></node></item>\n</oor:items>\n')
        gravar(self.t + "/.local/state/mpv/watch_later/AB12", "start=1\n")
        achados = {i.nome: i for i in limpeza.itens("programas")}
        self.assertEqual(set(achados), {"VLC", "LibreOffice", "mpv"})
        with mock.patch.object(limpeza, "rodando", return_value=True):
            self.assertEqual(limpeza.limpar({"programas": [achados["VLC"]]}), 1)
        with mock.patch.object(limpeza, "rodando", return_value=False):
            self.assertEqual(limpeza.limpar({"programas": list(achados.values())}), 0)
        with open(vlc) as arq:
            self.assertEqual(arq.read(), "[MainWindow]\nvolume=80\n\n[filedialog]\npath=/x\n")
        with open(lo) as arq:
            self.assertEqual(arq.read(), antes + "</oor:items>\n")
        self.assertEqual(limpeza.itens("programas"), [])
        self.assertEqual(os.listdir(os.path.dirname(vlc)), ["vlc-qt-interface.conf"])

    def test_terminal(self):
        gravar(self.t + "/.bash_history", "ls\n")
        gravar(self.t + "/.python_history", "")
        i, = limpeza.itens("terminal")
        self.assertEqual(i.nome, "Terminal (bash)")
        config.proteger(self.t + "/.bash_history")
        self.assertEqual(limpeza.itens("terminal"), [])


class Triturador(ComPastaPropria):
    def test_escreve_por_cima_e_some(self):
        c = self.t + "/Documentos/segredo.txt"
        gravar(c, b"SEGREDO" * 300_000)
        os.symlink(self.t + "/fora", self.t + "/Documentos/atalho")
        gravar(self.t + "/fora/fica.txt", "fico")
        gravar(self.t + "/Documentos/sub/vazio.txt", "")
        visto = []
        real = triturador.sumir

        def espiar(caminho, remover):
            if caminho == c:
                visto.append(os.path.getsize(c))
            real(caminho, remover)
        fd = os.open(c, os.O_RDONLY)  # ainda enxerga o disco depois de apagado
        self.addCleanup(os.close, fd)
        escrito = []
        with mock.patch.object(triturador, "sumir", espiar), mock.patch.object(triturador.os, "ftruncate", lambda f_, n: (
                escrito.append(os.pread(fd, 7 * 300_000, 0)), os.truncate(f_, n))):
            plano = triturador.planejar([self.t + "/Documentos"])
            passos = []
            self.assertEqual(triturador.triturar(plano, passos.append), (3, []))
        self.assertEqual(len(escrito[0]), 2_100_000)
        self.assertNotIn(b"SEGREDO", escrito[0])
        self.assertEqual((visto, passos[-1]), ([0], 1.0))
        self.assertEqual(sorted(os.listdir(self.t)), ["fora"])
        self.assertTrue(os.path.exists(self.t + "/fora/fica.txt"))

    def test_recusa_enganos(self):
        gravar(self.t + "/x/a.txt", "a")
        os.symlink(self.t + "/x", self.t + "/atalho")
        config.proteger(self.t + "/x")
        for c, motivo in ((self.t, "pasta pessoal inteira"), ("/", "pasta pessoal inteira"), (os.path.dirname(self.t), "pasta pessoal inteira"),
                          ("/etc/passwd", "Só dá"), (self.t + "/atalho", "atalho"), (self.t + "/x/a.txt", "protegida")):
            with self.assertRaisesRegex(f.Falha, motivo):
                triturador.planejar([c])

    def test_nao_estraga_o_outro_nome_do_mesmo_arquivo(self):
        gravar(self.t + "/a.txt", "conteudo")
        os.link(self.t + "/a.txt", self.t + "/b.txt")
        sumiram, ficaram = triturador.triturar(triturador.planejar([self.t + "/a.txt"]))
        self.assertEqual((sumiram, len(ficaram), sorted(os.listdir(self.t))), (1, 1, ["b.txt"]))
        with open(self.t + "/b.txt") as arq:
            self.assertEqual(arq.read(), "conteudo")

    def test_garantia(self):
        g = triturador
        for sistema_, gira, usb, certo in (("ext4", True, False, g.BOA), ("ext4", False, False, g.MEDIA), ("vfat", True, True, g.MEDIA), ("btrfs", True, False, g.NENHUMA)):
            with mock.patch.object(g, "tipo_do_sistema", return_value=sistema_), mock.patch.object(g.lentidao, "gira", return_value=gira), \
                    mock.patch.object(g, "no_usb", return_value=usb):
                self.assertEqual(g.garantia("/x"), certo)
        gravar(self.t + "/m", f"/dev/a / ext4 rw 0 0\n/dev/b {self.t} btrfs rw 0 0\n")
        self.assertEqual((g.tipo_do_sistema(self.t + "/m", self.t + "/m"), g.tipo_do_sistema("/usr", self.t + "/m")), ("btrfs", "ext4"))


class Maquina(unittest.TestCase):
    def test_formas_validas_em_qualquer_instante(self):
        def conferir(formas):
            for f_ in formas:
                if f_[0] == "giro":
                    conferir(f_[4])
                    continue
                self.assertTrue(f_[3] > 0 and f_[4] > 0, f_)
                if f_[0] == "corte":
                    conferir(f_[5])
                else:
                    self.assertTrue(0 <= f_[7] <= 1 and f_[6].startswith("#"), f_)
        for escuro in (True, False):
            conferir(maquina.desenhar(0, escuro, False))
            for n in range(120):
                conferir(maquina.desenhar(n * .05, escuro))
                conferir(vassoura.desenhar(n * .17, escuro))
            conferir(vassoura.desenhar(9, escuro, False))

    def test_vassoura_varre_o_que_esta_na_tela_antes_de_parar(self):
        for t in (0, .4, 2.6, 61.3):
            limite, fim = vassoura.desligar(t)
            self.assertTrue(0 <= fim - t < 2.4, fim - t)
            sujos = [x for x in vassoura.desenhar(fim + .01, True, True, limite) if x[0] == "giro" and len(x[4]) in (2, 3, 5)]
            self.assertEqual(sujos, [])

    def test_termina_a_folha_antes_de_parar(self):
        for t in (0, .3, 1.2, 7.77):
            folhas, fim = maquina.ultima_folha(t)
            self.assertTrue(0 < fim - t <= maquina.QUEDA)
            self.assertEqual([f_[5] for f_ in maquina.desenhar(fim, True, True, folhas) if f_[0] == "corte"], [[], [], []])


class Lentidao(unittest.TestCase):
    def test_avalia(self):
        L, g = lentidao.Leitura, lambda n, m, c: processos.Grupo(n, n, "", [], m, {}, c)
        gb = 10**9
        tranquilo = L(.05, [g("Firefox", gb, .02)], (4 * gb, 16 * gb), (0, 0), (90 * gb, 200 * gb))
        self.assertEqual(lentidao.avaliar(tranquilo), [])
        self.assertEqual(lentidao.resumir([])[0], "Nada está pesando agora")
        r = lentidao.avaliar(L(.9, [g("Chrome", 6 * gb, .8)], (7.5 * gb, 8 * gb), (0, 0), (2 * gb, 200 * gb), 40, True, 9, 20 * 86400))
        self.assertEqual([x.id for x in r], ["memoria", "cpu-Chrome", "espera", "espaco", "inicio", "ligado", "hd"])
        self.assertEqual(lentidao.resumir(r)[0], "Achei o que está pesando")
        self.assertEqual([x.id for x in lentidao.avaliar(L(.9, [], (1, 16), (0, 0), (90 * gb, 200 * gb)))], ["sistema"])

    def test_leituras(self):
        self.assertEqual(lentidao.troca("SwapTotal: 100 kB\nSwapFree: 40 kB\n"), (60 * 1024, 100 * 1024))
        self.assertEqual(lentidao.pressao("some avg10=21.50 avg60=1 avg300=0 total=1\nfull avg10=3.0"), 21.5)
        self.assertEqual(lentidao.pressao(""), 0)


class Vistos(ComPastaPropria):
    def olhar(self, *nomes, erros=(), dias=0):
        with mock.patch.object(vistos.time, "time", return_value=10**9 + dias * 86400):
            apps, _ = vistos.marcar([f.App(f.DEB, n, n) for n in nomes], erros)
        return {a.nome for a in apps if a.novo_desde}

    def test_na_primeira_vez_nada_e_novo(self):
        self.assertEqual(self.olhar("a", "b"), set())
        self.assertEqual(self.olhar("a", "b"), set())

    def test_novo_por_sete_dias(self):
        self.olhar("a")
        self.assertEqual(self.olhar("a", "b"), {"b"})
        self.assertEqual(self.olhar("a", "b", dias=6), {"b"})
        self.assertEqual(self.olhar("a", "b", dias=7), set())

    def test_removido_e_instalado_de_novo_volta_a_ser_novo(self):
        self.olhar("a", "b")
        self.olhar("a")
        self.assertEqual(self.olhar("a", "b"), {"b"})

    def test_uma_lista_com_defeito_nao_faz_tudo_parecer_novo(self):
        self.olhar("a", "b")
        self.olhar("a", erros=["Flatpak: falhou"])
        self.assertEqual(self.olhar("a", "b"), set())

    def test_primeira_vez_com_defeito_nao_conta(self):
        self.olhar("a", erros=["Flatpak: falhou"])
        self.assertEqual(self.olhar("a", "b"), set())

    def test_lista_ilegivel_recomeca(self):
        gravar(vistos.arquivo(), "{")
        self.assertEqual(self.olhar("a"), set())
        self.assertEqual(self.olhar("a", "b"), {"b"})


class AtalhoDoAppImage(ComPastaPropria):
    def test_liga_e_desliga(self):
        caminho = os.path.join(self.t, 'Meus 100% "legais"', "Faxina $1.AppImage")
        with mock.patch.dict(os.environ, FAXINA_APPIMAGE="1", APPIMAGE=caminho):
            self.assertFalse(appimage.no_menu())
            appimage.por_no_menu()
            self.assertTrue(appimage.no_menu())
            atalho = appimage.da_conta("applications", "local.faxina.Faxina.desktop")
            from gi.repository import GLib
            ficha = GLib.KeyFile()
            ficha.load_from_file(atalho, 0)
            _, partes = GLib.shell_parse_argv(ficha.get_string("Desktop Entry", "Exec").replace("%%", "%"))
            self.assertEqual(partes, [caminho])
            self.assertTrue(all(os.path.isfile(d) for _, d in appimage.icones()))
            appimage.tirar_do_menu()
            self.assertFalse(any(os.path.exists(c) for c in (atalho, *(d for _, d in appimage.icones()))))

    def test_nao_apaga_o_atalho_de_outro_faxina(self):
        atalho = appimage.da_conta("applications", "local.faxina.Faxina.desktop")
        gravar(atalho, "[Desktop Entry]\nExec=/usr/bin/python3 /outro/faxina.py\n")
        with mock.patch.dict(os.environ, FAXINA_APPIMAGE="1", APPIMAGE="/x/Faxina.AppImage"):
            appimage.tirar_do_menu()
        self.assertTrue(os.path.exists(atalho))


class TarefasDemoradas(unittest.TestCase):
    """O aviso comum some em segundos, e a tarefa pode levar minutos."""

    def rodar(self, metodo, *args):
        from faxina import telas
        eu = mock.Mock()
        eu.janela.ocupado = False
        with mock.patch.object(telas, "em_segundo_plano") as fundo:
            getattr(telas.Aplicativos, metodo)(eu, *args)
        eu.janela.avisar.assert_called_once()
        self.assertTrue(eu.janela.avisar.call_args.kwargs.get("fica"))
        frase, aviso = eu.janela.avisar.call_args.args[0], eu.janela.avisar.return_value
        aviso.dismiss.assert_not_called()
        fundo.call_args.args[1](None, f.Cancelado())
        aviso.dismiss.assert_called_once()
        return frase

    def test_restaurar(self):
        def frase(tipo, **dados):
            return self.rodar("restaurar", backups.Backup("/p", f.App(tipo, "x", "Bloco"), 0, "", 0, dados))
        for tipo in (f.FLATPAK, f.SNAP):
            self.assertEqual(frase(tipo), "Restaurando Bloco. Ele é baixado de novo e pode levar alguns minutos.")
        self.assertEqual(frase(f.DEB), "Restaurando Bloco. Pode levar alguns minutos.")
        # O Flatpak que veio de um arquivo volta da cópia guardada no backup.
        self.assertEqual(frase(f.FLATPAK, arquivo=backups.SOLTO), "Restaurando Bloco. Pode levar alguns minutos.")

    def test_remover(self):
        app = f.App(f.FLATPAK, "x", "Bloco")
        self.assertEqual(self.rodar("remover", app, False, [], True), "Fazendo backup de Bloco e removendo. Pode levar alguns minutos.")
        self.assertEqual(self.rodar("remover", app, False, [], False), "Removendo Bloco. Pode levar alguns minutos.")


class Icones(unittest.TestCase):
    def test_o_arquivo_junto_tem_todos_e_iguais(self):
        """Falhou? Rode ferramentas/juntar-icones.sh."""
        from gi.repository import Gio, GLib
        dados = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "dados")
        with open(os.path.join(dados, "icones.gresource"), "rb") as arq:
            juntos = Gio.Resource.new_from_data(GLib.Bytes.new(arq.read()))
        pasta = os.path.join(dados, "icons", "hicolor", "scalable", "actions")
        onde = "/local/faxina/icones/scalable/actions/"
        self.assertEqual(sorted(juntos.enumerate_children(onde, 0)), sorted(os.listdir(pasta)))
        for nome in os.listdir(pasta):
            with open(os.path.join(pasta, nome), "rb") as arq:
                self.assertEqual(juntos.lookup_data(onde + nome, 0).get_data(), arq.read(), nome)


class Lembrete(ComPastaPropria):
    def test_liga_e_desliga(self):
        with mock.patch.object(lembrete, "rodar", return_value=resposta()):
            self.assertEqual(lembrete.frequencia(), "nunca")
            for vez in ("mes", "semana"):
                lembrete.definir(vez)
                self.assertEqual(lembrete.frequencia(), vez)
            lembrete.definir("nunca")
            self.assertEqual((lembrete.frequencia(), os.listdir(lembrete.pasta())), ("nunca", []))
        with mock.patch.object(lembrete, "rodar", return_value=resposta(1, "", "sem sessão")):
            self.assertRaises(f.Falha, lembrete.definir, "mes")
            self.assertEqual(lembrete.frequencia(), "nunca")  # não fica pela metade

    def test_so_avisa_quando_vale_a_pena(self):
        for soma, vezes in ((lembrete.MINIMO - 1, 0), (lembrete.MINIMO, 1)):
            with mock.patch.object(lembrete, "quanto", return_value=soma), mock.patch.object(lembrete, "avisar", return_value=False) as avisar, \
                    mock.patch("builtins.print"):
                lembrete.principal()
                self.assertEqual(avisar.call_count, vezes)


class NovaVersao(ComPastaPropria):
    PACOTE = b"pacote novo" * 90_000

    def setUp(self):
        super().setUp()
        os.environ["no_proxy"] = "127.0.0.1"

    def lancar(self, versao="v99.0.0", conteudo=None, soma=None):
        """Publica um lançamento em um servidor deste computador."""
        conteudo = self.PACOTE if conteudo is None else conteudo
        soma = soma or hashlib.sha256(self.PACOTE).hexdigest()

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                corpo = conteudo
                if self.path == "/api":
                    corpo = json.dumps({"tag_name": versao, "assets": [
                        {"name": n, "size": len(NovaVersao.PACOTE), "digest": "sha256:" + soma, "browser_download_url": f"{onde}/{n}"}
                        for n in ("faxina.deb", "Faxina.AppImage")] + [
                        {"name": "de-fora", "size": 5, "digest": "sha256:" + soma, "browser_download_url": "https://outro.example/x"},
                        {"name": "sem-soma", "size": 5, "digest": None, "browser_download_url": f"{onde}/y"}]}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *_):
                pass
        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        onde = f"http://127.0.0.1:{site.server_port}"
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        for nome, valor in (("API", onde + "/api"), ("ORIGEM", onde + "/")):
            troca = mock.patch.object(novaversao, nome, valor)
            troca.start()
            self.addCleanup(troca.stop)

    def appimage(self):
        caminho = os.path.join(self.t, "Meus programas", "Faxina.AppImage")
        gravar(caminho, "antigo")
        os.chmod(caminho, 0o755)
        return caminho, mock.patch.dict(os.environ, FAXINA_APPIMAGE="1", APPIMAGE=caminho)

    def test_compara_versoes(self):
        with mock.patch.object(novaversao, "VERSAO", "0.9.10"):
            for versao, certo in (("v0.10.0", True), ("0.9.11", True), ("0.9.10", False), ("0.9.9", False), ("", False), ("v1.0.0-beta", False), (None, False)):
                self.assertEqual(novaversao.mais_nova(versao), certo, versao)

    def test_so_aceita_arquivo_do_projeto_e_com_soma(self):
        self.lancar()
        achado = novaversao.procurar()
        self.assertEqual((achado.versao, sorted(achado.arquivos)), ("99.0.0", ["Faxina.AppImage", "faxina.deb"]))

    def test_resposta_estranha_vira_aviso(self):
        self.lancar(versao="qualquer")
        self.assertRaises(f.Falha, novaversao.procurar)
        with mock.patch.object(novaversao, "API", "http://127.0.0.1:1/"):
            self.assertRaisesRegex(f.Falha, "internet", novaversao.procurar)

    def test_uma_vez_por_hora_e_so_se_a_pessoa_quiser(self):
        self.assertTrue(novaversao.esta_na_hora())
        novaversao.lembrar(novaversao.Lancamento("99.0.0", {}))
        self.assertEqual((novaversao.lembrada()[0], novaversao.esta_na_hora()), ("99.0.0", False))
        config.mudar(versao_quando=time.time() - 3500)
        self.assertFalse(novaversao.esta_na_hora())
        config.mudar(versao_quando=time.time() - 3700)
        self.assertTrue(novaversao.esta_na_hora())
        config.mudar(versao_quando=time.time() + 10**7)  # o relógio estava adiantado
        self.assertTrue(novaversao.esta_na_hora())
        config.mudar(procurar_versao=False)
        self.assertFalse(novaversao.esta_na_hora())
        gravar(config.arquivo(), "{")
        self.assertFalse(novaversao.esta_na_hora())

    def test_troca_o_appimage_no_mesmo_lugar(self):
        self.lancar()
        caminho, dentro = self.appimage()
        andou = []
        with dentro:
            self.assertEqual(novaversao.atualizar(andou.append), "99.0.0")
            self.assertEqual(novaversao.reabertura()[0], [caminho])
        with open(caminho, "rb") as arq:
            self.assertEqual(arq.read(), self.PACOTE)
        self.assertTrue(os.access(caminho, os.X_OK))
        self.assertEqual((andou[-2:], os.listdir(os.path.dirname(caminho))), ([1.0, None], ["Faxina.AppImage"]))

    def test_o_antigo_fica_se_algo_der_errado(self):
        for conteudo in (self.PACOTE[:-5], self.PACOTE + b"x", b"y" * len(self.PACOTE)):
            with self.subTest(len(conteudo)):
                self.lancar(conteudo=conteudo)
                caminho, dentro = self.appimage()
                with dentro:
                    self.assertRaises(f.Falha, novaversao.atualizar)
                    self.assertRaises(f.Cancelado, novaversao.atualizar, parar=lambda: True)
                with open(caminho, "rb") as arq:
                    self.assertEqual(arq.read(), b"antigo")
                self.assertEqual(os.listdir(os.path.dirname(caminho)), ["Faxina.AppImage"])

    def test_reconhece_a_si_mesmo(self):
        a = f.App
        with mock.patch.object(novaversao, "RAIZ", "/usr/share/faxina"):
            with mock.patch.object(f, "base_debian", return_value=True), \
                    mock.patch.object(f, "base_fedora", return_value=False):
                self.assertEqual(novaversao.forma(), novaversao.DEB)
                self.assertTrue(novaversao.sou_eu(a(f.DEB, "faxina", "Faxina")))
                self.assertFalse(novaversao.sou_eu(a(f.DEB, "vlc", "VLC")))
            with mock.patch.object(f, "base_debian", return_value=True), \
                    mock.patch.object(f, "base_fedora", return_value=True):
                self.assertEqual(novaversao.forma(), novaversao.DEB)
            with mock.patch.object(f, "base_debian", return_value=False), \
                    mock.patch.object(f, "base_fedora", return_value=True):
                self.assertEqual(novaversao.forma(), novaversao.RPM)
                self.assertTrue(novaversao.sou_eu(a(f.RPM, "faxina", "Faxina")))
                self.assertFalse(novaversao.sou_eu(a(f.DEB, "faxina", "Faxina")))
            caminho, dentro = self.appimage()
            with dentro:
                self.assertTrue(novaversao.sou_eu(a(f.APPIMAGE, os.path.realpath(caminho), "Faxina")))
                self.assertFalse(novaversao.sou_eu(a(f.DEB, "faxina", "Faxina")))
        self.assertFalse(novaversao.sou_eu(a(f.DEB, "faxina", "Faxina")))
        self.assertIn('dnf5 install -y -- "$d/faxina.rpm"', novaversao.INSTALAR_RPM)
        self.assertEqual(subprocess.run(["sh", "-n", "-c", novaversao.INSTALAR_RPM]).returncode, 0)

    def test_nao_volta_para_versao_antiga(self):
        self.lancar(versao="v0.0.1")
        self.assertRaisesRegex(f.Falha, "mais nova", novaversao.atualizar)

    def test_administrador_confere_de_novo_antes_de_instalar(self):
        pacote, programas = os.path.join(self.t, "x.deb"), os.path.join(self.t, "bin")
        gravar(pacote, "bom")
        soma = hashlib.sha256(b"bom").hexdigest()
        for nome, corpo in (("apt-get", 'for a; do u=$a; done; cat "$u" > "$SAIU"'), ("dpkg-deb", 'echo "${QUEM:-faxina}"')):
            gravar(os.path.join(programas, nome), "#!/bin/sh\n" + corpo)
            os.chmod(os.path.join(programas, nome), 0o755)
        saiu, sobra = os.path.join(self.t, "saiu"), os.path.join(self.t, "tmp")
        os.mkdir(sobra)
        for conteudo, quem, codigo in (("trocado", "faxina", 3), ("bom", "outro", 3), ("bom", "faxina", 0)):
            gravar(pacote, conteudo)
            r = subprocess.run(["/bin/sh", "-c", novaversao.INSTALAR, "faxina", pacote, soma],
                               env={"PATH": f"{programas}:{os.environ['PATH']}:/usr/bin:/bin", "SAIU": saiu, "QUEM": quem, "TMPDIR": sobra}, check=False)
            self.assertEqual((r.returncode, os.path.exists(saiu)), (codigo, codigo == 0))
        self.assertEqual(os.listdir(sobra), [])


class Jogos(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        env = mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=self.t + "/.cache", XDG_CONFIG_HOME=self.t + "/.config",
                              XDG_DATA_HOME=self.t + "/.local/share", HERONITE_DATA_DIR="")
        env.start()
        self.addCleanup(env.stop)

    def test_steam_deduplica_symlink_e_bibliotecas_fail_closed(self):
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        os.makedirs(os.path.join(steam, "steamapps", "compatdata", "100"))
        gravar(os.path.join(steam, "steamapps", "compatdata", "200", "pfx"), b"x" * 4096)
        os.makedirs(os.path.join(steam, "steamapps", "compatdata", str(2**31 + 5)))
        gravar(os.path.join(steam, "steamapps", "appmanifest_100.acf"), '"AppState" { "appid" "100" }')
        os.makedirs(os.path.join(self.t, ".steam"))
        os.symlink(steam, os.path.join(self.t, ".steam", "steam"))

        # Biblioteca adicional ausente: deve falhar fechado e não listar nenhum prefixo órfão.
        lib_ausente = os.path.join(self.t, "disco-fora")
        gravar(os.path.join(steam, "steamapps", "libraryfolders.vdf"), f'"libraryfolders" {{ "1" {{ "path" "{lib_ausente}" }} }}')
        self.assertEqual(jogos.itens_prefixos_orfaos(), [])

        # Agora com a biblioteca acessível e sem manifesto para o 200.
        os.makedirs(os.path.join(lib_ausente, "steamapps"))
        orfaos = jogos.itens_prefixos_orfaos()
        self.assertEqual([i.nome for i in orfaos], ["Steam: prefixo 200"])

    def test_acf_maiusculo_vazio_compatdata_especiais(self):
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        gravar(os.path.join(steam, "steamapps", "compatdata", "0", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "00102", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "300", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "400"), b"arquivo-regular" * 300)
        os.makedirs(os.path.join(steam, "steamapps", "compatdata", "500"))  # vazio
        # Manifesto com AppID maiúsculo e zeros à esquerda: deve casar com 00102.
        gravar(os.path.join(steam, "steamapps", "appmanifest_102.acf"), '"AppState" { "AppID" "00102" }')
        with mock.patch.object(limpeza, "rodando", return_value=False):
            orfaos = jogos.itens_prefixos_orfaos()
        self.assertEqual([i.nome for i in orfaos], ["Steam: prefixo 300"])

        # Manifesto vazio/corrompido: fail closed.
        gravar(os.path.join(steam, "steamapps", "appmanifest_999.acf"), "")
        self.assertIsNone(jogos.appids_instalados([steam]))
        self.assertEqual(jogos.itens_prefixos_orfaos(), [])

    def test_libraryfolders_vdf_comentarios_case_e_escapes(self):
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        os.makedirs(os.path.join(steam, "steamapps"))
        lib_ok = os.path.join(self.t, 'lib "jogos"')
        os.makedirs(os.path.join(lib_ok, "steamapps"))
        lib_escape = lib_ok.replace("\\", "\\\\").replace('"', '\\"')
        vdf = (
            '"libraryfolders"\n{\n'
            '  // "path" "/caminho/inexistente/comentado"\n'
            '  "1"\n  {\n'
            f'    "Path" "{lib_escape}" // comentario inline\n'
            '  }\n}\n'
        )
        gravar(os.path.join(steam, "steamapps", "libraryfolders.vdf"), vdf)
        libs = jogos.ler_bibliotecas_steam(steam)
        self.assertEqual(set(libs), {os.path.realpath(steam), os.path.realpath(lib_ok)})

        # Caminho com barra invertida escapada.
        self.assertEqual(jogos._desescapar_vdf(r'a\\b\"c'), 'a\\b"c')

        # libraryfolders.vdf como symlink quebrado: fail closed.
        vdf_path = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        os.unlink(vdf_path)
        os.symlink(os.path.join(self.t, "nao-existe.vdf"), vdf_path)
        self.assertIsNone(jogos.ler_bibliotecas_steam(steam))

    def test_heronite_heroic_lutris_shaders_e_sem_dupla_contagem(self):
        from faxina import jogos
        gravar(os.path.join(self.t, ".cache", "heronite", "thumbs", "a.png"), b"x" * 9000)
        gravar(os.path.join(self.t, ".cache", "heronite", "protondb", "p.json"), b"{}" * 500)
        gravar(os.path.join(self.t, ".cache", "mesa_shader_cache", "s.bin"), b"s" * 5000)
        gravar(os.path.join(self.t, ".cache", "nvidia", "GLCache", "g.bin"), b"g" * 5000)
        gravar(os.path.join(self.t, ".cache", "nvidia", "outro", "o.bin"), b"o" * 4000)
        gravar(os.path.join(self.t, ".cache", "AMD", "VkCache", "v.bin"), b"v" * 5000)
        gravar(os.path.join(self.t, ".cache", "AMD", "outro-amd", "a.bin"), b"a" * 4000)
        gravar(os.path.join(self.t, ".cache", "lutris", "banners", "b.png"), b"b" * 4000)
        gravar(os.path.join(self.t, ".cache", "lutris", "installer", "setup.exe"), b"i" * 4000)
        gravar(os.path.join(self.t, ".cache", "app-comum", "c.bin"), b"c" * 4000)
        gravar(os.path.join(self.t, ".config", "heroic", "images-cache", "i.png"), b"i" * 4000)
        gravar(os.path.join(self.t, ".local", "share", "Steam", "depotcache", "d.bin"), b"d" * 4000)
        gravar(os.path.join(self.t, ".local", "share", "Steam", "logs", "l.log"), b"l" * 4000)
        custom = os.path.join(self.t, "custom-heronite")
        gravar(os.path.join(custom, ".heronite", "cache", "store-media", "m.jpg"), b"m" * 4000)
        with mock.patch.dict(os.environ, HERONITE_DATA_DIR=custom), mock.patch.object(limpeza, "rodando", return_value=False):
            itens_j = jogos.itens_cache()
            nomes_j = {i.nome for i in itens_j}
            self.assertIn("Heronite: thumbs", nomes_j)
            self.assertIn("Heronite: store-media", nomes_j)
            self.assertIn("Heroic: images-cache", nomes_j)
            self.assertIn("Lutris: banners", nomes_j)
            self.assertNotIn("Lutris: installer", nomes_j)
            self.assertIn("Steam: logs", nomes_j)
            self.assertNotIn("Steam: depotcache", nomes_j)
            self.assertIn("Shaders GPU: mesa_shader_cache", nomes_j)
            self.assertIn("Shaders GPU: nvidia/GLCache", nomes_j)
            self.assertIn("Shaders GPU: AMD/VkCache", nomes_j)
            # Não deve aparecer duplicado em cache geral, mas subpastas vizinhas legítimas ficam.
            nomes_c = {i.nome for i in limpeza.itens("cache")}
            self.assertEqual(nomes_c, {"app-comum", "nvidia/outro", "AMD/outro-amd"})

    def test_heronite_data_dir_relativo_ignorado(self):
        from faxina import jogos
        with mock.patch.dict(os.environ, HERONITE_DATA_DIR="relativo/heronite"):
            pastas = jogos._pastas_heronite()
        self.assertEqual(pastas, [])

    def test_symlinks_em_pais_bloqueados(self):
        from faxina import jogos
        alvo = os.path.join(self.t, "alvo-real")
        gravar(os.path.join(alvo, "GLCache", "s.bin"), b"s" * 5000)
        gravar(os.path.join(alvo, "images-cache", "i.png"), b"i" * 5000)
        gravar(os.path.join(alvo, "banners", "b.png"), b"b" * 5000)
        os.makedirs(os.path.join(self.t, ".cache"))
        os.makedirs(os.path.join(self.t, ".config"))
        os.symlink(alvo, os.path.join(self.t, ".cache", "nvidia"))
        os.symlink(alvo, os.path.join(self.t, ".config", "heroic"))
        os.symlink(alvo, os.path.join(self.t, ".cache", "lutris"))

        # HERONITE_DATA_DIR com .heronite symlink.
        custom = os.path.join(self.t, "heronite-pai")
        os.makedirs(custom)
        os.symlink(alvo, os.path.join(custom, ".heronite"))

        # Steam com steamapps symlink.
        steam = os.path.join(self.t, ".local", "share", "Steam")
        os.makedirs(steam)
        os.symlink(alvo, os.path.join(steam, "steamapps"))
        os.makedirs(os.path.join(alvo, "compatdata"))
        gravar(os.path.join(alvo, "compatdata", "777", "pfx"), b"x" * 4096)

        with mock.patch.dict(os.environ, HERONITE_DATA_DIR=custom), mock.patch.object(limpeza, "rodando", return_value=False):
            nomes_j = {i.nome for i in jogos.itens_cache()}
            self.assertNotIn("Shaders GPU: nvidia/GLCache", nomes_j)
            self.assertNotIn("Heroic: images-cache", nomes_j)
            self.assertNotIn("Lutris: banners", nomes_j)
            self.assertEqual(jogos._pastas_heronite(), [])
            self.assertEqual(jogos.itens_prefixos_orfaos(), [])

    def test_xdg_custom_e_flatpak_nao_oculto(self):
        from faxina import jogos
        cfg = os.path.join(self.t, "cfg-custom")
        data = os.path.join(self.t, "data-custom")
        gravar(os.path.join(cfg, "heroic", "images-cache", "i.png"), b"i" * 4000)
        gravar(os.path.join(data, "Steam", "logs", "s.log"), b"s" * 4000)
        gravar(os.path.join(data, "lutris", "logs", "l.log"), b"l" * 4000)
        with mock.patch.dict(os.environ, XDG_CONFIG_HOME=cfg, XDG_DATA_HOME=data), \
                mock.patch.object(limpeza, "rodando", return_value=False):
            nomes_j = {i.nome for i in jogos.itens_cache()}
        self.assertIn("Heroic: images-cache", nomes_j)
        self.assertIn("Steam: logs", nomes_j)
        self.assertIn("Lutris: l.log", nomes_j)

        # Caches com mesmo nome dentro de Flatpak NÃO devem ser ocultados por mantivel().
        fp_base = os.path.join(self.t, ".var", "app", "org.exemplo.App", "cache")
        for nome in ("mesa_shader_cache", "heronite", "lutris"):
            self.assertTrue(limpeza.mantivel(os.path.join(fp_base, nome)))

    def test_jogos_dados_vai_para_lixeira_e_nunca_apagar(self):
        steam = os.path.join(self.t, ".local", "share", "Steam")
        prefixo = os.path.join(steam, "steamapps", "compatdata", "200")
        gravar(os.path.join(prefixo, "pfx"), "save")
        item = limpeza.Item("Steam: prefixo 200", "", 10, [prefixo])
        with mock.patch.object(limpeza, "rodando", return_value=False), \
                mock.patch.object(limpeza, "apagar") as apagar, \
                mock.patch.object(limpeza, "rodar", return_value=resposta(0)) as rodar:
            restaram = limpeza.limpar({"jogos_dados": [item]})
            apagar.assert_not_called()
            rodar.assert_called_once_with(["gio", "trash", "--", prefixo], tempo=600)
            self.assertEqual(restaram, 1)  # prefixo ainda existe no mock

        # Erro do gio deve contar em restaram.
        with mock.patch.object(limpeza, "rodando", return_value=False), \
                mock.patch.object(limpeza, "rodar", return_value=resposta(1, erro="falhou")):
            self.assertEqual(limpeza.limpar({"jogos_dados": [item]}), 1)

        # Symlink deve ser recusado sem chamar gio.
        link = os.path.join(self.t, "link-prefixo")
        os.symlink(prefixo, link)
        item_link = limpeza.Item("Steam: prefixo 201", "", 10, [link])
        with mock.patch.object(limpeza, "rodando", return_value=False), \
                mock.patch.object(limpeza, "rodar") as rodar:
            self.assertEqual(limpeza.limpar({"jogos_dados": [item_link]}), 1)
            rodar.assert_not_called()

        # Launcher rodando deve recusar limpeza em limpar().
        item_ativo = limpeza.Item("Steam: logs", "", 10, [prefixo], dados=("processos", ("steam",)))
        with mock.patch.object(limpeza, "rodando", return_value=True), \
                mock.patch.object(limpeza, "apagar") as apagar:
            self.assertEqual(limpeza.limpar({"jogos_cache": [item_ativo]}), 1)
            apagar.assert_not_called()

    def test_pastas_vazias_ignoradas_com_blocos_de_diretorio_ext4(self):
        import stat as stat_mod
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        os.makedirs(os.path.join(steam, "steamapps", "compatdata", "500"))
        os.makedirs(os.path.join(steam, "steamapps", "compatdata", "501", "pfx", "drive_c"))
        gravar(os.path.join(steam, "steamapps", "compatdata", "502", "pfx"), b"x" * 4096)
        os.makedirs(os.path.join(steam, "logs"))
        os.makedirs(os.path.join(steam, "steamapps", "shadercache", "500"))
        os.makedirs(os.path.join(self.t, ".config", "heroic", "images-cache"))
        os.makedirs(os.path.join(self.t, ".cache", "lutris", "banners"))
        os.makedirs(os.path.join(self.t, ".cache", "heronite", "thumbs"))
        os.makedirs(os.path.join(self.t, ".cache", "mesa_shader_cache"))

        lstat_real = os.lstat

        def lstat_ext4(caminho, *args, **kwargs):
            st = lstat_real(caminho, *args, **kwargs)
            if stat_mod.S_ISDIR(st.st_mode):
                return os.stat_result(tuple(st), {"st_blksize": st.st_blksize, "st_blocks": 8, "st_rdev": st.st_rdev})
            return st

        with mock.patch("os.lstat", side_effect=lstat_ext4), \
                mock.patch.object(limpeza, "rodando", return_value=False):
            self.assertEqual(limpeza.ocupado(os.path.join(steam, "steamapps", "compatdata", "500")), 4096)
            orfaos = [i.nome for i in jogos.itens_prefixos_orfaos()]
            self.assertEqual(orfaos, ["Steam: prefixo 502"])
            self.assertEqual(jogos.itens_cache(), [])

    def test_xdg_relativo_ou_espacos_usa_padrao(self):
        from faxina import jogos
        with mock.patch.dict(os.environ, XDG_CACHE_HOME="relativo/cache", XDG_CONFIG_HOME="   ", XDG_DATA_HOME="rel/data"):
            self.assertEqual(jogos._pasta_cache(), os.path.join(self.t, ".cache"))
            self.assertEqual(jogos._pasta_config(), os.path.join(self.t, ".config"))
            self.assertEqual(jogos._pasta_dados(), os.path.join(self.t, ".local", "share"))
        abs_cache = os.path.join(self.t, "cache-padded")
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=f"  {abs_cache}  "):
            self.assertEqual(jogos._pasta_cache(), abs_cache)

    def test_home_symlink_permitido_mas_subpastas_bloqueadas(self):
        from faxina import jogos
        real_home = os.path.join(self.t, "real-home")
        link_home = os.path.join(self.t, "link-home")
        gravar(os.path.join(real_home, ".cache", "mesa_shader_cache", "s.bin"), b"s" * 4096)
        gravar(os.path.join(real_home, ".config", "heroic", "images-cache", "i.png"), b"i" * 4096)
        gravar(os.path.join(real_home, ".cache", "heronite", "thumbs", "t.png"), b"t" * 4096)
        os.symlink(real_home, link_home)

        with mock.patch.dict(
            os.environ,
            HOME=link_home,
            XDG_CACHE_HOME=os.path.join(link_home, ".cache"),
            XDG_CONFIG_HOME=os.path.join(link_home, ".config"),
            XDG_DATA_HOME=os.path.join(link_home, ".local", "share"),
            HERONITE_DATA_DIR="",
        ), mock.patch.object(limpeza, "rodando", return_value=False):
            nomes_j = {i.nome for i in jogos.itens_cache()}
            self.assertIn("Shaders GPU: mesa_shader_cache", nomes_j)
            self.assertIn("Heroic: images-cache", nomes_j)
            self.assertIn("Heronite: thumbs", nomes_j)

        # Se .cache ou .config dentro do HOME symlink for symlink, deve continuar bloqueado.
        fora = os.path.join(self.t, "fora-home")
        gravar(os.path.join(fora, "mesa_shader_cache", "x.bin"), b"x" * 4096)
        home2 = os.path.join(self.t, "real-home2")
        link_home2 = os.path.join(self.t, "link-home2")
        os.makedirs(home2)
        os.symlink(fora, os.path.join(home2, ".cache"))
        os.symlink(home2, link_home2)
        with mock.patch.dict(
            os.environ,
            HOME=link_home2,
            XDG_CACHE_HOME=os.path.join(link_home2, ".cache"),
            XDG_CONFIG_HOME=os.path.join(link_home2, ".config"),
            XDG_DATA_HOME=os.path.join(link_home2, ".local", "share"),
            HERONITE_DATA_DIR="",
        ), mock.patch.object(limpeza, "rodando", return_value=False):
            self.assertEqual(jogos.itens_cache(), [])

    def test_demonstracao_habilita_jogos_e_icone_existe(self):
        raiz = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        codigo = (
            "from faxina import demonstracao, limpeza; "
            "demonstracao.ativar(); "
            "assert limpeza.disponivel('jogos_cache'); "
            "assert limpeza.disponivel('jogos_dados')"
        )
        subprocess.run([sys.executable, "-B", "-c", codigo], cwd=raiz, check=True)

        from gi.repository import Gio, GLib
        gresource = os.path.join(raiz, "dados", "icones.gresource")
        with open(gresource, "rb") as arq:
            juntos = Gio.Resource.new_from_data(GLib.Bytes.new(arq.read()))
        onde = "/local/faxina/icones/scalable/actions/"
        self.assertIn("ph-game-controller-symbolic.svg", juntos.enumerate_children(onde, 0))

    def test_tela_limpeza_nixos_e_nao_mede_no_init(self):
        raiz = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        codigo = """
import importlib, sys, types
from unittest import mock

class Widget:
    def __init__(self, **kw):
        self.visible = True
        self.active = bool(kw.get("active", False))
        self.label = kw.get("label", "")
        self.sensitive = bool(kw.get("sensitive", True))
    def append(self, _w): pass
    def add_prefix(self, _w): pass
    def add_suffix(self, _w): pass
    def add_named(self, _w, _n): pass
    def set_activatable_widget(self, _w): pass
    def set_visible(self, v): self.visible = bool(v)
    def get_visible(self): return self.visible
    def set_active(self, v): self.active = bool(v)
    def get_active(self): return self.active
    def set_label(self, s): self.label = s
    def set_sensitive(self, v): self.sensitive = bool(v)
    def set_hhomogeneous(self, _v): pass
    def set_child(self, _w): pass
    def connect(self, *_a): pass

class Bin(Widget):
    pass

gtk = types.SimpleNamespace(
    Box=Widget, Button=Widget, CheckButton=Widget, Image=Widget, Stack=Widget,
    Align=types.SimpleNamespace(CENTER=0), Justification=types.SimpleNamespace(CENTER=0),
    StackTransitionType=types.SimpleNamespace(CROSSFADE=0),
)
adw = types.SimpleNamespace(ActionRow=Widget, Bin=Bin)
base_stub = types.SimpleNamespace(
    Adw=adw, Gio=types.SimpleNamespace(), GLib=types.SimpleNamespace(), Gtk=gtk, Pango=types.SimpleNamespace(),
    coluna=lambda *a, **kw: Widget(**kw),
    em_segundo_plano=lambda fn, cb: cb(fn(), None),
    esc=lambda s: s, linhas=lambda *a, **kw: Widget(**kw),
    lista=lambda *a, **kw: Widget(**kw), pagina=lambda *a, **kw: Widget(**kw),
    texto=lambda s="", *a, **kw: Widget(label=s, **kw),
)
sys.modules["faxina.base"] = base_stub
sys.modules["faxina.animacao"] = types.SimpleNamespace(Animacao=lambda *a, **kw: Widget(**kw))
sys.modules["faxina.tela_instalar"] = types.SimpleNamespace(Instalar=Widget)
sys.modules["faxina.vassoura"] = types.SimpleNamespace(desligar=lambda: None)
from faxina import fontes, limpeza, orfas
telas = importlib.import_module("faxina.telas")
telas.Orfas = lambda *a, **kw: Widget(**kw)
janela = mock.Mock(ocupado=False)
janela.telas = {"visao": mock.Mock()}
with mock.patch.object(fontes, "base_nixos", return_value=True), \
     mock.patch.object(limpeza, "disponivel", side_effect=AssertionError("disponivel no __init__")) as disp:
    tela = telas.Limpeza(janela)
assert disp.call_count == 0
assert not tela.linhas["jogos_cache"].get_visible()
assert not tela.linhas["jogos_dados"].get_visible()
assert not tela.secoes["Jogos"].get_visible()
assert "pacotes" not in tela.linhas
chamadas = []
def rodar_ja(fn, pronto):
    try:
        res, erro = fn(), None
    except Exception as e:
        res, erro = None, e
    chamadas.append(erro)
    pronto(res, erro)
itens_chamadas = {"jogos_cache": 0, "jogos_dados": 0}
def fake_itens(cid):
    if cid in itens_chamadas:
        itens_chamadas[cid] += 1
    if cid == "jogos_cache":
        return [limpeza.Item("Steam: shaders", "", 2048)]
    return []
with mock.patch.object(fontes, "base_nixos", return_value=True), \
     mock.patch.object(telas, "em_segundo_plano", side_effect=rodar_ja), \
     mock.patch.object(orfas, "procurar", return_value=[]), \
     mock.patch.object(limpeza, "itens", side_effect=fake_itens), \
     mock.patch.object(limpeza, "disponivel", return_value=True):
    tela.carregar()
    assert chamadas == [None, None], chamadas
    assert itens_chamadas == {"jogos_cache": 1, "jogos_dados": 1}, itens_chamadas
    assert tela.linhas["jogos_cache"].get_visible()
    assert not tela.linhas["jogos_dados"].get_visible()
    assert tela.secoes["Jogos"].get_visible()
    assert "jogos_cache" not in [c.id for c in tela.escolhidas()]
    assert "jogos_dados" not in [c.id for c in tela.escolhidas()]
    tela.caixas["jogos_dados"].set_active(True)
    assert "jogos_dados" not in [c.id for c in tela.escolhidas()]
    tela.caixas["jogos_cache"].set_active(True)
    assert "jogos_cache" in [c.id for c in tela.escolhidas()]
"""
        subprocess.run([sys.executable, "-B", "-c", codigo], cwd=raiz, check=True)

    def test_redteam_v0230_invariantes(self):
        from faxina import jogos

        # 1. apagar(sym_dir + '/') remove só o symlink.
        victim = os.path.join(self.t, "victim_j")
        vf = os.path.join(victim, "keep.txt")
        gravar(vf, "KEEP")
        sym = os.path.join(self.t, "sym_j")
        os.symlink(victim, sym)
        self.assertTrue(limpeza.apagar(sym + "/"))
        self.assertFalse(os.path.lexists(sym))
        self.assertTrue(os.path.exists(vf))

        # 2. disco_local rejeita /dev/fuse.
        self.assertFalse(limpeza.disco_local("/dev/fuse", "/mnt/gdrive"))

        # 3. appmanifest case-insensitive + divergência filename vs appid falha fechado.
        steam = os.path.join(self.t, ".local", "share", "Steam")
        sa = os.path.join(steam, "steamapps")
        gravar(os.path.join(sa, "compatdata", "440", "pfx"), b"x" * 4096)
        gravar(os.path.join(sa, "AppManifest_440.acf"), '"AppState" { "appid" "440" }')
        with mock.patch.object(limpeza, "rodando", return_value=False):
            self.assertEqual(jogos.itens_prefixos_orfaos(), [])
        gravar(os.path.join(sa, "appmanifest_570.acf"), '"AppState" { "appid" "999" }')
        self.assertIsNone(jogos.appids_instalados([steam]))

        # 4. EC-003: bloco adicional sem `path` em libraryfolders.vdf falha fechado mesmo havendo bloco válido.
        gravar(os.path.join(sa, "libraryfolders.vdf"), f'"libraryfolders" {{ "0" {{ "path" "{steam}" }} "1" {{ "apps" {{ "440" "1" }} }} }}')
        self.assertIsNone(jogos.ler_bibliotecas_steam(steam))

        # 5. rodando() detecta wrappers NixOS truncados e python -wrapped.
        fake_proc = os.path.join(self.t, "proc_nix")
        gravar(os.path.join(fake_proc, "101", "comm"), ".heroicgameslau\n")
        gravar(os.path.join(fake_proc, "101", "cmdline"), b"/nix/store/x/bin/.heroicgameslauncher-wrapped\x00")
        gravar(os.path.join(fake_proc, "102", "comm"), "python3.12\n")
        gravar(os.path.join(fake_proc, "102", "cmdline"), b"/nix/store/py/bin/python3.12\x00-s\x00/nix/store/l/bin/.lutris-wrapped\x00")
        self.assertTrue(limpeza.rodando(("heroic", "heroicgameslauncher", "heroic-bin"), raiz=fake_proc))
        self.assertTrue(limpeza.rodando(("lutris",), raiz=fake_proc))

        # 6. HERONITE_DATA_DIR bloqueia ~/.ssh e diretório externo fora de $HOME.
        ssh_h = os.path.join(self.t, ".ssh", ".heronite", "cache", "sub")
        gravar(os.path.join(ssh_h, "f"), b"x" * 4096)
        with mock.patch.dict(os.environ, HERONITE_DATA_DIR=os.path.join(self.t, ".ssh")):
            self.assertFalse(jogos.cache_seguro_para_apagar(ssh_h))
        with tempfile.TemporaryDirectory() as ext:
            ext_h = os.path.join(ext, ".heronite", "cache", "sub")
            gravar(os.path.join(ext_h, "f"), b"x" * 4096)
            with mock.patch.dict(os.environ, HERONITE_DATA_DIR=ext):
                self.assertFalse(jogos.cache_seguro_para_apagar(ext_h))

    def test_redteam_r1_vdf_acf_glob_unicode_e_legado(self):
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        lib_colchetes = os.path.join(self.t, "Games [SSD]")
        lib_legado = os.path.join(self.t, "GamesLegado")
        gravar(os.path.join(steam, "steamapps", "compatdata", "555", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "666", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "777", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", str(2**31 + 5), "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "²", "pfx"), b"x" * 4096)
        gravar(os.path.join(steam, "steamapps", "compatdata", "١٢٣", "pfx"), b"x" * 4096)
        gravar(os.path.join(lib_colchetes, "steamapps", "appmanifest_555.acf"),
               '"AppState" {\n // "appid" "999"\n "name" "appid 999"\n "appid" "555"\n "nested" { "appid" "888" }\n}')
        gravar(os.path.join(lib_legado, "steamapps", "appmanifest_777.acf"), '"AppState" { "appid" "777" }')
        vdf = (
            '"libraryfolders" {\n'
            f'  "0" {{ "path" "{steam}" "apps" {{ "666" "1" }} }}\n'
            f'  "1" {{ "path" "{lib_colchetes}" }}\n'
            f'  "2" "{lib_legado}"\n'
            '}\n'
        )
        gravar(os.path.join(steam, "steamapps", "libraryfolders.vdf"), vdf)
        with mock.patch.object(limpeza, "rodando", return_value=False):
            self.assertEqual(jogos.itens_prefixos_orfaos(), [])
        gravar(os.path.join(lib_legado, "steamapps", "appmanifest_huge.acf"), f'"AppState" {{ "appid" "{"1" * 4500}" }}')
        self.assertIsNone(jogos.appids_instalados([lib_legado]))
        gravar(os.path.join(lib_legado, "steamapps", "appmanifest_huge.acf"),
               '"AppState" { "appid" "1" "appid" "2" }')
        self.assertIsNone(jogos.appids_instalados([lib_legado]))
        with mock.patch("os.listdir", side_effect=PermissionError(13, "denied")):
            self.assertIsNone(jogos.appids_instalados([lib_colchetes]))

    def test_redteam_r1_toctou_symlinks_processos_e_disponivel(self):
        from faxina import jogos
        steam = os.path.join(self.t, ".local", "share", "Steam")
        prefixo = os.path.join(steam, "steamapps", "compatdata", "300")
        gravar(os.path.join(prefixo, "pfx"), b"x" * 4096)
        with mock.patch.object(limpeza, "rodando", return_value=False):
            itens_o = jogos.itens_prefixos_orfaos()
        self.assertEqual(len(itens_o), 1)
        with mock.patch.object(limpeza, "rodando", return_value=True), \
                mock.patch.object(limpeza, "rodar") as rodar:
            self.assertEqual(limpeza.limpar({"jogos_dados": itens_o}), 1)
            rodar.assert_not_called()
        gravar(os.path.join(steam, "steamapps", "appmanifest_300.acf"), '"AppState" { "appid" "300" }')
        with mock.patch.object(limpeza, "rodando", return_value=False), \
                mock.patch.object(limpeza, "rodar") as rodar:
            self.assertEqual(limpeza.limpar({"jogos_dados": itens_o}), 1)
            rodar.assert_not_called()
        fora = os.path.join(self.t, "fora_gl")
        sentinela = os.path.join(fora, "GLCache", "keep.bin")
        gravar(sentinela, b"KEEP" * 1024)
        nv = os.path.join(self.t, ".cache", "nvidia")
        os.makedirs(nv, exist_ok=True)
        shutil.rmtree(nv)
        os.symlink(fora, nv)
        item_nv = limpeza.Item("Shaders GPU: nvidia/GLCache", "", 4096, [os.path.join(nv, "GLCache")])
        self.assertEqual(limpeza.limpar({"jogos_cache": [item_nv]}), 1)
        self.assertTrue(os.path.exists(sentinela))
        # Pasta de shader vazia não deixa disponivel=True.
        mesa_vazia = os.path.join(self.t, ".cache", "mesa_shader_cache")
        os.makedirs(mesa_vazia, exist_ok=True)
        self.assertFalse(limpeza.disponivel("jogos_cache"))
        self.assertFalse(limpeza.disponivel("jogos_dados"))
        gravar(os.path.join(self.t, ".local", "share", "bottles", "temp", "dl.exe"), b"b" * 4096)
        gravar(os.path.join(self.t, ".local", "share", "PrismLauncher", "cache", "assets", "a"), b"p" * 4096)
        por_nome = {i.nome: i.dados for i in jogos.itens_cache()}
        self.assertEqual(por_nome["Bottles: dl.exe"], ("processos", ("bottles",)))
        self.assertEqual(por_nome["Prism Launcher: assets"], ("processos", ("prismlauncher",)))
        proc = os.path.join(self.t, "fake_proc")
        gravar(os.path.join(proc, "123", "comm"), "heroicgameslaun\n")
        self.assertTrue(limpeza.rodando(("heroicgameslauncher",), proc))
        self.assertTrue(limpeza.tem_montagem(self.t, os.path.join(self.t, "nao_existe")))
        with mock.patch.dict(os.environ, XDG_CACHE_HOME="rel/cache"):
            self.assertEqual(limpeza.pasta_cache(), jogos._pasta_cache())
        os.unlink(nv)

    def test_r2_vdf_iterativo_fifo_nul_xdg_flatpak_toctou_rodando_e_mutantes(self):
        from faxina import jogos
        # 1. _parse_vdf iterativo rejeita aninhamento profundo sem RecursionError; rejeita NUL, '}' solto e string aberta; preserva escape desconhecido.
        profundo = ('"a" {' * 1200) + ('}' * 1200)
        self.assertIsNone(jogos._parse_vdf(profundo))
        self.assertIsNone(jogos._parse_vdf('"libraryfolders" { "0" { "path" "/tmp/bad\x00path" } }'))
        self.assertIsNone(jogos._parse_vdf('"a" "b" }'))
        self.assertIsNone(jogos._parse_vdf('"a" "b'))
        self.assertEqual(jogos._parse_vdf('"k" "/tmp/a\\xb"'), [("k", r"/tmp/a\xb")])

        # 2. _ler_vdf_arquivo() recusa FIFO sem travar, symlink, UTF-8 inválido e arquivo > MAX_VDF_BYTES.
        fifo = os.path.join(self.t, "fifo.vdf")
        os.mkfifo(fifo)
        self.assertIsNone(jogos._ler_vdf_arquivo(fifo))
        bad_utf8 = os.path.join(self.t, "bad.vdf")
        with open(bad_utf8, "wb") as arq:
            arq.write(b'"a" "\xff\xfe"')
        self.assertIsNone(jogos._ler_vdf_arquivo(bad_utf8))
        real_vdf = os.path.join(self.t, "real.vdf")
        gravar(real_vdf, '"k" "v"')
        sym_vdf = os.path.join(self.t, "sym.vdf")
        os.symlink(real_vdf, sym_vdf)
        self.assertIsNone(jogos._ler_vdf_arquivo(sym_vdf))
        with mock.patch.object(jogos, "MAX_VDF_BYTES", 4):
            self.assertIsNone(jogos._ler_vdf_arquivo(real_vdf))

        # 3. _pasta_xdg / _xdg_dir rejeitam symlink + '..' apontando para '/' ou HOME.
        sym_root = os.path.join(self.t, "sym_root")
        sym_home = os.path.join(self.t, "sym_home")
        os.symlink("/", sym_root)
        os.symlink(self.t, sym_home)
        for ruim in (f"{sym_root}/etc/..", f"{sym_home}/x/..", sym_home, "/", self.t):
            with mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=ruim):
                self.assertEqual(limpeza.pasta_cache(), os.path.join(self.t, ".cache"), ruim)
                self.assertEqual(jogos._pasta_cache(), os.path.join(self.t, ".cache"), ruim)

        # 4. _raizes_steam() recusa ~/.steam/steam -> HOME, fuga de HOME e ~/.local/share symlinked.
        steam_dir = os.path.join(self.t, ".steam")
        os.makedirs(steam_dir, exist_ok=True)
        steam_link = os.path.join(steam_dir, "steam")
        os.symlink(self.t, steam_link)
        self.assertNotIn(self.t, jogos._raizes_steam())
        os.unlink(steam_link)
        fora_st = os.path.join(self.t, "..", "fora_steam_nao_existe")
        os.symlink(fora_st, steam_link)
        self.assertEqual(jogos._raizes_steam(), [])
        os.unlink(steam_link)

        # 5. Flatpak Lutris e Bottles ficam só em jogos_cache (sem dupla contagem em cache).
        lut_fp = os.path.join(self.t, ".var", "app", "net.lutris.Lutris", "cache", "lutris", "banners", "a.png")
        bot_fp = os.path.join(self.t, ".var", "app", "com.usebottles.bottles", "cache", "dxvk", "b.bin")
        gravar(lut_fp, b"L" * 4096)
        gravar(bot_fp, b"B" * 4096)
        with mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=self.t + "/.cache"):
            caminhos_cache = [c for it in limpeza.itens("cache") for c in it.caminhos]
            self.assertNotIn(os.path.dirname(os.path.dirname(lut_fp)), caminhos_cache)
            self.assertNotIn(os.path.dirname(bot_fp), caminhos_cache)
            caminhos_jogos = [c for it in limpeza.itens("jogos_cache") for c in it.caminhos]
            self.assertIn(os.path.dirname(lut_fp), caminhos_jogos)
            self.assertIn(os.path.dirname(bot_fp), caminhos_jogos)

        # 6. cache_seguro_para_apagar() recusa arquivo fora da allow-list (ex.: ~/.ssh/id_ed25519).
        ssh_key = os.path.join(self.t, ".ssh", "id_ed25519")
        gravar(ssh_key, "KEY")
        self.assertFalse(jogos.cache_seguro_para_apagar(ssh_key))

        # 7. Anti-TOCTOU dir_fd em jogos_cache: troca de pai por symlink após validação não apaga vítima.
        mesa = os.path.join(self.t, ".cache", "mesa_shader_cache")
        gravar(os.path.join(mesa, "a"), "1")
        vit = os.path.join(self.t, "vit_nv")
        gravar(os.path.join(vit, "GLCache", "KEEP.txt"), "VIVA")
        nv = os.path.join(self.t, ".cache", "nvidia")
        os.makedirs(os.path.join(nv, "GLCache"), exist_ok=True)
        gravar(os.path.join(nv, "GLCache", "x"), "1")
        with mock.patch.dict(os.environ, HOME=self.t, XDG_CACHE_HOME=self.t + "/.cache"):
            self.assertTrue(jogos.cache_seguro_para_apagar(os.path.join(nv, "GLCache")))
            shutil.rmtree(nv)
            os.symlink(vit, nv)
            self.assertFalse(limpeza._apagar_jogo_cache(os.path.join(nv, "GLCache"), self.t))
            self.assertTrue(os.path.exists(os.path.join(vit, "GLCache", "KEEP.txt")))
        os.unlink(nv)

        # 8. jogos_dados TOCTOU: compatdata trocado por symlink não chama gio trash.
        st_root = os.path.join(self.t, ".local", "share", "Steam")
        gravar(os.path.join(st_root, "steamapps", "libraryfolders.vdf"), f'"libraryfolders" {{ "0" {{ "path" "{st_root}" }} }}')
        compat = os.path.join(st_root, "steamapps", "compatdata")
        pfx = os.path.join(compat, "300")
        gravar(os.path.join(pfx, "pfx"), "1")
        vit_c = os.path.join(self.t, "vit_compat")
        gravar(os.path.join(vit_c, "300", "SAVE"), "KEEP")
        with mock.patch.dict(os.environ, HOME=self.t, XDG_DATA_HOME=self.t + "/.local/share"):
            itens_o = jogos.itens_prefixos_orfaos()
            self.assertEqual([i.caminhos[0] for i in itens_o], [pfx])
            shutil.rmtree(compat)
            os.symlink(vit_c, compat)
            with mock.patch.object(limpeza, "rodar") as rodar:
                self.assertEqual(limpeza.limpar({"jogos_dados": itens_o}), 1)
                rodar.assert_not_called()
            self.assertTrue(os.path.exists(os.path.join(vit_c, "300", "SAVE")))

        # 9. rodando(): PrismLauncher case-insensitive, Bottles/Lutris em Python, sem falso positivo em python3 -c.
        proc = os.path.join(self.t, "fake_proc_r2")
        gravar(os.path.join(proc, "10", "comm"), "PrismLauncher\n")
        self.assertTrue(limpeza.rodando(("prismlauncher",), proc))
        gravar(os.path.join(proc, "11", "comm"), "python3\n")
        with open(os.path.join(proc, "11", "cmdline"), "wb") as arq:
            arq.write(b"python3\x00/app/bin/bottles\x00")
        self.assertTrue(limpeza.rodando(("bottles",), proc))
        with open(os.path.join(proc, "11", "cmdline"), "wb") as arq:
            arq.write(b"python3\x00-c\x00print('lutris')\x00")
        self.assertFalse(limpeza.rodando(("lutris",), proc))
        with open(os.path.join(proc, "11", "cmdline"), "wb") as arq:
            arq.write(b"python3\x00-m\x00lutris\x00")
        self.assertTrue(limpeza.rodando(("lutris",), proc))

        # 10. Mata M10/M11/M14/M15/M20: VDF dup path, bloco sem path, _seguro mount/protegido, appmanifest symlink.
        lib_dup = os.path.join(self.t, "lib_dup")
        gravar(os.path.join(lib_dup, "steamapps", "libraryfolders.vdf"),
               f'"libraryfolders" {{ "0" {{ "path" "{lib_dup}" "path" "{lib_dup}" }} }}')
        self.assertIsNone(jogos.ler_bibliotecas_steam(lib_dup))
        gravar(os.path.join(lib_dup, "steamapps", "libraryfolders.vdf"),
               '"libraryfolders" { "0" { "label" "sem_path" } }')
        self.assertIsNone(jogos.ler_bibliotecas_steam(lib_dup))
        alvo_m = os.path.join(self.t, "alvo_m")
        os.makedirs(alvo_m, exist_ok=True)
        with mock.patch.object(jogos.os.path, "ismount", return_value=True):
            self.assertFalse(jogos._seguro(alvo_m, [], self.t))
        self.assertFalse(jogos._seguro(alvo_m, [alvo_m], self.t))
        acf_sym = os.path.join(lib_dup, "steamapps", "appmanifest_55.acf")
        os.symlink(os.path.join(self.t, "real.vdf"), acf_sym)
        self.assertIsNone(jogos.appids_instalados([lib_dup]))

        # 11. HERONITE_DATA_DIR funciona sob HOME symlinked.
        real_h = os.path.join(self.t, "real_h")
        link_h = os.path.join(self.t, "link_h")
        os.makedirs(real_h)
        os.symlink(real_h, link_h)
        hd = os.path.join(link_h, "custom_heronite")
        gravar(os.path.join(hd, ".heronite", "cache", "img", "a.png"), b"H" * 4096)
        with mock.patch.dict(os.environ, HOME=link_h, XDG_CACHE_HOME=link_h + "/.cache", HERONITE_DATA_DIR=hd):
            self.assertEqual(len(jogos._pastas_heronite()), 1)

        # 12. Round 3: NUL em comentário VDF, AppID 0 em prefixo_orfao_seguro, bibliotecas Steam compartilhadas, flags Python em rodando() e _apagar_arvore_fd iterativo.
        self.assertIsNone(jogos._parse_vdf('"a" "b" // c\x00x\n"c" "d"'))
        # Dual Steam roots sharing a library: app 300 in Flatpak apps_vdf protects native view.
        st_nat = os.path.join(self.t, ".local", "share", "Steam")
        st_fp = os.path.join(self.t, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")
        ext_lib = os.path.join(self.t, "ext_steam_lib")
        gravar(os.path.join(ext_lib, "steamapps", "compatdata", "300", "pfx"), "1")
        gravar(os.path.join(ext_lib, "steamapps", "compatdata", "0", "pfx"), "1")
        gravar(os.path.join(st_nat, "steamapps", "libraryfolders.vdf"),
               f'"libraryfolders" {{ "0" {{ "path" "{st_nat}" }} "1" {{ "path" "{ext_lib}" }} }}')
        gravar(os.path.join(st_fp, "steamapps", "libraryfolders.vdf"),
               f'"libraryfolders" {{ "0" {{ "path" "{st_fp}" }} "1" {{ "path" "{ext_lib}" "apps" {{ "300" "123" }} }} }}')
        with mock.patch.dict(os.environ, HOME=self.t, XDG_DATA_HOME=self.t + "/.local/share"):
            self.assertEqual(jogos.itens_prefixos_orfaos(), [])
            self.assertFalse(jogos.prefixo_orfao_seguro(os.path.join(ext_lib, "steamapps", "compatdata", "300"), []))
            self.assertFalse(jogos.prefixo_orfao_seguro(os.path.join(ext_lib, "steamapps", "compatdata", "0"), []))
        # rodando() Python flags -W, -X, --check-hash-based-pycs, -m<mod>, -c<script>.
        for cmdline, esperado in (
            (b"python3\x00-W\x00ignore\x00-m\x00lutris\x00", True),
            (b"python3\x00-X\x00dev\x00/usr/bin/lutris\x00", True),
            (b"python3\x00-mlutris\x00", True),
            (b"python3\x00--check-hash-based-pycs\x00always\x00-m\x00bottles\x00", True),
            (b"python3\x00-cpass\x00lutris\x00", False),
        ):
            with open(os.path.join(proc, "11", "cmdline"), "wb") as arq:
                arq.write(cmdline)
            self.assertEqual(limpeza.rodando(("lutris", "bottles"), proc), esperado, cmdline)
        # _apagar_arvore_fd iterativo suporta árvore mais funda que recursionlimit.
        deep_root = os.path.join(self.t, "deep_fd")
        cur = deep_root
        for _ in range(80):
            cur = os.path.join(cur, "d")
        gravar(os.path.join(cur, "f.txt"), "1")
        import sys
        old_lim = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(150)
            self.assertTrue(limpeza._apagar_jogo_cache(deep_root, self.t))
        finally:
            sys.setrecursionlimit(old_lim)
        self.assertFalse(os.path.exists(deep_root))

    def test_biblioteca_desmontada_com_apps_appinfo_e_proton(self):
        import struct
        from faxina import jogos

        def kv_bytes(appid, nome, tipo):
            # strings: 0=appinfo, 1=common, 2=name, 3=type
            b = bytearray()
            b += bytes([0]) + struct.pack("<I", 0)  # appinfo {
            b += bytes([0]) + struct.pack("<I", 1)  # common {
            b += bytes([1]) + struct.pack("<I", 2) + nome.encode("utf-8") + b"\x00"
            b += bytes([1]) + struct.pack("<I", 3) + tipo.encode("utf-8") + b"\x00"
            b += bytes([8, 8])  # }}
            return bytes(b)

        def montar_v41(itens):
            strs = b"appinfo\x00common\x00name\x00type\x00"
            corpo = bytearray()
            for appid, nome, tipo in itens:
                kv = kv_bytes(appid, nome, tipo)
                hdr_entry = b"\x00" * 60
                corpo += struct.pack("<II", appid, len(hdr_entry) + len(kv)) + hdr_entry + kv
            corpo += struct.pack("<I", 0)
            st_off = 16 + len(corpo)
            return struct.pack("<IIq", 0x07564429, 1, st_off) + bytes(corpo) + struct.pack("<I", 4) + strs

        def montar_v42(itens, inflar_ultimo=0):
            strs = b"appinfo\x00common\x00name\x00type\x00"
            n_apps = len(itens)
            table_end = n_apps * 80
            entries = bytearray()
            blobs = bytearray()
            for idx, (appid, nome, tipo) in enumerate(itens):
                kv = kv_bytes(appid, nome, tipo)
                off = len(blobs)
                blobs += kv
                sz = len(kv) + (inflar_ultimo if idx == n_apps - 1 else 0)
                entries += struct.pack("<III", appid, off, sz) + b"\x00" * 68
            cab = struct.pack("<8I", 0x0756442A, 1, 0xDE, 256, n_apps, table_end, 4, len(strs)) + b"\x00" * 12
            return cab + bytes(entries) + strs + b"\x00" * 20 + bytes(blobs)

        steam = os.path.join(self.t, ".local", "share", "Steam")
        sa = os.path.join(steam, "steamapps")
        lib_off = os.path.join(self.t, "disco-desmontado")
        gravar(os.path.join(sa, "compatdata", "2502760", "pfx"), b"w" * 4096)  # órfão (Wolvesville)
        gravar(os.path.join(sa, "compatdata", "2180100", "pfx"), b"h" * 4096)  # Proton Hotfix (Tool)
        gravar(os.path.join(sa, "compatdata", "3400930", "pfx"), b"g" * 4096)  # instalado na lib desmontada
        gravar(os.path.join(sa, "compatdata", "777001", "pfx"), b"r" * 4096)   # jogo cujo nome começa com Proton
        gravar(os.path.join(sa, "compatdata", "888002", "pfx"), b"s" * 4096)   # sem appinfo (fallback)
        gravar(os.path.join(sa, "shadercache", "100", "cache.bin"), b"c" * 4096)
        gravar(os.path.join(sa, "appmanifest_100.acf"), '"AppState" { "appid" "100" "name" "Jogo Teste" }')

        # Biblioteca desmontada COM bloco apps: mantém lib montada e protege 3400930.
        gravar(
            os.path.join(sa, "libraryfolders.vdf"),
            f'"libraryfolders" {{ "0" {{ "path" "{steam}" }} "1" {{ "path" "{lib_off}" "apps" {{ "3400930" "1" }} }} }}',
        )
        # appinfo v42 com inflar_ultimo=20 reproduzindo exatamente o caso do Proton Hotfix.
        gravar(
            os.path.join(steam, "appcache", "appinfo", "appinfo_de.vdf"),
            montar_v42([(2502760, "Wolvesville", "Game"), (2180100, "Proton Hotfix", "Tool")], inflar_ultimo=20),
        )
        # appinfo v41 com jogo chamado "Proton Racer" (type=Game não deve ser ocultado).
        gravar(
            os.path.join(steam, "appcache", "appinfo.vdf"),
            montar_v41([(777001, "Proton Racer", "Game")]),
        )
        with mock.patch.object(limpeza, "rodando", return_value=False):
            orfaos = jogos.itens_prefixos_orfaos()
            nomes = sorted(i.nome for i in orfaos)
            self.assertEqual(nomes, [
                "Steam: prefixo 888002",
                "Steam: prefixo Proton Racer - 777001",
                "Steam: prefixo Wolvesville - 2502760",
            ])
            self.assertFalse(jogos.prefixo_orfao_seguro(os.path.join(sa, "compatdata", "2180100"), []))
            self.assertFalse(jogos.prefixo_orfao_seguro(os.path.join(sa, "compatdata", "3400930"), []))
            self.assertTrue(jogos.prefixo_orfao_seguro(os.path.join(sa, "compatdata", "2502760"), []))
            shaders = [i.nome for i in jogos.itens_cache() if i.nome.startswith("Steam: shader")]
            self.assertEqual(shaders, ["Steam: shader Jogo Teste - 100"])

        # apps inválido (string em vez de bloco): fail closed.
        gravar(
            os.path.join(sa, "libraryfolders.vdf"),
            f'"libraryfolders" {{ "0" {{ "path" "{steam}" }} "1" {{ "path" "{lib_off}" "apps" "invalido" }} }}',
        )
        self.assertIsNone(jogos.ler_bibliotecas_steam(steam))

        # appinfo corrompido: não quebra, cai para AppID puro.
        gravar(os.path.join(steam, "appcache", "appinfo.vdf"), b"corrompido")
        gravar(os.path.join(steam, "appcache", "appinfo", "appinfo_de.vdf"), b"curto")
        gravar(
            os.path.join(sa, "libraryfolders.vdf"),
            f'"libraryfolders" {{ "0" {{ "path" "{steam}" }} "1" {{ "path" "{lib_off}" "apps" {{ "3400930" "1" }} }} }}',
        )
        with mock.patch.object(limpeza, "rodando", return_value=False):
            nomes_fb = sorted(i.nome for i in jogos.itens_prefixos_orfaos())
            self.assertIn("Steam: prefixo 2502760", nomes_fb)
            self.assertNotIn("Steam: prefixo 3400930", nomes_fb)


class NixOS(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        troca = mock.patch.object(nix, "base", return_value=True)
        troca.start()
        self.addCleanup(troca.stop)

    def test_ter_o_nix_nao_faz_um_nixos(self):
        for existe, texto, certo in ((True, "", True), (False, 'ID=nixos\n', True), (False, 'ID="nixos"\n', True), (False, "ID=ubuntu\nID_LIKE=debian\n", False),
                                     (False, "ID=outro\nNAME=parecido com nixos\n", False)):
            e_nixos.cache_clear()
            with mock.patch.object(nix.os.path, "exists", return_value=existe), mock.patch("builtins.open", mock.mock_open(read_data=texto)):
                self.assertEqual(e_nixos(), certo, texto)
        e_nixos.cache_clear()

    def test_apt_instalado_pelo_nix_nao_manda_no_sistema(self):
        with mock.patch.object(f.shutil, "which", side_effect=lambda n: "/run/current-system/sw/bin/" + n):
            self.assertEqual((f.base_debian(), f.base_fedora(), f.suportado()), (False, False, True))
            self.assertEqual(f.listar_sistema(), [])

    def test_nada_chama_o_apt(self):
        with mock.patch.object(atualizacoes, "rodar") as rodar:
            atualizacoes.buscar_de_novo()
        rodar.assert_not_called()

    def test_nao_diz_que_esta_tudo_atualizado(self):
        r = verificacao.de_atualizacoes(atualizacoes.Busca())
        self.assertEqual(r.estado, verificacao.INFO)
        self.assertIn("configuração", r.titulo)

    def test_limpeza_so_com_o_que_existe(self):
        ids = {c.id for c in limpeza.categorias()}
        self.assertFalse(ids & {"pacotes", "sobras", "snaps"})
        self.assertLessEqual({"lixeira", "falhas", "registros"}, ids)
        texto = limpeza.comando_raiz({c.id for c in limpeza.CATEGORIAS})[3]
        self.assertNotIn("/usr/bin", texto)
        self.assertNotIn("apt", texto)
        self.assertIn("/run/current-system/sw/bin/find /var/log/journal", texto)
        self.assertEqual(limpeza.comando_raiz({"pacotes", "sobras", "snaps"}), [])

    def test_servico_so_pela_configuracao(self):
        s = servicos.Servico("cups.service", "CUPS", True, True, False)
        with mock.patch.object(servicos, "rodar") as rodar:
            self.assertRaisesRegex(f.Falha, "configuração", servicos.alternar, s, False)
        rodar.assert_not_called()

    def test_na_loja_o_faxina_nao_se_troca(self):
        with mock.patch.object(novaversao, "RAIZ", "/nix/store/abc-faxina-0.20.0/share/faxina"), mock.patch.object(novaversao.appimage, "caminho", return_value=""):
            self.assertEqual(novaversao.forma(), novaversao.NIX)
            with mock.patch.object(novaversao, "procurar", return_value=novaversao.Lancamento("99.0.0", {})), mock.patch.object(novaversao, "rodar") as rodar:
                self.assertRaisesRegex(f.Falha, "por onde você instalou", novaversao.atualizar)
            rodar.assert_not_called()

    def test_lembrete_so_com_endereco_fixo(self):
        for achado, certo in ((None, []), ("/nix/store/abc-faxina/bin/faxina", []), ("/run/current-system/sw/bin/faxina", ["/run/current-system/sw/bin/faxina"])):
            with mock.patch.object(lembrete.shutil, "which", side_effect=lambda n, achado=achado: achado if n == "faxina" else "/bin/" + n):
                self.assertEqual((lembrete.programa(), lembrete.disponivel()), (certo, bool(certo)))
                if not certo:
                    self.assertRaises(f.Falha, lembrete.definir, "mes")

    def test_reiniciar_so_quando_o_kernel_muda(self):
        for onde, kernel in (("ligado", "k1"), ("igual", "k1"), ("novo", "k2")):
            gravar(f"{self.t}/{kernel}", "x")
            os.makedirs(f"{self.t}/{onde}")
            os.symlink(f"{self.t}/{kernel}", f"{self.t}/{onde}/kernel")
        self.assertFalse(nix.falta_reiniciar(self.t + "/ligado", self.t + "/igual"))
        self.assertTrue(nix.falta_reiniciar(self.t + "/ligado", self.t + "/novo"))
        self.assertFalse(nix.falta_reiniciar(self.t + "/ligado", self.t + "/nada"))

    def test_programa_embrulhado(self):
        for nome, certo in ((".firefox-wrapped", "firefox"), (".zen-beta-wrapped_", "zen-beta"), ("firefox", "firefox"), (".oculto", ".oculto")):
            self.assertEqual(processos.sem_embrulho(nome), certo)
        self.assertTrue(processos.protegido(processos.sem_embrulho(".Hyprland-wrapped")))

    def test_programa_embrulhado_conta_como_aberto(self):
        """O sistema corta o nome do processo em 15 letras, e o embrulho do Nix ocupa parte delas."""
        for comm, certo in ((".vlc-wrapped", "vlc"), (".firefox-wrappe", "firefox"), (".zen-beta-wrapp", "zen-beta"), (".librewolf-wrap", "librewolf"),
                            (".oculto", ".oculto"), ("soffice.bin", "soffice.bin"), ("microsoft-edge-", "microsoft-edge-")):
            self.assertEqual(processos.nome_do_processo(comm), certo)
        gravar(self.t + "/proc/7/comm", ".vlc-wrapped\n")
        self.assertTrue(limpeza.rodando(("vlc",), self.t + "/proc"))
        self.assertFalse(limpeza.rodando(("soffice.bin",), self.t + "/proc"))
        gravar(self.t + "/proc/8/stat", "8 (.zen-beta-wrapp) S 1 " + " ".join(["0"] * 17) + " 55 0 0\n")
        os.makedirs(self.t + "/proc/8/fd")
        zen = next(processos_ for nome, _, processos_, _ in navegadores.MOZILLA if nome == "Zen")
        nav = navegadores.Navegador("Zen", (), True, self.t, [], zen)
        self.assertEqual(navegadores.donos(nav, self.t + "/proc"), [(8, 55)])

    def test_sem_permissao_para_pedir_a_senha(self):
        """A partir do NixOS 26.11, o pkexec só funciona se a configuração ligar."""
        frase = f.resumo_erro(resposta(127, erro="pkexec must be setuid root\n"))
        self.assertIn("security.polkit.enablePkexecWrapper", frase)
        self.assertNotIn("setuid", frase)

    def test_programa_aberto_direto_da_loja(self):
        """O NixOS abre a sessão gráfica por um arquivo solto na loja, e o endereço dele aparecia na tela de Processos."""
        ident = "ma2v42ziw97kw7c66msq2h30zickaphr"
        gravar(self.t + "/proc/7/cmdline", f"/bin/sh\0/nix/store/{ident}-xsession-wrapper\0")
        gravar(self.t + "/proc/8/cmdline", f"/nix/store/{ident}-meu-programa\0")
        leitor = processos.Leitor(self.t + "/proc", object())
        self.assertEqual([leitor.nome_de(p, "x") for p in ("7", "8")], ["xsession-wrapper", "meu-programa"])
        self.assertTrue(processos.protegido("xsession-wrapper") and processos.protegido("xsession"))

    def test_inicializacao_nao_guarda_endereco_da_loja(self):
        origem = self.t + "/sistema/a.desktop"
        gravar(origem, "[Desktop Entry]\nType=Application\nName=A\nExec=/nix/store/abc-a-1.0/bin/a --oi\n")
        with mock.patch.object(inicio.shutil, "which", side_effect=lambda n: "/run/current-system/sw/bin/a" if n == "a" else None), \
                mock.patch.object(inicio, "pastas_do_sistema", return_value=[self.t + "/sistema"]):
            inicio.alternar(inicio.listar(self.t + "/meu")[0], False, self.t + "/meu")
            with open(self.t + "/meu/a.desktop", encoding="utf-8") as arq:
                self.assertIn("\nExec=a --oi\n", arq.read())
            item = inicio.listar(self.t + "/meu")[0]
            self.assertFalse(item.ativo)
            inicio.alternar(item, True, self.t + "/meu")
            self.assertFalse(os.path.exists(self.t + "/meu/a.desktop"))
            self.assertTrue(inicio.listar(self.t + "/meu")[0].ativo)

    def test_ligar_de_novo_nao_apaga_o_que_a_pessoa_mudou(self):
        sistema, meu = self.t + "/sistema/a.desktop", self.t + "/meu/a.desktop"
        original = "[Desktop Entry]\nType=Application\nName=A\nExec=/nix/store/novo-a-2.0/bin/a --oi\n"
        gravar(sistema, original)
        desligado = inicio.CHAVE + "=false\nHidden=true\n"
        with mock.patch.object(inicio.shutil, "which", return_value=None), mock.patch.object(inicio, "pastas_do_sistema", return_value=[self.t + "/sistema"]):
            for copia, mudou in ((original.replace("novo-a-2.0", "velho-a-1.0") + desligado, ""),  # só o endereço envelheceu
                                (original.replace("--oi", "--escondido") + desligado, "--escondido"),
                                 (original + "X-GNOME-Autostart-Delay=30\n" + desligado, "Delay=30")):
                gravar(meu, copia)
                inicio.alternar(inicio.listar(self.t + "/meu")[0], True, self.t + "/meu")
                self.assertEqual(os.path.exists(meu), bool(mudou), copia)
                self.assertTrue(inicio.listar(self.t + "/meu")[0].ativo)
                if mudou:
                    with open(meu, encoding="utf-8") as arq:
                        self.assertIn(mudou, arq.read())

    def test_atalho_do_home_manager_fica_como_esta(self):
        gravar(self.t + "/loja/a.desktop", "[Desktop Entry]\nType=Application\nName=A\nExec=/sumiu/a\n")
        os.makedirs(self.t + "/meu")
        os.symlink(self.t + "/loja/a.desktop", self.t + "/meu/a.desktop")
        with mock.patch.object(nix, "LOJA", self.t + "/loja"):
            item = inicio.listar(self.t + "/meu", self.t + "/nada")[0]
            self.assertRaisesRegex(ValueError, "Home Manager", inicio.alternar, item, False, self.t + "/meu")
            self.assertEqual(f.listar_local(self.t + "/meu"), [])
        self.assertTrue(os.path.islink(self.t + "/meu/a.desktop"))

    def programa_do_nix(self, nome, atalho):
        """Um perfil do Nix com um programa, como o do sistema ou o do Home Manager."""
        gravar(f"{self.t}/perfil/bin/{nome}", "")
        gravar(f"{self.t}/perfil/share/applications/{atalho}.desktop", f"[Desktop Entry]\nType=Application\nName=X\nExec=/nix/store/abc-x/bin/{nome} %U\n")
        return mock.patch.object(nix, "perfis", return_value=[self.t + "/perfil", self.t + "/nada"])

    def test_pasta_de_programa_da_configuracao_nao_e_sobra(self):
        """O NixOS não anota o que saiu, então a pasta de um programa do sistema nunca pode ser chamada de sobra."""
        for c in (".config/vlc", ".config/obsidian", ".var/app/org.exemplo.Saiu/config"):
            gravar(f"{self.t}/{c}/a", "x")
        saiu = historico.Entrada(time.time(), historico.REMOCAO, "Removeu vlc")
        with mock.patch.dict(os.environ, {"HOME": self.t}), mock.patch.object(orfas.historico, "ler", return_value=[saiu]), \
                mock.patch.object(f, "listar_tudo", return_value=([], [])), mock.patch.object(orfas, "flatpaks_instalados", return_value=set()), \
                mock.patch.object(orfas, "snaps_instalados", return_value=set()), \
                mock.patch.object(f.shutil, "which", side_effect=lambda n, **_: "/run/current-system/sw/bin/" + n if n != "vlc" else None):
            self.assertIsNone(orfas.do_gerenciador())
            self.assertEqual([o.id for o in orfas.procurar()], ["org.exemplo.Saiu"])

    def test_programa_do_nix_ainda_usa_a_pasta(self):
        """Tirar um AppImage não oferece a pasta que o mesmo programa, vindo da configuração, continua usando."""
        gravar(self.t + "/.config/obsidian/a", "x")
        app = f.App(f.APPIMAGE, self.t + "/Obsidian.AppImage", "Obsidian", nomes=["Obsidian"])
        with mock.patch.dict(os.environ, {"HOME": self.t}):
            with mock.patch.object(nix, "perfis", return_value=[]):
                self.assertEqual([s.caminho for s in sobras.procurar(app)], [self.t + "/.config/obsidian"])
            for nome, atalho in (("obsidian", "a"), ("b", "Obsidian")):
                with self.programa_do_nix(nome, atalho):
                    self.assertEqual(sobras.procurar(app), [], nome)
                shutil.rmtree(self.t + "/perfil")

    def test_programa_trocado_pelo_do_nix_em_outra_distribuicao(self):
        """No Ubuntu, o apt anota que o programa saiu, e o Home Manager pode ter trazido o mesmo."""
        gravar(self.t + "/.config/vlc/a", "x")
        with mock.patch.dict(os.environ, {"HOME": self.t, "PATH": "/nada"}), mock.patch.object(nix, "base", return_value=False), \
                mock.patch.object(f, "listar_tudo", return_value=([], [])), mock.patch.object(orfas, "flatpaks_instalados", return_value=set()), \
                mock.patch.object(orfas, "snaps_instalados", return_value=set()), mock.patch.object(orfas, "removidos_faxina", return_value={}), \
                mock.patch.object(orfas, "do_gerenciador", return_value=({"vlc": time.time()}, {"bash"})), \
                mock.patch.object(orfas.shutil, "which", return_value=None):
            with mock.patch.object(nix, "perfis", return_value=[]):
                self.assertEqual([o.id for o in orfas.procurar()], ["vlc"])
            with self.programa_do_nix("vlc", "vlc"):
                self.assertEqual(orfas.procurar(), [])

    def test_flatpak_de_arquivo_acha_os_programas(self):
        """O roteiro com senha chamava /usr/bin/flatpak, que no NixOS não existe. Vale para instalar e para o backup que volta."""
        arquivo = instalador.Arquivo(self.t + "/a.flatpak", f.FLATPAK, "Arte", soma="s0", pacote="org.x.Arte")
        app = f.App(f.FLATPAK, "org.x.Arte", "Arte", escopo="system")
        roteiros = []
        for comeco in (b"flatpak", b"[Flatpak Ref]"):
            gravar(arquivo.caminho, comeco.decode())
            respostas = [resposta(1, erro="error: Flatpak system operation Deploy not allowed for user")] * (comeco != b"flatpak") + [resposta()]
            with mock.patch.object(instalador, "rodar", side_effect=respostas) as rodar, mock.patch.object(f, "listar_flatpak", side_effect=[[], [app]]):
                instalador.instalar_flatpak(arquivo)
            roteiros.append(rodar.call_args.args[0][3])
        copia = backups.Backup("/p", app, 0, "", 0, {"arquivo": backups.SOLTO, "somas": {backups.SOLTO: "s0"}})
        with mock.patch.object(backups, "executar") as executar, mock.patch.object(f, "ainda_instalado", return_value=True):
            backups.reinstalar(copia, ["pkexec"])
        roteiros.append(executar.call_args.args[0][3])
        for r in roteiros:
            self.assertNotIn("/usr/bin", r)
            self.assertIn("/run/current-system/sw/bin/flatpak install", r)

    def test_instalador_explica_o_nixos(self):
        gravar(self.t + "/p.deb", b"!<arch>\ndebian-binary   ")
        gravar(self.t + "/p.AppImage", b"\x7fELF" + b"\0" * 4 + b"AI\x02" + b"\0" * 50)
        with mock.patch.object(nix, "abre_appimage", return_value=False), mock.patch.object(instalador, "tem_apoio", return_value=False):
            self.assertIn("Ubuntu", instalador.olhar(self.t + "/p.deb").impede)
            self.assertIn("programs.appimage", instalador.olhar(self.t + "/p.AppImage").impede)
            self.assertIn("services.flatpak", instalador.sem_apoio(f.FLATPAK))
            self.assertIn("Snap", instalador.sem_apoio(f.SNAP))
            self.assertTrue(instalador.procure_por())
        with mock.patch.object(nix, "abre_appimage", return_value=True):
            self.assertTrue(instalador.serve_aqui(f.APPIMAGE))


if __name__ == "__main__":
    unittest.main()
