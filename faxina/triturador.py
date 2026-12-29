# SPDX-License-Identifier: MIT
"""Apaga arquivos escrevendo por cima antes. Não passa pela lixeira. Não depende do GTK."""

import errno
import hashlib
import os
import secrets
import stat
from dataclasses import dataclass, field
from urllib.parse import quote

from . import config, lentidao, limpeza, registro
from .fontes import Falha

BOA, MEDIA, NENHUMA = "boa", "media", "nenhuma"
EXPLICACAO = {
    BOA: "Neste disco, programas de recuperação não trazem de volta.",
    MEDIA: "Programas de recuperação não trazem de volta. Como o disco é SSD ou pendrive, um laboratório ainda poderia achar restos.",
    NENHUMA: "Este disco grava as mudanças em outro lugar, então restos do arquivo podem continuar nele por um tempo.",
}
# Estes sistemas de arquivos nunca escrevem por cima do que já existe.
COPIAM = {"btrfs", "zfs", "bcachefs", "f2fs", "nilfs2", "overlay"}
PEDACO = 2**20


@dataclass
class Plano:
    arquivos: list = field(default_factory=list)  # (caminho, tamanho)
    pastas: list = field(default_factory=list)
    garantia: str = BOA
    devs: dict = field(default_factory=dict)  # {caminho: st_dev}

    @property
    def total(self):
        return sum(t for _, t in self.arquivos)


def tipo_do_sistema(caminho, montados="/proc/self/mounts"):
    """Sistema de arquivos do ponto de montagem mais próximo."""
    return limpeza.tipo_do_sistema(caminho, montados)


def no_usb(caminho):
    try:
        n = os.stat(caminho).st_dev
        return "/usb" in os.path.realpath(f"/sys/dev/block/{os.major(n)}:{os.minor(n)}")
    except OSError:
        return True


def garantia(caminho):
    if tipo_do_sistema(caminho) in COPIAM:
        return NENHUMA
    # Muito pendrive se apresenta como HD, então o que está no USB não recebe a promessa maior.
    return BOA if lentidao.gira(caminho) and not no_usb(caminho) else MEDIA


