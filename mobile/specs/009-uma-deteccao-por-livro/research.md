# Research: Uma detecção por livro

Continua a numeração das specs anteriores (a 008 terminou em R60).

---

## R61 — Onde a regra entra

**Decisão.** A regra mora num arquivo novo, `MaskCover.swift`, com uma função
que **não filtra**: recebe as instâncias que saíram do `Decode`, os protótipos e
o limiar, e devolve, para cada instância, quem a cobriu (ou ninguém) e a fração
coberta. Ela é chamada em dois lugares:

1. **`InferenceEngine.run(on:)`**, logo depois do `Decode.instances`
   (`InferenceEngine.swift:196-202`). O `run` já é a passagem obrigatória do ao
   vivo (`SessionCoordinator.swift:298`), da foto (`ViziVisionModule.swift:400`),
   da releitura (`ViziVisionModule.swift:1037`) e do benchmark. Ali as cobertas
   saem de `RunResult.instances`. Tudo que vem depois — o `publish`, a faixa, a
   regra das bordas, a `ShelfGeometry`, o overlay, a contagem — passa a receber
   só as que ficaram, sem mudar uma linha.
2. **`CollectionTrace.decode`** (`CollectionTrace.swift:112-119`), que decodifica
   de novo o tensor cru a 0,05 para a coleta (R38). Ali nada sai: cada detecção
   é marcada como coberta ou não, e `counted` passa a exigir não coberta.

**Por que a lista de 0,05 continua reproduzindo a do app.** Uma instância só é
coberta por outra de confiança **maior**. As candidatas entre 0,05 e 0,25 entram
depois de todas as de 0,25 para cima e nunca cobrem nenhuma delas. Filtrar a
lista de 0,05 por `exists` e por `!covered` devolve exatamente as detecções que
o app contou. É a mesma propriedade que o R38 usou para o NMS.

**Quem pode cobrir.** Qualquer instância de confiança maior, inclusive uma que
também foi coberta. Assim o resultado não depende da ordem de visita, a conta é
a mesma da simulação que deu os números da spec, e a regra continua simples de
refazer fora do aparelho. Exigir que quem cobre tenha ficado mudaria pouco (uma
cobertura em cadeia é rara) e tornaria a regra sequencial.

**Alternativas.**
- Filtrar dentro do `Decode.instances`: ele teria que receber os protótipos, e
  a coleta perderia as detecções cobertas, que o FR-006 manda gravar.
- Aplicar só na contagem, depois da faixa: o overlay desenharia a duplicata, e
  a tela mostraria duas máscaras num livro que conta 1 (contra o FR-004).

---

## R62 — A silhueta e o custo

**Decisão.** A silhueta é a do `MaskCompose`, refeita do mesmo jeito: um único
`cblas_sgemm` `[N, 32] × [32, 25600]`, recorte à caixa em 160×160
(`floor(x/4)` até `ceil((x+w)/4)`) e positivo onde o logit passa de zero. É
também a fórmula que a coleta já publica (R39), então a régua fora do aparelho
refaz a mesma silhueta bit a bit.

A comparação só olha pares cujas caixas se cruzam, e só dentro do cruzamento das
duas caixas. A área de cada silhueta é contada uma vez.

**Custo esperado.** Com N = 50, o GEMM faz 41 milhões de multiplicações. O
`MaskCompose` já faz uma conta desse tamanho a cada frame (R10), e ela cabe com
folga no A15. Os pares que se cruzam são poucos por livro, e cada comparação
varre só o cruzamento das caixas, a 160×160. A estimativa fica abaixo de 1 ms
por frame. O tempo vai para um campo próprio da telemetria, `coverMs`, ao lado
do `decodeMs`, para o portão (SC-005) ver o custo separado.

Com 0 ou 1 instância a função retorna sem calcular nada.

**Na implementação (fase 2, 05/12/2026): sem o GEMM inteiro.** O
`MaskCover.swift` calcula cada silhueta só dentro da própria caixa recortada
(o produto escalar dos 32 canais pixel a pixel), em vez do `[N, 32] × [32, 25600]`
inteiro. O recorte já descartava todo o resto, então o resultado é o mesmo bit a
bit, e o custo cai para a soma das áreas das caixas a 160×160 — para lombadas,
uma pequena fração dos 25 600 pixels por instância. De quebra, a função não
guarda buffer nem estado: roda em qualquer fila, ao mesmo tempo (a da câmera, a
da foto, a da releitura), sem trava. Se o `coverMs` medido no aparelho passar
do portão (SC-005), o caminho de volta é o `cblas_sgemm` deste item.

**Por que não reaproveitar o `logits` do `MaskCompose`.** Ele roda no thread
principal, no `CADisplayLink`, e só para as instâncias que vão ser desenhadas
(membros da faixa acima do limiar de aparência). A regra precisa de todas, antes
da faixa, na fila da câmera. Dividir o buffer entre dois threads custaria uma
trava no caminho do desenho, contra o princípio I. Duplicar a conta custa menos
de 1 ms e não toca o desenho.

**Alternativas.**
- Comparar na resolução do overlay (640): 16 vezes mais pixels, e a silhueta
  deixaria de ser a que o app desenha.
- Comparar caixas: é o NMS de hoje, e é exatamente o que deixa as duplicatas
  passarem.

---

## R63 — O limiar de partida

