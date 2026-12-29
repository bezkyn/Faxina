# Guia de logs de diagnóstico do Faxina

Este guia é a referência principal — para pessoas e agentes — sobre como o Faxina registra informações de depuração, como escrever novos logs sem prejudicar desempenho ou privacidade e **o que justifica (e o que não justifica) um teste**.

> **Resumo rápido**: o Faxina mantém **um arquivo de log por sessão** (até os últimos **5**), salvo em `$XDG_STATE_HOME/faxina/logs/` (ou `~/.local/state/faxina/logs/`). Funciona mesmo quando o aplicativo é aberto pelo menu (`.desktop`, AppImage, `.deb` ou `.rpm`), sem depender de terminal.

---

## 1. Histórico (`historico.jsonl`) vs. Logs (`registro.py`)

O Faxina tem **dois** registros diferentes, com públicos e regras distintas:

| Aspecto | Histórico (`faxina/historico.py`) | Logs de diagnóstico (`faxina/registro.py`) |
|---|---|---|
| **Para quem** | Usuário final (tela **Histórico**). | Depuração técnica, manutenção e issues. |
| **Onde fica** | `~/.local/share/faxina/historico.jsonl` (`XDG_DATA_HOME`). | `~/.local/state/faxina/logs/sessao-*.log` (`XDG_STATE_HOME`). |
| **O que guarda** | Ações concluídas em linguagem simples (ex.: "Removeu Firefox"). | Eventos técnicos compactos, códigos de saída, `errno`, duração, `pkexec` 126/127 e tracebacks sanitizados. |
| **Retenção** | Até 500 entradas (enxugado acima de 600). | **1 arquivo por sessão**, até **5 sessões** interativas (`sessao-*.log`) e até **2** execuções do lembrete (`lembrete-*.log`). |
| **Impacto de falha** | Nunca atrapalha a tarefa principal. | Nunca atrapalha a tarefa principal (`_suspenso = True` se o disco falhar). |

O caminho `$XDG_STATE_HOME` foi escolhido conforme a especificação XDG:
- `$XDG_CACHE_HOME` (`~/.cache`) pode ser apagado a qualquer momento por ferramentas de limpeza (inclusive o próprio Faxina).
- `$XDG_DATA_HOME` (`~/.local/share`) é reservado a dados duráveis do usuário (como o histórico e os backups).
- `$XDG_RUNTIME_DIR` (`/run/user/<uid>`) desaparece no logout/reboot.
- `$XDG_STATE_HOME` (`~/.local/state`) é exatamente o lugar de logs e estado local entre sessões. Variáveis `XDG_STATE_HOME` relativas ou vazias são **ignoradas** por segurança.

---

## 2. Como os arquivos de sessão funcionam

- **Nomes únicos sem corrida**: `sessao-AAAAMMDD-HHMMSS-<pid>-<seq>.log` (aberto com `O_CREAT | O_EXCL | O_NOFOLLOW`). Se dois processos abrirem no mesmo segundo ou um PID for reciclado, `<seq>` sobe de `0` até `63` — uma colisão nunca desativa o log.
- **Permissões e symlinks**:
  - Os diretórios `faxina/` e `logs/` são abertos com `O_DIRECTORY | O_NOFOLLOW`, modo `0o700`, validando `st_uid == os.getuid()`.
  - O arquivo folha é criado **diretamente** em modo `0o600` usando `dir_fd` + `O_NOFOLLOW` — não existe janela de `chmod` depois da criação (o `RotatingFileHandler` da stdlib do Python 3.12–3.15 nem aceita parâmetro `opener=`).
