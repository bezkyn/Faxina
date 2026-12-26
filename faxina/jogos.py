# SPDX-License-Identifier: MIT
"""Encontra caches recriáveis e prefixos órfãos de jogos no Linux. Não depende do GTK."""

import os
import re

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
    valor = os.environ.get(nome, "").strip()
    if not valor or not os.path.isabs(valor):
        return _casa(*padrao)
    norm = os.path.normpath(valor)
    home_norm = os.path.normpath(os.path.abspath(_casa()))
    if norm in ("/", home_norm):
        return _casa(*padrao)
    if ".." in valor.split(os.sep):
        return os.path.realpath(valor)
    return norm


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
    if base != home_abs and os.path.realpath(alvo) != os.path.normpath(alvo):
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


def _raizes_steam():
    home_real = os.path.realpath(_casa())
    candidatas = [
        (os.path.join(_pasta_dados(), "Steam"), False),
        (_casa(".steam", "steam"), True),
        (_casa(".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"), False),
    ]
    vistas, achadas = set(), []
    for c, permitir_link_interno in candidatas:
        if os.path.islink(c):
            if not permitir_link_interno:
                continue
            real_link = os.path.realpath(c)
            if real_link != home_real and not real_link.startswith(home_real + os.sep):
                continue
        if os.path.isdir(c):
            real = os.path.realpath(c)
            if real not in vistas:
                vistas.add(real)
                achadas.append(real)
    return achadas


def _pastas_heronite_com_raiz():
    cache_home = _pasta_cache()
    candidatas = [(os.path.join(cache_home, "heronite"), _raiz_usuario(cache_home))]
    extra = os.environ.get("HERONITE_DATA_DIR", "").strip()
    if extra and os.path.isabs(extra):
        extra_norm = os.path.normpath(extra)
        home_norm = os.path.normpath(os.path.abspath(_casa()))
        if extra_norm not in ("/", home_norm) and ".." not in extra.split(os.sep):
            candidatas.append((os.path.join(extra_norm, ".heronite", "cache"), extra_norm))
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


MAX_VDF_BYTES = 16 * 1024 * 1024


def _tokenizar_vdf(texto):
    """Tokeniza Valve KeyValues (VDF/ACF). Devolve None se houver string aberta ou token inválido."""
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
                if c == "\\":
                    if i + 1 >= n:
                        return None
                    prox = texto[i + 1]
                    if prox in ('"', "\\"):
                        buf.append(prox)
                    elif prox == "n":
                        buf.append("\n")
                    elif prox == "t":
                        buf.append("\t")
                    else:
                        buf.append(prox)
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
    """Converte VDF/ACF em lista de pares (chave_cf, valor) preservando duplicatas; None se inválido."""
    tokens = _tokenizar_vdf(texto)
    if not tokens:
        return None
    pos = [0]

    def ler_bloco(no_topo=False):
        pares = []
        while pos[0] < len(tokens):
            tipo, val = tokens[pos[0]]
            if tipo == "}":
                if no_topo:
                    return None
                pos[0] += 1
                return pares
            if tipo != "str":
                return None
            chave = val.casefold()
            pos[0] += 1
            if pos[0] >= len(tokens):
                return None
            t_val, v_val = tokens[pos[0]]
            if t_val == "str":
                pares.append((chave, v_val))
                pos[0] += 1
            elif t_val == "{":
                pos[0] += 1
                sub = ler_bloco(False)
                if sub is None:
                    return None
                pares.append((chave, sub))
            else:
                return None
        if not no_topo:
            return None
        return pares

    return ler_bloco(True)


