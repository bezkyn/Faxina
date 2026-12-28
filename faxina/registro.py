# SPDX-License-Identifier: MIT
"""Registro local de diagnóstico por sessão. Não depende do GTK.

Guarda até 5 sessões interativas em `$XDG_STATE_HOME/faxina/logs/` (ou `~/.local/state/faxina/logs/`),
com formato `logfmt` estrito (1 linha por evento, bijetivo, anti-CRLF/ANSI/BiDi), permissões `0o700`/`0o600`,
proteção contra symlinks (`O_DIRECTORY`/`O_NOFOLLOW`), redação de caminhos/credenciais e impacto mínimo.
"""

import atexit
import collections
import errno as _errno
import os
import sys
import threading
import time

DEPURAR, INFO, AVISO, ERRO, CRITICO, DESLIGADO = 10, 20, 30, 40, 50, 100
_NOMES = {DEPURAR: "DEPURAR", INFO: "INFO", AVISO: "AVISO", ERRO: "ERRO", CRITICO: "CRITICO"}
_NIVEIS = {
    "depurar": DEPURAR, "debug": DEPURAR,
    "info": INFO,
    "aviso": AVISO, "warn": AVISO, "warning": AVISO,
    "erro": ERRO, "error": ERRO,
    "critico": CRITICO, "critical": CRITICO,
    "off": DESLIGADO, "desligado": DESLIGADO, "0": DESLIGADO, "nao": DESLIGADO,
}

MAX_BYTES = 2 * 1024 * 1024
LIMITE_SESSOES = 5
LIMITE_LEMBRETE = 2
JANELA_DEDUP_S = 30.0
CAP_DEDUP = 64
CAP_BREADCRUMBS = 8
MAX_PRESLICE = 16384
HEAD_PRESLICE = 2048
TAIL_PRESLICE = 14336
MAX_CAMPO_ERR = 1024
MAX_TB = 4096

_FLAGS_SEGREDOS = frozenset({
    "--token", "--pass", "--password", "--secret", "--apikey", "--api-key", "--auth", "-p",
})
_MARCADORES_ERRO = (
    "E:", "E ", "error:", "ERROR:", "FATAL", "Conflicting", "Not authorized",
    "No authentication agent", "must be setuid root", "Could not get lock",
    "Failed to", "Permission denied", "Unable to", "cannot ", "Cannot ",
)

_lock = threading.Lock()
_tls = threading.local()
_atexit_ok = False
_ganchos_ok = False
_glib_ok = False
_faulthandler_ativo = False
_orig_excepthook = None
_orig_thread_hook = None
_orig_unraisable_hook = None

_fd = -1
_caminho = ""
_prefixo_atual = "sessao"
_nivel = INFO
_bytes_escritos = 0
_suspenso = False
_espelhar_stderr = False
_erro_stderr = False
_permitir_autoabrir = False
_inicio_mono = time.monotonic()
_encerrado = False
_dedup = collections.OrderedDict()  # chave -> [inicio_janela, contagem_suprimidos, origem, evento, nivel]
_passos = collections.deque(maxlen=CAP_BREADCRUMBS)
_mods = None  # (re, hashlib, urllib.parse, regexes compilados) carregados sob demanda