def planejar(escolhidos):
    """Junta o que vai ser triturado e recusa o que seria um engano grave."""
    casa, plano, protegidas = os.path.realpath(os.path.expanduser("~")), Plano(), config.protegidas()
    montagens = limpeza._ler_montagens_ou_none()
    if montagens is None:
        registro.aviso("triturador", "planejar_recusado", motivo="sem_montagens")
        raise Falha("Não foi possível verificar as montagens do sistema. O Faxina não tritura sem essa conferência.")
    ordem = [BOA, MEDIA, NENHUMA]
    for c in dict.fromkeys(os.path.abspath(c) for c in escolhidos):
        nome = os.path.basename(c)
        if limpeza._e_remoto_em(c, montagens):
            registro.aviso("triturador", "planejar_recusado", motivo="remoto")
            raise Falha(f"{nome} está em uma pasta remota ou na nuvem. O Faxina não tritura arquivos remotos.")
        real = os.path.realpath(c)
        fora = [d for d in limpeza.discos_externos() if real.startswith(os.path.realpath(d) + os.sep)]
        if real == casa or casa.startswith(real.rstrip("/") + os.sep):
            registro.aviso("triturador", "planejar_recusado", motivo="pasta_pessoal")
            raise Falha("Isto apagaria a sua pasta pessoal inteira.")
        if os.path.islink(c):
            registro.aviso("triturador", "planejar_recusado", motivo="symlink")
            raise Falha(f"{nome} é um atalho para outro lugar. Escolha o arquivo de verdade.")
        if not real.startswith(casa + os.sep) and not fora:
            registro.aviso("triturador", "planejar_recusado", motivo="fora_escopo")
            raise Falha("Só dá para triturar o que está na sua pasta pessoal ou em um pendrive.")
        if limpeza.e_protegido(c, protegidas):
            registro.aviso("triturador", "planejar_recusado", motivo="protegida")
            raise Falha(f"{nome} está em uma pasta protegida nas Preferências.")
        if limpeza._e_remoto_em(real, montagens):
            registro.aviso("triturador", "planejar_recusado", motivo="remoto")
            raise Falha(f"{nome} está em uma pasta remota ou na nuvem. O Faxina não tritura arquivos remotos.")
        if os.path.isdir(c):
            if limpeza._tem_montagem_em(c, montagens):
                registro.aviso("triturador", "planejar_recusado", motivo="montagem_interna")
                raise Falha(f"Há outro disco ou pasta remota montada dentro de {nome}.")
            plano.pastas.append(c)

            def ao_falhar(erro, base=c, rotulo=nome, m=montagens):
                alvo = erro.filename or base
                if limpeza._e_remoto_em(alvo, m) or limpeza._tem_montagem_em(alvo, m):
                    registro.aviso("triturador", "planejar_recusado", motivo="remoto_ou_montagem")
                    raise Falha(f"Há uma pasta remota ou outro disco montado dentro de {rotulo}.")
                registro.aviso("triturador", "planejar_recusado", motivo="erro_leitura", errno=erro.errno)
                raise Falha(f"Não deu para conferir {os.path.basename(alvo) or rotulo}: {erro.strerror}.")

            for raiz, subpastas, nomes in os.walk(c, onerror=ao_falhar):
                if raiz != c and (limpeza._e_remoto_em(raiz, montagens) or os.path.ismount(raiz)):
                    registro.aviso("triturador", "planejar_recusado", motivo="montagem_interna")
                    raise Falha(f"Há outro disco montado dentro de {nome}.")
                # Atalhos para pastas aparecem como subpastas: sai só o atalho.
                atalhos = [s for s in subpastas if os.path.islink(os.path.join(raiz, s))]
                for s in subpastas:
                    if s in atalhos:
                        continue
                    p = os.path.join(raiz, s)
                    if limpeza._e_remoto_em(p, montagens):
                        subpastas[:] = []
                        registro.aviso("triturador", "planejar_recusado", motivo="remoto")
                        raise Falha(f"Há uma pasta remota ou na nuvem dentro de {nome}. O Faxina não tritura arquivos remotos.")
                    if os.path.ismount(p) or limpeza._tem_montagem_em(p, montagens):
                        subpastas[:] = []
                        registro.aviso("triturador", "planejar_recusado", motivo="montagem_interna")
                        raise Falha(f"Há outro disco montado dentro de {nome}.")
                for n in nomes:
                    p = os.path.join(raiz, n)
                    if os.path.islink(p):
                        continue
                    if limpeza._e_remoto_em(p, montagens):
                        registro.aviso("triturador", "planejar_recusado", motivo="remoto")
                        raise Falha(f"{n} está em uma pasta remota ou na nuvem. O Faxina não tritura arquivos remotos.")
                plano.pastas += [os.path.join(raiz, s) for s in subpastas if s not in atalhos]
                for p in (os.path.join(raiz, n) for n in [*nomes, *atalhos]):
                    try:
                        st = os.lstat(p)
                        plano.arquivos.append((p, 0 if stat.S_ISLNK(st.st_mode) else st.st_size))
                        plano.devs[p] = st.st_dev
                    except OSError:
                        continue
        elif os.path.isfile(c):
            try:
                st = os.lstat(c)
                plano.arquivos.append((c, st.st_size))
                plano.devs[c] = st.st_dev
            except OSError:
                continue
        plano.garantia = max(plano.garantia, garantia(c), key=ordem.index)
    plano.arquivos = list(dict.fromkeys(plano.arquivos))
    if registro.depurando():
        registro.depurar("triturador", "planejar_resumo", arquivos=len(plano.arquivos),
                         pastas=len(plano.pastas), total=plano.total, garantia=plano.garantia)
    return plano


def sobrescrever(caminho, andou, dev_esp=None):
    """Uma passada de dados aleatórios basta nos discos de hoje. Devolve False se o conteúdo tem outro nome no disco."""
    fd = os.open(caminho, os.O_WRONLY | os.O_NOFOLLOW)
    with open(fd, "wb", buffering=0) as arq:
        s = os.fstat(fd)
        if dev_esp is not None and s.st_dev != dev_esp:
            registro.aviso("triturador", "sobrescrever_recusado", motivo="disco_mudou")
            raise OSError("o disco mudou desde o plano")
        if s.st_nlink > 1:
            registro.aviso("triturador", "sobrescrever_ignorado", motivo="hardlink", nlink=s.st_nlink)
            return False
        feito = 0
        while feito < s.st_size:
            # Discos virtuais têm trechos vazios: escrever neles só encheria o disco.
            try:
                dado = os.lseek(fd, feito, os.SEEK_DATA)
                fim = min(s.st_size, os.lseek(fd, dado, os.SEEK_HOLE))
            except OSError as e:
                dado, fim = (s.st_size, s.st_size) if e.errno == errno.ENXIO else (feito, s.st_size)
            andou(dado - feito)
            feito = os.lseek(fd, dado, os.SEEK_SET)
            while feito < fim:
                n = arq.write(os.urandom(min(PEDACO, fim - feito)))
                feito += n
                andou(n)
        os.fsync(fd)
        os.ftruncate(fd, 0)
        os.fsync(fd)
    return True


