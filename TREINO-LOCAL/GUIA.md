# Guia — treinar o vizi-seg no notebook com Windows (RTX 3060)

Escrito em 04/12/2026 para o Claude que vai trabalhar neste computador e para o
autor do projeto. Antes de qualquer passo, leia
[CONHECIMENTO.md](CONHECIMENTO.md): ele explica o projeto, as decisões e o que
já foi medido. Este guia diz **como** treinar e medir. Aquele documento diz
**por que** e **o que não refazer**.

## 0. Regras de trabalho (do autor)

- **Pergunte tudo e não suponha nada.** Se algo não estiver claro, pergunte
  antes de agir. O autor prefere perguntas em bloco.
- **O autor não tem experiência com treino de modelos.** Explique em português
  simples. Defina termos como época, mAP, batch e taxa de aprendizado na
  primeira vez que aparecerem.
- **Nunca troque o modelo do app sem um "sim" explícito.** Mostre os números e
  espere a decisão.
- **Meça sempre com a mesma régua** (seção 5) e compare só números da mesma
  versão do Ultralytics (seção 2.4).
- **Não use o SageMaker Studio.** Ele é pago por hora na conta da AWS do autor.
  Ele foi desligado em 03/12 a pedido dele.
- **Nada de dados no git.** O `.gitignore` já ignora `vizi-coleta*`,
  `vizi-pacote*`, `/*.zip`, `*.pt`, `runs/` e `/train-*/`. Não force.
- A branch de trabalho é `mobile/008-coleta-treino`. Só faça commit se o autor
  pedir.

## 1. O que veio neste zip

```
vizi/
├── CLAUDE.md                  aponta para este guia
├── TREINO-LOCAL/
│   ├── GUIA.md                este arquivo
│   ├── CONHECIMENTO.md        memória do projeto + resumo da sessão de 03–04/12
│   ├── treinar.py             validar / treinar / retomar / adotar
│   ├── medir.py               a régua: 27 leituras + 50 fotos de teste
│   └── requirements.txt       ultralytics fixada na versão do Colab
├── mobile/                    o app (React Native + Expo + módulo nativo Swift)
│   ├── models/vizi-seg.mlpackage      o modelo que o app usa hoje (Core ML)
│   ├── models/vizi-seg.shapes.md      o contrato de entrada e saída do modelo
│   ├── models/regra-de-contagem.md    o que é livro (vale para marcar e contar)
│   ├── tools/coleta.py                pacote / limpar / prova (spec 008)
│   └── specs/                         todas as specs (001–008), com research
├── web/                       protótipo encerrado (referência)
├── .git/                      histórico completo
│
├── dataset-limpo.zip          O DATASET DE TREINO (Roboflow seg-book v3, limpo)
├── train-limpo/
│   ├── best-limpo.pt          O MODELO DO APP HOJE, sha256 66964d10cfca…
│   ├── results.csv            o treino que o gerou (50 épocas)
│   ├── reference-expected-limpo.json
│   └── vizi-seg-limpo.zip     o mesmo modelo exportado para Core ML
├── vizi-coleta-2026-10-20T10-18-38/   15 marcas com gabarito  ┐ a régua
├── vizi-coleta-2026-10-20T10-41-44/   12 capturas com gabarito ┘ (seção 5)
├── vizi-coleta-2026-10-23T*/          4 sessões de treino brutas (270 capturas)
├── vizi-pacote-2026-10-23/            351 imagens já DENTRO do dataset-limpo
├── vizi-seg/best.mlpackage            1º retreino (23/10), descartado
├── best (1).pt                        o mesmo 1º retreino, em .pt (descartado)
├── dataset.zip                        dataset v3 ANTES da limpeza (não usar)
└── temp.json                          arquivo solto antigo, sem uso conhecido
```

O que ficou de fora: `node_modules` (`npm install` refaz), `web/dist` (sai do
build), `__pycache__`, `.expo` e `AltServerData/`, que tem a chave privada do
certificado Apple e não deve sair do Linux.

**O que não veio e está no Google Drive do autor** (`My Drive/vizi/`):

- `runs/vizi-seg-limpo-fino/weights/best.pt` e `last.pt`: um ajuste fino
  (receita da seção 6) que rodou 27 de 60 épocas no Colab e caiu quando o tempo
  gratuito acabou. A melhor nota de máscara foi 0,663, na época 5. **Ainda não
  foi medido na régua.** Peça ao autor para baixar os dois arquivos.