def _carregar_regex():
    """Importa `re`, `hashlib` e `urllib.parse` somente quando há texto real para sanitizar."""
    global _mods
    if _mods is not None:
        return _mods
    import hashlib
    import re
    import urllib.parse

    home_bruto = os.environ.get("HOME") or os.path.expanduser("~")
    candidatos = set()
    for base in (home_bruto, os.path.realpath(home_bruto) if home_bruto else ""):
        b = base.rstrip("/")
        if b and b != "/":
            candidatos.add(b)
            cod = urllib.parse.quote(b, safe="/")
            if cod != b:
                candidatos.add(cod)
    # Ordena do mais longo para o mais curto para não casar prefixo parcial.
    homes_ord = sorted(candidatos, key=len, reverse=True)
    # Não mescla dois caminhos ou URLs separados por espaço (lookahead negativo após espaço).
    sep_cont = r"(?!(?:/|[A-Za-z][A-Za-z0-9+.-]*://))"
    if homes_ord:
        homes_alt = "|".join(re.escape(h) for h in homes_ord)
        # 1. Caminhos entre aspas (preserva espaços em pastas/arquivos, ex.: OSError, repr).
        re_home_q = re.compile(rf"(['\"])((?:file://)?(?:{homes_alt})(?:/(?:(?!\1)[^\r\n])*)?)\1")
        # 2. Caminhos sem aspas (permite espaço seguido de segmento relativo com `/`, sem engolir novo caminho/URL).
        re_home = re.compile(
            rf"(?:file://)?(?:{homes_alt})(?:/[^\s'\"<>)\],;|]+)*(?:\s+{sep_cont}[^\s'\"<>)\],;|/]+/[^\s'\"<>)\],;|]*)*(?=$|[\s'\"<>)\],;|])"
        )
    else:
        re_home_q = None
        re_home = None
    re_run_media_q = re.compile(r"(['\"])((?:file://)?/run/media/[^/\r\n]+(?:/(?:(?!\1)[^\r\n])*)?)\1")
    re_run_media = re.compile(
        rf"(?:file://)?/run/media/[^/\s'\"<>)\],;|]+(?:/[^\s'\"<>)\],;|]+)*(?:\s+{sep_cont}[^\s'\"<>)\],;|/]+/[^\s'\"<>)\],;|]*)*"
    )
    re_run_user_q = re.compile(r"(['\"])((?:file://)?/run/user/\d+(?:/(?:(?!\1)[^\r\n])*)?)\1")
    re_run_user = re.compile(
        rf"(?:file://)?/run/user/\d+(?:/[^\s'\"<>)\],;|]+)*(?:\s+{sep_cont}[^\s'\"<>)\],;|/]+/[^\s'\"<>)\],;|]*)*"
    )
    re_url_cred = re.compile(r"(://)[^/\s@'\"<>]+@")
    re_kv_segredo = re.compile(
        r"(?i)\b(token|key|secret|password|passwd|sig|signature|auth|apikey|api_key)(=)([^&\s'\"<>]+)"
    )
    re_bearer = re.compile(r"(?i)\b(Bearer)\s+\S+")
    re_flag_segredo = re.compile(r"(?i)(--(?:token|pass|password|secret|key|apikey|api-key|auth)=)(\S+)")
    re_chave = re.compile(r"[^a-z0-9_]+")
    re_ext = re.compile(r"^[A-Za-z0-9]{1,8}$")
    _mods = (
        re, hashlib, re_home_q, re_home, re_run_media_q, re_run_media,
        re_run_user_q, re_run_user, re_url_cred, re_kv_segredo, re_bearer,
        re_flag_segredo, re_chave, re_ext,
    )
    return _mods


def _hash8(texto):
    _, hashlib, *_ = _carregar_regex()
    return hashlib.sha256(texto.encode("utf-8", errors="backslashreplace")).hexdigest()[:8]


def _redigir_bruto(bruto, rotulo):
    re_ext = _carregar_regex()[-1]
    bruto = bruto.removeprefix("file://")
    # Não preserva nome do arquivo nem da pasta pessoal; preserva apenas hash curto e extensão segura.
    base = os.path.basename(bruto.rstrip("/"))
    h = _hash8(bruto)
    ext = ""
    if "." in base and not base.startswith("."):
        cand = base.rsplit(".", 1)[-1]
        if re_ext.match(cand):
            ext = "." + cand.lower()
    return f"{rotulo}/h:{h}{ext}" if ext else f"{rotulo}/h:{h}"


def _substituir_caminho(match, rotulo):
    return _redigir_bruto(match.group(0), rotulo)


def _substituir_caminho_aspas(match, rotulo):
    aspas = match.group(1)
    return f"{aspas}{_redigir_bruto(match.group(2), rotulo)}{aspas}"


def _pre_fatiar(texto):
    """Corte O(1) antes de qualquer regex, preservando início e fim (onde erros de apt/dnf5/pacman ficam)."""
    if len(texto) <= MAX_PRESLICE:
        return texto
    cabeca = texto[:HEAD_PRESLICE]
    cauda = texto[-TAIL_PRESLICE:]
    # Alinha início da cauda na próxima quebra de linha para não partir um caminho sensível ao meio.
    pos = cauda.find("\n")
    if 0 <= pos < 512:
        cauda = cauda[pos + 1:]
    cortados = len(texto) - len(cabeca) - len(cauda)
    return f"{cabeca}\n...[cortado:{cortados}]...\n{cauda}"


def sanitizar_texto(texto, limite=MAX_CAMPO_ERR):
    """Redige caminhos pessoais, URLs com credenciais e tokens; segura para surrogates e entradas grandes."""
    if not texto:
        return ""
    if not isinstance(texto, str):
        texto = str(texto)
    # Limita antes de aplicar regex para evitar picos de CPU/RAM.
    s = _pre_fatiar(texto)
    (
        _, _, re_home_q, re_home, re_run_media_q, re_run_media,
        re_run_user_q, re_run_user, re_url_cred, re_kv_segredo, re_bearer,
        re_flag_segredo, _, _,
    ) = _carregar_regex()
    if re_home_q is not None:
        s = re_home_q.sub(lambda m: _substituir_caminho_aspas(m, "~"), s)
    if re_home is not None:
        s = re_home.sub(lambda m: _substituir_caminho(m, "~"), s)
    s = re_run_media_q.sub(lambda m: _substituir_caminho_aspas(m, "/run/media"), s)
    s = re_run_media.sub(lambda m: _substituir_caminho(m, "/run/media"), s)
    s = re_run_user_q.sub(lambda m: _substituir_caminho_aspas(m, "/run/user"), s)
    s = re_run_user.sub(lambda m: _substituir_caminho(m, "/run/user"), s)
    s = re_url_cred.sub(r"\1***@", s)
    s = re_kv_segredo.sub(r"\1\2***", s)
    s = re_bearer.sub(r"\1 ***", s)
    s = re_flag_segredo.sub(r"\1***", s)
    if limite > 0 and len(s) > limite:
        omitidos = len(s) - limite
        sufixo = f"...[+{omitidos}]"
        if limite > len(sufixo):
            s = s[:limite - len(sufixo)] + sufixo
        else:
            s = s[:limite]
    return s