- **Poda segura contra relógio regressivo (NTP)**: ao abrir uma sessão nova, o arquivo ativo é **explicitamente excluído** da lista de poda. Os demais arquivos com o mesmo prefixo são ordenados por `(nome, mtime)` e apenas os `limite - 1` mais recentes ficam. Assim, mesmo que o relógio do sistema volte atrás, a sessão recém-aberta nunca é apagada.
- **Separação do `--lembrete` e do `--autoteste`**: o timer opcional do `systemd --user` grava em `lembrete-*.log` (limite `2`) e `--autoteste` grava em `autoteste-*.log` (limite `2`, nível `DEPURAR`). Nenhum dos dois expulsa as últimas 5 sessões abertas pelo usuário.
- **Abertura via `.desktop` e instância única**:
  - Quando o usuário clica no ícone do menu (`.deb`, `.rpm`, AppImage ou `instalar.sh`), não há terminal e `stderr` costuma ir para lugar nenhum. `Aplicativo.do_startup()` abre o arquivo de sessão automaticamente e ativa `faulthandler.enable(fd, all_threads=True)` para registrar até mesmo crashes nativos (`SIGSEGV`/`SIGABRT`).
  - Se o Faxina já estiver aberto e uma segunda chamada (ex.: `--limpeza` vinda do lembrete ou segundo clique) repassar o comando via D-Bus para a janela primária, a segunda instância **não** cria um novo arquivo de sessão.
- **CLIs rápidos e testes unitários não sujam o disco**: `--versao`, `--nova-versao`, `--olhar` e `testes/teste_fontes.py` não criam arquivos em `~/.local/state/faxina/logs/` (salvo quando `--depurar` ou `FAXINA_LOG` são passados explicitamente).

### Como ativar mais detalhes ao investigar um bug

```bash
# Modo depuração (ativa nível DEPURAR, espelha no terminal e liga captura GLib WARNING/CRITICAL):
python3 faxina.py --depurar

# Ou via variável de ambiente (funciona também em .desktop / AppImage):
FAXINA_LOG=depurar /usr/bin/faxina

# Desativar completamente:
FAXINA_LOG=off /usr/bin/faxina
```

Valores aceitos em `FAXINA_LOG`: `depurar` (`debug`), `info`, `aviso` (`warn`, `warning`), `erro` (`error`), `critico` (`critical`), `off` (`desligado`, `0`, `nao`).

---

## 3. Formato de saída: `logfmt` estrito

Cada evento ocupa **exatamente uma linha** em formato `logfmt` estrito (legível por humanos em issues e parseável sem ambiguidade por scripts):

```text
2026-12-28T16:10:02Z INFO registro inicio pid=4120 py=3.15.3 sessao=wayland desktop=GNOME dbus=true uid=1000 euid=1000 appimage=false versao=0.24.0 empacotado=true
2026-12-28T16:10:15Z INFO fontes pkexec_cancelado cmd="pkexec /bin/sh -c script:inline:3a9f12c0:148B" ms=2140
2026-12-28T16:10:22Z AVISO fontes cmd_falhou cmd="dnf5 check-upgrade" rc=101 ms=830 err="Failed to download metadata"
2026-12-28T16:11:04Z INFO registro fim dur_ms=62100 rc=0
```

Por que não texto livre `chave=valor` sem aspas?
- Sem aspas e escape formal, um espaço ou `=` no valor quebra qualquer parser, e caracteres de controle (`\r`, `\n`, `\x1b` ANSI, `\u202e` BiDi) permitem **injeção de log** (`CWE-93` / `CWE-117`) e falsificação visual ao colar o arquivo em uma issue.
- No `registro.py`, todo valor vazio ou com caractere fora de `[A-Za-z0-9_./:-]` recebe aspas duplas e escape bijetivo (`\\`, `\"`, `\n`, `\r`, `\t` e `\uXXXX` para C0, DEL/C1, `\u2028–\u2029`, marcadores BiDi e `surrogateescape`).
- Tracebacks vão no campo `tb="..."`, mantendo **1 evento = 1 linha**.

---

## 4. Níveis de log: o que usar em cada caso

