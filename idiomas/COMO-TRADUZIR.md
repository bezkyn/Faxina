# Como traduzir o Faxina

Você não precisa saber programar. Cada idioma tem uma pasta com um arquivo, o `faxina.po`, e dentro dele as frases vêm em pares:

```
#: faxina/telas.py
msgid "Remover {nome}?"
msgstr "Remove {nome}?"
```

O `msgid` é a frase original, em português. A tradução vai no `msgstr`. O [Poedit](https://poedit.net) abre esse arquivo e mostra tudo em uma lista, mas um editor de texto comum também serve.

Não lê português? Abra o `en/faxina.po` ao lado e traduza a partir do inglês.

## Começar um idioma

Os códigos são os de sempre: `es` para espanhol, `fr` para francês, `de` para alemão.

```bash
python3 ferramentas/idiomas.py --novo es
```

Isso cria `idiomas/es/faxina.po` com todas as frases vazias. No começo do arquivo, preencha:

- `X-Faxina-Nome`: o nome do idioma escrito nele mesmo, como `Español`. É o que aparece em Preferências.
- `X-Faxina-Decimal`: o separador dos números quebrados, `,` ou `.`.

Não precisa traduzir tudo de uma vez. O que estiver vazio aparece em inglês.

## O que não pode mudar

- **O que está entre chaves**, como `{nome}` e `{tamanho}`. O Faxina troca isso pelo nome do programa, pelo tamanho e assim por diante. Pode mudar de lugar na frase, mas não de nome.
- **Comandos**, como `sudo dpkg --configure -a`. A pessoa vai copiar e colar.
- **Números.** Se a frase diz 1 GB, a tradução também diz 1 GB.
- **Espaço no começo ou no fim** da frase, porque ela se junta com outra.

Em datas, como `%d/%m/%Y`, use a ordem do seu idioma. `%d` é o dia, `%m` é o mês e `%Y` é o ano.

## Frases marcadas com CUIDADO

São as que aparecem antes de apagar ou remover alguma coisa. Nelas a pessoa decide se clica ou não, então a tradução precisa dizer a mesma coisa, sem suavizar. "Isto não pode ser desfeito" não pode virar "talvez não dê para desfazer".

Essas frases precisam ser lidas por uma segunda pessoa que fale o idioma antes de entrar.

Se ficou em dúvida em uma frase, deixe vazia.

## O jeito de escrever

O Faxina fala com quem está começando no Linux. Use frases curtas e palavras do dia a dia, e prefira o que a pessoa vê na tela ("os programas abrem mais devagar na primeira vez") ao termo técnico.

## Ver como ficou

```bash
FAXINA_IDIOMA=es python3 faxina.py          # abre o Faxina no seu idioma
python3 ferramentas/idiomas.py --conferir   # aponta o que está errado e quanto falta
```

Repare nos botões: se a palavra for comprida demais e sair cortada, procure uma mais curta.