def extrair_erro(stderr="", stdout="", limite=MAX_CAMPO_ERR):
    """Extrai a causa real priorizando linhas de erro e a cauda (com fallback `stderr` -> `stdout`)."""
    bruto_err = _pre_fatiar(stderr) if stderr else ""
    bruto_out = _pre_fatiar(stdout) if stdout else ""
    linhas_err = [x.strip() for x in bruto_err.splitlines() if x.strip()]
    linhas_out = [x.strip() for x in bruto_out.splitlines() if x.strip()]
    graves_err = [x for x in linhas_err if not x.startswith(("W: ", "N: "))]
    graves_out = [x for x in linhas_out if not x.startswith(("W: ", "N: "))]
    fonte = graves_err or graves_out or linhas_err or linhas_out
    if not fonte:
        return ""
    destaque = []
    for linha in fonte:
        if any(m in linha for m in _MARCADORES_ERRO) and linha not in destaque:
            destaque.append(linha)
    if destaque:
        selecionadas = destaque[-4:]
        ultima = fonte[-1]
        if ultima not in selecionadas:
            selecionadas.append(ultima)
    else:
        selecionadas = fonte[-4:]
    return sanitizar_texto(" | ".join(selecionadas), limite=limite)


def sanitizar_cmd(args, rotulo=""):
    """Resume um comando de forma segura: esconde scripts inline e caminhos pessoais, mascara segredos."""
    if not args:
        return ""
    if isinstance(args, (str, bytes)):
        return sanitizar_texto(args if isinstance(args, str) else args.decode("utf-8", errors="replace"), limite=256)
    partes = [str(a) for a in args]
    # Resume scripts inline passados a `sh -c` / `pkexec /bin/sh -c`.
    out = []
    i = 0
    mascarar_proximo = False
    while i < len(partes):
        p = partes[i]
        if mascarar_proximo:
            out.append("***")
            mascarar_proximo = False
            i += 1
            continue
        base = os.path.basename(p)
        if base in ("sh", "bash", "dash") and i + 2 < len(partes) and partes[i + 1] == "-c":
            script = partes[i + 2]
            tag = rotulo or "inline"
            out.append(base)
            out.append("-c")
            out.append(f"script:{tag}:{_hash8(script)}:{len(script.encode('utf-8', errors='replace'))}B")
            i += 3
            # Preserva argumentos posicionais seguintes sanitizados (nome do programa + contagem ou tokens).
            continue
        if p.lower() in _FLAGS_SEGREDOS:
            out.append(p)
            mascarar_proximo = True
            i += 1
            continue
        out.append(sanitizar_texto(p, limite=180))
        i += 1
    return sanitizar_texto(" ".join(out), limite=360)


def classificar_pkexec(rc, stderr="", *, sintetico=False):
    """Classifica exit code do `pkexec` sem confundir cancelamento (`126`) ou falha sintética com erro real."""
    if sintetico:
        if rc == 124:
            return "timeout"
        if rc == 127:
            return "ausente"
        return "falha"
    if rc == 0:
        return "ok"
    if rc == 126:
        return "cancelado"
    if rc == 127:
        inicio = (stderr or "")[:4096]
        if "Not authorized" in inicio:
            return "negado"
        if any(m in inicio for m in (
            "No authentication agent",
            "textual authentication agent",
            "local authentication agent",
            "Error creating textual",
            "Error registering local",
        )):
            return "sem_agente"
        if any(m in inicio for m in (
            "must be setuid root",
            "Error checking for authorization",
            "Error getting authority",
        )):
            return "erro_polkit"
        return "falha"
    return "falha"


def _escapar_valor(valor):
    """Formata valor no padrão `logfmt` estrito (bijetivo, escapa C0, C1, DEL, LS/PS, BiDi e surrogates)."""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        return f"{valor:.3f}"
    if valor is None:
        return '""'
    s = valor if isinstance(valor, str) else str(valor)
    if not s:
        return '""'
    precisa = False
    for ch in s:
        c = ord(ch)
        if not (
            (48 <= c <= 57) or (65 <= c <= 90) or (97 <= c <= 122) or ch in "_./:-"
        ):
            precisa = True
            break
    if not precisa:
        return s
    buf = ['"']
    for ch in s:
        c = ord(ch)
        if ch == "\\":
            buf.append("\\\\")
        elif ch == '"':
            buf.append('\\"')
        elif ch == "\n":
            buf.append("\\n")
        elif ch == "\r":
            buf.append("\\r")
        elif ch == "\t":
            buf.append("\\t")
        elif (
            c < 0x20
            or (0x7F <= c <= 0x9F)
            or (0x2028 <= c <= 0x2029)
            or c in (0x200E, 0x200F)
            or (0x202A <= c <= 0x202E)
            or (0x2066 <= c <= 0x2069)
            or (0xD800 <= c <= 0xDFFF)
        ):
            buf.append(f"\\u{c:04x}")
        else:
            buf.append(ch)
    buf.append('"')
    return "".join(buf)