**Decisão.** `coverThreshold = 0,8`, em `SessionOptions`, ao lado de
`iouThreshold`. Do TypeScript para o `SessionCoordinator`, como o `iouThreshold`
(`ViziVisionModule.swift:109`, `SessionCoordinator.swift:89`): o ao vivo, a foto
e a releitura leem o mesmo valor.

O default do lado nativo é inválido (-1), como o `rereadMembership = 2` da 006.
Um valor fora de (0, 1] faz o `startSession` recusar a sessão com um erro que
diz o nome do campo. Um default silencioso desligaria a regra sem ninguém ver.

**A varredura que fixou o valor** (27 leituras de 20/10; exatas / erro médio;
teste = erro nas 50 fotos):

| `L` | best-limpo, simulado a 160 | pioram | original de 14/09, gravado pelo app em 20/10 | pioram |
|---|---|---|---|---|
| sem regra | 11 / 2,04 · teste 3,26 | — | 7 / 4,00 | — |
| 0,5 | 16 / 0,85 · teste 1,92 | m0003 (−3), m0015 | 11 / 1,22 | c0003 (−2) |
| 0,6 | 16 / 0,81 · teste 2,12 | m0003 | 9 / 1,30 | c0003 |
| 0,7 | 15 / 1,00 · teste 2,14 | m0003 | 10 / 1,67 | c0003 |
| **0,8** | **16 / 1,07 · teste 2,30** | **nenhum** | **10 / 1,78** | c0003 |
| 0,9 | 15 / 1,30 · teste 2,48 | nenhum | 8 / 2,41 | c0003 |

Com o modelo antigo, c0003 perde um livro em todos os limiares (35 → 34): é
um caso a olhar na primeira coleta com a regra, e não um argumento para um
limiar ou outro.

A coluna da direita é a mais fiel ao aparelho: as detecções, os coeficientes e
os protótipos que o próprio iPhone gravou em 20/10, só com outro modelo (o
original de 14/09, que estava no app naquele dia). A regra funciona com os
números reais do Core ML, e não só com a simulação.

**Por que 0,8 e não 0,6.** Os limiares mais baixos tiram mais, inclusive livros
de verdade: m0003 perde um livro a 0,6 e 0,7 e três a 0,5. O 0,8 é o único que não
piora nenhuma leitura com o modelo do app (SC-004) e ainda dá as 16 exatas. O
0,6 fica anotado como candidato para quando as coletas novas chegarem. Por isso
o limiar é política e fica gravado em cada item da coleta.

---

## R64 — O que a coleta grava

**Decisão.** Três campos novos por detecção, no `detection()` de
`CollectionTrace.swift:302-311`:

- `covered` (bool): a regra a tirou;
- `coveredBy` (âncora da detecção que a cobriu), só quando `covered`;
- `coverage` (fração da silhueta coberta), só quando `covered`.

`counted` passa a ser `exists && !covered && inBand` (ou `inCore`, na releitura).
Os `thresholds` de cada item ganham `cover`. A junção continua pela âncora
(R38).

O formato fica no `format: 1`. A seção "Versões" do
[zip-format.md](../008-coleta-treino/contracts/zip-format.md) já permite campos
novos sem subir o número. Pacote sem `thresholds.cover` é de antes da regra.

**Alternativas.** Gravar só as detecções que ficaram: a régua não conseguiria
repassar com outro limiar (contra a US2). Gravar a matriz de coberturas inteira:
grande, e quase toda zero.

---

## R65 — Como verificar sem o aparelho

Não há Mac nem teste de Swift no projeto, e o build sai do CI. O plano verifica
em três camadas:

1. **A régua com a regra**, no computador: `TREINO-LOCAL/medir.py` ganha
   `--cobertura L`, desligado por padrão para os números de referência não
   mudarem. A silhueta é a do app (R62), feita a partir dos protótipos e
   coeficientes que a Ultralytics devolve. Dá os SC-001 a SC-004 com o modelo do
   app.
2. **O repasse do que o app gravou**: `mobile/tools/recontar.py` lê um pacote
   de coleta, refaz silhuetas, faixa, bordas e cobertura pelo `FORMAT.md` e
   compara, item por item, com a contagem que a tela mostrou. Antes do build ele
   roda sobre a coleta de 20/10 (sem `cover`, então a contagem tem que bater com
   a gravada); depois do build, sobre uma coleta nova (SC-006).
3. **O aparelho**, em Release: uma sessão de 1 minuto ao vivo com a telemetria
   (SC-005) e uma prateleira com duplicata conhecida, conferida na tela.

---

## R66 — O que não muda

- O NMS por caixa (IoU 0,7) continua igual, antes da regra.
- O modelo, o export e a entrada 640 continuam os mesmos (FR-010).
- O JavaScript continua recebendo números: a contagem cai sozinha, porque as
  cobertas não chegam nem à faixa. O único campo novo que atravessa é o
  `coverThreshold`, de ida, e o `coverMs`, de volta na telemetria.
- O `MaskCompose` não muda: desenha o que recebe, e agora só recebe quem ficou.
- O limiar de aparência e a regra das bordas continuam como estão.

**Revisto depois da fase 1.** Os contratos e o modelo de dados não acrescentam
nada que fira os princípios: nenhuma silhueta atravessa, a regra roda na fila da
câmera e não no desenho, o limiar é política, e o portão é numérico. Nenhuma
violação.
