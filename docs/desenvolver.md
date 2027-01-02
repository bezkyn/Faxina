# Para quem quer mexer no código

Python 3.12, GTK 4 e libadwaita, sem dependência baixada da internet e sem etapa de compilação.

## Rodar

```bash
git clone https://github.com/bezkyn/Faxina.git
cd Faxina
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 qpdf     # Ubuntu/Debian
sudo dnf5 install python3-gobject gtk4 libadwaita qpdf           # Fedora
sudo pacman -S python-gobject gtk4 libadwaita qpdf pacman-contrib fakeroot  # Arch
nix develop                                                      # NixOS, ou qualquer sistema com o Nix
python3 faxina.py
```

Para testar sem risco, com dados inventados:

```bash
bash fotos.sh                       # uma foto de cada tela, em fotos/
python3 testes/teste_fontes.py      # testes da lógica: não removem nada do sistema
python3 testes/guardrails.py        # confere se alguma regra foi quebrada
python3 faxina.py --autoteste       # abre a janela, passa pelas telas e fecha
```

## Como está organizado

A lógica não sabe que existe janela. Isso deixa os testes rápidos e permite reaproveitar tudo em outra interface.

| Arquivos | O que fazem |
|---|---|
| `fontes.py`, `sobras.py`, `backups.py` | Acham, removem, guardam e restauram aplicativos |
| `arch.py` | O que é próprio do Arch: pacman, AUR e o jeito de atualizar |
| `nix.py` | O que é próprio do NixOS, e o que o Nix guarda, em qualquer sistema |
| `instalador.py` | Reconhece o arquivo baixado, simula e instala |
| `limpeza.py`, `jogos.py`, `navegadores.py`, `triturador.py` | O que apaga |
| `metadados.py` | Lê os dados escondidos e cria a cópia limpa |
| `pecas.py`, `espaco.py`, `repetidos.py`, `lentidao.py`, `emuso.py`, `verificacao.py` | O que só olha |
| `atualizacoes.py`, `servicos.py`, `repositorios.py`, `processos.py`, `inicio.py` | O que conversa com o sistema |
| `novaversao.py` | Procura, confere e instala a versão nova do próprio Faxina |
| `config.py`, `historico.py`, `lembrete.py`, `registro.py` | Preferências, histórico, aviso e logs de diagnóstico |
| `janela.py`, `telas*.py`, `tela_*.py`, `base.py` | A interface |
| `idiomas.py` | Escolhe o idioma e troca cada frase pela tradução, que fica na pasta `idiomas/` |
| `vassoura.py`, `maquina.py`, `animacao.py` | As animações, desenhadas com formas simples |
| `appimage.py` | Cuidados para rodar de dentro do AppImage |

## Combinados

O resumo com todas as regras, para pessoas e para IAs, está no [AGENTS.md](../AGENTS.md).

- **O que apaga mostra antes.** Sem exceção.
- **Comando com senha é texto fixo.** Nada lido do sistema entra no meio do texto. Quando um nome precisa ir, vai como argumento separado e já conferido.
- **Na dúvida, não apaga.** Se um arquivo de preferências estiver ilegível, a limpeza para em vez de supor que não há nada protegido.
- **Texto de tela é para quem nunca abriu um terminal.** Se precisar de termo técnico, explique ao lado.
- **Correção vem com teste** que falharia sem ela.
- **Logs de diagnóstico seguem [docs/logs.md](logs.md).** Leia antes de adicionar ou mudar logs, redação de privacidade, `ok=(...)` em `rodar()` ou testes relacionados.

## Idiomas

O texto fica no código, em português, e as traduções ficam em `idiomas/<idioma>/faxina.po`. Quem traduz não precisa mexer no código: veja [Como traduzir](../idiomas/COMO-TRADUZIR.md).

```python
from .idiomas import tr, trn

tr("Remover {nome}?", nome=app.nome)
trn("1 item", "{n} itens", len(itens))
```

- Escreva a frase inteira dentro de `tr()`. Frases montadas aos pedaços não dão para traduzir, porque a ordem das palavras muda.
- O texto entre aspas é fixo. Nada de f-string: o que muda vai como argumento.
- Não use `tr()` em comandos, em logs nem em nomes que o código compara depois.
- Mudou ou acrescentou uma frase? Rode `python3 ferramentas/idiomas.py`. Ele atualiza os arquivos, e os testes reclamam se você esquecer.
- Para abrir em outro idioma sem mudar suas preferências: `FAXINA_IDIOMA=en python3 faxina.py`.

Português do Brasil e de Portugal abrem em português. Um idioma com tradução abre nele, e os outros abrem em inglês. Frase que ainda não foi traduzida também aparece em inglês.

## Montar os pacotes

```bash
bash empacotar.sh --so-montar          # .deb (Debian/Ubuntu) , .rpm (Fedora) ou .pkg.tar.zst (Arch) em dist/
bash ferramentas/montar-appimage.sh    # AppImage em dist/. Precisa de um Ubuntu 24.04
```

Sem o `--so-montar`, o primeiro também instala.

Para o Nix, o pacote está em `nix/pacote.nix`, e o `nix build` monta. Os testes e os cuidados estão em [Faxina no NixOS](nixos.md#mexer-no-código).

Trocou ou acrescentou um ícone em `dados/icons`? Rode `bash ferramentas/juntar-icones.sh`. O Faxina lê todos de um arquivo só.

## Como sai uma versão

Ninguém publica na mão:

1. Você abre um pull request. O GitHub testa a lógica, monta os pacotes (`.deb`, `.rpm`, `.pkg.tar.zst` e AppImage) e abre cada um em um Ubuntu 24.04, um Debian 13, um Linux Mint 22, um Fedora e um Arch limpos, passando por todas as telas. No Arch, ele também remove, restaura, limpa e atualiza com o pacman de verdade.
2. No merge para a `main`, tudo é testado de novo.
3. Passou? Ele cria a tag e publica o lançamento com o `.deb`, o `.rpm`, o pacote do Arch e o AppImage. Falhou? Nada é publicado.

O número sobe sozinho no final: de `0.12.0` para `0.12.1`. Para uma mudança maior, escreva o número que quiser em `faxina/__init__.py`, no mesmo pull request, e ele vale.

Se houver um trecho com esse número em [NOVIDADES.md](../NOVIDADES.md), ele vira o texto do lançamento. Mudanças só de documentação, de testes ou da pasta `.github` não geram versão.