def _limpar_chave(chave):
    s = str(chave).lower()
    out = []
    for ch in s:
        c = ord(ch)
        if (97 <= c <= 122) or (48 <= c <= 57) or ch == "_":
            out.append(ch)
        else:
            out.append("_")
    return "".join(out).strip("_") or "campo"


def _timestamp():
    agora = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(agora))


def _formatar_linha(nivel, origem, evento, campos):
    partes = [
        _timestamp(),
        _NOMES.get(nivel, str(nivel)),
        _escapar_valor(_limpar_chave(origem)),
        _escapar_valor(_limpar_chave(evento)),
    ]
    for k, v in campos.items():
        if v is None:
            continue
        if isinstance(v, str):
            val = v if k == "cmd" else sanitizar_texto(v, limite=MAX_TB if k == "tb" else MAX_CAMPO_ERR)
        else:
            val = v
        partes.append(f"{_limpar_chave(k)}={_escapar_valor(val)}")
    return " ".join(partes) + "\n"


def _formatar_exc(exc):
    if exc is None:
        return "", ""
    import traceback

    tipo = type(exc).__name__
    tb_obj = getattr(exc, "__traceback__", None)
    try:
        linhas = traceback.format_exception(type(exc), exc, tb_obj, limit=12)
        texto = "".join(linhas)
    except Exception:  # noqa: BLE001
        texto = f"{tipo}: {exc}"
    return tipo, sanitizar_texto(texto, limite=MAX_TB)


def _ler_nivel_env():
    bruto = (os.environ.get("FAXINA_LOG") or "").strip().lower()
    if not bruto:
        return None
    return _NIVEIS.get(bruto)


def pasta_logs():
    """Retorna `$XDG_STATE_HOME/faxina/logs` (apenas se absoluto) ou `~/.local/state/faxina/logs`."""
    xdg = (os.environ.get("XDG_STATE_HOME") or "").strip()
    if xdg and os.path.isabs(xdg):
        base = xdg
    else:
        base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "faxina", "logs")


def _abrir_dir_seguro(pasta):
    """Cria e abre o diretório de logs com `O_DIRECTORY|O_NOFOLLOW` em `faxina/` e `logs/`, validando `st_uid`."""
    faxina_dir = os.path.dirname(pasta)
    base_dir = os.path.dirname(faxina_dir)
    os.makedirs(base_dir, mode=0o700, exist_ok=True)
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    try:
        os.mkdir(faxina_dir, 0o700)
    except FileExistsError:
        pass
    pfd = os.open(faxina_dir, flags)
    try:
        st_pai = os.fstat(pfd)
        if st_pai.st_uid != os.getuid():
            raise PermissionError("diretório pai de logs não pertence ao usuário atual")
        nome_logs = os.path.basename(pasta)
        try:
            os.mkdir(nome_logs, 0o700, dir_fd=pfd)
        except FileExistsError:
            pass
        dfd = os.open(nome_logs, flags, dir_fd=pfd)
    finally:
        try:
            os.close(pfd)
        except OSError:
            pass
    try:
        st = os.fstat(dfd)
        if st.st_uid != os.getuid():
            os.close(dfd)
            raise PermissionError("diretório de logs não pertence ao usuário atual")
    except Exception:
        try:
            os.close(dfd)
        except OSError:
            pass
        raise
    return dfd


def _chave_ordenacao(nome, mtime_ns):
    # Ordena numericamente por (mtime_ns, estampa, pid, seq) para `seq=10` vir depois de `seq=2`.
    partes = nome[:-4].rsplit("-", 2)
    if len(partes) == 3 and partes[1].isdigit() and partes[2].isdigit():
        return (mtime_ns, partes[0], int(partes[1]), int(partes[2]))
    return (mtime_ns, nome, 0, 0)


def _proximo_seq(dfd, prefixo, estampa, pid):
    """Evita reusar `-0` já podado no mesmo segundo, preservando ordem cronológica."""
    cab = f"{prefixo}-{estampa}-{pid}-"
    maior = -1
    try:
        for entry in os.scandir(dfd):
            n = entry.name
            if n.startswith(cab) and n.endswith(".log"):
                suf = n[len(cab):-4]
                if suf.isdigit():
                    maior = max(maior, int(suf))
    except OSError:
        return 0
    return maior + 1


