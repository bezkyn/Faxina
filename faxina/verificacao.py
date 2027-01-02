# SPDX-License-Identifier: MIT
"""Responde se o computador está bem, em linguagem simples. Só lê."""

import json
import os
import shutil
from dataclasses import dataclass

from . import arch, fontes, nix, registro, sistema
from .fontes import rodar, tamanho_legivel
from .idiomas import tr, trn

BOM, ATENCAO, INFO, ESPERA = "bom", "atencao", "info", "espera"


@dataclass
class Resultado:
    id: str
    estado: str
    titulo: str
    detalhe: str
    acao: str = ""  # texto do botão
    destino: str = ""  # tela que ele abre, ou "reiniciar"


def reinicio(marca="/var/run/reboot-required"):
    precisa = os.path.exists(marca)
    if not precisa and marca == "/var/run/reboot-required" and fontes.base_fedora():
        r = rodar(["dnf5", "--cacheonly", "needs-restarting", "-r"], tempo=15, ok=(0, 1))
        precisa = r.returncode == 1 and "Reboot is required" in (r.stdout + r.stderr)
    if not precisa and marca == "/var/run/reboot-required" and fontes.base_arch():
        precisa = arch.falta_reiniciar()
    if not precisa and marca == "/var/run/reboot-required" and fontes.base_nixos():
        precisa = nix.falta_reiniciar()
    if not precisa:
        return None
    return Resultado("reinicio", ATENCAO, tr("Reinicie quando puder"), tr("Uma atualização só termina depois de reiniciar"),
                     tr("Reiniciar"), "reiniciar")


def espaco(livre, total):
    detalhe = tr("{livre} livres de {total}", livre=tamanho_legivel(livre), total=tamanho_legivel(total))
    if livre < 5 * 10**9 or livre < total * 0.05:
        return Resultado("espaco", ATENCAO, tr("O disco está quase cheio"), detalhe, tr("Ver o que ocupa"), "espaco")
    if livre < total * 0.12:
        return Resultado("espaco", ATENCAO, tr("O espaço está acabando"), detalhe, tr("Ver o que ocupa"), "espaco")
    return Resultado("espaco", BOM, tr("Espaço de sobra"), detalhe, tr("Ver o que ocupa"), "espaco")


def memoria(usada, total):
    livre = 1 - sistema.porcento(usada, total)
    if livre < 0.1:
        return Resultado("memoria", ATENCAO, tr("Memória quase cheia"), tr("Feche programas que não está usando para ganhar velocidade"),
                         tr("Ver programas"), "processos")
    return Resultado("memoria", BOM, tr("Memória tranquila"), tr("{parte:.0f}% livre para abrir mais programas", parte=livre * 100))


def calor(medida):
    return Resultado("calor", ATENCAO, tr("O processador está quente demais"), tr("{graus:.0f} °C há mais de meio minuto. Para se proteger, ele pode ficar mais lento", graus=medida.graus),
                     tr("Ver o que fazer"), "calor")


def interpretar_discos(texto):
    """'bom', 'ruim' ou 'sem dados', a partir dos objetos do UDisks."""
    try:
        objetos = json.loads(texto)["data"][0]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        registro.aviso("verificacao", "udisks_json_invalido", erro=type(e).__name__)
        return "sem dados"
    visto = False
    for interfaces in objetos.values():
        ata = interfaces.get("org.freedesktop.UDisks2.Drive.Ata", {})
        nvme = interfaces.get("org.freedesktop.UDisks2.NVMe.Controller", {})
        valor = lambda d, k: d.get(k, {}).get("data")
        if valor(ata, "SmartUpdated"):
            visto = True
            if valor(ata, "SmartFailing"):
                registro.aviso("verificacao", "disco_smart_ruim", tipo="ata")
                return "ruim"
        if valor(nvme, "SmartUpdated"):
            visto = True
            if valor(nvme, "SmartCriticalWarning"):
                registro.aviso("verificacao", "disco_smart_ruim", tipo="nvme")
                return "ruim"
    if not visto:
        registro.depurar("verificacao", "disco_sem_dados")
        return "sem dados"
    return "bom"


def saude_do_disco():
    r = rodar(["busctl", "--json=short", "call", "org.freedesktop.UDisks2", "/org/freedesktop/UDisks2",
               "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"], tempo=15)
    estado = interpretar_discos(r.stdout)
    if estado == "ruim":
        return Resultado("disco", ATENCAO, tr("O disco dá sinais de defeito"), tr("Copie seus arquivos importantes para outro lugar o quanto antes"))
    if estado == "bom":
        return Resultado("disco", BOM, tr("Disco saudável"), tr("Nenhum sinal de defeito"))
    return Resultado("disco", INFO, tr("Saúde do disco desconhecida"), tr("Este disco não informou o estado dele"))


def rapidas():
    disco = shutil.disk_usage(os.path.expanduser("~"))
    usada, total = sistema.ler_memoria()
    achados = [reinicio(), espaco(disco.free, disco.used + disco.free), saude_do_disco(), memoria(usada, total)]
    res = [a for a in achados if a]
    if registro.depurando():
        registro.depurar("verificacao", "rapidas", total=len(res),
                         atencao=sum(a.estado == ATENCAO for a in res),
                         estados=",".join(f"{a.id}:{a.estado}" for a in res))
    return res


def de_atualizacoes(busca):
    n = len(busca.itens)
    if not n:
        if busca.erros:
            return Resultado("atualizacoes", INFO, tr("Não deu para ver todas as atualizações"), tr("Confira a internet e verifique de novo"),
                             tr("Abrir"), "atualizacoes")
        if fontes.base_nixos():
            return Resultado("atualizacoes", INFO, tr("O NixOS se atualiza pela configuração"), tr("O Faxina só acompanha o que não vem dela, como os Flatpaks"))
        return Resultado("atualizacoes", BOM, tr("Tudo atualizado"), tr("Nenhuma atualização esperando"))
    seguras = sum(i.seguranca for i in busca.itens)
    titulo = trn("Há 1 atualização esperando", "Há {n} atualizações esperando", n)
    detalhe = (trn("1 delas corrige uma falha de segurança", "{n} delas corrigem falhas de segurança", seguras)) \
        if seguras else tr("Trazem melhorias e correções")
    return Resultado("atualizacoes", ATENCAO, titulo, detalhe, tr("Ver atualizações"), "atualizacoes")


def de_versao(versao):
    return Resultado("versao", INFO, tr("Saiu o Faxina {versao}", versao=versao), tr("Uma versão nova deste programa"), tr("Ver"), "atualizacoes")


def de_limpeza(soma):
    if soma < 200 * 10**6:
        return None
    return Resultado("limpeza", INFO, tr("Dá para liberar {tamanho}", tamanho=tamanho_legivel(soma)), tr("Miniaturas e lixeira") if fontes.base_nixos() else tr("Pacotes baixados, miniaturas e lixeira"),
                     tr("Revisar limpeza"), "limpeza")


def resumir(resultados):
    """(título, frase) do topo da tela."""
    n = sum(r.estado == ATENCAO for r in resultados)
    if any(r.id == "disco" and r.estado == ATENCAO for r in resultados):
        return tr("Seu computador precisa de cuidado"), tr("O disco dá sinais de defeito")
    if n:
        return tr("Está quase tudo certo"), trn("1 ponto pede a sua atenção", "{n} pontos pedem a sua atenção", n)
    return tr("Está tudo certo"), tr("Nenhum problema encontrado")
