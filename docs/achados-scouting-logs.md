# Achados do scouting de logs (`v0.24.0`, `a69ef45`)

Este documento separa **problemas pré-existentes** encontrados durante o levantamento dos 52 arquivos Python da `v0.24.0` (e da auditoria externa GWA + debate adversarial) que **não** foram introduzidos pela criação de `faxina/registro.py`.

> Bugs diretamente expostos ou exigidos pela criação dos logs (como `repositorios.py:301` sem `LC_ALL="C.UTF-8"` para classificar `pkexec` em inglês) foram corrigidos junto com a instrumentação. Os itens abaixo permanecem registrados para triagem e correção em PRs focados.

---

## Alta / Média prioridade (comportamento ou perda silenciosa)

| Local (`v0.24.0`) | Problema encontrado | Risco / Impacto | Sugestão |
|---|---|---|---|
| `faxina/instalador.py:275` | `subprocess.run(["/usr/bin/dpkg-deb", "--fsys-tarfile", ...], stderr=subprocess.DEVNULL, check=False, timeout=300)` ignora `returncode`. | Pacote `.deb` corrompido falha silenciosamente na extração de atalho interno. | Checar `returncode` (já passaremos a registrar em `AVISO` no Lote 2; avaliar propagar aviso na prévia). |
| `faxina/instalador.py:420` | `subprocess.Popen(["bsdtar", "-xOf", ...], stderr=subprocess.DEVNULL)` não checa `returncode` no fluxo normal. | Arquivo extraído truncado ou falho depende só da conferência de tamanho posterior. | Validar `returncode` e `stderr` de forma explícita. |
| `faxina/limpeza.py:1387` | `except OSError:` em `_ler_montagens_ou_none` não captura `as e` (descarta `errno`). | Difícil saber por que `/proc/self/mounts` falhou no modo fail-closed. | Corrigir captura `as e` durante instrumentação (ou manter teste específico). |
| `faxina/telas.py:843-847` | Em `remover.tarefa`, `backups.descartar(...)` após `ainda_instalado` roda sem `try/except OSError` próprio antes do `raise`. | Se `descartar` falhar, a exceção de disco mascara o erro original de remoção. | Proteger `descartar` com `try/except OSError` (será protegido no Lote 5). |
| `faxina/telas.py:881,924,970,1010` | Chamadas síncronas de disco (`backups.listar`, `backups.descartar`, `inicio.listar`, `inicio.disponiveis`) sem tratamento de exceção na UI. | Permissão negada ou disco falhando pode lançar exceção dentro de handler GTK. | Avaliar mover para `em_segundo_plano` ou tratar `OSError` com `mostrar_erro`. |
| `faxina/tela_instalar.py:383,450` | `os.path.getsize(self.original)` sem `try/except OSError`. | Se o instalador for apagado/movido entre selecionar e instalar, levanta exceção na UI. | Tratar `OSError` e mostrar aviso claro. |
| `faxina/tela_instalar.py:118` | Acesso direto a `espaco.pastas_do_usuario()["DOWNLOAD"]`. | Se `user-dirs.dirs` omitir ou tiver entrada estranha, pode gerar `KeyError`. | Usar `.get("DOWNLOAD")` com fallback seguro. |
| `faxina/sistema.py:20,96` | `tempos_cpu()` e `shutil.disk_usage("/")` não tratam leitura vazia ou `OSError`. | Chamados a cada 2 s na thread de UI (`VisaoGeral.medir`); erro transitório gera exceção no tick GLib. | Tratar `(OSError, ValueError)` e retornar fallback neutro. |
| `faxina/fontes.py:167-181` | `rodar_vivo()` não aceita `timeout` e corta `erros.read()` inteiro na memória antes de pegar `[-8000:]`. | Comando travado pode segurar a tela indefinidamente; `stderr` gigante aloca RAM inteira antes do corte. | Adicionar limite de escrita/leitura ou drenagem limitada em PR próprio. |
| `faxina/backups.py:343,346` | Falhas em `systemctl --user` durante backup/restauração (quando presentes) não têm retorno verificado em alguns caminhos. | Estado de serviço do usuário pode divergir silenciosamente após restauração. | Auditar e confirmar cada chamada `systemctl` em `backups.py`. |
| `faxina/repositorios.py:301` | `subprocess.run` direto sem `LC_ALL="C.UTF-8"` / `LANGUAGE=""` nem `timeout=None` explícito. | Mensagens de erro do `pkexec` saem traduzidas, quebrando regexes em inglês (`Not authorized`, `No authentication agent`). | **Corrigido neste trabalho** (Lote 3 — Worker 2). |
| `faxina/backups.py:90-97` | `copiar()` usa `os.link(origem, destino)` compartilhando o mesmo inode entre o binário vivo e o backup. | Qualquer mutação de permissão/conteúdo no arquivo original altera também a cópia guardada sem invalidar caminhos (descoberto no Chaos Drill). | Avaliar cópia isolada (`shutil.copy2`) ou verificação/registro explícito de `modo` ao restaurar. |
| `faxina/fontes.py:562-568,801` | `e_appimage()` checa apenas bytes mágicos ELF/`AI` e `ainda_instalado()` checa apenas `os.path.exists(app.id)` para AppImage/Local. | Um AppImage sem permissão `+x` é aceito como "instalado" e a restauração reporta sucesso mesmo sem poder abrir (ao contrário de `instalador.py:757` e `novaversao.py:244`). | Avaliar garantir bit `+x` em `backups.reinstalar()` e/ou validar execução em PR separado. |

