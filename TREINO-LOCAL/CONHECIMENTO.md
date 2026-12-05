# Conhecimento do projeto vizi

Reunido em 04/12/2026, no Linux do autor, para o Claude que vai treinar o modelo
no Windows. Tem três partes:

1. **O projeto em uma página.** O mínimo para se situar.
2. **Resumo da sessão de 03–04/12/2026.** O treino mais recente: o que foi
   feito, o que deu errado e o que se aprendeu.
3. **Memória do projeto.** As notas que o Claude do Linux mantém entre
   conversas, copiadas como estão. As datas são de 2026. Onde uma nota cita um
   arquivo, confira se ele ainda existe antes de confiar nela.

Para o detalhe técnico, a fonte da verdade são `README.md`, `mobile/README.md`
e as specs em `mobile/specs/` (cada uma com `research.md`). A spec 008
(`mobile/specs/008-coleta-treino`) é a do treino.

---

## 1. O projeto em uma página

- **O que é:** um app iOS (React Native + Expo + módulo nativo em Swift) que
  aponta a câmera para uma estante e **conta os livros** com um modelo
  YOLOv8n-seg (detecção + segmentação, uma classe: `book`) rodando em Core ML
  no Neural Engine (3,1 ms por inferência num iPhone 14 Plus).
- **O gate:** contar com exatidão **todos os livros da casa do autor**. É um
  mundo fechado, sempre os mesmos livros e prateleiras, então treinar com fotos
  da casa é a principal alavanca.
- **O pipeline de contagem:** foto de 12 MP → acha os livros → endireita a
  estante → recorta a prateleira → encaixa o recorte num **quadrado de 640 com
  fundo preto** → o modelo **relê** esse quadrado → só essa releitura conta (spec
  006). Por isso o treino mostra ao modelo recortes encaixados com preto, e não
  só fotos esticadas.
- **O modo coleta** (specs 007 e 008) grava no app capturas e quadros com a
  contagem real e exporta um zip (formato em `vizi-coleta-*/*/FORMAT.md`). As
  sessões podem ser de **treino** (viram imagens para o Roboflow) ou de
  **prova** (medem o app e **nunca** entram no treino).
- **Do dado ao modelo:** sessões de treino → `mobile/tools/coleta.py pacote
  --so-imagens` → Roboflow (marcação com "Find Objects with AI", SAM 3, texto
  "book") → exporta YOLOv8 → `coleta.py limpar` (remove marcações
  contraditórias) → treino → `.pt` → exporta Core ML → `mobile/models/`.
- **Sem Mac:** o build do iOS sai do GitHub Actions. A assinatura e a
  instalação no iPhone são feitas no Linux, com o AltServer.
- **Desenvolvimento dirigido por spec** (GitHub Spec Kit). Nada é implementado
  fora do ciclo `perguntar → specify → plan → tasks → implement`, e as perguntas
  vêm **antes** da spec.

---

## 2. Resumo da sessão de 03–04/12/2026

**O pedido:** treinar o modelo com as imagens da raiz, usando o Colab.

**O que se descobriu sobre os dados:** as 351 imagens de `vizi-pacote-2026-10-23`
já estão **dentro** do `dataset-limpo.zip`. São as mesmas que treinaram o modelo
do app em 24/10. Não havia imagem nova. O autor escolheu **treinar mais tempo**
com o mesmo dataset, partindo do modelo do app (`best-limpo.pt`, sha256
`66964d10cfca…`, que foi subido para `My Drive/vizi/best-limpo.pt`).

**Treino 1, Colab T4** (`runs/vizi-seg-limpo-100`): 100 épocas, patience 20,
otimizador automático. Ele escolheu AdamW com lr 0,002 e 3 épocas de
aquecimento. Parou na época 21, com o melhor resultado na época 1 (máscara
0,645, caixa 0,788). Leitura: uma taxa alta com aquecimento desajusta um modelo
que já estava pronto.

