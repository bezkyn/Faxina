# Faxina no NixOS

No NixOS, os programas e os serviços vêm de uma configuração, e não de um gerenciador como o apt. O Faxina respeita isso: ele mostra, limpa o que é seu e deixa para a configuração o que é dela.

Se você tem o Nix em outra distribuição, como o Ubuntu ou o Fedora, o Faxina continua igual, e ganha a tela **Nix** em **Avançado**.

## Experimentar sem instalar

```bash
nix run github:bezkyn/Faxina
```

Se o Nix reclamar de recurso experimental, acrescente `--extra-experimental-features 'nix-command flakes'` depois de `nix`.

## Instalar

Com flakes, no `flake.nix` do seu sistema:

```nix
{
  inputs.faxina.url = "github:bezkyn/Faxina";
  inputs.faxina.inputs.nixpkgs.follows = "nixpkgs";
}
```

E na configuração do NixOS:

```nix
{ inputs, pkgs, ... }:
{
  environment.systemPackages = [ inputs.faxina.packages.${pkgs.stdenv.hostPlatform.system}.default ];
}
```

O `inputs` chega aí se você passar `specialArgs = { inherit inputs; };` para o `nixosSystem`. No Home Manager é a mesma linha, em `home.packages`, com `extraSpecialArgs`.

Só na sua conta, sem mexer na configuração:

```bash
nix profile install github:bezkyn/Faxina
```

Para limpar os registros e os relatórios de falha, o Faxina pede a sua senha pelo `pkexec`. Desde o NixOS 26.11 ele vem desligado, e só algumas áreas de trabalho, como o GNOME, ligam por conta própria. Nas outras, ponha na configuração:

```nix
security.polkit.enablePkexecWrapper = true;
```

Quem atualiza o Faxina é o Nix, por onde você instalou: `nix flake update faxina` na sua configuração, ou `nix profile upgrade`. O Faxina avisa quando sai uma versão, mas não se troca sozinho.

## O que muda em cada tela

| Tela          | No NixOS                                                                                                                    |
|---------------|-----------------------------------------------------------------------------------------------------------------------------|
| Limpeza       | Lixeira, cache, rastros, peças do Flatpak sem uso, relatórios de falha e registros. O que o Nix guarda fica na tela **Nix** |
| Sobras        | Só as de Flatpak e Snap. O NixOS não anota quais programas saíram, então o resto fica quieto                                |
| Atualizações  | Só os Flatpaks. O NixOS se atualiza pela configuração                                                                       |
| Aplicativos   | Flatpak, AppImage e o que você pôs à mão. O que vem da configuração não aparece                                             |
| Instalar      | Flatpak, se estiver ligado. AppImage, com `programs.appimage` ligado, `enable` e `binfmt`                                   |
| Inicialização | Liga e desliga, menos o que o Home Manager criou                                                                            |
| Serviços      | Só mostra. Eles se ligam e desligam na configuração                                                                         |
| Repositórios  | Não aparece                                                                                                                 |
| Visão geral   | Avisa para reiniciar quando o próximo início usa outro kernel                                                               |

O lembrete de limpeza só aparece com o Faxina instalado. Aberto por `nix run`, ele não tem um endereço fixo para o sistema chamar.

## A tela Nix

Fica em **Avançado** e responde a três perguntas.

**Quanto dá para liberar?** O Nix nunca apaga sozinho o que deixou de ser usado. O número grande soma os pacotes que nenhum programa, projeto ou versão guardada usa. É uma estimativa: vem do tamanho que o Nix anotou, e o disco pode ganhar um pouco mais ou um pouco menos. Se o seu Nix junta arquivos iguais (`auto-optimise-store`), costuma ser menos. O número exato aparece depois da limpeza, medido pelo próprio Nix.

Um programa aberto por outra conta, ou pelo sistema, pode aparecer como sem uso: daqui não dá para ver. Na hora de limpar, o Nix vê, e ele fica.

**O que segura o resto?** A lista mostra versões do sistema, projetos com um atalho `result` ou `.direnv` e programas abertos, com o espaço que cada um segura sozinho.

**Que versões estão guardadas?** Do sistema, do Home Manager e da sua conta, com a data e o que está em uso.

Olhar não muda nada. O Faxina não usa o `nix-store --gc --print-dead`, porque ele apaga restos de downloads e atalhos quebrados enquanto responde.

### O que conta como sem uso

O botão **i** da tela traz o resumo. Aqui está o critério inteiro.

Um pacote **fica** se algo desta lista precisa dele, direta ou indiretamente:

- qualquer versão guardada do sistema, do Home Manager ou da sua conta, **até as antigas**;
- um projeto com o atalho `result`, do `nix build`, ou com a pasta `.direnv`;
- um programa aberto agora, ou o sistema com que o computador ligou;
- qualquer outro atalho que você ou um programa registrou no Nix.

Todo o resto conta como sem uso. Costuma ser o que veio de versões que já foram apagadas, o que só serviu para montar outro pacote e o que você abriu com `nix run` ou `nix shell`. É o mesmo critério do `nix-collect-garbage` sem opções.

O ambiente de um `nix develop` aberto sem o direnv também entra aí, porque o Nix não registra que você vai voltar a ele. Se sair, é baixado de novo na próxima vez.

### Como a limpeza funciona

1. Você vê a lista, com o motivo de cada pacote ter sobrado. Cada grupo mostra os 200 maiores itens, e **Copiar a lista** traz o endereço de todos.
2. Ao confirmar, o Faxina olha tudo de novo e pergunta ao Nix o que está aberto em qualquer conta.
3. Só sai o que estava na lista **e** continua sem uso. O que apareceu depois fica, com tudo de que precisa.
4. Quem apaga é o próprio Nix, com `nix-store --delete`, que confere cada pacote mais uma vez e se recusa a tirar o que tem uso.

Não pede senha, e dá para cancelar no meio: o que já saiu, saiu, e o resto fica inteiro. Se você precisar de algo que foi limpo, o Nix baixa ou monta de novo.

Ao começar a apagar, o Nix também tira os atalhos quebrados que ele mesmo criou em `/nix/var/nix/gcroots/auto`, de projetos que não existem mais. Ele faz isso em qualquer limpeza.

### O que o Faxina não faz

- **Não apaga versões anteriores.** São elas que deixam voltar atrás se uma mudança der errado, e apagar uma ainda pede refazer o menu de inicialização, que muda de um computador para outro. Quem quiser usa o Nix. Este comando apaga as do sistema com mais de 30 dias, e já limpa junto tudo o que ninguém usa:

  ```bash
  sudo nix-collect-garbage --delete-older-than 30d
  ```

- **Não junta arquivos iguais da loja.** É outra tarefa, demorada: `nix store optimise`.
- **Não mexe na sua configuração** e nunca refaz o sistema.

## Não deu certo?

**"O serviço do Nix não respondeu."** Veja com `systemctl status nix-daemon.socket`.

**"O Nix não deu permissão para a sua conta."** O computador só deixa algumas contas usarem o Nix. Quem escolhe é a opção `nix.settings.allowed-users`, na configuração.

**"Este Nix é antigo demais."** Para limpar, o Faxina precisa do Nix 2.15 ou mais novo. Olhar funciona nos outros.

**Um pacote ficou.** Algum programa passou a usar. Para saber qual: `nix-store --query --roots /nix/store/…`

**O número quase não caiu.** O espaço costuma estar nas versões antigas e nos projetos. Veja **O que mais segura espaço**.

**O ícone não aparece na barra, e o Faxina não está no menu.** Com `nix run`, ele abre sem ser instalado, e o sistema não acha o ícone nem o atalho. Instalado, os dois aparecem.

**Um AppImage não abre.** Ligue na configuração e refaça o sistema:

```nix
programs.appimage = { enable = true; binfmt = true; };
```

**A limpeza diz que o NixOS não deixou pedir a senha.** Ligue `security.polkit.enablePkexecWrapper`, como está em [Instalar](#instalar). Se a janela da senha não aparece, falta um agente do polkit na sua sessão, comum no Hyprland e parecidos.

## Mexer no código

```bash
nix develop                                  # Python, GTK e as ferramentas, sem instalar nada no sistema
python3 faxina.py                            # dentro dele, abre o Faxina da pasta
python3 testes/teste_fontes.py               # testes da lógica
nix build                                    # monta o pacote em ./result
nix flake check                              # tudo, com uma máquina virtual NixOS
python3 -B -m faxina.fotos                   # uma foto de cada tela, em fotos/, com dados inventados
nix build .#checks.x86_64-linux.loja         # só os testes, com o Nix de verdade em uma loja descartável
```

Um arquivo novo só entra no pacote depois de um `git add`: o flake enxerga apenas o que o git conhece.

O `nix develop` usa a **mesma** loja do seu computador. Para testar limpeza, use sempre uma loja só do teste, como faz a classe `LojaDescartavel`, ou a máquina virtual de `nix/teste-nixos.nix`, que abre todas as telas em um NixOS inteiro e some no fim. Ela também serve para o que pede senha.

O pacote foi testado em x86_64. Em aarch64 ele é avaliado, mas ninguém rodou ainda. Rodou? [Conte aqui](https://github.com/bezkyn/Faxina/issues/new/choose).