## Baixa prioridade (ergonomia e robustez)

| Local (`v0.24.0`) | Problema encontrado | Sugestão |
|---|---|---|
| `faxina/telas_inicio.py:21,24` | `subprocess.Popen(["gnome-session-quit", "--reboot"])` e `["systemctl", "reboot"]` sem `try/except OSError`. | Envolver em `try/except OSError` com `mostrar_erro` (coberto no Lote 5). |
| `faxina/tela_espaco.py:648-649`, `tela_metadados.py:161`, `tela_orfas.py:93`, `tela_repetidos.py:125`, `tela_novaversao.py:129`, `janela.py:504` | `Gtk.FileLauncher` / `Gtk.UriLauncher` chamados com `launch(..., None, None)` sem callback de erro. | Opcional: passar callback para registrar falha ao abrir gerenciador de arquivos ou navegador. |
| `faxina/tela_espaco.py:389-390` | Erro em `ver_discos.pronto` só altera o rótulo na UI sem chamar `anotar`. | Já capturado por `em_segundo_plano()`; opcional chamar `anotar(erro, origem="espaco")`. |
| `faxina/tela_triturador.py:74` | Erro em `olhar_disco.pronto` cai silenciosamente para `triturador.MEDIA`. | Já capturado por `em_segundo_plano()`; avaliar avisar quando detecção de SSD/HD falhar. |
| `faxina/tela_instalar.py:473-476` | `except OSError:` em `lancar()` descarta `e` antes de mostrar erro. | Registrar `errno` (coberto no Lote 5). |
| `faxina/tela_espaco.py:771` | `except OSError: return` em `pedir_para_tirar` engole falha silenciosamente. | Registrar `errno` em `AVISO` (coberto no Lote 5). |
| `faxina/limpeza.py:274+` / `faxina/orfas.py:100+` | Algumas sondagens retornam `{}` / `None` em falha, deixando a UI vazia sem distinguir "nada encontrado" de "erro ao ler". | Agora ficarão visíveis no log (`AVISO`); avaliar feedback visual separado na UI em PR futuro. |
| `testes/teste_fontes.py` | Durante a execução da suíte, `socketserver` imprime 1 traceback benigno (`BrokenPipeError` / `ConnectionResetError`) vindo de servidor HTTP de teste quando o cliente fecha cedo. | Apenas ruído de teste; silenciar `handle_error` no helper de teste se incomodar. |
