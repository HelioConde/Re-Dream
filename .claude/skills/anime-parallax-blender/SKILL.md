---
name: anime-parallax-blender
description: Use when the user wants an anime parallax video, 2.5D or multiplane camera animation, a moving anime background, or a still illustration turned into a video with depth (parallax, pan, truck, dolly, zoom, vertigo, orbit) for YouTube or Shorts, rendered with Blender. Also use when an existing illustration must be cut into layers (separate character from background, remove a flat background) for that purpose. Triggers em português - vídeo parallax, parallax anime, efeito 2.5D, câmera multiplano, animar cenário ou ilustração em camadas, recortar imagem ou personagem para parallax, separar em camadas, vídeo para o canal com profundidade.
---

# Parallax anime no Blender

## Princípio

Parallax é distância. Cada camada 2D vira um plano a uma distância própria da
câmera do Blender, e a câmera se move de verdade. O script dimensiona cada
plano em proporção à distância, então com a câmera parada no centro o quadro é
idêntico à arte chapada; toda a profundidade vem do movimento.

**Regra fixa: você nunca cria nem desenha imagens.** Toda arte é pedida pelo
usuário ao ChatGPT, e camadas da frente são sempre pedidas com fundo
transparente. Isso vale também para imagens de teste e para repintar o que
falta numa cena (placa limpa, versão mais larga).

**Recortar é com você.** Separar uma ilustração pronta em camadas, tirar um
fundo de cor chapada e preencher a franja escondida atrás de um recorte são
feitos com `scripts/cut_layers.py` (ver `reference/cutting.md`).

