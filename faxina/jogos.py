# SPDX-License-Identifier: MIT
"""Encontra caches recriáveis e prefixos órfãos de jogos no Linux. Não depende do GTK."""

import os
import re
import stat
import struct

from . import config, limpeza

APPID_NAO_STEAM = 2**31
# Caches de shader tratados aqui ficam fora de limpeza.itens("cache") para evitar contagem dupla.
CACHE_SHADERS = (
    "mesa_shader_cache",
    "mesa_shader_cache_db",
    "radv_builtin_shaders",
    "vulkan_shader_cache",
    "nvidia/GLCache",
    "AMD/VkCache",
)
TOPO_SHADERS = tuple(dict.fromkeys(p.split("/", 1)[0] for p in CACHE_SHADERS))
SHADERS_DIRETOS = {p for p in CACHE_SHADERS if "/" not in p}
SHADERS_ANINHADOS = {}
for _p in CACHE_SHADERS:
    if "/" in _p:
        _pai, _filho = _p.split("/", 1)
        SHADERS_ANINHADOS.setdefault(_pai, []).append(_filho)

LUTRIS_CACHE_PERMITIDOS = ("banners", "coverart", "shaders", "logs", "cache")


def _casa(*partes):
    return os.path.join(os.path.expanduser("~"), *partes)


def _xdg_dir(nome, *padrao):
    return limpeza._pasta_xdg(nome, *padrao)


def _pasta_cache():
    return _xdg_dir("XDG_CACHE_HOME", ".cache")


def _pasta_config():
    return _xdg_dir("XDG_CONFIG_HOME", ".config")


def _pasta_dados():
    return _xdg_dir("XDG_DATA_HOME", ".local", "share")


def _sem_symlink_no_caminho(caminho, raiz=None):
    """Verdadeiro se nenhum componente relevante até `caminho` (inclusive) for symlink."""
    if ".." in caminho.split(os.sep):
        return False
    alvo = os.path.abspath(caminho)
    if raiz is None:
        return not os.path.islink(alvo)
    if ".." in raiz.split(os.sep):
        return False
    base = os.path.abspath(raiz)
    try:
        rel = os.path.relpath(alvo, base)
    except ValueError:
        return False
    if rel == ".." or rel.startswith(".." + os.sep):
        return False
    home_abs = os.path.abspath(_casa())
    home_real = os.path.realpath(home_abs)
    if base != home_abs and os.path.realpath(base) != home_real and os.path.realpath(alvo) != os.path.normpath(alvo):
        return False
    if rel == ".":
        return True
    atual = base
    for parte in rel.split(os.sep):
        atual = os.path.join(atual, parte)
        if os.path.islink(atual):
            return False
    return True


def _raiz_usuario(caminho):
    alvo = os.path.abspath(caminho)
    home = os.path.abspath(_casa())
    if alvo == home or alvo.startswith(home + os.sep):
        return home
    for raiz in (_pasta_cache(), _pasta_config(), _pasta_dados()):
        base = os.path.abspath(raiz)
        if alvo == base or alvo.startswith(base + os.sep):
            return base
    return alvo


def e_cache_jogo(caminho):
    """Verdadeiro se `caminho` é um cache de jogo/shader tratado aqui (só no topo de XDG_CACHE_HOME)."""
    cache_home = os.path.abspath(_pasta_cache())
    alvo = os.path.abspath(caminho)
    if os.path.dirname(alvo) == cache_home:
        return os.path.basename(alvo) in (*SHADERS_DIRETOS, "heronite", "lutris")
    aninhados = {os.path.normpath(os.path.join(cache_home, p)) for p in CACHE_SHADERS if "/" in p}
    return alvo in aninhados


def e_cache_jogo_flatpak(caminho):
    """Verdadeiro se `caminho` é cache Flatpak de launcher gerenciado em jogos_cache."""
    alvo = os.path.abspath(caminho)
    lutris_fp = os.path.abspath(_casa(".var", "app", "net.lutris.Lutris", "cache", "lutris"))
    bottles_fp = os.path.abspath(_casa(".var", "app", "com.usebottles.bottles", "cache"))
    return (
        alvo == lutris_fp or alvo.startswith(lutris_fp + os.sep)
        or alvo == bottles_fp or alvo.startswith(bottles_fp + os.sep)
    )


def _raizes_steam():
    home_abs = os.path.abspath(_casa())
    home_real = os.path.realpath(home_abs)
    candidatas = [
        (os.path.join(_pasta_dados(), "Steam"), False),
        (_casa(".steam", "steam"), True),
        (_casa(".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"), False),
    ]
    vistas, achadas = set(), []
    for c, permitir_link_interno in candidatas:
        raiz = _raiz_usuario(c)
        if os.path.islink(c):
            if not permitir_link_interno:
                continue
            if not _sem_symlink_no_caminho(os.path.dirname(c), raiz):
                continue
            real_link = os.path.realpath(c)
            if not real_link.startswith(home_real + os.sep):
                continue
        elif not _sem_symlink_no_caminho(c, raiz):
            continue
        if os.path.isdir(c):
            real = os.path.realpath(c)
            if real == home_real or real == "/":
                continue
            if real not in vistas:
                vistas.add(real)
                achadas.append(real)
    return achadas