def sumir(caminho, remover):
    """Troca o nome antes de apagar, para ele também não ficar no disco."""
    novo = os.path.join(os.path.dirname(caminho), secrets.token_hex(8))
    os.rename(caminho, novo)
    try:
        remover(novo)
    except OSError:
        os.rename(novo, caminho)
        raise


def apagar_miniaturas(caminho):
    nome = hashlib.md5(("file://" + quote(caminho, safe="/!$&'()*+,;=:@~")).encode(), usedforsecurity=False).hexdigest() + ".png"
    for tamanho in ("normal", "large", "x-large", "xx-large"):
        limpeza.apagar(os.path.join(limpeza.pasta_cache(), "thumbnails", tamanho, nome))


def triturar(plano, andar=lambda f: None, parar=lambda: False):
    """Devolve (quantos sumiram, [mensagens do que ficou]). Só para entre um arquivo e outro."""
    feito, sumiram, ficaram, total = 0, 0, [], plano.total or 1
    planejados = len(plano.arquivos)
    recusas = {}
    parou = False
    rmdir_falhos = 0
    registro.marcar("triturador:triturar")
    registro.info("triturador", "triturar_inicio", planejados=planejados, pastas=len(plano.pastas),
                  total=plano.total, garantia=plano.garantia)

    def anotar(motivo):
        recusas[motivo] = recusas.get(motivo, 0) + 1

    def finalizar():
        if recusas:
            motivos_txt = ",".join(f"{k}:{v}" for k, v in sorted(recusas.items()))
            registro.aviso("triturador", "triturar_recusas", incluir_passos=True,
                           total=sum(recusas.values()), motivos=motivos_txt)
        if rmdir_falhos and registro.depurando():
            registro.depurar("triturador", "rmdir_falhos", qtd=rmdir_falhos)
        registro.info("triturador", "triturar_fim", planejados=planejados, sumiram=sumiram,
                      ficaram=len(ficaram), parou=parou)

    def andou(n):
        nonlocal feito
        feito += n
        andar(min(1.0, feito / total))
    for caminho, _ in plano.arquivos:
        if parar():
            parou = True
            ficaram.append("Você parou antes do fim.")
            finalizar()
            return sumiram, ficaram
        montagens = limpeza._ler_montagens_ou_none()
        if montagens is None:
            anotar("sem_montagens")
            ficaram.append(f"{os.path.basename(caminho)}: não foi possível verificar as montagens do sistema.")
            continue
        pai = os.path.dirname(os.path.abspath(caminho))
        if limpeza._e_remoto_em(pai, montagens):
            anotar("remoto")
            ficaram.append(f"{os.path.basename(caminho)}: está em uma pasta remota ou na nuvem.")
            continue
        try:
            st = os.lstat(caminho)
        except FileNotFoundError:
            continue
        except OSError as e:
            anotar("oserror_lstat")
            ficaram.append(f"{os.path.basename(caminho)}: {e.strerror}")
            continue
        dev_esp = plano.devs.get(caminho)
        if dev_esp is not None and st.st_dev != dev_esp:
            anotar("disco_mudou")
            ficaram.append(f"{os.path.basename(caminho)}: o disco mudou desde o plano.")
            continue
        eh_link = stat.S_ISLNK(st.st_mode)
        if not eh_link and limpeza._e_remoto_em(caminho, montagens):
            anotar("remoto")
            ficaram.append(f"{os.path.basename(caminho)}: está em uma pasta remota ou na nuvem.")
            continue
        try:
            if stat.S_ISREG(st.st_mode) and not sobrescrever(caminho, andou, dev_esp):
                anotar("hardlink")
                ficaram.append(f"{os.path.basename(caminho)}: saiu daqui, mas o mesmo conteúdo existe com outro nome.")
            sumir(caminho, os.unlink)
            apagar_miniaturas(caminho)
            sumiram += 1
        except FileNotFoundError:
            continue
        except OSError as e:
            anotar("oserror_triturar")
            ficaram.append(f"{os.path.basename(caminho)}: {e.strerror}")
    for pasta in sorted(set(plano.pastas), key=lambda p: -p.count(os.sep)):
        montagens = limpeza._ler_montagens_ou_none()
        if montagens is None or limpeza._e_remoto_em(pasta, montagens) or limpeza._tem_montagem_em(pasta, montagens):
            continue
        try:
            sumir(pasta, os.rmdir)
        except OSError:
            rmdir_falhos += 1  # ficou algo dentro, e isso já foi avisado
    finalizar()
    return sumiram, ficaram