def _podar_dir(dfd, prefixo, limite, ativo_nome):
    """Mantém até `limite` arquivos `<prefixo>-*.log`, nunca removendo a sessão ativa."""
    if limite <= 0:
        return
    outros = []
    try:
        for entry in os.scandir(dfd):
            nome = entry.name
            if nome == ativo_nome or not (nome.startswith(prefixo + "-") and nome.endswith(".log")):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
                outros.append((nome, st.st_mtime_ns))
            except OSError:
                continue
    except OSError:
        return
    manter = max(0, limite - 1)
    if len(outros) <= manter:
        return
    outros.sort(key=lambda item: _chave_ordenacao(item[0], item[1]))
    for nome, _ in outros[:len(outros) - manter]:
        try:
            os.unlink(nome, dir_fd=dfd)
        except OSError:
            pass


def _desabilitar_faulthandler_travado():
    global _faulthandler_ativo
    if _faulthandler_ativo:
        _faulthandler_ativo = False
        try:
            import faulthandler
            faulthandler.disable()
        except Exception:  # noqa: BLE001, S110
            pass


def _fechar_fd_travado():
    """Desabilita `faulthandler` estritamente ANTES de fechar o `fd` para impedir uso de fd reciclado."""
    global _fd
    _desabilitar_faulthandler_travado()
    if _fd >= 0:
        fd = _fd
        _fd = -1
        try:
            os.close(fd)
        except OSError:
            pass


def _escrever_bytes_travado(dados, forcar_flush=False):
    """Grava bytes respeitando teto rígido `MAX_BYTES` e suspendendo em `OSError` sem propagar exceção."""
    global _bytes_escritos, _suspenso
    if _suspenso or _fd < 0:
        return
    restante = MAX_BYTES - _bytes_escritos
    if restante <= 0:
        _suspenso = True
        return
    if len(dados) > restante:
        aviso = b"log_limite_atingido=true\n"
        if restante >= len(aviso):
            try:
                n = os.write(_fd, aviso)
                _bytes_escritos += n
            except OSError:
                pass
        _suspenso = True
        return
    try:
        vista = memoryview(dados)
        total = 0
        while total < len(dados):
            n = os.write(_fd, vista[total:])
            if n <= 0:
                _suspenso = True
                return
            total += n
        _bytes_escritos += total
        if forcar_flush and hasattr(os, "fsync"):
            # Não faz fsync para evitar travar UI; `os.write` já entrega ao kernel.
            pass
    except OSError:
        _suspenso = True
        _fechar_fd_travado()


def _escrever_stderr(linha):
    global _erro_stderr
    if not _espelhar_stderr or _erro_stderr:
        return
    try:
        sys.stderr.write(linha)
        sys.stderr.flush()
    except (OSError, ValueError):
        _erro_stderr = True


def _contexto_inicial(extra=None):
    ctx = {
        "pid": os.getpid(),
        "py": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "sessao": os.environ.get("XDG_SESSION_TYPE") or "desconhecida",
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP") or "desconhecido",
        "dbus": bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")),
        "uid": os.getuid(),
        "euid": os.geteuid(),
        "appimage": bool(os.environ.get("FAXINA_APPIMAGE")),
        "invocacao": os.environ.get("INVOCATION_ID") or None,
    }
    if extra:
        ctx.update(extra)
    return ctx


def _abrir_arquivo(prefixo="sessao", limite=LIMITE_SESSOES, pasta=None, nivel=None,
                   espelhar_stderr=False, contexto=None, usar_faulthandler=False):
    global _fd, _caminho, _prefixo_atual, _nivel, _bytes_escritos, _suspenso, _espelhar_stderr
    global _erro_stderr, _inicio_mono, _encerrado, _faulthandler_ativo, _atexit_ok

    nivel_env = _ler_nivel_env()
    if nivel is None:
        nivel = nivel_env if nivel_env is not None else INFO
    if nivel >= DESLIGADO:
        with _lock:
            _fechar_fd_travado()
            _nivel = DESLIGADO
            _caminho = ""
            _suspenso = False
            _encerrado = False
            _dedup.clear()
            _passos.clear()
        return ""

    alvo_pasta = pasta or pasta_logs()
    dfd = -1
    nome_ativo = ""
    novo_fd = -1
    try:
        dfd = _abrir_dir_seguro(alvo_pasta)
        estampa = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        pid = os.getpid()
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
        seq_ini = _proximo_seq(dfd, prefixo, estampa, pid)
        for delta in range(64):
            cand = f"{prefixo}-{estampa}-{pid}-{seq_ini + delta}.log"
            try:
                novo_fd = os.open(cand, flags, 0o600, dir_fd=dfd)
                nome_ativo = cand
                break
            except OSError as e:
                if e.errno == _errno.EEXIST:
                    continue
                raise
        if novo_fd < 0:
            raise OSError(_errno.EEXIST, "não foi possível criar nome único de log")
        _podar_dir(dfd, prefixo, limite, nome_ativo)
    except OSError:
        if novo_fd >= 0:
            try:
                os.close(novo_fd)
            except OSError:
                pass
        with _lock:
            _nivel = nivel
            _suspenso = True
            _espelhar_stderr = bool(espelhar_stderr)
            _erro_stderr = False
        return ""
    finally:
        if dfd >= 0:
            try:
                os.close(dfd)
            except OSError:
                pass

    linha_inicio = _formatar_linha(INFO, "registro", "inicio", _contexto_inicial(contexto))
    dados_inicio = linha_inicio.encode("utf-8", errors="backslashreplace")

    with _lock:
        _fechar_fd_travado()
        _fd = novo_fd
        _caminho = os.path.join(alvo_pasta, nome_ativo)
        _prefixo_atual = prefixo
        _nivel = nivel
        _bytes_escritos = 0
        _suspenso = False
        _espelhar_stderr = bool(espelhar_stderr)
        _erro_stderr = False
        _inicio_mono = time.monotonic()
        _encerrado = False
        _dedup.clear()
        _escrever_bytes_travado(dados_inicio)
        if usar_faulthandler and _fd >= 0 and not _suspenso:
            try:
                import faulthandler
                faulthandler.enable(_fd, all_threads=True)
                _faulthandler_ativo = True
            except Exception:  # noqa: BLE001
                _faulthandler_ativo = False
        if not _atexit_ok:
            atexit.register(encerrar)
            _atexit_ok = True

    _escrever_stderr(linha_inicio)
    if _nivel <= DEPURAR:
        instalar_glib()
    return _caminho


