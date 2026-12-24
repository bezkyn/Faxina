# SPDX-License-Identifier: MIT
"""Cuidados para rodar de dentro de um AppImage. Fora dele, não faz nada.

O AppImage aponta variáveis de ambiente para as bibliotecas que vêm com ele. O Faxina já as leu ao
abrir, e os programas que ele chama (apt, flatpak, gio) precisam usar as do sistema.
"""

import os

DO_INICIO = ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "ARGV0")
DEPOIS_DO_GTK = ("GI_TYPELIB_PATH", "GDK_PIXBUF_MODULE_FILE", "XDG_DATA_DIRS")


def caminho():
    """O arquivo .AppImage que está rodando, ou vazio."""
    return os.environ.get("APPIMAGE", "") if os.environ.get("FAXINA_APPIMAGE") else ""


def devolver(nomes):
    if not os.environ.get("FAXINA_APPIMAGE"):
        return
    for nome in nomes:
        antigo = os.environ.pop("FAXINA_ANTES_" + nome, "")
        if antigo:
            os.environ[nome] = antigo
        else:
            os.environ.pop(nome, None)


def antes():
    devolver(DO_INICIO)


def depois():
    """Chamado com o GTK já carregado."""
    if not os.environ.get("FAXINA_APPIMAGE"):
        return
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    # Os dois são lidos uma vez só e ficam guardados.
    GLib.get_system_data_dirs()
    GdkPixbuf.Pixbuf.get_formats()
    devolver(DEPOIS_DO_GTK)


def programa(nome):
    """(caminho, ambiente) de um programa que vem dentro do AppImage. Fora dele, é o do sistema."""
    usr = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../.."))
    dentro = os.path.join(usr, "bin", nome)
    if caminho() and os.path.isfile(dentro):
        return dentro, dict(os.environ, LC_ALL="C.UTF-8", LD_LIBRARY_PATH=os.path.join(usr, "lib"))
    return nome, dict(os.environ, LC_ALL="C.UTF-8")