| Nível | Quando usar | Exemplo real no Faxina |
|---|---|---|
| `DEPURAR` | Diagnóstico sob demanda (`--depurar`). Resumos agregados, durações lentas (`>= 500 ms`), fallbacks opcionais ou causas internas já traduzidas em `Falha`. | Resumo de tempo/bytes por categoria na Limpeza; contagem de `downloads` inacessíveis; falha de `vacuum` no navegador. |
| `INFO` | Marcos de fluxo real da sessão e ações iniciadas/concluídas/canceladas pelo usuário. Poucas linhas por sessão. | `inicio` / `fim`; `limpeza_inicio` / `limpeza_fim`; `remover_inicio` / `remover_ok`; `pkexec_cancelado` (`126`). |
| `AVISO` | Falha recuperável ou condição anômala que merece atenção, mas não impede o app de continuar. | Subprocesso com `rc` inesperado; `pkexec` `127` (sem agente Polkit ou senha negada); `config.json` corrompido; falha em `historico.jsonl`; backup inválido pulado. |
| `ERRO` | A operação pedida pelo usuário falhou de fato, timeout de subprocesso, ou exceção inesperada em thread de fundo. | `TimeoutExpired` (`124`); `remover_ainda_instalado`; restauração parcial de backup; falha de `reiniciar()`; exceção não-`Falha` em `em_segundo_plano()`. |
| `CRITICO` | Exceção não tratada no topo do processo, em thread solta ou em callback `GLib.idle_add`. | `sys.excepthook`, `threading.excepthook`, falha dentro de `entregar()` em `base.em_segundo_plano()`. |

### Regra de ouro para subprocessos (`fontes.rodar` e `fontes.rodar_vivo`)

`rodar()` e `rodar_vivo()` já registram automaticamente qualquer retorno fora de `ok=(0,)`. Por isso, **sempre declare os códigos esperados de leitura** para evitar falsos positivos:

- `dnf5 check-upgrade` → `ok=(0, 100)` (`100` = há atualizações).
- `dnf5 --cacheonly autoremove --assumeno` / `dnf5 remove --assumeno` / `dnf5 install --assumeno` → `ok=(0, 1)` (`1` = simulação abortada de propósito).
- `dnf5 --cacheonly needs-restarting -r` → `ok=(0, 1)` (`1` = reinício necessário).
- `dpkg-query -S` / `dpkg-query -W` / `dpkg --compare-versions` / `rpm -q` / `rpm -qf` / `rpm -K` / `flatpak info` / `snap list` → `ok=(0, 1)`.
- `rpmdev-vercmp` → `ok=(0, 11, 12)` (`11` e `12` significam versão maior/menor).
- `pacman -Qmq` / `-Qdtq` / `-Qu` / `-Qo` → `ok=(0, 1)`.
- `pacman -T` → `ok=(0, 127)` (`127` = dependências faltando).
- `checkupdates` → `ok=(0, 2)` (`2` = nenhuma atualização).
- `pw-dump` → `ok=(0, 127)` (ausente = fallback esperado para `pactl`).
- `systemctl --user is-enabled` → `ok=(0, 1, 3, 4)` (`1` desabilitado, `4` unidade não encontrada).
- `pkexec ...` → `ok=(0, 126)` (`126` = usuário cancelou o diálogo de senha; fluxo normal, logado em `INFO`).

### Classificação exata de `pkexec` (`126` vs `127`)

O `pkexec` roda no Faxina com `LC_ALL="C.UTF-8"` e `LANGUAGE=""`, então suas mensagens chegam em inglês. Use sempre `registro.classificar_pkexec(rc, stderr, sintetico=...)`:

| Exit code | Condição | Classificação | Nível |
|---|---|---|---|
| `124` (sintético) | `subprocess.TimeoutExpired` | `timeout` | `ERRO` |
| `127` (sintético) | `FileNotFoundError` | `ausente` | `AVISO` |
| `0` | Sucesso | `ok` | (silencioso) |
| `126` | Usuário cancelou diálogo (`Request dismissed`) | `cancelado` | `INFO` |
| `127` | `Not authorized` | `negado` | `AVISO` |
| `127` | `No authentication agent` / `textual` / `local authentication agent` | `sem_agente` | `AVISO` |
| `127` | `must be setuid root` / `Error checking for authorization` / `Error getting authority` | `erro_polkit` | `AVISO` |
| `1..125`, `128+` | Falha do programa executado como root | `falha` | `ERRO` |

**Atenção**: um código `127` sintético gerado por `FileNotFoundError` em `fontes.py` nunca deve ser confundido com falha do agente Polkit — por isso existe o parâmetro `sintetico=True`. Em ações não idempotentes, nunca assuma que "nada executou" apenas pelo código de saída sem conferir o estado real do sistema.

---

## 5. Privacidade e redação: o que NUNCA pode ir para o log

O Faxina lida com arquivos pessoais, navegadores, metadados de fotos e trituração segura. Mesmo com logs locais (`0o600`), usuários anexam esses arquivos em issues públicas.

**Regras automáticas do `registro.py`:**
- **Caminhos pessoais**: prefixos `$HOME`, `realpath($HOME)` (inclusive forma `file://` e percent-encoded), `/run/media/<user>` e `/run/user/<uid>` têm o **caminho inteiro** (incluindo o nome do arquivo!) substituído por `~/h:<hash8>.<ext>` (allowlist alfanumérica de até 8 chars). Assim, `~/Imposto.pdf` vira `~/h:9c12ab34.pdf` — preserva a extensão e a correlação de que é o mesmo arquivo sem expor o nome.
- **URLs e credenciais**: `://user:pass@host` vira `://***@host`; `Bearer <token>`, `token=...`, `password=...`, `sig=...`, `--token=X` e pares `["--token", "X"]` viram `***`.
- **Scripts privilegiados**: `pkexec /bin/sh -c <script>` vira `script:<rotulo>:<hash8>:<N>B`.
- **Pre-slice O(1)**: antes de qualquer regex, entradas maiores que `16 KiB` são fatiadas mantendo os primeiros `2 KiB` e os últimos `14 KiB` (alinhando na quebra de linha). Na extração de erros (`extrair_erro`), `W:`/`N:` são ignorados se houver linhas mais graves e é feito fallback `stderr → stdout`.

**Regras manuais por módulo (nunca passar no log nem como campo extra):**
- `navegadores.py` / `tela_privacidade.py`: **zero** URLs, domínios, `cookies_mantidos`, favoritos, nomes de perfis ou campos de formulário.
- `metadados.py` / `tela_metadados.py`: **zero** coordenadas GPS, autor, modelo do aparelho, datas EXIF, títulos de PDF, caminhos ou JSON do `qpdf`.
- `triturador.py` / `tela_triturador.py`: **zero** nomes/caminhos triturados, hashes MD5 de miniaturas ou token aleatório de `sumir()`.
- `espaco.py` / `mapa.py` / `repetidos.py` / `tela_espaco.py` / `tela_repetidos.py`: **zero** nomes/caminhos de arquivos pessoais, `Path=` da lixeira ou hashes de arquivo.
- `repositorios.py`: **zero** URIs ou linhas brutas de arquivo de repositório (podem conter `user:pass@host` ou tokens).
- `processos.py` / `emuso.py` / `tela_emuso.py`: **zero** `/proc/<pid>/cmdline`, IPs remotos, portas ou lista de aplicativos usando câmera/microfone.
- `atualizacoes.py`: **zero** `stdout` bruto de `apt-get --print-uris`.
- `config.py` / `historico.py`: **zero** conteúdo de `protegidas`, `cookies_mantidos` ou linhas do histórico.

---

## 6. Desempenho, concorrência e fail-safe