def iniciar_sessao(prefixo="sessao", limite=LIMITE_SESSOES, pasta=None, nivel=None,
                   espelhar_stderr=False, contexto=None, usar_faulthandler=False):
    """Abre um arquivo exclusivo para a sessão e poda sessões antigas mantendo até `limite`."""
    return _abrir_arquivo(
        prefixo=prefixo,
        limite=limite,
        pasta=pasta,
        nivel=nivel,
        espelhar_stderr=espelhar_stderr,
        contexto=contexto,
        usar_faulthandler=usar_faulthandler,
    )


def permitir_autoabertura(sim=True):
    """Permite que ganchos de crash precoce abram um log se ocorrer erro antes de `iniciar_sessao()`."""
    global _permitir_autoabrir
    _permitir_autoabrir = bool(sim)


def depurando():
    """Checagem O(1) antes de montar campos caros de `DEPURAR`."""
    return _nivel <= DEPURAR and not _suspenso


def ativo():
    return _fd >= 0 and not _suspenso and _nivel < DESLIGADO


def caminho_atual():
    return _caminho


def marcar(acao):
    """Registra breadcrumb leve em memória (0 I/O), despejado em `ERRO`/`CRITICO` ou `AVISO(incluir_passos=True)`.

    Evita repetir o mesmo rótulo consecutivo para que loops em lote não expulsem eventos anteriores.
    """
    if not acao:
        return
    if _passos and _passos[-1].endswith(":" + acao):
        return
    dt_ms = int((time.monotonic() - _inicio_mono) * 1000)
    _passos.append(f"{dt_ms}:{acao}")


def resumo_arquivo(caminho):
    """Impressão digital segura de um arquivo (modo, nlink, exec, link, bytes) sem vazar caminho nem nome."""
    try:
        st = os.lstat(caminho)
    except OSError as e:
        return {"erro": e.errno}
    import stat as _stat
    eh_link = _stat.S_ISLNK(st.st_mode)
    modo = _stat.S_IMODE(st.st_mode)
    return {
        "modo": f"0o{modo:03o}",
        "nlink": st.st_nlink,
        "exec": bool(modo & 0o111) if not eh_link else False,
        "link": eh_link,
        "bytes": st.st_size,
    }


def _flush_suprimidos_item_travado(chave, info_item):
    _, qtd, origem, evento, nivel_item = info_item
    if qtd <= 0:
        return None
    exc_tipo, err_no, rc = chave[3], chave[4], chave[5]
    campos = {"suprimidos": qtd}
    if exc_tipo:
        campos["exc"] = exc_tipo
    if err_no is not None:
        campos["errno"] = err_no
    if rc is not None:
        campos["rc"] = rc
    return _formatar_linha(nivel_item, origem, f"{evento}_suprimidos", campos)


