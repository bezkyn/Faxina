# Como instalar

O Faxina funciona no **Ubuntu 24.04 ou mais novo**, no **Zorin OS 18**, no **Linux Mint 22** e no **Debian 13**, em computadores de 64 bits comuns (x86_64). Em Fedora, Arch e outras famílias ele avisa que não é compatível e não abre.

Existem dois jeitos. Na dúvida, vá de `.deb`.

| | `.deb` | AppImage |
|---|---|---|
| Aparece no menu | Sim | Não, você abre pelo arquivo |
| Pede senha para instalar | Sim | Não instala nada |
| Bom para | Usar sempre | Experimentar, ou levar no pendrive |

## Com o arquivo .deb

1. Baixe o [faxina.deb](https://github.com/bezkyn/Faxina/releases/latest/download/faxina.deb).
2. Abra a pasta Downloads e dê dois cliques nele.
3. Clique em Instalar e digite a sua senha.

Pronto, o Faxina está no menu de aplicativos.

Se preferir o terminal, ou se os dois cliques não abrirem o instalador:

```bash
cd ~/Downloads
sudo apt install ./faxina.deb
```

O `./` antes do nome faz diferença: sem ele, o apt procura na internet em vez de usar o arquivo que você baixou.

## Com o AppImage

1. Baixe o [Faxina.AppImage](https://github.com/bezkyn/Faxina/releases/latest/download/Faxina.AppImage).
2. Clique nele com o botão direito e abra **Propriedades**.
3. Ligue a opção **Executável como programa**. O nome muda um pouco de um sistema para outro.
4. Dê dois cliques para abrir.

Pelo terminal:

```bash
chmod +x ~/Downloads/Faxina.AppImage
~/Downloads/Faxina.AppImage
```

Se você ligar o lembrete de limpeza e depois mudar o AppImage de pasta, ligue o lembrete de novo em Preferências. Ele guarda o endereço do arquivo.

## Atualizar

Baixe a versão nova e repita os passos. Suas preferências, seu histórico e seus backups continuam no lugar.

O Faxina ainda não avisa quando sai uma versão nova. Para receber um e-mail do GitHub, clique em **Watch**, no alto da página do projeto, depois em **Custom** e marque **Releases**.

## Remover

```bash
sudo apt remove faxina
```

No caso do AppImage, basta apagar o arquivo. Suas preferências, o histórico e os backups ficam em duas pastas. Se quiser apagar isso também:

```bash
rm -r ~/.config/faxina ~/.local/share/faxina
```

Isso leva junto os backups dos aplicativos que você removeu. Se tiver ligado o lembrete, desligue em Preferências antes de remover o Faxina.

## Conferir se o arquivo é o verdadeiro

Cada lançamento traz um `SHA256SUMS`. Com ele e o arquivo na mesma pasta:

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

Tem que aparecer `OK` (ou `SUCESSO`) ao lado do nome.

## Não deu certo?

**"Dependências não satisfeitas" ao instalar o .deb.** O sistema provavelmente é mais antigo que o Ubuntu 24.04. O Faxina precisa do GTK 4.14 e da libadwaita 1.5, que só chegaram nele.

**O AppImage não abre e fala em FUSE.** Instale o que falta com `sudo apt install fuse3` ou abra assim: `./Faxina.AppImage --appimage-extract-and-run`.

**Outra coisa.** Abra pelo terminal, digitando `faxina`, copie o que aparecer e [conte aqui](https://github.com/bezkyn/Faxina/issues/new/choose).
