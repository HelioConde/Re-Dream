# Transformar uma imagem pronta em camadas

Para quando o usuário traz **uma ilustração única** (em geral do ChatGPT) e
quer parallax nela. Recortar, limpar e encaixar é trabalho seu; gerar ou
repintar conteúdo continua sendo pedido ao ChatGPT.

## Decomposição em camadas completas (padrão)

O alvo é um conjunto de camadas em que cada elemento está inteiro, como se a
cena tivesse sido pintada em vidros separados. Numa cena de paisagem com
personagens, isso costuma dar de 8 a 10 camadas:

| # | Camada | Como deve vir |
|---|---|---|
| 1 | Céu | opaco, só o degradê e o sol/lua, sem nuvens |
| 2 | Nuvens | transparente, só as nuvens |
| 3 | Montanhas distantes | faixa completa, continuando para baixo até a borda |
| 4 | Marco distante (cidade, castelo, torre) | isolado, inteiro, com a base |
| 5 | Terreno do meio (colinas, rio, floresta) | faixa completa até a borda de baixo |
| 6 | Chão onde o sujeito pisa | completo, **sem** os personagens |
| 7 | Cada personagem | um por imagem, corpo inteiro, em alta resolução |
| 8 | Efeitos (magia, brilho, fumaça) | sozinhos, com transparência suave |
| 9 | Moldura de primeiro plano (galhos, folhas, capim) | só as bordas, centro vazio |

### 1. Planejar

Olhe a ilustração e liste os elementos do mais distante ao mais próximo, com o
nome de arquivo de cada um (`00_ceu.png`, `10_nuvens.png`, ... `90_moldura.png`).
Rode `split` uma vez só para ler `_depth.png`: ele confirma o que está em qual
distância. Mostre a lista ao usuário junto com os prompts.

### 2. Pedir cada elemento ao ChatGPT

Um pedido por elemento, sempre com a ilustração original anexada.

Elemento de cenário:

```
Da imagem anexada, crie uma camada contendo SOMENTE [elemento], no mesmo
estilo, com as mesmas cores e luz, na mesma posição e no mesmo tamanho de
imagem. Complete as partes de [elemento] que estão escondidas atrás de outros
elementos: [ex.: "as montanhas continuam para baixo até a borda inferior"].
Sem nenhum outro elemento da cena. Fundo transparente de verdade (PNG com
canal alfa).
```

Céu: troque a última frase por "Imagem opaca, de borda a borda, sem nuvens e
sem cenário."

Personagem:

```
Da imagem anexada, crie SOMENTE o personagem [descrição: o da esquerda, de
capa clara], sozinho, de corpo inteiro, na mesma pose, com o mesmo traço e as
mesmas cores, em alta resolução. Complete as partes dele que estavam cobertas.
Sem cenário, sem chão, sem sombra no fundo, sem efeitos. Fundo transparente de
verdade (PNG com canal alfa).
```

Personagens e efeitos podem vir em outro tamanho e formato (retrato, maiores):
é até melhor, porque ganham resolução. O encaixe é feito no passo 4.

### 3. Conferir e limpar

`inspect_layers.py PASTA` em tudo. Depois abra cada PNG:

- **Halo colorido na borda** (contorno vermelho, amarelo ou branco, comum em
  nuvens, capim e folhas): `cut_layers.py defringe CAMADA.png --out CAMADA.png`.
  Ele recolore os pixels semitransparentes da borda com a cor sólida mais
  próxima e recolhe o contorno 1 px.
- **Fundo de cor chapada** em vez de transparente: `cut_layers.py key`.
- **Elemento incompleto, com pedaço de outro, ou em estilo diferente**: pedir
  de novo ao ChatGPT.

### 4. Encaixar o que veio em outro tamanho

```
python scripts/cut_layers.py align 60_personagem.png ILUSTRACAO.png
```

Procura o elemento dentro da ilustração original e imprime o `scale` e o
`offset` para colar na camada dentro do `scene.json` (cujo `canvas` é o tamanho
da ilustração). Use só em elementos gerados à parte, como personagens.
Camadas de cenário que já vieram no tamanho da ilustração ficam com escala 1 e
sem offset. Confiança abaixo de ~0,5 (efeitos, elementos muito redesenhados):
posicione a olho, partindo dos valores do personagem ao qual o efeito pertence.

### 5. Montar e validar

Escreva o `scene.json` com as camadas do fundo para a frente e as distâncias
da tabela do `SKILL.md`. Personagens ficam um pouco à frente do chão em que
pisam (chão 32, personagens 27–30) e efeitos junto do seu personagem.

`--flat` é o teste: deve reproduzir a ilustração original. Depois `--check`,
`--still` nos extremos e `--preview`. Com camadas completas vale
`"amount": "auto"` e movimentos longos.

Medido num caso real de 10 camadas (1672×941, dois personagens): os dois
personagens encaixaram sozinhos com confiança 0,57 e 0,69, o `--flat`
reproduziu a composição, e um `diagonal` automático em loop renderizou sem
franjas nem buracos; preview em 43 s.

## Recorte automático (atalho)