def _registrar_interno(nivel, origem, evento, *, exc=None, dedup="", rc=None,
                       bloqueante=True, incluir_passos=False, **campos):
    if nivel < _nivel:
        return
    if _suspenso and not _espelhar_stderr:
        return
    if getattr(_tls, "em_log", False):
        return
    # Se houve crash antes de `iniciar_sessao()`, tenta abrir automaticamente (se permitido).
    if _fd < 0 and _permitir_autoabrir and nivel >= ERRO and _nivel < DESLIGADO:
        iniciar_sessao(prefixo="sessao", limite=LIMITE_SESSOES, espelhar_stderr=_espelhar_stderr)

    _tls.em_log = True
    linhas_extra = []
    try:
        # Formatação e sanitização sempre FORA do lock (evita deadlock se str(exc) reentrar).
        exc_tipo, tb_str = _formatar_exc(exc)
        err_no = getattr(exc, "errno", None) if exc is not None else campos.get("errno")
        rc_val = rc if rc is not None else campos.get("rc")
        if exc_tipo and "exc" not in campos:
            campos["exc"] = exc_tipo
        if exc is not None and "msg" not in campos:
            msg_exc = str(exc)
            if msg_exc:
                campos["msg"] = msg_exc
        if err_no is not None and "errno" not in campos:
            campos["errno"] = err_no
        if rc is not None and "rc" not in campos:
            campos["rc"] = rc
        if (nivel >= ERRO or incluir_passos) and _passos and "passos" not in campos:
            campos["passos"] = ",".join(_passos)
        if nivel >= ERRO and tb_str and "tb" not in campos:
            campos["tb"] = tb_str

        linha = _formatar_linha(nivel, origem, evento, campos)
        dados = linha.encode("utf-8", errors="backslashreplace")

        agora = time.monotonic()
        chave_dedup = (origem, evento, nivel, exc_tipo, err_no, rc_val) if dedup is not None else None
        usar_dedup = bool(dedup) or nivel == AVISO

        if not _lock.acquire(blocking=bloqueante):
            return
        try:
            if usar_dedup and chave_dedup is not None:
                existente = _dedup.get(chave_dedup)
                if existente is not None:
                    if agora - existente[0] < JANELA_DEDUP_S:
                        existente[1] += 1
                        _dedup.move_to_end(chave_dedup)
                        return
                    ev_linha = _flush_suprimidos_item_travado(chave_dedup, existente)
                    if ev_linha:
                        linhas_extra.append(ev_linha)
                    _dedup.move_to_end(chave_dedup)
                elif len(_dedup) >= CAP_DEDUP:
                    antiga_k, antiga_v = _dedup.popitem(last=False)
                    ev_linha = _flush_suprimidos_item_travado(antiga_k, antiga_v)
                    if ev_linha:
                        linhas_extra.append(ev_linha)
                _dedup[chave_dedup] = [agora, 0, origem, evento, nivel]

            for extra in linhas_extra:
                _escrever_bytes_travado(extra.encode("utf-8", errors="backslashreplace"))
            _escrever_bytes_travado(dados, forcar_flush=(nivel >= ERRO))
        finally:
            _lock.release()

        for extra in linhas_extra:
            _escrever_stderr(extra)
        _escrever_stderr(linha)
    except Exception:  # noqa: BLE001, S110
        pass
    finally:
        _tls.em_log = False


def registrar(nivel, origem, evento, *, exc=None, dedup="", rc=None, incluir_passos=False, **campos):
    _registrar_interno(nivel, origem, evento, exc=exc, dedup=dedup, rc=rc, incluir_passos=incluir_passos, **campos)


def depurar(origem, evento, **campos):
    if _nivel <= DEPURAR:
        _registrar_interno(DEPURAR, origem, evento, **campos)


def info(origem, evento, **campos):
    if _nivel <= INFO:
        _registrar_interno(INFO, origem, evento, **campos)


def aviso(origem, evento, *, exc=None, dedup="", rc=None, incluir_passos=False, **campos):
    if _nivel <= AVISO:
        _registrar_interno(AVISO, origem, evento, exc=exc, dedup=dedup, rc=rc, incluir_passos=incluir_passos, **campos)


def erro(origem, evento, *, exc=None, dedup="", rc=None, **campos):
    if _nivel <= ERRO:
        _registrar_interno(ERRO, origem, evento, exc=exc, dedup=dedup, rc=rc, **campos)


def critico(origem, evento, *, exc=None, rc=None, **campos):
    if _nivel <= CRITICO:
        _registrar_interno(CRITICO, origem, evento, exc=exc, rc=rc, **campos)


def encerrar(codigo=None):
    """Despeja contagens suprimidas, grava linha `fim`, desabilita `faulthandler` e fecha o `fd`."""
    global _encerrado
    if getattr(_tls, "em_log", False):
        return
    _tls.em_log = True
    try:
        linhas_extra = []
        linha_fim = ""
        dur_ms = int((time.monotonic() - _inicio_mono) * 1000)
        with _lock:
            if _encerrado and _fd < 0:
                return
            _encerrado = True
            for k, v in list(_dedup.items()):
                ev_linha = _flush_suprimidos_item_travado(k, v)
                if ev_linha:
                    linhas_extra.append(ev_linha)
            _dedup.clear()
            if _fd >= 0 and not _suspenso and _nivel < DESLIGADO:
                campos_fim = {"dur_ms": dur_ms}
                if codigo is not None:
                    campos_fim["rc"] = codigo
                linha_fim = _formatar_linha(INFO, "registro", "fim", campos_fim)
                for extra in linhas_extra:
                    _escrever_bytes_travado(extra.encode("utf-8", errors="backslashreplace"))
                _escrever_bytes_travado(linha_fim.encode("utf-8", errors="backslashreplace"))
            _fechar_fd_travado()
        for extra in linhas_extra:
            _escrever_stderr(extra)
        if linha_fim:
            _escrever_stderr(linha_fim)
    except Exception:  # noqa: BLE001, S110
        pass
    finally:
        _tls.em_log = False