**SageMaker:** o "Colab da Amazon" do autor é o **SageMaker Studio** (Space
`test`, `ml.g4dn.2xlarge`, us-east-2), e **não** o Studio Lab gratuito. Ele é
**pago por hora**. O erro "Quota limit reached" aparecia porque o próprio Space
já estava ligado e a cota é de uma máquina desse tipo. O desligamento automático
do Space estava configurado para 525.600 minutos, ou seja, **1 ano**. A pedido
do autor, o Space foi parado, e "Running instances" ficou vazio. O Space ainda
guarda o `dataset-limpo` e a pasta `runs`. **Não usar.**

**A régua muda com a versão:** na Ultralytics **8.4.226**, o próprio
`best-limpo.pt` dá **caixa 0,808 / máscara 0,639** na validação. O 0,688 de
24/10 foi calculado na 8.4.184. Por isso o Treino 1 não tinha piorado o modelo,
como se pensou no começo: ficou praticamente igual. **Só compare notas da mesma
versão.**

**Treino 2, Colab T4: ajuste fino** (`runs/vizi-seg-limpo-fino`): AdamW lr0
0,0002, lrf 0,1, cos_lr, warmup_epochs 0, 60 épocas, patience 30, batch 16.
Rodou 27 épocas e caiu quando o tempo gratuito do Colab acabou. A nota de
máscara ficou entre 0,643 e 0,663 (melhor na época 5) e a de caixa entre 0,800 e
0,810. Os pesos estão no Drive. **Não foram medidos na régua.**

**A régua local** (`TREINO-LOCAL/medir.py`, CPU, 8.4.226): `best-limpo.pt` acerta
11/27 leituras, com erro médio de 2,04 e erro de 3,26 no teste. O original de
14/09 acerta 6/27, com 3,74 e 5,82. A regra de contagem usada no script bate com
as flags `counted` gravadas pelo app em 933 de 941 detecções.

**Conclusões e recomendação deixadas ao autor:**

1. Medir o `best.pt` do ajuste fino na régua **antes** de treinar mais.
2. Se a régua não melhorar, o limite são **os dados**: prateleira densa, closes,
   fotos de noite (hoje 0), fotos sem livro (hoje 0), uma sessão de prova, e a
   remoção de duplicatas pela máscara no app.
3. `imgsz` fica em 640, porque o app sempre entrega 640. A ideia de treinar em
   800, levantada nesta sessão, foi descartada por isso.
4. O Colab gratuito cai depois de algumas horas. Por isso o autor vai treinar
   na RTX 3060 do notebook com Windows (6 GB: use batch 8).

**Do autor nesta sessão:** "pergunte tudo, suponha nada". Ele quer controle
sobre gastos (nada pago sem garantia de que é gratuito) e sobre a troca do
modelo (só com o "sim" dele).

---

## 3. Memória do projeto (notas do Claude no Linux)

### user-ml-experience

*O autor não tem experiência com treino de modelos de visão — explicar ML em linguagem simples*

O autor disse em 19/10/2026 que não tem nenhuma experiência com treino de
modelos (YOLO, datasets, métricas). Domina o app e o pipeline nativo; o treino
e o export rodam num Colab fora do repositório, com dataset no Roboflow.

**How to apply:** em perguntas sobre modelo/treino, definir termos (mAP,
instância, aumento de dados), dar passos concretos para o Colab/Roboflow e
ordenar por custo. Relacionado: [[releitura-ladrilhada]].

### gate-leitura-casa

*Gate do projeto (20/10/2026) — contar com exatidão todos os livros da casa; plano em rodadas de coleta → marcação → treino → prova*

O autor definiu o gate em 20/10/2026: ler com precisão cirúrgica todos os
livros da casa dele; se não fizer isso, o app não serve. Mundo fechado (mesmos
livros e prateleiras), então treinar com fotos da casa é a alavanca principal.
A regra do que conta está em `mobile/models/regra-de-contagem.md` (livro, mangá
e HQ; a peça clara ao lado da luminária não é livro).

