# Recortar uma ilustração pronta em camadas

Para quando o usuário traz **uma ilustração única** e quer parallax nela.
Recortar, limpar e encaixar é trabalho seu. Gerar ou repintar conteúdo
continua sendo pedido ao ChatGPT.

## O gabarito: como é um bom recorte

Um recorte para parallax separa a cena nos elementos que ficam a distâncias
diferentes, um por camada, do fundo para a frente:

| # | Camada | Como deve ficar |
|---|---|---|
| 1 | Céu | opaco, cobrindo a imagem inteira |
| 2 | Nuvens | só as nuvens, transparente em volta |
| 3 | Montanhas distantes | faixa que continua para baixo até a borda |
| 4 | Marco distante (cidade, castelo) | inteiro, com a base |
| 5 | Terreno do meio (colinas, rio) | faixa que continua até a borda de baixo |
| 6 | Chão onde o sujeito pisa | inteiro, **sem** os personagens |
| 7 | Cada personagem | **um por camada**, inteiro |
| 8 | Efeitos (magia, brilho) | sozinhos, com transparência suave |
| 9 | Moldura de primeiro plano (galhos, capim, folhas) | só as bordas, centro vazio |

Três regras tiradas desse gabarito:

- **Um elemento por camada.** Dois personagens na mesma camada, ou a árvore
  junto com o chão, é recorte errado.
- **Faixas de terreno continuam para baixo**, por trás do que está na frente.
  Camada de terreno que termina onde o personagem começa deixa buraco.
- **Nada de um elemento sobrando na camada de outro** (pedaço de capa no chão,
  brilho no fundo).

## Instalar

```
venv/bin/pip install "rembg[cpu]" opencv-python-headless pillow numpy
```

Os modelos baixam sozinhos no primeiro uso, de releases do GitHub, e rodam em
CPU: profundidade (Depth Anything V2, 370 MB) e recorte de sujeito
(`birefnet-general`, cerca de 1 GB; mais um auxiliar de 180 MB).

## Recortar: `split`

```
python scripts/cut_layers.py split IMAGEM.png --out PASTA [--resolution 1080x1920] [--duration 5]
```

Como ele chega ao gabarito:

1. **Profundidade** da imagem inteira. O céu aberto sai como zero, o que o
   separa de tudo.
2. **Personagens** com um modelo de recorte de contorno suave; cada massa
   separada vira a sua própria camada (`personagem_1`, `personagem_2`, da
   esquerda para a direita).
3. **Planos do cenário**: quebras naturais da profundidade em escala
   logarítmica, para que montanhas, cidade e colinas (todas "muito longe")
   não caiam na mesma faixa. Saem como `plano1`, `plano2`... do mais distante
   ao mais próximo.
4. **Chão**: o plano em que os pés do sujeito estão. Os personagens entram
   logo à frente dele, na distância dos pés.
5. **Moldura**: o plano mais próximo, mais qualquer peça na distância do chão
   que esteja pendurada na borda da imagem (um galho no canto).
6. **Continuação do terreno**: cada faixa é estendida para baixo, por trás do
   que a cobre, até a borda. A extensão é um preenchimento de cor (não é
   pintura nova): só a franja dele aparece quando a câmera se move.
7. **Relevo**: camadas que atravessam muita distância (chão, colinas) ganham
   mapa de profundidade próprio.
8. Grava as camadas, `scene.json`, `_depth.png` e `_preview_layers.png`.

Depois renomeie `planoN` para o que cada um é (`montanhas`, `cidade`,
`colinas`), ajustando os nomes também no `scene.json`.

Tempo medido em 4 núcleos, imagem 1672×941, modelos já baixados: cerca de 50 s.

### Conferir contra o gabarito

**Abra `_preview_layers.png` sempre.** Cada camada aparece sobre magenta.
Percorra as três regras: um elemento por camada, terreno continuando para
baixo, nada sobrando na camada errada.

| O que apareceu | Correção |
|---|---|
| Dois elementos no mesmo plano (cidade junto com colinas) | `--bands 6` ou mais |
| Um elemento partido em dois planos | `--bands` menor, ou `--thresholds` com os limites escolhidos lendo `_depth.png` (a faixa distante usa números minúsculos: montanhas ~0,003, cidade ~0,01, colinas ~0,05) |
| Personagens grudados numa camada só | estão se tocando na imagem; aceite, ou peça um deles separado ao ChatGPT |
| Recorte de sujeito pegou a coisa errada, ou não há sujeito | `--no-subject` |
| Quer nuvens separadas do céu | `--clouds` (experimental: costuma pegar só o contorno das nuvens; confira) |

### O que o recorte não alcança

Medido no caso de referência (paisagem com dois personagens, 10 camadas de
gabarito): o recorte acertou céu, os três planos de cenário, o chão, os dois
personagens separados e a moldura. Ficaram de fora:

- **Nuvens separadas do céu**: saem juntas com o céu por padrão.
- **Efeitos semitransparentes** (magia, brilho, fumaça): ficam no plano em que
  estão pintados.
- **O que estava escondido**: a continuação das faixas é preenchimento
  borrado, não cenário. Aguenta movimento curto.

Para qualquer um desses, o caminho é pedir a camada ao ChatGPT (seção abaixo)
e trocar só aquela no `scene.json`.

### Limite do movimento

Comece com o deslocamento relativo entre camadas vizinhas abaixo de uns 60 px
em 1080p (a tabela do `parallax_render.py` mostra os deslocamentos). O
`scene.json` gerado vem com um `truck` curto (`amount: 1.0`); aumente aos
poucos, conferindo `--still` nos dois extremos. `"amount": "auto"` não serve
aqui: ele conhece a margem da arte, não o preenchimento.

`--flat` deve reproduzir a ilustração original; diferença visível ali é erro
de recorte.

## Completar com camadas do ChatGPT (opcional)

Quando o usuário quer movimento maior, nuvens ou efeitos próprios, peça a ele
as camadas que faltam, uma por pedido, com a ilustração anexada:

```
Da imagem anexada, crie uma camada contendo SOMENTE [elemento], no mesmo
estilo, com as mesmas cores e luz, na mesma posição e no mesmo tamanho de
imagem. Complete as partes de [elemento] que estão escondidas atrás de outros
elementos. Sem nenhum outro elemento da cena. Fundo transparente de verdade
(PNG com canal alfa).
```

Para a cena inteira sem os personagens (placa limpa), use
`split ORIGINAL.png --plate PLACA.png`: o cenário é recortado da placa e só os
personagens vêm da original.

Ferramentas para o que voltar:

| Situação | Comando |
|---|---|
| Halo colorido na borda (contorno vermelho, amarelo, branco) | `cut_layers.py defringe CAMADA.png --out CAMADA.png` |
| Fundo de cor chapada em vez de transparente | `cut_layers.py key CAMADA.png --out CAMADA.png` |
| Elemento veio em outro tamanho ou formato (personagem maior, em retrato) | `cut_layers.py align CAMADA.png ILUSTRACAO.png` imprime `scale` e `offset` para o `scene.json`; confiança abaixo de ~0,5: posicione a olho |

`key` detecta a cor pela borda e remove só o fundo ligado a ela (branco dentro
do desenho fica). Se a borda não for uma cor única (xadrez falso, cenário),
ele recusa. Medido contra gabarito: 97% a 98,5% de sobreposição da máscara.

## Depois do recorte

Siga o fluxo da skill a partir da validação: `--check`, `--flat`, `--still 0`,
`--still <fim>`, `--preview`.