def desligar():
    """Encerra e reseta estado global para isolamento entre testes."""
    global _nivel, _suspenso, _espelhar_stderr, _erro_stderr, _permitir_autoabrir
    global _caminho, _encerrado
    encerrar()
    with _lock:
        _fechar_fd_travado()
        _nivel = INFO
        _suspenso = False
        _espelhar_stderr = False
        _erro_stderr = False
        _permitir_autoabrir = False
        _caminho = ""
        _encerrado = False
        _dedup.clear()
        _passos.clear()


def _hook_excecao(exc_type, exc_value, exc_tb):
    if issubclass(exc_type, KeyboardInterrupt):
        if _orig_excepthook is not None:
            _orig_excepthook(exc_type, exc_value, exc_tb)
        return
    try:
        exc = exc_value if exc_value is not None else exc_type()
        _registrar_interno(CRITICO, "crash", "excecao_nao_tratada", exc=exc, bloqueante=False)
    finally:
        # Não retém `exc_value` (evita ciclo de referência).
        if _orig_excepthook is not None:
            _orig_excepthook(exc_type, exc_value, exc_tb)


def _hook_thread(args):
    if issubclass(args.exc_type, KeyboardInterrupt):
        if _orig_thread_hook is not None:
            _orig_thread_hook(args)
        return
    try:
        nome = args.thread.name if args.thread is not None else "desconhecida"
        exc = args.exc_value if args.exc_value is not None else args.exc_type()
        _registrar_interno(CRITICO, "crash", "thread_excecao", thread=nome, exc=exc, bloqueante=False)
    finally:
        if _orig_thread_hook is not None:
            _orig_thread_hook(args)


def _hook_unraisable(unraisable):
    try:
        exc = unraisable.exc_value
        if exc is not None:
            _registrar_interno(
                AVISO, "runtime", "excecao_unraisable",
                exc=exc, dedup="unraisable", bloqueante=False,
            )
    finally:
        if _orig_unraisable_hook is not None:
            _orig_unraisable_hook(unraisable)


def instalar_ganchos():
    """Instala ganchos Python sem realizar nenhum I/O no startup."""
    global _ganchos_ok, _orig_excepthook, _orig_thread_hook, _orig_unraisable_hook
    if _ganchos_ok:
        return
    _orig_excepthook = sys.excepthook
    _orig_thread_hook = threading.excepthook
    _orig_unraisable_hook = sys.unraisablehook
    sys.excepthook = _hook_excecao
    threading.excepthook = _hook_thread
    sys.unraisablehook = _hook_unraisable
    _ganchos_ok = True


def instalar_glib():
    """Opt-in (`--depurar` / `FAXINA_LOG=depurar`): captura WARNING/CRITICAL/ERROR do GLib sem bloquear."""
    global _glib_ok
    if _glib_ok:
        return
    try:
        from gi.repository import GLib
        if not hasattr(GLib, "log_set_writer_func"):
            return

        def _escritor(nivel_glib, campos, *_resto):
            try:
                if nivel_glib & (GLib.LogLevelFlags.LEVEL_ERROR | GLib.LogLevelFlags.LEVEL_CRITICAL):
                    lv = ERRO
                elif nivel_glib & GLib.LogLevelFlags.LEVEL_WARNING:
                    lv = AVISO
                else:
                    return GLib.LogWriterOutput.HANDLED
                mapa = {}
                for c in campos or ():
                    k = getattr(c, "key", None)
                    v = getattr(c, "value", None)
                    if not isinstance(k, str):
                        continue
                    if isinstance(v, (bytes, bytearray)):
                        mapa[k] = v.decode("utf-8", errors="surrogateescape")
                    elif isinstance(v, str):
                        mapa[k] = v
                msg = mapa.get("MESSAGE", "")
                if not msg and hasattr(GLib, "log_writer_format_fields"):
                    try:
                        msg = (GLib.log_writer_format_fields(nivel_glib, campos, False) or "").strip()
                    except Exception:  # noqa: BLE001
                        msg = ""
                dom = mapa.get("GLIB_DOMAIN") or "glib"
                _registrar_interno(lv, "glib", "aviso", dominio=dom, msg=msg, dedup=f"glib:{dom}", bloqueante=False)
            except Exception:  # noqa: BLE001, S110
                pass
            return GLib.LogWriterOutput.HANDLED

        GLib.log_set_writer_func(_escritor, None)
        _glib_ok = True
    except Exception:  # noqa: BLE001, S110
        pass