def _ler_vdf_arquivo(caminho):
    try:
        st = os.lstat(caminho)
        if st.st_size > MAX_VDF_BYTES:
            return None
        with open(caminho, encoding="utf-8", errors="replace") as arq:
            texto = arq.read(MAX_VDF_BYTES + 1)
    except OSError:
        return None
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
    """Devolve (bibliotecas_validas, appids_no_vdf) ou (None, None) em modo fail closed."""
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
                achou_path = False
                for sk, sv in valor:
                    if sk == "path" and isinstance(sv, str):
                        if achou_path:
                            return None, None
                        caminhos.append(sv)
                        achou_path = True
                    elif sk == "apps" and isinstance(sv, list):
                        for app_k, _ in sv:
                            norm = _appid_valido(app_k)
                            if norm:
                                apps_vdf.add(norm)
                if not achou_path:
                    return None, None
        elif isinstance(valor, str) and chave.isascii() and chave.isdigit():
            caminhos.append(valor)
    if not caminhos:
        return None, None
    vistas, validas = set(), []
    for base in [steam_root, *caminhos]:
        if not base or not os.path.isabs(base):
            return None, None
        steamapps = os.path.join(base, "steamapps")
        if not _sem_symlink_no_caminho(steamapps, base) or not os.path.isdir(steamapps):
            return None, None
        try:
            os.listdir(steamapps)
        except OSError:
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
            if not (n.startswith("appmanifest_") and n.endswith(".acf")):
                continue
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
            if norm is None:
                return None
            instalados.add(norm)
    return instalados


def _seguro(caminho, protegidas, raiz=None):
    return (
        _sem_symlink_no_caminho(caminho, raiz)
        and os.path.exists(caminho)
        and not os.path.islink(caminho)
        and not os.path.ismount(caminho)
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
            for entry in limpeza.dentro(shaders):
                if _seguro(entry, protegidas, steam):
                    tam = limpeza.tamanho_se_conteudo(entry)
                    if tam > 0:
                        nome = os.path.basename(entry)
                        detalhe = f"Cache de shaders da Steam (recriável). {steam_ativo}".strip()
                        achados.append(
                            limpeza.Item(
                                f"Steam: shader {nome}",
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
    for rel in CACHE_SHADERS:
        alvo = os.path.join(cache_home, rel)
        if _seguro(alvo, protegidas, cache_raiz):
            tam = limpeza.tamanho_se_conteudo(alvo)
            if tam > 0:
                achados.append(
                    limpeza.Item(
                        f"Shaders GPU: {rel}",
                        "Cache de compilação de shaders (recriável)",
                        tam,
                        [alvo],
                        limpeza.curto(alvo),
                    )
                )

    return achados


def cache_seguro_para_apagar(caminho):
    """Revalida symlink pai, montagem e proteção antes de apagar item de jogos_cache."""
    protegidas = [*limpeza.sempre_protegidas(), *config.protegidas()]
    raiz = _raiz_usuario(caminho)
    for steam in _raizes_steam():
        if caminho == steam or caminho.startswith(steam + os.sep):
            raiz = steam
            break
    else:
        for _, r_h in _pastas_heronite_com_raiz():
            if caminho == r_h or caminho.startswith(r_h + os.sep):
                raiz = r_h
                break
    return _seguro(caminho, protegidas, raiz)


def itens_prefixos_orfaos():
    """Prefixos Wine/Proton da Steam sem appmanifest correspondente. Sempre enviados à Lixeira."""
    achados = []
    vistas = set()
    protegidas = [*limpeza.sempre_protegidas(), *config.protegidas()]
    steam_procs = ("steam", "steamwebhelper")
    steam_ativo = "Feche a Steam antes." if limpeza.rodando(steam_procs) else ""

    for steam in _raizes_steam():
        bibliotecas, apps_vdf = _ler_libraryfolders_info(steam)
        if not bibliotecas:
            continue
        instalados = appids_instalados(bibliotecas)
        if instalados is None:
            continue
        if apps_vdf:
            instalados |= apps_vdf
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
                detalhe = "Prefixo Wine/Proton sem jogo instalado. Pode conter saves. Vai para a lixeira."
                if steam_ativo:
                    detalhe += f" {steam_ativo}"
                achados.append(
                    limpeza.Item(
                        f"Steam: prefixo {appid}",
                        detalhe,
                        tam,
                        [entry],
                        limpeza.curto(entry),
                        dados=("processos", steam_procs),
                    )
                )
    return achados