Plano combinado: inventário por prateleira → sessão "prova" que nunca entra no
treino → dedup por máscara → ~300 capturas variadas da casa + ~10% sem livro →
marcação no Roboflow com pré-rótulos do app → treino no Colab → medir na prova
e repetir. Gate: exato em todas as prateleiras em duas provas novas seguidas.

Modelo atual: YOLOv8n-seg (3,4 M parâmetros), dataset de ~1.000 fotos esticadas
para 640 no Roboflow. A releitura entrega recorte **sem esticar e com preto**,
que o modelo nunca viu: por isso o pacote manda o recorte encaixado num
quadrado de 2048 com preto (o Roboflow reduz a 640 sem distorcer — igual ao
`reread-square.jpg`, conferido por correlação ≥ 0,97) e a foto como está
(esticada pelo Roboflow = `photo-square.jpg`). Trocar para o `s` só depois,
comparando os dois `.pt` na prova aqui no Linux, sem build.

**Estado (22/10/2026):** spec 008 (`mobile/specs/008-coleta-treino`) escrita e
implementada na branch `mobile/008-coleta-treino`, sem commit e sem build —
treino/prova ao ligar, prateleiras e guia na Medição, modo rápido, e
`mobile/tools/coleta.py` (`pacote` para o Roboflow em COCO, `prova`). Achado
da pesquisa: o `crop.jpg` da 007 gravava em branco a cunha fora da foto, que a
releitura vê preta; o app passa a gravar preta e a ferramenta refaz a das
sessões antigas pela homografia. Faltam os portões no aparelho e a primeira
importação no Roboflow (fotos sem livros chegam como null?). Em 22/10 o autor
achou ruins os contornos do pacote (máscara do app, 160×160, vaza no topo dos
livros); o `pacote` passou a redesenhar cada contorno com SAM 2.1 pela caixa
(R58, ~7 s/imagem na CPU, `--sem-sam` para o antigo). Não marco à mão: sem
precisão de pixel. Com SAM continuou ruim para ele: decidiu mandar **só as
imagens** (`--so-imagens`, R59) e marcar com o "Find Objects with AI" (SAM 3,
texto "book") do Roboflow.

**23/10:** primeiras 4 sessões de treino (270 capturas, todas de dia, 12
prateleiras com 9/9 células; 0 de noite, 0 sem livros, nenhuma prova). Pacote
`--so-imagens` em `vizi-pacote-2026-10-23/` na raiz (359 imagens, gitignored).
A reconstrução da cunha pela homografia estava errada (70 recortes com livros
pintados de preto); agora só nas sessões sem tipo. Câmera caiu a ~30 fps em
parte do tempo (lado da câmera, não do app) — investigar.

**Primeiro retreino (23/10):** `best (1).pt` e `vizi-seg/best.mlpackage` na
raiz (sha dd0002261916, formato idêntico ao do app). Nas 27 leituras de 20/10
com gabarito: erro médio 4,0 → 3,1, exatas 7 → 6; melhora os Spy x Family
(35→21) mas piora prateleira densa (c0008 46→61, real 38), com cada livro em
duas caixas deslocadas e confiança caída (0,3–0,7 contra ~0,9). Suspeita:
rótulos inconsistentes do "Find Objects with AI". Recomendei não trocar o
modelo e auditar o dataset exportado do Roboflow.

**Auditoria do dataset v3 (23/10, R60):** 154 fotos antigas + 351 novas; o
Roboflow aumenta 10× e gira 90°. Rótulos contraditórios nas antigas e nas
novas (estojo + livros, grupo + livros, duplicatas, fragmentos) e 2.585
marcações só com caixa, que a Ultralytics lê como polígono de 2 pontos (lixo).
Criei `coleta.py limpar` → `dataset-limpo.zip` na raiz (caixas viram
retângulo, 4.812 removidas). Próximo: retreinar com o zip limpo e comparar.