1. **Zero dependências pesadas no caminho crítico**: `registro.py` usa apenas `atexit`, `collections`, `errno`, `os`, `sys`, `threading` e `time`. Não importa `logging.handlers` (evita ~34 ms de `socket`/`pickle`/`queue`). `re`, `hashlib` e `urllib.parse` são carregados **sob demanda** somente quando há texto real para sanitizar; `traceback` somente quando há exceção; `faulthandler` somente na abertura da GUI real.
2. **Zero threads extras**: não existe fila/worker em segundo plano só para escrever logs.
3. **Sem log em hot paths**:
   - **Proibido** logar dentro de loops de `os.scandir` / `os.walk`, leitura de `/proc/<pid>`, parsing linha a linha de `stdout`/`sqlite`, loops de cópia/hash em blocos de 1 MiB, ticks de polling (2–3 s) ou renderização GTK (`do_measure`, `do_snapshot`, `do_size_allocate`, `animacao.py`, `maquina.py`, `vassoura.py`).
   - Use **contagem agregada** no fim da operação quando o detalhe for útil (ex.: `limpeza`: tempo e total de bytes por categoria em `DEPURAR`).
4. **Checagem rápida para `DEPURAR`**: sempre envolva campos caros com `if registro.depurando():`.
5. **Deduplicação O(1) sem esconder progressão**: `OrderedDict` LRU (limite `64` entradas, janela `30 s`), usando chave `(origem, evento, nivel, exc_tipo, errno, rc)`. Se o erro mudar de causa ou subir de nível, **ele é logado imediatamente**. Ao expirar a janela, evictar ou chamar `encerrar()`, a linha `<evento>_suprimidos suprimidos=N` registra quantas repetições foram omitidas.
6. **Sem deadlock e sem derrubar o app**:
   - Sanitização e formatação acontecem **antes** de adquirir `_lock` (impede deadlock se `str(exc)` disparar `sys.unraisablehook`).
   - Flag thread-local `_tls.em_log` corta qualquer reentrância.
   - Hooks nativos (`sys.excepthook`, `threading.excepthook`, `sys.unraisablehook`, `GLib.log_set_writer_func`) usam `bloqueante=False` — se o lock estiver ocupado, descartam o evento em vez de travar.
   - Erro no `stderr` espelhado (`EPIPE`/`ENOSPC`) desliga **apenas** o espelhamento em `stderr`, nunca o arquivo.
   - Teto rígido de **2 MiB por sessão** (incluindo o aviso de corte).
   - `faulthandler.disable()` é chamado **estritamente antes** de `os.close(fd)` (evita escrever stack trace em um descritor reutilizado por socket ou SQLite).
   - `GLib.log_set_writer_func` é **opt-in** (ligado apenas com `--depurar` ou `FAXINA_LOG=depurar`), pois no uso normal pode expor caminhos/URIs internos do GTK/GVFS e entra no GIL em threads nativas.

---

## 7. Exemplos práticos: o que FAZER vs. o que NÃO fazer

### Fazer (útil para debug, limpo e seguro)

```python
# 1. Declare códigos esperados de leitura no rodar():
r = rodar(["dnf5", "check-upgrade"], tempo=120, ok=(0, 100))

# 2. Registre apenas o resumo de uma operação longa, com guarda O(1) em DEPURAR:
if registro.depurando():
    registro.depurar("espaco", "analise_fim", ms=ms, pastas=len(pastas), grandes=len(grandes))

# 3. Ao capturar OSError inesperado fora de loop quente, guarde errno e motivo — nunca caminho pessoal:
except OSError as e:
    registro.aviso("espaco", "item_inacessivel", errno=e.errno, dedup="espaco_item")
    return

# 4. Diferencie cancelamento pelo usuário (INFO) de erro real (AVISO/ERRO):
if r.returncode == 126:
    registro.info("limpeza", "limpeza_cancelada")
    raise Cancelado()

# 5. Em módulos sensíveis, registre apenas códigos, extensões e contagens:
registro.info("triturador", "triturar_fim", planejados=len(plano.arquivos), sumiram=sumiram, ficaram=len(ficaram))

# 6. Em polling de tela (2–3 s), passe origem e dedup para janela.anotar():
self.janela.anotar(erro, origem="emuso", dedup="emuso_ler")
```

