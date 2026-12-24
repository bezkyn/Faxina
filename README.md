# Faxina

Verifica se o computador está bem, mostra o que ocupa espaço, instala atualizações, limpa arquivos desnecessários, remove aplicativos (.deb, Flatpak, Snap e AppImage) e controla inicialização, processos, serviços e repositórios. Feito em Python com GTK4 e libadwaita.

## Instalar

    cd ~/Projeto/Faxina
    bash instalar.sh

O script instala o que faltar (pede a senha do sudo), roda os testes, passa pelas telas (guardando uma imagem de cada em `telas/`, só no seu computador) e cria o atalho no menu.
Não há compilação: o atalho aponta para esta pasta, então não a mova depois de instalar.

Feito para Ubuntu 24.04, Debian 13 e sistemas baseados neles, como Zorin OS 18 e Linux Mint 22. Precisa do GTK 4.14, da libadwaita 1.5 e do Python 3.12, ou mais novos. Testado no Zorin OS 18.
Em outras famílias, como Fedora e Arch, ele avisa que não é compatível e não abre.

## Verificação, espaço e atualizações

- Visão geral: atualizações, reinício pendente, espaço, saúde do disco (pelo UDisks) e memória
- Espaço: arquivos acima de 100 MB, pastas e itens esquecidos em Downloads. O que é apagado vai para a lixeira. Pastas ocultas não entram nos arquivos
- Atualizações: apt (`upgrade`, que nunca remove pacotes), Flatpak e Snap em um botão só

- Durante a atualização, a barra segue o que o apt e o Flatpak informam. O Snap não informa o andamento

## Histórico

Mostra o que o Faxina limpou, atualizou, removeu ou mudou, com botão para restaurar o que tem backup. Fica em `~/.local/share/faxina/historico.jsonl`, só neste computador, com os últimos 500 registros. Dá para apagar pela própria tela.

## Arquivos repetidos

Em Espaço, aba Repetidos. Compara o conteúdo inteiro de fotos, vídeos, músicas e documentos acima de 200 KB. Pastas ocultas, protegidas e projetos com `.git` ficam de fora.
Nada vem marcado, uma cópia sempre fica, e cada arquivo é conferido de novo antes de ir para a lixeira.

## O computador está lento?

Na Visão geral. Observa por alguns segundos o processador, a memória, o disco e os programas, e diz o que está pesando. Só lê.

## Lembrete de limpeza

Desligado de fábrica. Em Preferências, dá para escolher toda semana ou todo mês. Usa um timer do systemd na sua conta (`faxina-lembrete`), avisa se houver mais de 1 GB para limpar e nunca apaga nada.

## Pacote .deb

`bash empacotar.sh` testa, monta o pacote em `dist/` e instala. Depois disso o programa não depende mais desta pasta.
Para tirar: `sudo apt remove faxina`.

## Fotos para divulgação

`bash fotos.sh` tira uma foto de cada tela, nos dois temas, em `fotos/`. Os dados são de exemplo. Com `--reais`, aparecem os do computador.

## Como remove

- .deb: simula com o `apt-get`, mostra o que mais sairia junto e recusa se atingir partes essenciais do sistema
- Flatpak: `flatpak uninstall`, com opção de apagar os dados
- Snap: `snap remove`, que guarda uma cópia dos dados, a menos que você peça para apagar
- AppImage: manda o arquivo e o atalho para a lixeira

AppImages são procurados em `~/AppImages`, `~/Applications`, `~/Aplicativos`, `~/Downloads`, `~/.local/bin` e na área de trabalho.

## Backup antes de remover

A confirmação traz marcada a opção de backup. As cópias ficam em `~/.local/share/faxina/backups` e voltam pelo botão "Backups" da tela Aplicativos.

- .deb: guarda os pacotes removidos, na mesma versão. Usa o cache do apt ou baixa do repositório. Restaura sem internet se as dependências ainda estiverem instaladas
- Flatpak e Snap: guarda a origem e os dados que seriam apagados. Ao restaurar, baixa a versão atual
- AppImage: guarda o arquivo e o atalho

Se o backup falhar, nada é removido sem você confirmar.
Depois de uma restauração completa, o backup é apagado. Se a restauração falhar, ele continua guardado. Se só as configurações não voltarem, restaurar de novo traz o que faltou.

## Programas instalados à mão e sobras

O filtro Locais mostra programas da sua conta com atalho no menu. Se o programa estiver fora de `~/.local/bin` e `~/bin`, sai só o atalho.