**Retreino limpo (24/10, SageMaker, partindo do modelo do app — o `best.pt` de
14/09 em ~/Downloads é o do app, confirmado):** em `train-limpo/` na raiz.
Ganha nas leituras de 20/10 (exatas 6→9 de 27, erro 3,9→2,3) e nas 35 fotos
novas do teste (erro 6,8→3,0, confiança 0,77→0,83). Curva ainda subindo na
época 50. Troquei `mobile/models/vizi-seg.mlpackage` (sha 7ef4a5c02874) e
`assets/reference-expected.json`, sem commit; falta build e a prova.

**Retreino longo (03/12):** o autor pediu para treinar mais com o dataset-limpo
(as 351 do pacote já estão nele), partindo do `best-limpo.pt` (sha 66964d10cfca,
subido para `My Drive/vizi/best-limpo.pt`). Colab T4: 100 épocas, patience 20,
imgsz 640 → `My Drive/vizi/runs/vizi-seg-limpo-100`. Variação imgsz 800 no
SageMaker — cancelado: é o SageMaker Studio pago (Space `test`, ml.g4dn.2xlarge, idle shutdown de 1 ano); parei o Space em 03/12 a pedido, só Colab daqui em diante. `runs/vizi-seg-limpo` no Drive é um treino
de 23/10 interrompido na época 29 — não é o do app. Medição local (venv CPU,
script medir.py: regra de faixa/núcleo do app em .pt): best-limpo 11/27 exatas,
erro 2,04, teste 3,26; original 6/27, 3,74, 5,82.
O run de 100 épocas (AdamW 0,002 + aquecimento) parou na 21, melhor na 1 (máscara 0,645).
**Cuidado:** na Ultralytics 8.4.226 o próprio best-limpo dá máscara 0,639 / caixa 0,808 na validação
(o 0,688 de 24/10 era da 8.4.184) — comparar notas só na mesma versão. Ajuste fino em curso:
AdamW 0,0002, sem aquecimento, cos, 60 épocas → `runs/vizi-seg-limpo-fino` (época 1: 0,647/0,803). Trocar o modelo só com o sim do autor.

**Why:** o autor não tem experiência com ML ([[user-ml-experience]]) e precisa
de um caminho mensurável. Resultados das coletas: [[primeira-coleta-resultados]].

**How to apply:** o próximo trabalho meu é a spec da dedup por máscara na
contagem do app (perguntar antes, [[ask-before-specifying]]) e o roteiro do
Colab; medir cada rodada na prova, nunca em fotos que entraram no treino.

### primeira-coleta-resultados

*Coletas de 20/10/2026 (15 marcas + 12 capturas) — só conta a mais; remover duplicata pela máscara é a regra que vale nos dois caminhos; limiar 0,5 foi refutado pelas capturas*

Duas sessões na raiz do repo (gitignored): `vizi-coleta-2026-10-20T10-18-38`
(15 marcas do ao vivo) e `vizi-coleta-2026-10-20T10-41-44` (12 capturas,
todas respondidas). As mesmas prateleiras aparecem nas duas e os erros se
repetem nos mesmos lugares.

**Marcas:** 336 contra 298 reais; erros = duplicatas da mesma lombada
(máscaras ≥0,8 sobrepostas, IoU das caixas 0,64–0,70, logo abaixo do NMS 0,7)
e não-livros (veio de madeira até 0,80, dobradiça, vaso, estojo da Ferrante,
peça clara ao lado da luminária).

**Capturas:** a releitura mostrou 323 contra 253 reais (3/12 exatas, erro
médio 5,8); a leitura da foto deu 271. Quase metade do excesso vem de c0005 e
c0006 (Spy x Family): recorte quase quadrado, livros com ~530 px de altura no
quadrado da releitura (contra ~180 nas outras) e o modelo quebra cada livro
em pedaços de score baixo. Toque→pronto 690–831 ms.