Se o usuário pedir para você mesmo gerar a arte ("faz tudo aí", "desenha
você", "estou com pressa"), a regra continua valendo: diga em uma frase que as
imagens vêm do ChatGPT e entregue na mesma resposta os prompts prontos, para
ele não perder tempo.

## Dois caminhos

| O usuário tem | Caminho | Resultado |
|---|---|---|
| Só a ideia da cena | Camadas separadas pedidas ao ChatGPT (fluxo abaixo) | o mais limpo; aguenta movimento longo |
| Uma ilustração pronta e quer o melhor resultado | **Decomposição**: planejar os elementos, pedir cada um completo ao ChatGPT com a ilustração anexada, limpar bordas e encaixar (`reference/cutting.md`, primeira seção) | igual ao de cima, fiel à ilustração |
| Uma ilustração pronta e pressa | Recorte automático `split` (`reference/cutting.md`) | rápido; poucas camadas, movimento curto |

Com ilustração pronta, o padrão é a decomposição. Uma camada só serve para
parallax se estiver **completa**: as montanhas continuam por baixo das
colinas, o chão existe sem os personagens em cima, cada personagem está
sozinho e inteiro. Recorte puro não cria o que estava escondido; por isso o
`split` é o atalho, não o destino.

## Fluxo

1. **Combinar a cena** com o usuário: o que aparece, quantas camadas, qual
   movimento de câmera, duração, formato (1920×1080 ou 1080×1920). O que ele
   não disse, decida você, liste as escolhas em poucas linhas e siga para os
   prompts; não segure o trabalho com perguntas.
2. **Escrever os prompts do ChatGPT**, um bloco por imagem, seguindo
   `reference/chatgpt-prompts.md`. Entregue e **pare até receber os PNGs**.
3. **Conferir**: `python scripts/inspect_layers.py PASTA --write-scene`
   (com `--resolution 1080x1920` e `--duration 8` quando não for o padrão
   1920x1080 de 6 s).
   Fundo de cor chapada (branco, verde) você resolve com
   `cut_layers.py key`. Xadrez falso, elemento cortado ou estilo errado não
   têm conserto por recorte: devolva ao usuário a frase de correção da tabela
   em `reference/chatgpt-prompts.md`. Enquanto a imagem nova não chega, pode
   adiantar a validação das camadas boas, mas não entregue vídeo.
4. **Ajustar `scene.json`**: distâncias e câmera (tabelas abaixo; todos os
   campos em `reference/scene-spec.md`).
5. **Validar antes de renderizar**, nesta ordem, olhando cada PNG gerado:
   - `--check` (bordas; segundos)
   - `--flat` (alinhamento das camadas)
   - `--still 0` e `--still <duração>` (início e fim do movimento)
6. **`--preview`** e mostrar ao usuário. Ajustar com ele.
7. **Render final** sem opções. Entregar o MP4.

```
python scripts/parallax_render.py PASTA/scene.json --check
python scripts/parallax_render.py PASTA/scene.json --flat
python scripts/parallax_render.py PASTA/scene.json --still 0
python scripts/parallax_render.py PASTA/scene.json --preview
python scripts/parallax_render.py PASTA/scene.json
```

## Preparar o ambiente

```
python -m venv venv && venv/bin/pip install bpy pillow numpy
venv/bin/pip install "rembg[cpu]" opencv-python-headless   # só para recortar
```

Testado com `bpy` 5.3.1 em Python 3.13 e `ffmpeg` no PATH. Com o Blender
instalado, também funciona `blender -b -P scripts/parallax_render.py -- scene.json`.

O motor padrão é **Cycles na CPU**, o único que roda sem placa de vídeo nem
tela. `--engine eevee` é muito mais rápido, mas falha em servidor sem GPU
(erro `libEGL` / `Vulkan`); use só na máquina do usuário.

Tempo medido em 4 núcleos de CPU, 7 camadas: cerca de 5 s por quadro em
1920×1080 (6 s de vídeo a 24 fps ≈ 12 min) e 0,1 s por quadro em `--preview`
de uma cena 960×540. Com `dof` ou `motion_blur` o custo sobe umas 5 vezes.

## Distâncias (`depth`)

O deslocamento de uma camada na tela é proporcional a `1 / depth`. Só as
proporções importam.

| Camada | `depth` de partida |
|---|---|
| Céu, fundo pintado | 400 |
| Sol, lua, nuvens distantes | 200–320 |
| Montanhas, horizonte | 140 |
| Cenário do meio | 70 |
| Sujeito / personagem | 30–40 |
| Primeiro plano (galhos, grama) | 10–15 |

Cada camada a mais ou menos metade da distância da anterior dá um parallax
bem escalonado. O script imprime o deslocamento de cada camada em pixels:
em 1080p e 6 s, 150–350 px na camada mais próxima e 10–30 px no fundo é um bom
ponto de partida. Fundo parado demais = aproxime as distâncias; tudo andando
junto = afaste.

## Movimentos de câmera

| Quero | `move` | Observação |
|---|---|---|
| Parallax lateral clássico | `truck` | `"amount": "auto"` usa toda a margem disponível |
| Revelar a cena subindo/descendo | `pedestal` | precisa de arte mais alta que o quadro |
| Entrar na cena | `dolly` | camadas próximas crescem mais; avançando não há risco de borda, recuando (valor negativo) há |
| Aproximar sem profundidade | `zoom` | **não gera parallax**; raramente é o que se quer |
| Vertigo | `dolly_zoom` | a lente abre e mostra mais fundo: exige muita margem |
| Girar em volta do sujeito | `orbit` | defina `focus_depth` = depth do sujeito |
| Vídeo que repete sem corte | `"loop": true` | vai e volta suave |
| Câmera na mão | `"shake": 0.03` | sutil; combine com qualquer movimento |

Movimento contínuo e lento com `ease_in_out` lê como anime; `linear` serve
para loops e para cortes de edição.

`dolly` e `dolly_zoom` pedem `amount` em número: comece com um terço do
`depth` da camada mais próxima (ela cresce 1,5×) e nunca chegue perto desse
`depth`, ou a câmera atravessa a camada. No vertical há pouca largura para
`truck`; `dolly` e `pedestal` costumam render mais.

## Margem (overscan)

Ao mover a câmera, aparece o que estava fora do quadro. Por padrão o quadro
mostra os 83% centrais da arte e o resto é margem. Se `--check` reclamar:

1. `"amount": "auto"` (truck, pedestal, diagonal, orbit), ou reduzir `amount`;
2. diminuir `view_width` (mais margem, menos nitidez);
3. aumentar `scale` só da camada curta;
4. pedir ao usuário uma versão mais larga da camada no ChatGPT.

Não use `--force` para entregar: ele existe para investigar.

## Erros comuns

| Sintoma | Causa | Correção |
|---|---|---|
| Faixa preta ou borda da camada entrando no quadro | margem insuficiente | seção Margem |
| Franja borrada atrás do personagem | imagem única recortada e movimento longo demais | encurtar o movimento, ou placa limpa (`reference/cutting.md`) |
| Camada da frente tapa a cena inteira | PNG sem transparência (fundo branco ou xadrez falso) | `inspect_layers.py`; fundo chapado: `cut_layers.py key`; xadrez: pedir de novo |
| Camadas desalinhadas | imagens de tamanhos diferentes | `scale` e `offset` por camada; conferir com `--flat` |
| Nada parece ter profundidade | `zoom` no lugar de `dolly`, ou depths muito parecidos | trocar movimento; escalonar depths |
| Cores lavadas ao montar a cena à mão no Blender | view transform AgX/Filmic | o script usa Raw + texturas Non-Color; não altere |
| Pixel art borrada | filtro suave | `"pixel_art": true` ou `"filter": "nearest"` na camada |
| Render muito lento | amostras demais, `dof`/`motion_blur` ligados | iterar em `--preview`; efeitos só no final |
| Relevo (`depth_map`) com bordas esticadas | movimento grande demais | encurtar o movimento ou usar camadas separadas |

## Arquivos

- `scripts/parallax_render.py` — monta a cena no Blender e renderiza.
- `scripts/inspect_layers.py` — confere os PNGs e rascunha o `scene.json`.
- `scripts/cut_layers.py` — limpa halo de borda (`defringe`), encaixa um
  elemento na posição da ilustração (`align`), remove fundo de cor chapada
  (`key`) e recorta uma ilustração automaticamente (`split`).
- `reference/cutting.md` — como recortar, conferir o recorte e seus limites.
- `reference/chatgpt-prompts.md` — o que pedir ao ChatGPT, em que ordem, e como
  pedir correções.
- `reference/scene-spec.md` — todos os campos do `scene.json` e opções.

Vídeos, quadros e `.blend` são saída de trabalho: mantenha-os fora do
controle de versão, a menos que o usuário peça para guardar.