Ao remover .deb, AppImage e locais, a confirmação lista configurações, dados, cache e serviços com nome idêntico ao do programa. Vêm desmarcados, e os marcados vão para a lixeira.
Nada é listado quando outro programa instalado usa o mesmo nome.

## Processos, serviços e repositórios

- Processos: só os da sua conta, agrupados por aplicativo. Os que sustentam a sessão não aparecem
- Serviços: os essenciais ficam com cadeado. Os outros usam `systemctl enable/disable --now`
- Repositórios: só os de terceiros podem ser desligados. O arquivo anterior fica guardado com `.save` no final

## Privacidade

Apaga histórico, cookies e formulários de Firefox, LibreWolf, Zen, Waterfox, Chrome, Brave, Chromium, Edge, Vivaldi e Opera. Se o navegador estiver aberto, avisa que vai fechá-lo antes de apagar.
Favoritos, senhas, cartões, endereços e abas abertas não são tocados. Os ícones dos sites visitados saem junto com o histórico, menos os dos favoritos.

Em "Sites que continuam conectados", você escolhe os sites cujos cookies nunca saem. Vale para o domínio todo: `google.com` inclui `accounts.google.com`.

## Triturador

Tem tela própria no menu. Aceita arquivos arrastados e mostra uma máquina triturando enquanto trabalha. Ela segue a opção de animações do sistema.

Ele escreve dados aleatórios por cima do arquivo, troca o nome e apaga, sem passar pela lixeira. Também tira as miniaturas dele. Só aceita o que está na pasta pessoal ou em discos externos, e nunca a pasta pessoal inteira.
Em HD, programas de recuperação não trazem de volta. Em SSD e pendrive, um laboratório ainda poderia achar restos. Em btrfs e parecidos não há garantia. A revisão diz qual é o seu caso. Backups e nuvem não são tocados.

## O que a limpeza apaga

Antes de apagar, mostra cada item. Enquanto limpa, uma vassoura varre a tela. Só sai o que apareceu na lista, exceto pacotes baixados, relatórios e registros, que são limpos por inteiro.
As pastas protegidas, em Preferências, nunca são apagadas.


- Lixeira, miniaturas e cache da sua conta. Modelos de IA em `~/.cache` (huggingface, torch, whisper, ollama, lm-studio, gpt4all, kagglehub) e as pastas do rclone e do Playwright são mantidos
- Lixeira dos pendrives e HDs externos conectados, só a sua (`.Trash-1000`)
- Recentes guardados pelo VLC, LibreOffice, mpv e Editor de Texto, com o programa fechado, e o histórico do terminal
- Lista de documentos recentes (não os documentos) e atalhos do menu que apontam para programas inexistentes
- Pacotes que sobraram (`apt-get autoremove`) e versões antigas de Snap
- Pacotes .deb já baixados (`apt-get clean`), relatórios em `/var/crash` e registros do sistema com mais de 7 dias

## Código

- `faxina/fontes.py`: encontra e remove aplicativos, sem depender do GTK
- `faxina/sistema.py`, `limpeza.py`, `inicio.py`: medição, limpeza e inicialização, também sem GTK
- `faxina/navegadores.py`, `tela_privacidade.py`: rastros dos navegadores
- `faxina/animacao.py`, `vassoura.py`, `maquina.py`: as cenas animadas, desenhadas com formas simples
- `faxina/triturador.py`, `tela_triturador.py`: triturador
- `faxina/config.py`: pastas protegidas e tema (sistema, claro ou escuro)
- `faxina/sobras.py`: arquivos que cada programa deixou
- `faxina/backups.py`: cópia e restauração dos aplicativos removidos
- `faxina/processos.py`, `servicos.py`, `repositorios.py`: as três telas do sistema, sem GTK
- `faxina/verificacao.py`, `espaco.py`, `atualizacoes.py`: a lógica dessas telas, sem GTK
- `faxina/historico.py`, `repetidos.py`, `lentidao.py`, `lembrete.py`: lógica do histórico, dos repetidos, do exame de lentidão e do lembrete, sem GTK
- `faxina/tela_historico.py`, `tela_repetidos.py`, `tela_lentidao.py`: a interface delas
- `faxina/janela.py`, `telas.py`, `telas_inicio.py`, `telas_sistema.py`, `base.py`: interface
- `testes/`: testes da lógica, que não removem nada

## Licença e créditos

GPL-3.0-or-later. Inspirado no [Stacer](https://github.com/oguzhaninan/Stacer), de Oguzhan Inan (GPL-3.0).
Algumas categorias da limpeza foram inspiradas no [BleachBit](https://www.bleachbit.org).
Ícones [Phosphor](https://phosphoricons.com), licença MIT, em `dados/icons/`.