**Simulação nas duas juntas (27 itens):** hoje 7/27, erro médio 4,0.
Remover a detecção cuja máscara está ≥80% dentro de uma mais forte (depois do
NMS, `Decode.swift`) → 12/27, 1,2; captura 261 contra 253. Limiar 0,5 sozinho
apaga livros reais na releitura (c0008 46→29, real 38) — a sugestão de 0,5 que
dei depois da 1ª sessão está refutada. Gabarito de c0002 (18) parece 1 abaixo:
contei 19 no recorte.

**Why:** é o primeiro número de verdade sobre o modelo e o pipeline.

**How to apply:** a mudança barata é a dedup por máscara (vale para ao vivo e
releitura, e a caixa suprimida nem conta nem aparece — coerente com a 006).
Não propor voltar a contar pela foto nem comparar leituras (o autor recusou;
ver [[releitura-ladrilhada]]). Para treino: closes com poucos livros enchendo
o quadro, fundos sem livro e a convenção para estojo/capa virada. Ver
[[user-ml-experience]].

### releitura-ladrilhada

*Releitura da faixa endireitada (spec 006, 25–27/09/2026): decisão do autor, estado da implementação e o que não reabrir*

**Decisão do autor, 27/09/2026.** A releitura roda por último no pipe de
captura, sobre o recorte endireitado **encaixado no quadrado de 640 com fundo
preto, exatamente como a tela mostra**, e só os dados dela contam (contagem,
caixas, máscaras, fileiras, divisões). A foto fica só para achar os livros,
endireitar e recortar. Respostas dele antes da spec: filtro das bordas ligado;
divisões recalculadas da releitura; "não existe caixa que conta mas não
aparece"; FR-004 da 004 revogado.

**Estado (27/09):** spec 006 escrita e implementada na branch
`mobile/006-releitura-recorte` (`mobile/specs/006-releitura-recorte`), sem
commit, **sem build** (não há Swift no Linux; o CI compila). Faltam os portões
no aparelho (T015–T017, T020, T023) e a T024. Uma leitura minha para o autor
confirmar: falha da releitura cai na leitura da foto (FR-012).

**Histórico (25–26/09), superado:** a análise dizia que a releitura em 640 não
ganha pixel por lombada numa prateleira que atravessa a foto, e propunha
ladrilhos ou entrada larga, medidos no Colab. O autor recusou esse caminho —
treino, export diferente, cinza 114, achatamento 0,75, comparação entre
leituras. Eu tinha entendido errado o pedido (propus validar por discordância)
e ele corrigiu.

**Why:** o autor quer que os dados da captura venham da imagem que a pessoa vê,
e prefere o simples a ganhar resolução.

**How to apply:** não trazer de volta pixels por lombada, ladrilhos, entrada
larga ou preenchimento diferente do preto sem o autor pedir contagem melhor.
Para o estado e os detalhes, ler a spec 006 (research R29–R35), não esta nota.

### ask-before-specifying

*Perguntar tudo antes de escrever uma spec do Spec Kit; não entregar spec com [NEEDS CLARIFICATION] esperando /speckit-clarify*

Ao rodar `/speckit-specify` neste projeto, fazer todas as perguntas cuja
resposta mudaria escopo, critérios de aceite ou requisitos **antes** de escrever
a spec. Não entregar spec com marcadores `[NEEDS CLARIFICATION]` contando com
`/speckit-clarify` depois.

**Why:** o usuário pediu explicitamente em 15/09/2026, depois que a spec do
marco 1 saiu com dois marcadores. `/speckit-clarify` como etapa planejada
institucionaliza entregar trabalho ambíguo e corrigir num segundo passe — custa
um ciclo inteiro por algo que uma pergunta resolveria antes.

**How to apply:** antes de escrever qualquer spec, levantar as ambiguidades e
perguntar em bloco (AskUserQuestion serve bem). Quando uma decisão depender de
um número que ainda não existe, não é caso de pergunta: registrar como
**decisão adiada** na própria spec, dizendo o que a destravará. O usuário aceita
adiar conscientemente; não aceita não ter perguntado.

Está também na constituição do projeto (v1.1.0, seção "Fluxo de
desenvolvimento"), em `mobile/.specify/memory/constitution.md`.