_SENSIVEIS_HOME = (
    ".ssh", ".gnupg", ".pki", ".aws", ".kube", ".var", ".mozilla", ".thunderbird", ".config", ".local",
    "Documentos", "Documents", "Downloads", "Imagens", "Pictures",
    "Música", "Music", "Vídeos", "Videos", "Área de Trabalho", "Desktop",
)


def _heronite_extra_permitido(extra_norm, home_abs, home_real):
    if extra_norm in ("/", home_abs, home_real) or os.path.realpath(extra_norm) in ("/", home_real):
        return False
    extra_real = os.path.realpath(extra_norm)
    if not (extra_norm.startswith(home_abs + os.sep) and extra_real.startswith(home_real + os.sep)):
        return False
    for sub in _SENSIVEIS_HOME:
        for h in (home_abs, home_real):
            s = os.path.join(h, sub)
            if extra_norm == s or extra_norm.startswith(s + os.sep) or extra_real == s or extra_real.startswith(s + os.sep):
                return False
    try:
        if os.lstat(extra_norm).st_uid != os.getuid():
            return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def _pastas_heronite_com_raiz():
    cache_home = _pasta_cache()
    candidatas = [(os.path.join(cache_home, "heronite"), _raiz_usuario(cache_home))]
    extra = os.environ.get("HERONITE_DATA_DIR", "").strip()
    if extra and os.path.isabs(extra) and ".." not in extra.split(os.sep):
        extra_norm = os.path.normpath(extra)
        home_abs = os.path.abspath(_casa())
        home_real = os.path.realpath(home_abs)
        if _heronite_extra_permitido(extra_norm, home_abs, home_real):
            raiz_extra = home_abs if extra_norm.startswith(home_abs + os.sep) else home_real
            candidatas.append((os.path.join(extra_norm, ".heronite", "cache"), raiz_extra))
    vistas, achadas = set(), []
    for c, raiz in candidatas:
        if _sem_symlink_no_caminho(c, raiz) and os.path.isdir(c):
            real = os.path.realpath(c)
            if real not in vistas:
                vistas.add(real)
                achadas.append((c, raiz))
    return achadas


def _pastas_heronite():
    return [c for c, _ in _pastas_heronite_com_raiz()]


def _pastas_launchers():
    return {
        "Heroic": [
            os.path.join(_pasta_config(), "heroic"),
            _casa(".var", "app", "com.heroicgameslauncher.hgl", "config", "heroic"),
        ],
        "Lutris": [
            os.path.join(_pasta_cache(), "lutris"),
            _casa(".var", "app", "net.lutris.Lutris", "cache", "lutris"),
            os.path.join(_pasta_dados(), "lutris", "logs"),
        ],
        "Bottles": [
            _casa(".var", "app", "com.usebottles.bottles", "cache"),
            os.path.join(_pasta_dados(), "bottles", "temp"),
        ],
        "Prism Launcher": [
            os.path.join(_pasta_dados(), "PrismLauncher", "cache"),
            _casa(".var", "app", "org.prismlauncher.PrismLauncher", "data", "PrismLauncher", "cache"),
        ],
    }


def detectado():
    """Verdadeiro quando há ao menos um launcher ou cache de jogo presente."""
    if _raizes_steam() or _pastas_heronite():
        return True
    for pastas in _pastas_launchers().values():
        if any(os.path.isdir(p) and not os.path.islink(p) for p in pastas):
            return True
    cache = _pasta_cache()
    raiz = _raiz_usuario(cache)
    return any(
        _sem_symlink_no_caminho(os.path.join(cache, p), raiz)
        and os.path.exists(os.path.join(cache, p))
        for p in CACHE_SHADERS
    )


def _desescapar_vdf(valor):
    return re.sub(r'\\(["\\])', r"\1", valor)


MAX_VDF_BYTES = 2 * 1024 * 1024
MAX_VDF_DEPTH = 32