### Não fazer (ruído, happy path inútil ou vazamento)

```python
# RUIM 1: log dentro de loop quente (centenas/milhares de linhas, queda de performance)
for entry in os.scandir(pasta):
    registro.depurar("espaco", "lendo", caminho=entry.path)  # NUNCA!

# RUIM 2: happy path verboso no nível INFO
registro.info("fontes", "cmd_ok", cmd=args, stdout=r.stdout)  # afoga erros reais!

# RUIM 3: vazamento de privacidade (nome de arquivo, URL, domínio, GPS, cmdline)
registro.aviso("triturador", "falhou", arquivo=caminho)  # NUNCA!
registro.aviso("navegadores", "cookies", site=host)      # NUNCA!

# RUIM 4: chamar rodar() em sondagem sem ok=(...) e gerar AVISO falso todo boot
r = rodar(["rpm", "-q", "--", pacote])  # falta ok=(0, 1)!

# RUIM 5: engolir exceção dentro de worker sem deixar pista
except OSError:
    return  # se falhar no computador de alguém, ninguém nunca descobre por quê!

# RUIM 6: montar string cara antes de checar depurando()
registro.depurar("limpeza", "resumo", itens=str([i.nome for i in lista]))  # paga custo mesmo desligado!

# RUIM 7: logar cancelamento de diálogo GTK como erro
except GLib.Error:
    registro.aviso("tela", "cancelou")  # usuário só fechou o seletor!
```

---

## 8. O que justifica (*warrants*) um teste — e o que não justifica

### O que JUSTIFICA teste automatizado

Teste **invariantes mecânicos que, se quebrarem, causam vazamento, perda de log, travamento ou regressão silenciosa**:

