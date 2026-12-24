#!/usr/bin/python3
# SPDX-License-Identifier: MIT
import sys

from faxina import appimage

appimage.antes()
if "--versao" in sys.argv:
    from faxina import VERSAO
    print("Faxina", VERSAO)
    sys.exit(0)
if "--lembrete" in sys.argv:
    from faxina.lembrete import principal
else:
    from faxina.janela import principal
appimage.depois()

sys.exit(principal())
