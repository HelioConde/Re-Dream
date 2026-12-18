# scene.json — referência completa

Caminhos de arquivo são relativos à pasta do `scene.json`.
Eixos: **x = direita, y = cima, z = para frente** (em direção à arte).
Distâncias em unidades do Blender; só as proporções entre elas importam.

## Raiz

| Campo | Padrão | Significado |
|---|---|---|
| `output` | `parallax.mp4` | Vídeo final (H.264, yuv420p). O rascunho do inspetor usa `out/parallax.mp4`, para a saída não se misturar com as camadas. |
| `resolution` | `[1920, 1080]` | Saída. Use `[1080, 1920]` para Shorts. |
| `fps` | `24` | 24 é o padrão de anime; 30/60 para movimentos muito rápidos. |
| `duration` | `6` | Segundos. |
| `focal_mm` | `35` | Lente (sensor 36 mm). Menor = mais perspectiva no dolly. |
| `canvas` | tamanho da 1ª camada | `[largura, altura]` em pixels da arte. |
| `view_width` | 83% da arte | Quantos pixels da arte cabem na largura do quadro na pose de referência. O padrão mostra os 83% centrais e guarda o resto como margem para a câmera. Menor = mais margem (mais movimento possível) e menos nitidez. |
| `background` | `#000000` | Cor atrás de tudo (aparece onde nenhuma camada cobre). |
| `pixel_art` | `false` | `true` = textura sem suavização e filtro de pixel "box". |
| `motion_blur` | `0` | Obturador (0.5 = 180°). Exige mais amostras; deixa o render mais lento. |
| `dof` | — | Desfoque de profundidade, ver abaixo. |
| `keep_frames` | `false` | Mantém a pasta de PNGs depois de gerar o MP4. |
| `layers` | obrigatório | Lista de camadas, **do fundo para a frente**. |
| `camera` | truck automático | Movimento de câmera. |

## Camada (`layers[]`)

| Campo | Padrão | Significado |
|---|---|---|
| `image` | — | PNG com alfa. Todas as camadas no mesmo tamanho de canvas é o caso normal. |
| `frames` | — | Em vez de `image`: pasta com PNGs de uma animação em ciclo (sprite). |
| `frame_fps` | `8` | Velocidade do ciclo de `frames` (anime "on twos/threes": 8 a 12). |
| `depth` | obrigatório | Distância da câmera. Maior = mais longe = move menos. |
| `scale` | `1` | Aumenta a camada em torno do centro (ganha margem sem repintar; perde nitidez). |
| `offset` | `[0, 0]` | Deslocamento em pixels de canvas (x direita, y cima). |
| `drift` | `[0, 0]` | Movimento próprio em px de canvas por segundo (nuvens, névoa). |
| `filter` | `smooth` | `nearest` para pixel art. |
| `depth_map` | — | PNG em tons de cinza (branco = perto): transforma a camada em relevo. |
| `depth_near` / `depth_far` | `depth*0.5` / `depth` | Distância do branco e do preto do `depth_map`. |
| `grid` | `256` | Subdivisões do relevo. |

O plano é dimensionado automaticamente em proporção à distância, então na pose
de referência (câmera em `[0,0,0]`) o quadro é idêntico à arte chapada.

## Câmera (`camera`)

### Predefinições

```json
"camera": {"move": "truck", "amount": "auto", "ease": "ease_in_out"}
```

| `move` | O que a câmera faz | `amount` | Efeito |
|---|---|---|---|
| `truck` | desliza para o lado | unidades, ou `"auto"` | parallax clássico |
| `pedestal` | desliza na vertical | unidades, ou `"auto"` | revelar cena de baixo para cima |
| `diagonal` | lado + metade na vertical | unidades, ou `"auto"` | mais dinâmico que truck |
| `dolly` | avança (negativo = recua) | unidades | camadas próximas crescem mais rápido |
| `zoom` | só muda a lente | fator (1.3 = 30% mais perto) | **sem parallax**, tudo cresce junto |
| `dolly_zoom` | avança e abre a lente | unidades | efeito vertigo: sujeito fixo, fundo deforma |
| `orbit` | truck mirando um ponto | unidades, ou `"auto"` | câmera gira em volta do sujeito |

O percurso é centrado: `truck` com `amount` 2 vai de x = -1 a x = +1. Valor
positivo leva a câmera para a direita/cima (as camadas deslizam para a
esquerda/baixo); negativo inverte o sentido.

`"auto"` calcula o maior percurso que não revela a borda de nenhuma camada.
`dolly`, `zoom` e `dolly_zoom` exigem um número.

Outros campos:

| Campo | Padrão | Significado |
|---|---|---|
| `ease` | `ease_in_out` | `linear`, `ease_in`, `ease_out`, `ease_in_out`, `smoother`. |
| `loop` | `false` | Vai e volta em senoide; o último quadro emenda no primeiro. |
| `shake` | `0` | Câmera na mão: amplitude em unidades (comece com 2% do `amount`). |
| `focus_depth` | camada do meio | Distância do sujeito para `dolly_zoom` e `orbit`. |
| `look_at` | — | `[x, y, z]` que a câmera mira o tempo todo. |

### Chaves explícitas

```json
"camera": {
  "ease": "smoother",
  "keys": [
    {"t": 0, "pos": [-1.0, 0.0, 0.0], "focal": 35},
    {"t": 4, "pos": [ 1.0, 0.2, 3.0], "focal": 35},
    {"t": 6, "pos": [ 1.0, 0.2, 3.0], "focal": 50, "roll": 2}
  ]
}
```

`t` em segundos, `pos` = `[x, y, z]`, `roll` em graus. A suavização vale para
cada trecho entre duas chaves.

## Desfoque de profundidade (`dof`)

```json
"dof": {"focus_depth": 35, "background_blur_px": 8}
```

`background_blur_px` é o diâmetro do desfoque, em pixels da saída, de algo
infinitamente distante; o script converte para f-stop e imprime o desfoque
aproximado de cada camada. Camadas mais próximas que o foco desfocam mais
rápido: uma camada na metade da distância de foco recebe o mesmo desfoque que
o infinito.

## Relevo a partir de uma imagem única (`depth_map`)

Cada vértice é empurrado ao longo do seu próprio raio de câmera, então na pose
de referência a imagem fica idêntica; ao mover a câmera, as partes claras do
mapa andam mais. Onde o mapa muda bruscamente a textura estica: use movimentos
curtos (o deslocamento da parte mais próxima deve ficar abaixo de ~40 px).
A análise de bordas considera só a distância nominal `depth` da camada, então
confira os cantos com `--still` no início e no fim.

## Opções de linha de comando

| Opção | Uso |
|---|---|
| `--check` | Só a análise de bordas; sai com código 2 se alguma camada ficar curta. |
| `--flat` | Um PNG na pose de referência (câmera parada no centro): confere o alinhamento das camadas. |
| `--still T` | Um PNG no segundo `T`. |
| `--preview` | Metade da resolução, menos amostras, um quadro sim outro não. Grava `<output>_preview.mp4`, nunca o arquivo final. |
| `--force` | Renderiza mesmo com problema de cobertura. |
| `--save-blend` | Salva o `.blend` para abrir e ajustar no Blender. |
| `--engine eevee` | Só com GPU/tela disponível. Sem isso, use o padrão `cycles`. |
| `--samples N` | Amostras por pixel. Padrão 6 (32 com `dof` ou `motion_blur`); no preview, um terço. |