Quando não vale a pena pedir as camadas, `split` fatia a própria ilustração.
São poucas camadas e o que estava escondido vira preenchimento borrado, então
só aguenta movimento curto.

## Instalar

```
venv/bin/pip install "rembg[cpu]" opencv-python-headless pillow numpy
```

Os modelos baixam sozinhos no primeiro uso, de releases do GitHub, e rodam em
CPU: profundidade (Depth Anything V2, 370 MB) e recorte de sujeito
(`birefnet-general`, cerca de 1 GB).

```
python scripts/cut_layers.py split IMAGEM.png --out PASTA [--resolution 1080x1920] [--duration 5]
```

O que ele faz:

1. **Profundidade**: estima um mapa de proximidade da imagem (1 s).
2. **Sujeito**: recorta personagens/objeto principal com contorno suave
   (cerca de 1 min em CPU).
3. **Faixas**: divide o resto em faixas de profundidade (`fundo`, `meio`,
   `frente`), cortando onde há "degrau" de distância, e ajusta as bordas ao
   desenho.
4. **Sujeito na ordem certa**: entra logo à frente da faixa em que pisa, na
   distância dos pés, para não escorregar no chão.
5. **Preenchimento**: continua cada camada por baixo do que estava na frente
   dela, puxando as cores vizinhas (não é geração de imagem; é um borrão que
   só aparece numa franja fina quando a câmera se move).
6. **Relevo**: camadas que atravessam muita distância (chão, colinas) ganham
   mapa de profundidade próprio, em vez de virar um cartão chapado.
7. Grava as camadas numeradas, `scene.json`, `_depth.png` e
   `_preview_layers.png`.

Tempo medido em 4 núcleos: cerca de 35 s para uma imagem 1672×941 (com os
modelos já baixados).

**Sempre abra `_preview_layers.png` e `_depth.png` antes de seguir.** Cada
camada aparece sobre magenta: confira se o sujeito está inteiro, se cada
elemento caiu na faixa certa e se não sobrou pedaço de um na camada do outro.

### Ajustes

| Problema no preview | Opção |
|---|---|
| Elemento na faixa errada (árvore junto com o chão) | `--thresholds 0.13,0.55`: limites de proximidade (0 = longe, 1 = perto); leia os tons em `_depth.png` |
| Faixas demais ou de menos | `--bands 2` ou `--bands 4` |
| Não há sujeito, ou o recorte pegou a coisa errada | `--no-subject` (só faixas de profundidade) |
| Franja borrada visível atrás do sujeito no vídeo | reduzir o movimento, ou usar `--plate` |
| Efeitos soltos (brilho, magia, fumaça) ficaram no fundo | limitação: o recorte de sujeito pega formas sólidas; aceite ou peça ao ChatGPT o efeito como camada própria com fundo transparente |

### Limites do movimento

Depois do recorte, o que estava escondido atrás de cada camada é só
preenchimento. Comece com o deslocamento relativo entre camadas vizinhas
abaixo de uns 60 px em 1080p (a tabela impressa pelo `parallax_render.py` mostra
os deslocamentos). O `scene.json` gerado já vem com um `truck` curto
(`amount: 1.0`); aumente aos poucos, conferindo `--still` nos dois extremos.
`"amount": "auto"` não serve aqui: ele só conhece a margem da arte, não o
preenchimento.

Imagem recortada não tem sobra nas bordas além dos 17% que o quadro já deixa
de fora; movimentos longos pedem arte mais larga.

## Melhor qualidade: placa limpa (`--plate`)

Peça ao usuário para gerar no ChatGPT, anexando a ilustração:

```
Recrie esta mesma imagem, com a mesma composição, o mesmo enquadramento e o
mesmo tamanho, mas SEM os personagens: complete o cenário que estava atrás
deles. Mantenha todo o resto igual.
```

Depois:

```
python scripts/cut_layers.py split ORIGINAL.png --plate PLACA.png --out PASTA
```

O cenário passa a ser recortado da placa (onde nada falta atrás do sujeito) e
só o sujeito vem da original. Como o ChatGPT nunca devolve a cena
pixel a pixel igual, confira com `--flat` se o sujeito continua assentado no
chão; ajuste `offset` da camada do sujeito se precisar.

## Fundo de cor chapada: `key`

Quando um elemento pedido "com fundo transparente" volta com fundo branco (ou
verde, magenta):

```
python scripts/cut_layers.py key ELEMENTO.png --out ELEMENTO_recortado.png
```

Detecta a cor pela borda, remove só o fundo ligado à borda (branco dentro do
desenho, como olhos e roupas, fica) e limpa o contorno. Se a borda não for uma
cor única (xadrez falso, cenário), ele recusa: aí é `split` ou pedir a imagem
de novo. `--color #00ff00` e `--tolerance 40` ajustam.

Medido contra recortes de gabarito: 97% a 98,5% de sobreposição da máscara.

## Depois do recorte

Siga o fluxo normal da skill a partir da validação: `--check`, `--flat`,
`--still 0`, `--still <fim>`, `--preview`. O `--flat` deve parecer a imagem
original; diferença visível ali é erro de recorte, não de câmera.
