# Guia para agentes de IA

Se você é uma IA mexendo no Faxina, leia este arquivo inteiro antes de mudar qualquer coisa. Se você é uma pessoa, ele também serve: são as regras do projeto em uma página.

## O que é o Faxina

Um aplicativo para cuidar do Linux: limpa arquivos, remove programas, mostra o que ocupa espaço e atualiza o sistema. É feito em Python 3.12, GTK 4.14 e libadwaita 1.5, sem etapa de compilação.

Quem usa é gente que está começando no Linux e talvez nunca tenha aberto um terminal. Essa pessoa precisa entender o que vai acontecer antes de clicar, e não pode conseguir quebrar o sistema por engano. Quando houver dúvida entre um recurso a mais e uma tela mais clara, fique com a tela clara.

O Faxina apaga arquivos e roda comandos como administrador no computador dos outros. Um erro aqui custa as fotos de alguém.

## O que ler antes

| Vai mexer em | Leia |
|---|---|
| Qualquer coisa | [docs/desenvolver.md](docs/desenvolver.md): como rodar e o que cada arquivo faz |
| Algo que uma trava barrou | [GUARDRAILS.md](GUARDRAILS.md): o que é barrado sozinho e quando parar e perguntar |
| Algo que apaga | [docs/o-que-e-apagado.md](docs/o-que-e-apagado.md): o que o Faxina promete a quem usa |
| Logs, ou chamadas a `rodar()` | [docs/logs.md](docs/logs.md): níveis, privacidade e códigos de saída esperados |
| NixOS | [docs/nixos.md](docs/nixos.md) |
| Textos da tela | [docs/desenvolver.md](docs/desenvolver.md#idiomas): como marcar uma frase para tradução |
| Algo que já mudou antes | [NOVIDADES.md](NOVIDADES.md): o changelog, versão por versão |

Leia também a função inteira que você vai mudar e quem a chama. Não suponha que uma função existe: procure com `grep`.

## Regras que não podem ser quebradas

### Apagar

1. **Nada é apagado sem confirmação.** A pessoa vê o nome, o lugar e o tamanho do que vai sair, e confirma em uma janela. Vale também para uma limpeza pequena.
2. **Só sai o que estava na lista.** Não procure de novo na hora de apagar para incluir o que apareceu depois. As poucas categorias limpas em bloco (`limpeza.ATOMICAS`) são a exceção, e estão explicadas em [docs/o-que-e-apagado.md](docs/o-que-e-apagado.md). Não crie outras.
3. **Na dúvida, não apague.** Se uma leitura falhou, pare e avise. Um erro não pode ser tratado como "não há nada protegido" ou "ninguém está usando".
4. **O que pode ter valor vai para a lixeira.** Só apague de vez o que o sistema ou o programa recria sozinho, ou o que a pessoa pediu para triturar.
5. **O Faxina nunca apaga sozinho.** O lembrete só avisa.

Use as travas que já existem, em vez de escrever outras:

| Função | Para quê |
|---|---|
| `limpeza.apagar(caminho)` | Apaga sem seguir links e recusa montagens e pastas remotas. Não olha as pastas protegidas: isso é com você |
| `limpeza.e_protegido(caminho, config.protegidas())` | Diz se a pessoa protegeu essa pasta |
| `limpeza.e_remoto(caminho)` | Diz se é pasta de rede ou da nuvem. Essas nunca são varridas nem apagadas |
| `limpeza.tem_montagem(pasta)` | Diz se há um pendrive ou uma nuvem montada ali dentro |
| `espaco.para_lixeira(caminho)` | Manda para a lixeira e devolve o necessário para desfazer |
| `fontes.PROTEGIDOS` | Pacotes que não podem ser removidos |
| `telas.janela_de_revisao(...)` | A janela que mostra a lista antes |
| `janela.perguntar(...)` | A janela de confirmação simples |

Não use `shutil.rmtree`, `os.remove` ou `rm -rf` direto em arquivos da pessoa. Não afrouxe uma trava para fazer um teste passar.

### Comandos com senha

- O comando que roda com `pkexec` é texto fixo, escrito no código. Nenhum nome, caminho ou dado lido do sistema entra no meio dele.
- Quando um nome precisa ir, ele vai como argumento separado (`"$1"`, `"$@"`), depois de conferido.
- Peça a senha só para o que precisa dela, e de preferência uma vez por tarefa.
- A pessoa pode fechar a janela de senha. Isso é um cancelamento (`fontes.Cancelado`), e não um erro.

### Privacidade

- Nada sai do computador: sem conta, estatística ou envio de dados. Uma conexão nova com a internet precisa ser combinada antes.
- Nomes de arquivos, sites, dados de fotos e endereços de rede não vão para os logs. A lista completa está em [docs/logs.md](docs/logs.md).

### Dependências

Não acrescente dependência sem combinar antes. Nada de `pip install`: o Faxina usa só a biblioteca padrão do Python e o que já vem nos pacotes do sistema.

## Como o código é organizado

- **A lógica não conhece a janela.** Módulos como `limpeza.py`, `fontes.py` e `espaco.py` não importam GTK. A interface fica em `janela.py`, `base.py`, `telas*.py` e `tela_*.py`.
- **Trabalho demorado roda fora da interface**, com `base.em_segundo_plano(tarefa, pronto)`. Só mexa em widgets dentro de `pronto`.
- **Comando do sistema passa por `fontes.rodar()` ou `fontes.rodar_vivo()`**, sempre com lista de argumentos. Se um código diferente de zero é normal, declare em `ok=(...)`.
- **Erro que a pessoa vai ler é `fontes.Falha`**, com uma mensagem que ela entenda.
- **Nomes e comentários são em português.** Siga o estilo do arquivo em que você está. Comente só o motivo que o código não mostra.
- **O visual fica em `base.py`.** Use as peças e as cores que já existem, e confira nos temas claro e escuro.
- **Ícones são do Phosphor**, em `dados/icons`. Trocou ou acrescentou um? Rode `bash ferramentas/juntar-icones.sh`.
- **O modo de demonstração usa dados inventados**, em `demonstracao.py`. Se uma tela passou a ler algo novo, acrescente o exemplo lá.

## Vários sistemas, comportamentos diferentes

O Faxina roda em Ubuntu, Debian, Mint, Zorin, Fedora, Arch, NixOS e derivados. Antes de mudar algo ligado a pacotes, veja como cada um se comporta:

| Sistema | Pacotes | Cuidado |
|---|---|---|
| Ubuntu, Debian e derivados | `apt`, `dpkg` | |
| Fedora | `dnf5`, `rpm` | Vários comandos devolvem 1 ou 100 sem ser erro |
| Arch e derivados | `pacman` e AUR | Instalar sem atualizar o resto pode quebrar o sistema. O próprio fica em `arch.py` |
| NixOS | `nix` | Não existe `/usr/bin/apt-get` nem parecido. O próprio fica em `nix.py` |

Flatpak, Snap e AppImage também contam, e o Faxina pode estar rodando de dentro de um AppImage (veja `appimage.py`).

Não invente opções de comando. Se não tiver certeza de como o `pacman` ou o `dnf5` responde, confira no manual ou rode de verdade, e diga no pull request o que não conseguiu conferir.

## Textos da tela

- Em português do Brasil, frases curtas, falando com "você".
- Diga o que acontece na prática. "Alguns programas abrem mais devagar na primeira vez" ajuda mais do que "limpa o cache".
- Frase que aparece na tela vai dentro de `tr()` ou `trn()`, inteira e sem f-string. Depois rode `python3 ferramentas/idiomas.py`.
- Evite termo técnico. Se precisar dele, explique ao lado.
- Mensagem de erro diz o que houve e o que fazer agora.
- Não assuste nem exagere. O Faxina não promete deixar o computador "muito mais rápido".

## Testes

```bash
python3 testes/teste_fontes.py      # a lógica. Não remove nada do sistema
python3 testes/guardrails.py        # confere as regras deste guia. Só lê o código
python3 faxina.py --autoteste       # abre a janela, passa por todas as telas e fecha
bash fotos.sh                       # uma foto de cada tela, com dados inventados
```

- Toda correção vem com um teste que falharia sem ela.
- Mudou algo que apaga? Teste também o que **não** pode sair: link simbólico, pasta protegida, montagem, leitura que falhou.
- Teste em pasta temporária, nunca na pasta pessoal nem no sistema de verdade.
- Imite as respostas dos comandos com `mock`, usando a saída real de cada sistema.
- Não apague nem enfraqueça um teste para ele passar. Se achar que o teste está errado, explique no pull request.

O GitHub repete tudo em Ubuntu, Debian, Mint, Fedora e Arch limpos.

## Pull request

- Um assunto por pull request. Não reformate nem reorganize o que não faz parte da mudança.
- Conte o que muda para quem usa e como conferir, seguindo o modelo que já aparece na página.
- **Diga em qual sistema foi testado de verdade, e o que não foi testado.** Nunca escreva que testou algo que não rodou. Mudança que apaga ou remove só entra depois de alguém testar no sistema afetado.
- Quem envia é responsável pelo código, mesmo que uma IA tenha escrito. Leia tudo antes de enviar.
- Mudou o que é apagado ou como algo funciona? Atualize a página certa em `docs/`.
- O crédito é da pessoa: o @ dela entra em `CONTRIBUIDORES`, em `faxina/__init__.py`, e em Quem faz, no `README.md`. Não tire o crédito de ninguém.
- Não mude `VERSAO` nem crie tag ou lançamento. A versão sai sozinha quando o pull request entra na `main`.
- Não renomeie o `NOVIDADES.md` nem mude o formato dos títulos (`## 0.25.0`). A publicação lê esse arquivo para montar o texto do lançamento.

Mudança grande, tela nova ou dependência nova: abra uma conversa antes, em uma [issue](https://github.com/bezkyn/Faxina/issues) ou no [Discord](https://discord.com/invite/9AKK9VEHWb).

Achou uma falha de segurança? Não abra issue pública. Siga o [SECURITY.md](SECURITY.md).

## Antes de dizer que terminou

- [ ] Rodei os testes e o `guardrails.py`, e li o resultado
- [ ] Se algo apaga, a pessoa vê a lista e confirma antes
- [ ] Nenhum dado lido do sistema entrou no texto de um comando com senha
- [ ] Pensei nos outros sistemas, além do que eu usei
- [ ] Os textos fazem sentido para quem nunca abriu um terminal
- [ ] Contei o que não consegui testar
