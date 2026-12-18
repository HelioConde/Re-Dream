# Pedir as imagens ao ChatGPT

Toda imagem da cena vem do ChatGPT, pedida pelo usuário. Esta página diz o que
escrever para ele e em que ordem. Entregue os prompts prontos para copiar, um
bloco por imagem, e espere os PNGs.

## Ordem dos pedidos

1. **Fundo primeiro**, sozinho e completo.
2. **Cada camada da frente em um pedido separado**, na mesma conversa do
   ChatGPT, com a imagem do fundo anexada como referência de estilo.
3. Do mais distante para o mais próximo.

Pedir cada elemento separado é o que torna o parallax limpo: o fundo já vem
pintado por trás de onde o personagem vai ficar, então nada aparece "furado"
quando a câmera se move.

## Formato e tamanho

| Vídeo | Pedir ao ChatGPT |
|---|---|
| Horizontal 1920×1080 | "formato paisagem (horizontal, 3:2)" |
| Vertical 1080×1920 (Shorts) | "formato retrato (vertical, 2:3)" |

Os modelos abaixo estão escritos para horizontal; no vertical, troque a frase
de formato em todos os pedidos. Todas as camadas de uma cena no mesmo formato.

Peça sempre a maior resolução que o ChatGPT oferecer. O quadro usa só os 83%
centrais da arte, então uma imagem de 1536 px de largura é ampliada cerca de
1,5× para chegar a 1920 (e uma de 1024×1536, também 1,5× no vertical). Fica
aceitável em anime de cores chapadas; avise o usuário que arte maior dá vídeo
mais nítido.

O quadro em repouso mostra só o centro da arte: cerca de 8% de cada lado (e
de cima e de baixo) é margem e só aparece com o movimento. Acrescente aos
pedidos de sujeito e de moldura: "mantenha o que é importante longe das
bordas da imagem".

## Quantas camadas

| Cena | Camadas |
|---|---|
| Mínimo que já dá profundidade | fundo + meio + frente (3) |
| Padrão recomendado | céu/fundo, elemento distante, cenário do meio, personagem ou sujeito, primeiro plano (5) |
| Acima de 7 | raramente compensa: cada camada custa tempo de render |

## Modelo: fundo

```
Crie uma ilustração de cenário em estilo anime, formato paisagem (horizontal, 3:2).
Cena: [descreva o lugar, hora do dia, clima, paleta de cores].
Somente o cenário distante: céu e [o que fica lá no fundo].
Sem personagens, sem objetos em primeiro plano, sem texto, sem moldura.
A pintura deve ocupar a imagem inteira, de borda a borda, sem áreas vazias.
Arte original, sem personagens ou marcas de obras existentes.
```

## Modelo: camada da frente (fundo transparente)

Anexar a imagem do fundo neste pedido.

```
Usando a imagem anexada apenas como referência de estilo, cores e iluminação,
crie SOMENTE este elemento: [descreva um único elemento, ex.: "uma fileira de
prédios em silhueta vista de longe"].
Fundo transparente de verdade (PNG com canal alfa), sem céu, sem chão, sem
cenário atrás, sem sombra projetada no fundo, sem texto.
Formato paisagem (horizontal, 3:2). [posição: ver tabela abaixo]
Mesmo traço e mesma direção de luz da referência. Arte original.
```

Frase de posição, conforme o elemento:

| Elemento | Acrescentar ao prompt |
|---|---|
| Faixa que atravessa a cena (prédios, montanhas, chão, grama) | "O elemento vai da borda esquerda até a borda direita e encosta na borda de baixo; a parte de cima da imagem fica transparente." |
| Personagem ou objeto isolado | "Elemento inteiro, centralizado, sem cortar nas bordas, com espaço transparente em volta." |
| Moldura de primeiro plano (galhos, folhas, poste) | "Elementos só nos cantos e nas laterais; o centro da imagem fica transparente." |
| Nuvens, névoa, partículas | "Elementos soltos espalhados, sem encostar nas bordas." |
| Sujeito sobre um pedaço de chão (templo na clareira, casa no morro) | Combine as duas primeiras: "o chão vai da borda esquerda à direita e encosta na borda de baixo, com [sujeito] centralizado sobre ele", e troque "sem chão" por "sem chão além de [o pedaço]". |

**Personagem em pé no chão:** o chão vem em outra camada. Peça o personagem de
corpo inteiro e assente os pés depois com `offset` e `scale` no `scene.json`,
conferindo com `--flat`. Como o modelo proíbe sombra, a sombra de contato deve
ser pedida na camada do chão ("com uma sombra suave no chão onde uma pessoa
estaria em pé, ao centro"), se o usuário quiser.

## Personagem em movimento (opcional)

Para um ciclo animado (cabelo ao vento, caminhada), cada quadro é um PNG
transparente do mesmo tamanho, numerados `000.png`, `001.png`... em uma pasta
só deles. Peça ao ChatGPT um quadro por vez, anexando o anterior, com: "mesmo
personagem, mesma escala e posição na imagem, apenas [mudança da pose]".
Consistência entre quadros é o ponto fraco desse caminho: 4 a 8 quadros
simples funcionam melhor que movimentos complexos.

## Imagem única com mapa de profundidade (alternativa)

Quando o usuário tem uma ilustração pronta e não quer refazê-la em camadas,
peça ao ChatGPT o mapa, anexando a ilustração:

```
Gere o mapa de profundidade desta imagem: mesma composição e mesmo tamanho,
em tons de cinza, branco = mais perto da câmera, preto = mais longe.
Sem contornos, sem textura, transições suaves.
```

O resultado é mais fraco que camadas separadas (as bordas dos objetos esticam)
e só aguenta movimentos curtos de câmera.

## Conferir o que voltou

O usuário envia os PNGs pelo chat ou coloca em uma pasta; você os guarda sem
alterar em uma pasta de trabalho da cena. Diga a ele qual nome dar a cada
arquivo junto com o prompt. Use nomes que ordenem do fundo para a frente
(`00_fundo.png`, `10_montanhas.png`, `20_cidade.png`, `50_personagem.png`,
`90_frente.png`) e rode `inspect_layers.py`. Problemas comuns:

| O inspetor diz | O que pedir de novo ao ChatGPT |
|---|---|
| "FAKE painted checkerboard" | "O fundo veio com um xadrez desenhado. Gere de novo com transparência real (canal alfa), não um padrão xadrez." |
| "white background" | "O fundo veio branco. Gere de novo com fundo transparente." |
| "no transparency" (sem palpite de cor) | Abra a imagem, veja o que há no fundo e peça: "O fundo veio [cor/cenário]. Gere de novo a mesma imagem com fundo transparente de verdade (PNG com canal alfa)." |
| "backmost layer has transparent pixels" | "O cenário de fundo precisa cobrir a imagem inteira, sem áreas transparentes." |
| Elemento cortado na lateral sem ser faixa | "Gere de novo com o elemento inteiro dentro da imagem, sem encostar nas bordas." |
| Estilo diferente do fundo | Reenviar o fundo como anexo e repetir "mesmo traço, mesma paleta, mesma direção de luz". |

Não corrija a imagem por conta própria (recortar fundo, pintar borda, ampliar
com preenchimento): peça a nova versão.