- `runs/vizi-seg-limpo-100/`: o treino de 03/12 com taxa alta, que parou na
  época 21. Nada a aproveitar.
- `runs/vizi-seg-limpo/`: o treino de 23/10 interrompido na época 29, que depois
  continuou no SageMaker e virou o `best-limpo.pt`.

## 2. Preparar o computador (uma vez)

Hardware conferido: i7-11800H, 16 GB de RAM, **RTX 3060 Laptop com 6 GB**,
cerca de 96 GB livres. Isso basta para o YOLOv8n-seg em 640 px.

### 2.1 Driver e GPU

No PowerShell:

```powershell
nvidia-smi
```

Ele precisa listar a RTX 3060 e uma "CUDA Version". Se o comando não existir,
o autor instala o driver mais recente em nvidia.com (GeForce Game Ready ou
Studio) e reinicia.

### 2.2 Python

Use Python **3.12, 64 bits**. O PyTorch com CUDA no Windows é mais garantido
nessa versão.

```powershell
winget install -e --id Python.Python.3.12
py -3.12 --version
```

### 2.3 Ambiente isolado, fora da pasta do projeto

```powershell
py -3.12 -m venv $env:USERPROFILE\vizi-venv
& $env:USERPROFILE\vizi-venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Se o PowerShell bloquear o `Activate.ps1`, rode uma vez
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Isso é uma mudança de
configuração do sistema, então peça ao autor antes.

### 2.4 PyTorch com CUDA, depois o Ultralytics

Pegue o comando exato em https://pytorch.org/get-started/locally/, com Stable,
Windows, Pip, Python e uma versão de CUDA que o `nvidia-smi` aceite. O comando
tem esta forma:

```powershell
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
```

Depois:

```powershell
pip install -r TREINO-LOCAL\requirements.txt
python -c "import torch, ultralytics; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0), ultralytics.__version__)"
```

O resultado esperado é `True` e `NVIDIA GeForce RTX 3060 Laptop GPU`. Se vier
`False`, o PyTorch instalado é o de CPU: desinstale (`pip uninstall torch
torchvision`) e instale de novo pelo índice com CUDA.

**Por que a versão do Ultralytics é fixa (8.4.226):** a nota (mAP) muda de uma
versão para outra. O mesmo `best-limpo.pt` dava 0,688 de máscara na 8.4.184 e
dá 0,639 na 8.4.226. Comparar notas de versões diferentes engana. Em 03/12 isso
levou a uma conclusão errada. Se precisar mudar de versão, meça de novo a linha
de base (seção 4).

### 2.5 Para o treino não cair

- Notebook **na tomada**, perfil de energia "Melhor desempenho", e "Suspender"
  em **Nunca** enquanto estiver na tomada. Peça ao autor para configurar.
- A tampa aberta, ou "fechar a tampa → não fazer nada", e boa ventilação.
- Cada época leva uns 4 minutos no T4 do Colab. Na 3060, espere algo entre 2 e
  4 minutos. Anote o tempo real da primeira época e passe ao autor a previsão
  do total.

## 3. Preparar os dados

Na raiz do projeto (a pasta `vizi` extraída):

```powershell
mkdir treino
Expand-Archive dataset-limpo.zip -DestinationPath treino\dataset-limpo
dir treino\dataset-limpo       # data.yaml, train\, valid\, test\
```

O dataset tem 3.540 imagens de treino (o Roboflow já aplicou aumento de dados),
101 de validação e 50 de teste, com uma classe só (`book`). O `data.yaml`
aponta para `../train/images`. Na Ultralytics isso funciona com este layout, e
foi o mesmo no Colab.

`treino/` não está no `.gitignore`. Não faça commit dele. Se o autor quiser,
acrescente `/treino/` ao `.gitignore`, mas pergunte antes.

## 4. Linha de base: conferir a instalação

Antes de treinar, confirme que a máquina reproduz os números conhecidos.

```powershell
python TREINO-LOCAL\treinar.py validar --modelo train-limpo\best-limpo.pt
```

Esperado na 8.4.226: **caixa ≈ 0,808 e máscara ≈ 0,639**. Pode variar algumas
milésimas entre GPU e CPU. Se o resultado ficar muito diferente, pare e
investigue a versão e o dataset antes de seguir.

## 5. A régua: medir um modelo

A nota de validação usa só 101 fotos e não é o que importa para o app. **A
medida que decide** é a contagem do app nas 27 leituras de 20/10, que têm
gabarito contado à mão pelo autor. A medida de apoio é o erro de contagem nas
50 fotos de teste.

```powershell
python TREINO-LOCAL\medir.py --raiz . --teste treino\dataset-limpo\test train-limpo\best-limpo.pt OUTRO.pt
```

Números de referência, medidos em 03/12 em CPU, na 8.4.226:

| Modelo | Leituras exatas (de 27) | Erro médio nas leituras | Erro médio no teste (50) |
|---|---|---|---|
| `best-limpo.pt` (o do app) | **11** | **2,04** | **3,26** |
| `best.pt` de 14/09 (o original) | 6 | 3,74 | 5,82 |

Por item, o `best-limpo.pt` dá (contado/real):
m0001 22/22 · m0002 22/22 · m0003 51/51 · m0004 3/2 · m0005 15/3 ·
m0006 28/26 · m0007 33/27 · m0008 11/11 · m0009 11/10 · m0010 12/11 ·
m0011 27/27 · m0012 40/38 · m0013 24/23 · m0014 16/16 · m0015 9/9 ·
c0001 22/22 · c0002 20/18 · c0003 36/35 · c0004 23/23 · c0005 19/16 ·
c0006 18/16 · c0007 29/26 · c0008 53/38 · c0009 27/27 · c0010 11/11 ·
c0011 12/11 · c0012 12/10

Se a linha do `best-limpo.pt` medida aqui não bater, a régua não está igual.
Não compare nada até descobrir por quê.

Como o `medir.py` conta: ele imita a regra do app. Nas marcas usa score ≥ 0,30
e a caixa dentro da faixa. Nas capturas usa a releitura, score ≥ 0,25 e a caixa
dentro do núcleo. O NMS é 0,7. Ele roda o `.pt` em PyTorch, e o app roda o Core
ML em fp16, então os números não são idênticos aos do aparelho. Servem para
**comparar modelos entre si**. O gabarito de c0002 (18) pode estar 1 abaixo do
real: o autor contou 19 no recorte.

## 6. Treinar: ajuste fino a partir do modelo do app

### O que aprendemos em 03/12

- Recomeçar um treino a partir de um modelo pronto com a taxa de aprendizado
  automática (AdamW 0,002) e 3 épocas de aquecimento **piora** o começo. Esse
  treino parou na época 21 sem superar a época 1.
- A receita abaixo (AdamW 0,0002, sem aquecimento, queda em cosseno) não piora,
  e a nota de máscara subiu de 0,639 para 0,663 na validação em poucas épocas.
  Isso ainda não foi confirmado na régua da seção 5.
- **Treinar mais com os mesmos dados muda pouco.** Se a régua não melhorar,
  pare de gastar horas de treino e vá para a seção 9.

### Passo 0 (recomendado): medir o ajuste fino que já existe

Se o autor baixou do Drive `runs/vizi-seg-limpo-fino/weights/best.pt`:

```powershell
python TREINO-LOCAL\medir.py --raiz . --teste treino\dataset-limpo\test train-limpo\best-limpo.pt C:\caminho\do\best.pt
```

Mostre os números ao autor. Só então pergunte se vale continuar treinando.

### Continuar o ajuste fino do Colab (época 28 em diante)

Se o autor baixou também o `last.pt` daquele treino:

```powershell
python TREINO-LOCAL\treinar.py adotar --pesos C:\caminho\do\last.pt --nome vizi-seg-limpo-fino
python TREINO-LOCAL\treinar.py retomar --nome vizi-seg-limpo-fino
```

O `adotar` troca dentro do arquivo os caminhos do Colab pelos desta máquina,
como foi feito no SageMaker em 24/10. Se ele disser época −1, aquele `last.pt`
não tem mais o otimizador e não dá para retomar: use o treino novo abaixo.

**Atenção ao batch:** o treino do Colab usou `batch=16` (5,3 GB). O `adotar`
grava `batch=8`, que cabe com folga em 6 GB, mas isso muda um pouco a dinâmica
do treino. Avise o autor.

### Treino novo com a mesma receita

```powershell
python TREINO-LOCAL\treinar.py treinar --nome vizi-seg-fino-local
```

Os padrões são: partir de `train-limpo\best-limpo.pt`, 60 épocas, parar depois
de 30 épocas sem melhora, AdamW com lr0 0,0002, lrf 0,1, queda em cosseno, sem
aquecimento, imgsz 640, batch 8, cache em disco e 4 workers. Os resultados vão
para `treino\runs\<nome>\`: `weights\best.pt`, `weights\last.pt` (salvo a cada
época) e `results.csv`.

- **Faltou memória de vídeo (`CUDA out of memory`)?** Use `--batch 6`, ou
  `--batch -1` para o Ultralytics escolher sozinho.
- **O treino caiu no meio?** `python TREINO-LOCAL\treinar.py retomar --nome
  vizi-seg-fino-local`.
- **Travou ao carregar os dados (problema conhecido do Windows)?** Use
  `--workers 0` (fica mais lento) ou `--workers 2`.
- **`imgsz` fica em 640, sempre.** O app entrega ao modelo um quadrado de 640.
  Treinar em 800 só faria sentido mudando o pipeline do app, e isso não está em
  discussão.

### Como ler o progresso

Em cada época aparecem as perdas de treino e uma linha `all 101 2399 …`. Os
números que importam são os dois **mAP50-95**, o de caixa (Box) e o de máscara
(Mask). Mais alto é melhor. Use o `results.csv` para mostrar a curva ao autor.

## 7. Decidir

1. Meça o `best.pt` novo e o `best-limpo.pt` juntos, com o `medir.py`.
2. Para ser candidato, o modelo novo precisa ter **mais leituras exatas e menor
   erro médio** nas 27 leituras, **sem piorar o teste**. Olhe item por item,
   principalmente c0008 (a prateleira densa: 53 contra 38 reais) e m0005
   (15 contra 3).
3. Mostre a tabela ao autor e **espere o "sim"** para trocar o modelo do app.

## 8. Levar o modelo para o app (só depois do "sim")

**O Core ML não exporta direito no Windows.** O `coremltools` só tem suporte
oficial no macOS e no Linux. Faça a exportação no Linux do autor ou num Colab:

```python
from ultralytics import YOLO
YOLO("best.pt").export(format="coreml", imgsz=640, half=True, nms=False)
```

Em seguida:

1. Substitua `mobile/models/vizi-seg.mlpackage` pelo `best.mlpackage` gerado,
   com o mesmo nome do arquivo de hoje.
2. Confira as formas com `mobile/models/vizi-seg.shapes.md`: entrada 640×640,
   saída `[1, 37, 8400]` e protótipos `[1, 32, 160, 160]`. Os nomes `var_*`
   mudam a cada export, e o app resolve as saídas pela forma.
3. Gere de novo `mobile/assets/reference-expected.json` com o modelo novo:

   ```python
   import json
   from ultralytics import YOLO
   r = YOLO("best.pt").predict("mobile/assets/reference.jpg", imgsz=640, conf=0.25)[0]
   json.dump({"classes": r.boxes.cls.tolist(), "confidences": r.boxes.conf.tolist(),
              "boxes_xyxy": r.boxes.xyxy.tolist()}, open("mobile/assets/reference-expected.json", "w"), indent=2)
   ```

4. O build do iOS sai do GitHub Actions. A medição de verdade é a **prova** no
   aparelho (spec 008, `tools/coleta.py prova`), com sessões que nunca entraram
   no treino.

## 9. Se o treino não melhorar a régua

O limite são os dados, não o treino. Pela memória do projeto, o próximo passo
é coletar, e não treinar de novo:

- **Prateleiras densas** e **closes com poucos livros ocupando o quadro.** O
  modelo quebra livros grandes em pedaços (Spy x Family, c0005 e c0006).
- **Fotos de noite:** hoje são 0. **Fotos sem livro:** cerca de 10% do total,
  hoje 0. Ajudam contra madeira, vaso, dobradiça e a peça clara ao lado da
  luminária.
- Uma **sessão de prova** gravada no app, para medir sem contaminar.
- Marcação seguindo a `regra-de-contagem.md`, e depois
  `coleta.py limpar` antes de treinar.
- A **remoção de duplicatas pela máscara** na contagem do app (descartar a
  detecção cuja máscara fica ≥ 80% dentro de uma mais forte) levou as leituras
  de 7 para 12 exatas de 27 numa simulação. É uma mudança de código, não de
  treino, e precisa de spec (perguntar antes, `/speckit-specify`).

Proponha ao autor, não decida por ele.