def _tokenizar_vdf(texto):
    """Tokeniza Valve KeyValues (VDF/ACF). Devolve None se houver string aberta, NUL ou token inválido."""
    if "\x00" in texto:
        return None
    tokens = []
    i, n = 0, len(texto)
    if texto.startswith("\ufeff"):
        i = 1
    while i < n:
        ch = texto[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and texto[i + 1] == "/":
            i = texto.find("\n", i + 2)
            if i == -1:
                break
            continue
        if ch in ("{", "}"):
            tokens.append((ch, ch))
            i += 1
            continue
        if ch == '"':
            i += 1
            buf = []
            fechou = False
            while i < n:
                c = texto[i]
                if c == "\x00":
                    return None
                if c == "\\":
                    if i + 1 >= n:
                        return None
                    prox = texto[i + 1]
                    if prox == "\x00":
                        return None
                    if prox in ('"', "\\"):
                        buf.append(prox)
                    elif prox == "n":
                        buf.append("\n")
                    elif prox == "t":
                        buf.append("\t")
                    else:
                        buf.append("\\" + prox)
                    i += 2
                    continue
                if c == '"':
                    fechou = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if not fechou:
                return None
            tokens.append(("str", "".join(buf)))
            continue
        return None
    return tokens


def _parse_vdf(texto):
    """Converte VDF/ACF em lista de pares (chave_cf, valor) preservando duplicatas (iterativo, limite de profundidade)."""
    tokens = _tokenizar_vdf(texto)
    if not tokens:
        return None
    raiz = []
    pilha = [(raiz, None)]  # (lista_atual, chave_aberta_no_pai)
    pos = 0
    total = len(tokens)
    while pos < total:
        tipo, val = tokens[pos]
        if tipo == "}":
            if len(pilha) == 1:
                return None
            pilha.pop()
            pos += 1
            continue
        if tipo != "str":
            return None
        chave = val.casefold()
        pos += 1
        if pos >= total:
            return None
        t_val, v_val = tokens[pos]
        if t_val == "str":
            pilha[-1][0].append((chave, v_val))
            pos += 1
        elif t_val == "{":
            if len(pilha) >= MAX_VDF_DEPTH:
                return None
            sub = []
            pilha[-1][0].append((chave, sub))
            pilha.append((sub, chave))
            pos += 1
        else:
            return None
    if len(pilha) != 1:
        return None
    return raiz


def _ler_vdf_arquivo(caminho):
    fd = -1
    try:
        fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_VDF_BYTES:
            return None
        with os.fdopen(fd, "r", encoding="utf-8", errors="strict") as arq:
            fd = -1
            texto = arq.read(MAX_VDF_BYTES + 1)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(texto) > MAX_VDF_BYTES:
        return None
    return _parse_vdf(texto)


def _appid_valido(texto):
    if not isinstance(texto, str):
        return None
    t = texto.strip()
    if not t or len(t) > 10 or not (t.isascii() and t.isdigit()):
        return None
    return str(int(t))


def _ler_libraryfolders_info(steam_root):
    """Devolve (bibliotecas_validas, appids_no_vdf) ou (None, None) em modo fail closed.

    Bibliotecas adicionais desmontadas são toleradas apenas quando possuem bloco `apps`
    válido no `libraryfolders.vdf`, cujos AppIDs são preservados como instalados.
    """
    vdf = os.path.join(steam_root, "steamapps", "libraryfolders.vdf")
    if not os.path.lexists(vdf):
        padrao = os.path.join(steam_root, "steamapps")
        if not _sem_symlink_no_caminho(padrao, steam_root) or not os.path.isdir(padrao):
            return None, None
        try:
            os.listdir(padrao)
        except OSError:
            return None, None
        return [steam_root], set()
    if not _sem_symlink_no_caminho(vdf, steam_root):
        return None, None
    raiz_pares = _ler_vdf_arquivo(vdf)
    if not raiz_pares or len(raiz_pares) != 1 or raiz_pares[0][0] != "libraryfolders":
        return None, None
    corpo = raiz_pares[0][1]
    if not isinstance(corpo, list):
        return None, None
    caminhos = []
    apps_vdf = set()
    for chave, valor in corpo:
        if isinstance(valor, list):
            if chave.isascii() and chave.isdigit():
                path_val = None
                achou_path = False
                tem_apps = False
                for sk, sv in valor:
                    if sk == "path" and isinstance(sv, str):
                        if achou_path:
                            return None, None
                        path_val = sv
                        achou_path = True
                    elif sk == "apps":
                        if not isinstance(sv, list):
                            return None, None
                        tem_apps = True
                        for app_k, _ in sv:
                            norm = _appid_valido(app_k)
                            if norm:
                                apps_vdf.add(norm)
                if not achou_path:
                    return None, None
                caminhos.append((path_val, tem_apps))
        elif isinstance(valor, str) and chave.isascii() and chave.isdigit():
            caminhos.append((valor, False))
    if not caminhos:
        return None, None
    # A raiz principal precisa estar acessível e íntegra.
    sa_raiz = os.path.join(steam_root, "steamapps")
    if not _sem_symlink_no_caminho(sa_raiz, steam_root) or not os.path.isdir(sa_raiz):
        return None, None
    try:
        os.listdir(sa_raiz)
    except OSError:
        return None, None
    raiz_real = os.path.realpath(steam_root)
    vistas, validas = {raiz_real}, [raiz_real]
    for base, tem_apps in caminhos:
        if not base or not os.path.isabs(base):
            return None, None
        steamapps = os.path.join(base, "steamapps")
        if os.path.islink(base) or os.path.islink(steamapps):
            return None, None
        if not _sem_symlink_no_caminho(steamapps, base):
            return None, None
        if not os.path.isdir(steamapps):
            if tem_apps:
                continue
            return None, None
        try:
            os.listdir(steamapps)
        except OSError:
            if tem_apps:
                continue
            return None, None
        real = os.path.realpath(base)
        if real not in vistas:
            vistas.add(real)
            validas.append(real)
    return validas, apps_vdf


def ler_bibliotecas_steam(steam_root):
    """Lê todas as bibliotecas em libraryfolders.vdf (fail closed)."""
    validas, _ = _ler_libraryfolders_info(steam_root)
    return validas


def appids_instalados(bibliotecas):
    """Conjunto de AppIDs normalizados presentes em appmanifest_*.acf nas bibliotecas válidas."""
    instalados = set()
    for lib in bibliotecas:
        steamapps = os.path.join(lib, "steamapps")
        if not _sem_symlink_no_caminho(steamapps, lib):
            return None
        try:
            nomes = os.listdir(steamapps)
        except OSError:
            return None
        for n in nomes:
            n_cf = n.casefold()
            if not (n_cf.startswith("appmanifest_") and n_cf.endswith(".acf")):
                continue
            m_acf = re.fullmatch(r"appmanifest_([0-9]+)\.acf", n, re.I)
            if m_acf is None:
                return None
            arq_nome = os.path.join(steamapps, n)
            if not _sem_symlink_no_caminho(arq_nome, lib):
                return None
            raiz_pares = _ler_vdf_arquivo(arq_nome)
            if not raiz_pares or len(raiz_pares) != 1 or raiz_pares[0][0] != "appstate":
                return None
            campos = raiz_pares[0][1]
            if not isinstance(campos, list):
                return None
            achados_id = [sv for sk, sv in campos if sk == "appid" and isinstance(sv, str)]
            if len(achados_id) != 1:
                return None
            norm = _appid_valido(achados_id[0])
            id_arquivo = _appid_valido(m_acf[1])
            if norm is None or id_arquivo is None or norm != id_arquivo:
                return None
            instalados.add(norm)
    return instalados


MAX_APPINFO_BYTES = 64 * 1024 * 1024
MAX_APPINFO_SHARD_BYTES = 8 * 1024 * 1024
_APPINFO_V41 = 0x07564429
_APPINFO_V42 = 0x0756442A
_PREFIXOS_RUNTIME = ("proton", "steam linux runtime", "steamworks common")


def _limpar_nome_jogo(texto):
    if not isinstance(texto, str):
        return ""
    limpo = re.sub(r"[\x00-\x1f\x7f]+", " ", texto).strip()
    return limpo[:120]


def _ler_binario_seguro(caminho, limite):
    fd = -1
    try:
        fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limite:
            return None
        with os.fdopen(fd, "rb") as arq:
            fd = -1
            dados = arq.read(limite + 1)
    except OSError:
        return None
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
    return dados if len(dados) <= limite else None


def _ler_kv_binario(data, pos, end, strings):
    def ir(p, depth=0):
        out = {}
        while p < end and depth < 16:
            t = data[p]
            p += 1
            if t == 8:
                return out, p
            if p + 4 > end:
                return out, end
            idx = struct.unpack_from("<I", data, p)[0]
            p += 4
            chave = strings[idx] if idx < len(strings) else None
            if t == 0:
                sub, p = ir(p, depth + 1)
                if chave is not None:
                    out[chave] = sub
            elif t == 1:
                z = data.find(b"\x00", p, end)
                if z == -1:
                    return out, end
                if chave is not None:
                    out[chave] = data[p:z].decode("utf-8", "replace")
                p = z + 1
            elif t in (2, 3, 4, 6):
                p += 4
            elif t == 7:
                p += 8
            elif t == 5:
                z = data.find(b"\x00\x00", p, end)
                p = (z + 2) if z != -1 else end
            else:
                return out, end
        return out, p

    res, _ = ir(pos)
    return res


def _extrair_common_appinfo(kv):
    if not isinstance(kv, dict):
        return None
    app = kv.get("appinfo", kv)
    if not isinstance(app, dict):
        return None
    common = app.get("common")
    if not isinstance(common, dict):
        return None
    nome = _limpar_nome_jogo(common.get("name", ""))
    tipo = _limpar_nome_jogo(common.get("type", "")).casefold()
    if not nome and not tipo:
        return None
    return (nome, tipo)


def _ler_appinfo_v41(data, alvo_ids, achados):
    if len(data) < 16:
        return
    magic, _univ, st_off = struct.unpack_from("<IIq", data, 0)
    if magic != _APPINFO_V41 or st_off < 16 or st_off + 4 > len(data):
        return
    cnt = struct.unpack_from("<I", data, st_off)[0]
    if cnt > 200_000:
        return
    p = st_off + 4
    strings = []
    for _ in range(cnt):
        z = data.find(b"\x00", p)
        if z == -1:
            return
        strings.append(data[p:z].decode("utf-8", "replace"))
        p = z + 1
    pos = 16
    while pos + 8 <= st_off and len(achados) < len(alvo_ids):
        appid, size = struct.unpack_from("<II", data, pos)
        if appid == 0:
            break
        if size < 60 or pos + 8 + size > st_off:
            break
        aid = str(appid)
        if aid in alvo_ids and aid not in achados:
            kv = _ler_kv_binario(data, pos + 8 + 60, pos + 8 + size, strings)
            info = _extrair_common_appinfo(kv)
            if info:
                achados[aid] = info
        pos += 8 + size


def _ler_appinfo_v42(data, alvo_ids, achados):
    if len(data) < 44:
        return
    magic, _u, _b, _nb, n_apps, table_end, n_strings, st_len = struct.unpack_from("<8I", data, 0)
    if magic != _APPINFO_V42 or n_apps > 100_000 or n_strings > 200_000:
        return
    entries_start = 44
    entries_end = entries_start + n_apps * 80
    st_start = table_end + 44
    st_end = st_start + st_len
    kv_base = st_end + 20
    if entries_end > len(data) or st_start < entries_start or st_end > len(data) or kv_base > len(data):
        return
    p = st_start
    strings = []
    for _ in range(n_strings):
        z = data.find(b"\x00", p, st_end)
        if z == -1:
            return
        strings.append(data[p:z].decode("utf-8", "replace"))
        p = z + 1
    for i in range(n_apps):
        if len(achados) >= len(alvo_ids):
            break
        ep = entries_start + i * 80
        appid, off, sz = struct.unpack_from("<III", data, ep)
        aid = str(appid)
        if aid in alvo_ids and aid not in achados and kv_base + off < len(data) and sz > 0:
            kv = _ler_kv_binario(data, kv_base + off, min(kv_base + off + sz, len(data)), strings)
            info = _extrair_common_appinfo(kv)
            if info:
                achados[aid] = info


def _metadados_steam(alvo_ids, bibliotecas=()):
    """Resolve localmente {appid: (nome, tipo)} via appmanifest_*.acf e appinfo binário."""
    alvos = {str(a) for a in alvo_ids if a}
    if not alvos:
        return {}
    achados = {}
    # 1. Manifestos das bibliotecas montadas (fonte direta para jogos instalados).
    for lib in bibliotecas:
        if len(achados) >= len(alvos):
            break
        steamapps = os.path.join(lib, "steamapps")
        if not _sem_symlink_no_caminho(steamapps, lib) or not os.path.isdir(steamapps):
            continue
        for aid in sorted(alvos - achados.keys()):
            acf = os.path.join(steamapps, f"appmanifest_{aid}.acf")
            if not _sem_symlink_no_caminho(acf, lib) or not os.path.isfile(acf):
                continue
            raiz_pares = _ler_vdf_arquivo(acf)
            if not raiz_pares or len(raiz_pares) != 1 or raiz_pares[0][0] != "appstate":
                continue
            campos = raiz_pares[0][1]
            if not isinstance(campos, list):
                continue
            for sk, sv in campos:
                if sk == "name" and isinstance(sv, str):
                    nome = _limpar_nome_jogo(sv)
                    if nome:
                        achados[aid] = (nome, "")
                    break
    if len(achados) >= len(alvos):
        return achados
    # 2. Cache binário local appinfo (v41 único e v42 fragmentado).
    for steam in _raizes_steam():
        if len(achados) >= len(alvos):
            break
        unico = os.path.join(steam, "appcache", "appinfo.vdf")
        if _sem_symlink_no_caminho(unico, steam) and os.path.isfile(unico):
            data = _ler_binario_seguro(unico, MAX_APPINFO_BYTES)
            if data:
                _ler_appinfo_v41(data, alvos, achados)
        if len(achados) >= len(alvos):
            break
        pasta_shards = os.path.join(steam, "appcache", "appinfo")
        if _sem_symlink_no_caminho(pasta_shards, steam) and os.path.isdir(pasta_shards):
            try:
                nomes_shards = sorted(n for n in os.listdir(pasta_shards) if n.startswith("appinfo_") and n.endswith(".vdf"))
            except OSError:
                nomes_shards = []
            for n in nomes_shards:
                if len(achados) >= len(alvos):
                    break
                arq = os.path.join(pasta_shards, n)
                if not _sem_symlink_no_caminho(arq, steam):
                    continue
                data = _ler_binario_seguro(arq, MAX_APPINFO_SHARD_BYTES)
                if data:
                    _ler_appinfo_v42(data, alvos, achados)
    return achados


def _eh_prefixo_proton(nome, tipo):
    """Verdadeiro para Proton e runtimes oficiais da Steam (nunca oculta jogos comuns)."""
    tipo_cf = (tipo or "").strip().casefold()
    nome_cf = (nome or "").strip().casefold()
    return tipo_cf == "tool" and nome_cf.startswith(_PREFIXOS_RUNTIME)


def _rotulo_steam(prefixo, appid, metadados):
    nome = metadados.get(appid, ("", ""))[0]
    if nome:
        return f"{prefixo} {nome} - {appid}"
    return f"{prefixo} {appid}"


def _seguro(caminho, protegidas, raiz=None):
    return (
        _sem_symlink_no_caminho(caminho, raiz)
        and os.path.exists(caminho)
        and not os.path.islink(caminho)
        and not os.path.ismount(caminho)
        and not limpeza.e_remoto(caminho)
        and not limpeza.tem_montagem(caminho)
        and not limpeza.e_protegido(caminho, protegidas)
    )


def _juntar_subpastas(achados, launcher, base, subpastas, descricao, protegidas, aviso_uso="", processos=(), raiz=None):
    raiz_check = raiz if raiz is not None else _raiz_usuario(base)
    dados = ("processos", processos) if processos else ()
    for rel in subpastas:
        alvo = os.path.join(base, rel)
        if not _seguro(alvo, protegidas, raiz_check):
            continue
        tam = limpeza.tamanho_se_conteudo(alvo)
        if tam <= 0:
            continue
        detalhe = f"{descricao}. {aviso_uso}".strip() if aviso_uso else descricao
        achados.append(limpeza.Item(f"{launcher}: {rel}", detalhe, tam, [alvo], limpeza.curto(alvo), dados=dados))


def itens_cache():
    """Caches recriáveis e logs de launchers e shaders de GPU."""
    achados = []
    protegidas = [*limpeza.sempre_protegidas(), *config.protegidas()]

    steam_procs = ("steam", "steamwebhelper")
    steam_ativo = "Feche a Steam antes." if limpeza.rodando(steam_procs) else ""
    for steam in _raizes_steam():
        _juntar_subpastas(
            achados,
            "Steam",
            steam,
            ("config/htmlcache", "appcache/httpcache", "logs", "dumps"),
            "Cache ou registros da Steam (recriável)",
            protegidas,
            steam_ativo,
            steam_procs,
            steam,
        )
        shaders = os.path.join(steam, "steamapps", "shadercache")
        if _sem_symlink_no_caminho(shaders, steam) and os.path.isdir(shaders):
            entradas_shader = [e for e in limpeza.dentro(shaders) if _seguro(e, protegidas, steam)]
            ids_shader = {os.path.basename(e) for e in entradas_shader if _appid_valido(os.path.basename(e))}
            meta_shader = _metadados_steam(ids_shader, [steam]) if ids_shader else {}
            for entry in entradas_shader:
                tam = limpeza.tamanho_se_conteudo(entry)
                if tam > 0:
                    nome = os.path.basename(entry)
                    aid = _appid_valido(nome)
                    rotulo = _rotulo_steam("Steam: shader", aid, meta_shader) if aid else f"Steam: shader {nome}"
                    detalhe = f"Cache de shaders da Steam (recriável). {steam_ativo}".strip()
                    achados.append(
                        limpeza.Item(
                            rotulo,
                            detalhe,
                            tam,
                            [entry],
                            limpeza.curto(entry),
                            dados=("processos", steam_procs),
                        )
                    )

    heroic_procs = ("heroic", "heroicgameslauncher", "heroic-bin")
    heroic_ativo = "Feche o Heroic antes." if limpeza.rodando(heroic_procs) else ""
    for base in _pastas_launchers()["Heroic"]:
        raiz = _raiz_usuario(base)
        if _sem_symlink_no_caminho(base, raiz) and os.path.isdir(base):
            _juntar_subpastas(
                achados,
                "Heroic",
                base,
                ("Cache", "Code Cache", "GPUCache", "DawnCache", "images-cache", "logs", "Crashpad/reports"),
                "Cache ou registros do Heroic (recriável)",
                protegidas,
                heroic_ativo,
                heroic_procs,
                raiz,
            )

    lutris_ativo = "Feche o Lutris antes." if limpeza.rodando(("lutris",)) else ""
    lutris_bases = _pastas_launchers()["Lutris"]
    for base in lutris_bases:
        raiz = _raiz_usuario(base)
        if not _sem_symlink_no_caminho(base, raiz) or not os.path.isdir(base):
            continue
        if os.path.basename(base) == "logs":
            for entry in limpeza.dentro(base):
                if _seguro(entry, protegidas, raiz):
                    tam = limpeza.tamanho_se_conteudo(entry)
                    if tam > 0:
                        nome = os.path.basename(entry)
                        detalhe = f"Cache ou registros do Lutris (recriável). {lutris_ativo}".strip()
                        achados.append(
                            limpeza.Item(
                                f"Lutris: {nome}",
                                detalhe,
                                tam,
                                [entry],
                                limpeza.curto(entry),
                                dados=("processos", ("lutris",)),
                            )
                        )
        else:
            _juntar_subpastas(
                achados,
                "Lutris",
                base,
                LUTRIS_CACHE_PERMITIDOS,
                "Cache ou registros do Lutris (recriável)",
                protegidas,
                lutris_ativo,
                ("lutris",),
                raiz,
            )

    heronite_ativo = "Feche o Heronite antes." if limpeza.rodando(("heronite",)) else ""
    for base, raiz in _pastas_heronite_com_raiz():
        for entry in limpeza.dentro(base):
            if _seguro(entry, protegidas, raiz):
                tam = limpeza.tamanho_se_conteudo(entry)
                if tam > 0:
                    nome = os.path.basename(entry)
                    detalhe = f"Cache do Heronite (recriável). {heronite_ativo}".strip()
                    achados.append(
                        limpeza.Item(
                            f"Heronite: {nome}",
                            detalhe,
                            tam,
                            [entry],
                            limpeza.curto(entry),
                            dados=("processos", ("heronite",)),
                        )
                    )

    extras_procs = {"Bottles": ("bottles",), "Prism Launcher": ("prismlauncher",)}
    for nome_extra in ("Bottles", "Prism Launcher"):
        procs_extra = extras_procs[nome_extra]
        for base in _pastas_launchers()[nome_extra]:
            raiz = _raiz_usuario(base)
            if os.path.isdir(base) and _seguro(base, protegidas, raiz):
                for entry in limpeza.dentro(base):
                    if _seguro(entry, protegidas, raiz):
                        tam = limpeza.tamanho_se_conteudo(entry)
                        if tam > 0:
                            achados.append(
                                limpeza.Item(
                                    f"{nome_extra}: {os.path.basename(entry)}",
                                    f"Cache do {nome_extra} (recriável)",
                                    tam,
                                    [entry],
                                    limpeza.curto(entry),
                                    dados=("processos", procs_extra),
                                )
                            )

    cache_home = _pasta_cache()
    cache_raiz = _raiz_usuario(cache_home)
    shader_procs = ("steam", "steamwebhelper", "wineserver", "gamescope", "reaper")
    shader_ativo = "Feche jogos ou a Steam antes." if limpeza.rodando(shader_procs) else ""
    for rel in CACHE_SHADERS:
        alvo = os.path.join(cache_home, rel)
        if _seguro(alvo, protegidas, cache_raiz):
            tam = limpeza.tamanho_se_conteudo(alvo)
            if tam > 0:
                detalhe = f"Cache de compilação de shaders (recriável). {shader_ativo}".strip()
                achados.append(
                    limpeza.Item(
                        f"Shaders GPU: {rel}",
                        detalhe,
                        tam,
                        [alvo],
                        limpeza.curto(alvo),
                        dados=("processos", shader_procs),
                    )
                )

    return achados


def _raiz_cache_permitida(caminho):
    """Confere se `caminho` pertence a um alvo conhecido de jogos_cache e devolve sua raiz confiável."""
    alvo = os.path.abspath(caminho)
    if ".." in caminho.split(os.sep):
        return None
    for steam in _raizes_steam():
        for rel in ("config/htmlcache", "appcache/httpcache", "logs", "dumps"):
            if alvo == os.path.normpath(os.path.join(steam, rel)):
                return steam
        shaders = os.path.normpath(os.path.join(steam, "steamapps", "shadercache"))
        if os.path.dirname(alvo) == shaders:
            return steam
    for base_h, raiz_h in _pastas_heronite_com_raiz():
        if os.path.dirname(alvo) == os.path.abspath(base_h):
            return raiz_h
    launchers = _pastas_launchers()
    for base in launchers["Heroic"]:
        b_abs = os.path.abspath(base)
        for rel in ("Cache", "Code Cache", "GPUCache", "DawnCache", "images-cache", "logs", "Crashpad/reports"):
            if alvo == os.path.normpath(os.path.join(b_abs, rel)):
                return _raiz_usuario(base)
    for base in launchers["Lutris"]:
        b_abs = os.path.abspath(base)
        if os.path.basename(b_abs) == "logs":
            if os.path.dirname(alvo) == b_abs:
                return _raiz_usuario(base)
        else:
            for rel in LUTRIS_CACHE_PERMITIDOS:
                if alvo == os.path.normpath(os.path.join(b_abs, rel)):
                    return _raiz_usuario(base)
    for nome_extra in ("Bottles", "Prism Launcher"):
        for base in launchers[nome_extra]:
            if os.path.dirname(alvo) == os.path.abspath(base):
                return _raiz_usuario(base)
    cache_home = os.path.abspath(_pasta_cache())
    for rel in CACHE_SHADERS:
        if alvo == os.path.normpath(os.path.join(cache_home, rel)):
            return _raiz_usuario(cache_home)
    return None


def cache_seguro_para_apagar(caminho):
    """Revalida allow-list, symlink pai, montagem e proteção antes de apagar item de jogos_cache."""
    raiz = _raiz_cache_permitida(caminho)
    if raiz is None:
        return False
    protegidas = [*limpeza.sempre_protegidas(), *config.protegidas()]
    return _seguro(caminho, protegidas, raiz)


def _bibliotecas_e_instalados_globais():
    """Agrega bibliotecas e AppIDs instalados entre todas as raízes Steam para não classificar jogo compartilhado como órfão."""
    libs_vistas = []
    apps_vdf_global = set()
    for steam in _raizes_steam():
        bibliotecas, apps_vdf = _ler_libraryfolders_info(steam)
        if not bibliotecas:
            return None, None
        for lib in bibliotecas:
            if lib not in libs_vistas:
                libs_vistas.append(lib)
        if apps_vdf:
            apps_vdf_global |= apps_vdf
    if not libs_vistas:
        return [], set()
    instalados = appids_instalados(libs_vistas)
    if instalados is None:
        return None, None
    return libs_vistas, instalados | apps_vdf_global


def prefixo_orfao_seguro(caminho, protegidas):
    """Revalida biblioteca dona, ausência de symlink nos pais, montagem e AppID imediatamente antes da Lixeira."""
    if not os.path.isabs(caminho) or ".." in caminho.split(os.sep):
        return False
    if os.path.islink(caminho) or os.path.ismount(caminho) or limpeza.e_remoto(caminho) or limpeza.tem_montagem(caminho):
        return False
    if limpeza.e_protegido(caminho, protegidas):
        return False
    bibliotecas, instalados = _bibliotecas_e_instalados_globais()
    if not bibliotecas:
        return False
    alvo = os.path.abspath(caminho)
    for lib in bibliotecas:
        compat = os.path.normpath(os.path.join(lib, "steamapps", "compatdata"))
        if os.path.dirname(alvo) != compat:
            continue
        appid = _appid_valido(os.path.basename(alvo))
        if not appid or int(appid) == 0 or int(appid) >= APPID_NAO_STEAM or appid in instalados:
            return False
        if not (_sem_symlink_no_caminho(alvo, lib) and os.path.isdir(alvo)):
            return False
        meta = _metadados_steam({appid}, bibliotecas)
        nome_app, tipo_app = meta.get(appid, ("", ""))
        if _eh_prefixo_proton(nome_app, tipo_app):
            return False
        return True
    return False


def itens_prefixos_orfaos():
    """Prefixos Wine/Proton da Steam sem appmanifest correspondente. Sempre enviados à Lixeira."""
    achados = []
    vistas = set()
    candidatos = []
    protegidas = [*limpeza.sempre_protegidas(), *config.protegidas()]
    steam_procs = ("steam", "steamwebhelper")
    steam_ativo = "Feche a Steam antes." if limpeza.rodando(steam_procs) else ""

    bibliotecas, instalados = _bibliotecas_e_instalados_globais()
    if not bibliotecas:
        return []
    for lib in bibliotecas:
        compat = os.path.join(lib, "steamapps", "compatdata")
        if not _sem_symlink_no_caminho(compat, lib) or not os.path.isdir(compat):
            continue
        for entry in limpeza.dentro(compat):
            nome = os.path.basename(entry)
            if not nome or len(nome) > 10 or not (nome.isascii() and nome.isdigit()):
                continue
            numero = int(nome)
            if numero == 0 or numero >= APPID_NAO_STEAM:
                continue
            appid = str(numero)
            if appid in instalados:
                continue
            if not _seguro(entry, protegidas, lib) or not os.path.isdir(entry):
                continue
            real = os.path.realpath(entry)
            if real in vistas:
                continue
            tam = limpeza.tamanho_se_conteudo(entry)
            if tam <= 0:
                continue
            vistas.add(real)
            candidatos.append((appid, entry, tam))
    if not candidatos:
        return []
    metadados = _metadados_steam({appid for appid, _, _ in candidatos}, bibliotecas)
    for appid, entry, tam in candidatos:
        nome_app, tipo_app = metadados.get(appid, ("", ""))
        if _eh_prefixo_proton(nome_app, tipo_app):
            continue
        detalhe = "Prefixo Wine/Proton sem jogo instalado. Pode conter saves. Vai para a lixeira."
        if steam_ativo:
            detalhe += f" {steam_ativo}"
        achados.append(
            limpeza.Item(
                _rotulo_steam("Steam: prefixo", appid, metadados),
                detalhe,
                tam,
                [entry],
                limpeza.curto(entry),
                dados=("processos", steam_procs),
            )
        )
    return achados