1. **Segurança e permissões de disco**: diretório criado em `0o700`, arquivo em `0o600`, rejeição de symlink tanto na folha quanto em `faxina/` ou `logs/` (`O_NOFOLLOW`) sem levantar exceção.
2. **Retenção e isolamento**: criar 7 sessões `sessao-*.log` mantém exatamente as 5 mais recentes; sessões `lembrete-*.log` nunca expulsam `sessao-*.log`; regressão de `mtime` nunca apaga a sessão ativa; colisão no mesmo segundo+PID tenta `<seq>` sem desligar o logger.
3. **Privacidade e redação**: `$HOME`, `realpath($HOME)`, `file://` percent-encoded, `/run/media/<user>`, `/run/user/<uid>` ocultam **inclusive o nome do arquivo** (preservando só hash e extensão segura); `user:pass@`, `Bearer`, `token=`, `--token=X`, `["--token", "X"]` viram `***`; `pkexec /bin/sh -c` nunca vaza o corpo do script.
4. **Injeção e encoding**: round-trip/escape bijetivo em `logfmt` para espaço, `=`, `"`, `\`, `\r`, `\n`, ANSI `\x1b`, BiDi `\u202e` e `surrogateescape` (`\udc80`).
5. **Pre-slice e extração de causa**: `stderr` de `10 MiB` com erro fatal no fim preserva a linha fatal; fallback `stderr → stdout` quando `stderr` só tem `W:`.
6. **Fail-safe e teto**: `ENOSPC` / `EACCES` suspendem o arquivo sem exceção; `EPIPE` no `stderr` não desliga o arquivo; `st_size` nunca ultrapassa `MAX_BYTES`.
7. **Concorrência e anti-spam**: múltiplas threads gravando + `encerrar()` sem deadlock nem linha corrompida; deduplicação suprime repetições, permite escalonamento de nível/mudança de `errno` e despeja `suprimidos=N` no `encerrar()`.
8. **Classificação `pkexec` e contratos de borda**: `126` = `cancelado`, `127` sintético ≠ `127` do Polkit, `127` com `Not authorized` / `No authentication agent` / `setuid root`, `rodar(..., ok=(0, 1))` silencioso, `em_segundo_plano()` loga exceção inesperada com traceback mas não `Cancelado`.
9. **Sem efeito colateral**: `XDG_STATE_HOME` relativo é ignorado; `testes/teste_fontes.py` cria 0 arquivos em `~/.local/state/faxina/logs/`; `--autoteste` usa prefixo `autoteste` (limite `2`, nível `DEPURAR`) sem expulsar sessões do usuário.

### O que NÃO justifica teste

- **Casar frases exatas ou texto cosmético de log** (ex.: `assertIn("limpeza feita com sucesso", texto)`): trava refatorações úteis sem proteger nenhum invariante real.
- **Testar um log em cada `if`/tela que só repassa para `registro.aviso()`**: basta testar o gancho central (`anotar`, `mostrar_erro`, `em_segundo_plano`, `rodar`) e os poucos fluxos com lógica própria (ex.: `pkexec` em `repositorios`, `qpdf` em `metadados`, `bsdtar` em `instalador`).
- **Testar mocks de `logging.handlers`**: `registro.py` não usa `logging.handlers`.
- **Simular `SIGSEGV` real no meio da suíte principal** (derruba o runner de testes): validar `faulthandler` em subprocesso isolado ou como verificação manual quando necessário.
- **Testar manualmente o que o automatizado não pode confirmar**: abertura real pelo `.desktop`, foco de segunda instância via D-Bus e inspeção real de um log gerado após usar Privacidade/Metadados/Espaço.

---

## 9. Pós-condições, transições (`de → para`) e breadcrumbs

Um log de sucesso que só diz `*_ok` ou `*_fim` porque "não deu exceção" pode esconder bugs silenciosos e mutações cruzadas entre módulos (ex.: um arquivo que passa no SHA-256 mas perde o bit de execução por causa de um hardlink alterado em outro módulo).

Por isso, siga estes quatro padrões em toda operação que altera o estado do sistema:

1. **Registre pós-condições verificáveis sem vazar privacidade**: use `registro.resumo_arquivo(caminho)` para registrar `modo`, `nlink`, `exec`, `link` e `bytes` (zero nome ou caminho) em operações críticas de arquivo (`backups`, `instalador`, `novaversao`, `metadados`, `espaco`).
2. **Registre transições `de → para` e o caminho (`via`)**:
   - Exemplos: `de=0.24.0 para=0.25.0` (`novaversao`), `de=false para=true` (`servicos`, `repositorios`, `inicio`), `via=hardlink|copia` (`backups`), `bytes_orig` → `bytes_limpo` (`metadados`), `bytes_antes` → `bytes_depois` (`navegadores`).
3. **Nunca esconda no-ops, pulos ou fallbacks**: conte e registre `pulados`, `pulados_protegidos`, `pulados_ausentes` e `restaurados` para diferenciar *"falhou"* de *"nem executou porque já existia/estava protegido"*.
4. **Breadcrumbs sem spam (`registro.marcar`) + `incluir_passos=True`**:
   - Chame `registro.marcar("modulo:acao")` na entrada de mutações relevantes (custo 0 de I/O). Repetições consecutivas do mesmo rótulo são deduplicadas automaticamente para que loops em lote (ex.: `limpeza:apagar`) nunca expulsem eventos anteriores da janela de 8 passos.
   - Em `AVISO` de quebra de invariante pós-operação (ex.: AppImage restaurado sem `+x`, sobra de metadados, versão divergente, falha de `pkexec` em `repositorios`), passe `incluir_passos=True` para despejar `passos="..."` com a linha do tempo causal.
