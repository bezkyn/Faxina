# O que o Faxina apaga, e o que ele nunca toca

Entregar a limpeza do computador para um programa pede confiança. Esta página conta o que acontece em cada botão.

## As regras que valem sempre

- **Você vê antes.** Toda limpeza abre uma lista com o nome, o lugar e o tamanho de cada item. Nada sai antes de você confirmar.
- **Só sai o que estava na lista.** Se um arquivo chegar à lixeira depois da revisão, ele fica. A exceção são os pacotes baixados, os relatórios de falha e os registros antigos, que o próprio sistema limpa por inteiro.
- **Sozinho, ele não apaga nada.** O lembrete só avisa.
- **Nada sai do seu computador.** Não há conta, estatística nem envio de dados. A internet é usada apenas para buscar atualizações e baixar pacotes, pelos programas do sistema.

## Limpeza

| Categoria | O que é | Já vem marcada |
|---|---|:---:|
| Lixeira | O que você já tinha apagado | ✓ |
| Lixeira de pendrives e HDs | A sua lixeira em cada disco conectado | |
| Miniaturas | Imagens pequenas das pastas. Voltam quando você abre a pasta | ✓ |
| Cache de aplicativos | Arquivos temporários. Alguns programas abrem mais devagar na primeira vez | |
| Pacotes baixados | Instaladores que o apt já usou | ✓ |
| Pacotes que sobraram | Vieram com programas que você não tem mais | |
| Versões antigas de Snap | Guardadas para voltar atrás | |
| Relatórios de falha | Só interessam a quem desenvolve | |
| Registros antigos | Com mais de 7 dias | |
| Documentos recentes | Só a lista. Os documentos ficam | |
| Recentes dos programas | VLC, LibreOffice, mpv e Editor de Texto | |
| Histórico do terminal | Os comandos que você digitou | |
| Atalhos quebrados | Itens do menu que abrem programas que não existem mais | |

### O que fica mesmo dentro do cache

- Modelos de inteligência artificial: huggingface, torch, whisper, ollama, lm-studio, gpt4all e kagglehub. São grandes e demoram para baixar.
- A pasta do rclone, que pode ter arquivos seus ainda a caminho da nuvem.
- Os navegadores de teste do Playwright.
- Qualquer pasta que você colocar em **Preferências > Pastas protegidas**.

## Aplicativos

Antes de remover, o Faxina pergunta ao apt o que mais sairia junto e mostra a lista. Se a remoção levasse uma parte essencial do sistema, ele recusa.

O backup já vem marcado:

| Tipo | O que o backup guarda | Como volta |
|---|---|---|
| `.deb` | Os pacotes, na mesma versão | Sem internet, se as dependências ainda existirem |
| Flatpak e Snap | De onde veio e os dados que seriam apagados | Baixa a versão atual e devolve os dados |
| AppImage e locais | O arquivo e o atalho | Do jeito que estava |

Se o backup falhar, a remoção para e você decide. Quando você restaura um aplicativo por completo, o backup dele é apagado.

As sobras (configurações, dados e cache do programa) aparecem **desmarcadas**. As que você marcar vão para a lixeira.

## Privacidade

Apaga histórico, cookies e formulários do Firefox, LibreWolf, Zen, Waterfox, Chrome, Brave, Chromium, Edge, Vivaldi e Opera.

**Nunca são tocados:** senhas, favoritos, cartões, endereços e abas abertas.

Em **Sites que continuam conectados**, você escolhe os sites que não quer ter que entrar de novo.

## Triturador

É o único lugar em que o arquivo some sem passar pela lixeira. Ele escreve dados aleatórios por cima do conteúdo, troca o nome e só então apaga.

**Não tem volta, nem com programa de recuperação.** Por isso a tela mostra a lista completa antes.

O quanto isso protege depende do disco:

- **HD comum:** programas de recuperação não trazem de volta.
- **SSD e pendrive:** programas de recuperação também não. Um laboratório especializado ainda poderia achar restos, porque esses discos trocam os dados de lugar por conta própria.
- **Btrfs, ZFS e parecidos:** não há garantia, e o Faxina avisa.

Ele só aceita o que está na sua pasta pessoal ou em discos externos, e nunca a pasta pessoal inteira. Cópias em backups e na nuvem não são tocadas.

## Quando ele pede a senha

Só para o que é do sistema: pacotes, registros, serviços e repositórios. Quem pede é a janela do próprio sistema, então o Faxina não vê a sua senha. Ao cancelar, nada é feito.

Os comandos que rodam como administrador são textos fixos no código. Dá para ler todos em [`limpeza.py`](../faxina/limpeza.py), [`fontes.py`](../faxina/fontes.py), [`backups.py`](../faxina/backups.py), [`atualizacoes.py`](../faxina/atualizacoes.py), [`servicos.py`](../faxina/servicos.py) e [`repositorios.py`](../faxina/repositorios.py).
