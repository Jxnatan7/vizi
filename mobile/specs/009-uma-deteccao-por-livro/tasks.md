---
description: "Task list for Uma detecção por livro"
---

# Tasks: Uma detecção por livro

**Input**: Design documents from `/specs/009-uma-deteccao-por-livro/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/cover.md](./contracts/cover.md), [quickstart.md](./quickstart.md)

**Tests**: sem suíte automatizada, como nos marcos anteriores. A regra é medida
antes do build, no computador (régua e repasse das coletas), e depois no
aparelho, **em Release**, pelo [quickstart](./quickstart.md).

**Organization**: por história. A régua com a regra vem primeiro (fase 1): ela
é o portão de entrada, e não precisa de Swift. As peças nativas nascem sem mudar
a contagem (fase 2). A US1 liga a regra no app; a US2 grava o que ela tirou.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: pode ser feita em paralelo — arquivo diferente, sem dependência pendente
- **[Story]**: a história da spec (US1, US2)
- 🚦: portão — verificação que decide se a fase vale

## Path Conventions

Caminhos relativos a `mobile/`, exceto `TREINO-LOCAL/` e `treino/`, que ficam na
raiz do projeto (`../`).

---

## Phase 1: Setup — a régua antes do código

**Purpose**: fixar os números que o app vai ter de repetir, com o modelo do app
e sem aparelho.

- [X] T001 [P] Em `../TREINO-LOCAL/medir.py`, a opção `--cobertura L` (padrão: desligada). Ligada, depois do filtro de confiança e **antes** da faixa e das bordas, tira toda detecção cuja silhueta tem fração ≥ L dentro da silhueta de outra de `score` maior. A silhueta é a do app: coeficientes × protótipos em 160×160, recortada à caixa dividida por 4 (`floor` no início, `ceil` no fim), positiva onde o logit passa de zero (R62). Use os protótipos e coeficientes que a Ultralytics devolve, não a máscara ampliada. "Uma silhueta vazia nunca é coberta" (contrato). Sem a opção, a saída fica idêntica à de hoje
- [X] T002 [P] Criar `tools/recontar.py`: recebe uma pasta de coleta (`vizi-coleta-*`) e, opcionalmente, `--cobertura L`. Para cada item com `truth.json`, refaz:
  - a silhueta pela seção "Máscaras" do `zip-format.md`;
  - `inBand` e `inCore` a partir de `box`, `band` e `reread.core`;
  - `covered` com `thresholds.cover` (ou com o `L` pedido).

  Depois conta pela tabela "Refazer a contagem" do [contrato](./contracts/cover.md#refazer-a-contagem) e compara com o que a tela mostrou: `frameCount` na marca, `result.count` na captura. Sem `--cobertura` e sem `thresholds.cover` no item, ninguém está coberto. Imprime, por item, `refeito / mostrado / verdade`, e no fim exatas e erro médio contra `truth.json`. Rode com `python -I`, porque lê dados de fora (R65)
- [X] T003 🚦 Rodar o passo 1 do [quickstart](./quickstart.md):
  - sem a opção, a régua repete 11/27, 2,04 e 3,26;
  - com `--cobertura 0.8`, dá ≥ 16/27, erro ≤ 1,10, teste ≤ 2,35, e nenhum item piora (SC-001 a SC-004).

  Gravar a saída em `specs/009-uma-deteccao-por-livro/medicoes/regua-cobertura.txt`. **Se não passar, parar aqui.**
- [X] T004 🚦 Rodar o passo 2 do quickstart, antes do build, sobre as duas coletas de 20/10:
  - sem a opção, cada item refeito bate com o mostrado;
  - com `--cobertura 0.8`, dá 10/27 e erro 1,59 (o 1,78 do R63 contava, nas marcas, também as abaixo do limiar de aparência).

  Gravar em `medicoes/recontar-20-10.txt`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: a função da regra e a política, sem mudar nenhuma contagem.

**⚠️ CRITICAL**: as duas histórias dependem destas peças.

- [X] T005 [P] Em `modules/vizi-vision/src/ViziVision.types.ts`:
  - `coverThreshold: number` em `SessionOptions` e em `BenchmarkOptions`, com o comentário do contrato ("Fração da silhueta… (0, 1]. 1 desliga na prática. Spec 009.");
  - `coverMs` no tipo da amostra de telemetria.
- [X] T006 [P] Em `src/camera/useSession.ts`, `coverThreshold: 0.8` em `DEFAULT_SESSION`, comentado com o que decide e com a referência ao R63. Em `src/bench/runBenchmark.ts`, o mesmo campo nas opções do benchmark
- [X] T007 [P] Criar `modules/vizi-vision/ios/MaskCover.swift` com uma função que **não filtra**. Entrada: instâncias (com `coefficients`), protótipos `[1, 32, 160, 160]`, lado da entrada (640) e limiar. Saída: para cada instância, `coveredBy` (índice ou nenhum) e `coverage` (data-model, "Cobertura"). Regras do data-model, ao pé da letra:
  - "Só olha pares com `scoreB > scoreA`";
  - "Só olha pares cujas caixas se cruzam";
  - "0 ou 1 instância: retorna tudo 'nenhum', sem calcular silhueta";
  - `area` 0 "nunca é coberta";
  - `coveredBy` é "a de **maior fração** entre as de `score` maior com fração ≥ `coverThreshold`. Empate de fração: a de maior `score`".

  Implementação (R62):
  - um `cblas_sgemm` `[N, 32] × [32, 25600]`, com o mesmo guarda de memória contígua do `MaskCompose` (sem passos regulares, devolve tudo "nenhum");
  - o recorte de cada silhueta à sua caixa a 160×160, como no `MaskCompose`;
  - a área de cada uma contada uma vez;
  - a interseção de cada par varrida só no cruzamento das duas caixas.

  Buffers reaproveitados entre chamadas, como no `MaskCompose`. Não tocar o `MaskCompose`
- [X] T008 Em `modules/vizi-vision/ios/InferenceEngine.swift`:
  - `run(on:confidenceThreshold:iouThreshold:)` e `runOnce` ganham `coverThreshold`;
  - depois do `Decode.instances` (hoje nas linhas 196-202), chamar o `MaskCover` e medir o tempo num `coverMs` novo no `RunResult`;
  - **por enquanto, não tirar ninguém**: guardar a cobertura no `RunResult`, para a fase 2 terminar sem mudar a contagem.

  O `decodeMs` continua medindo só o `Decode` (contrato, "Telemetria")
- [X] T009 Em `modules/vizi-vision/ios/SessionCoordinator.swift`:
  - `start(...)` recebe e guarda `coverThreshold`, ao lado do `iouThreshold` (linha ~89);
  - `process(_:)` passa o valor ao `engine.run`;
  - a amostra de 2 Hz (linhas ~240-256) ganha `coverMs`, a mediana da janela, como o `decodeMs`.
- [X] T010 Em `modules/vizi-vision/ios/ViziVisionModule.swift`:
  - `@Field var coverThreshold: Double = -1` em `SessionOptions` (perto da linha 109) e em `BenchmarkOptions` (perto da 17), "inválido de propósito";
  - `startSession` rejeita fora de (0, 1] com `coverThreshold inválido: <valor>`;
  - repassar ao `coordinator.start`;
  - a foto (`engine.run`, linha ~400), a releitura (linha ~1037) e o `runBenchmark` (linha ~239) passam o valor da sessão (`coordinator`) ou do benchmark.

**Checkpoint**: o CI compila. No aparelho, a contagem e o desenho ficam iguais aos da 008, e a telemetria mostra `coverMs`. Uma sessão com `coverThreshold: 0` não abre.

---

## Phase 3: User Story 1 - Cada livro conta uma vez (Priority: P1) 🎯 MVP

**Goal**: a duplicata sai antes da faixa e das bordas, e some do ao vivo, da foto, da releitura e do desenho de uma vez.

**Independent Test**: as 27 leituras de 20/10 pela régua com a regra (fase 1), e no aparelho uma prateleira com duplicata conhecida: uma máscara por livro, contagem junto.

- [X] T011 [US1] Em `modules/vizi-vision/ios/InferenceEngine.swift`, ligar a regra: `RunResult.instances` passa a ter só as instâncias sem `coveredBy`, na mesma ordem. Nenhum consumidor muda (R61). A faixa, `Reread.inside`, `ShelfGeometry`, `publish`, overlay e `MaskCompose` recebem a lista já sem as cobertas
- [X] T012 [US1] Conferir em `modules/vizi-vision/ios/ViziVisionModule.swift` e `modules/vizi-vision/ios/SessionCoordinator.swift` que nenhum caminho de leitura chama o `Decode` por fora do `run`, exceto o `CollectionTrace` (US2). Se aparecer outro, ele passa pelo `run` ou pelo `MaskCover`
- [ ] T013 [US1] 🚦 **Duplicata e vizinhos**, no aparelho, em Release, pelo quickstart, passo 3, itens 1 e 2:
  - a prateleira do c0008 mostra uma máscara por livro;
  - a contagem cai junto;
  - dois livros iguais encostados continuam contando 2.
- [ ] T014 [US1] 🚦 **SC-005**, quickstart passo 3, item 3: 1 minuto ao vivo com caixas e máscaras.
  - Critérios: frames processados = capturados, 60 fps, mediana de `coverMs` abaixo de 1 ms, `e2eMs` sem subir mais que `coverMs` contra o marco 3.
  - Gravar em `specs/009-uma-deteccao-por-livro/medicoes/`.
  - Se `coverMs` passar de 1 ms, medir antes de otimizar: N típico, pares que se cruzam e tempo do GEMM.
- [ ] T015 [US1] 🚦 Quickstart passo 3, item 4: `coverThreshold: 0` no TS, a sessão não abre e o erro diz o nome do campo. Voltar para 0,8

**Checkpoint**: o app conta cada livro uma vez, a 60 fps.

---

## Phase 4: User Story 2 - A coleta mostra o que a regra tirou (Priority: P2)

**Goal**: cada detecção coberta fica no pacote como coberta, com quem a cobriu, e a régua refaz a contagem do app a partir do pacote.

**Independent Test**: coletar uma prateleira com duplicata conhecida e rodar `tools/recontar.py` no pacote: cada item bate com o mostrado e cada `covered` refeito bate com o gravado.

- [ ] T016 [US2] Em `modules/vizi-vision/ios/CollectionTrace.swift`:
  - `CollectionTrace.decode` (linhas ~112-119), depois de decodificar a 0,05, chama o `MaskCover` com o `thresholds.cover` sobre as detecções `exists`;
  - nas três leituras (marca ~146-158, foto ~216-223, releitura ~234-242), cada detecção ganha `covered`;
  - `counted` vira `exists && !covered && inBand` (ou `inCore`); na marca, `shown` vira `exists && !covered && inBand && score >= appearance`;
  - `frameCount` conta `exists ∧ ¬covered ∧ inBand`.

  A junção continua pela âncora (R38)
- [ ] T017 [US2] Em `modules/vizi-vision/ios/CollectionTrace.swift`:
  - o helper `detection()` (linhas ~302-311) aceita, além das flags booleanas, `coveredBy` (a **âncora** de quem cobre, não o índice) e `coverage` (Float), escritos só quando `covered`;
  - `Thresholds` (17-28) e `common()` (284-289) ganham `cover`, preenchido em `currentThresholds()` (`ViziVisionModule.swift`, ~1207-1212) a partir do coordinator.
- [ ] T018 [P] [US2] Em `specs/008-coleta-treino/contracts/zip-format.md` (o `FORMAT.md` do pacote), aplicar as mudanças do [contrato](./contracts/cover.md#coleta--mudanças-no-formato):
  - `cover` nos `thresholds`;
  - `covered`, `coveredBy` e `coverage` na tabela da detecção;
  - os significados novos de `shown` e `counted`;
  - a tabela "Refazer a contagem" com `¬covered`;
  - a linha da 009 em "Versões".
- [ ] T019 [US2] 🚦 **SC-006**, quickstart passo 3, item 5, e passo 2 depois do build: uma coleta curta (5 marcas, 3 capturas, uma com duplicata).
  - `tools/recontar.py` no pacote: cada item refeito = mostrado, e cada `covered` refeito = gravado.
  - Com `--cobertura 0.6`, o script diz quanto teria dado com o candidato do R63.
  - Gravar em `medicoes/`.

**Checkpoint**: o pacote explica cada número da tela.

---

## Phase 5: Polish & Cross-Cutting Concerns

- [ ] T020 [P] Em `README.md` (mobile), a linha da 009 com o estado e o placar da régua (antes → depois). Na seção dos marcos, um parágrafo curto com a medição, no estilo dos outros
- [ ] T021 [P] Em `../TREINO-LOCAL/GUIA.md`, documentar `--cobertura` em `medir.py` e o `tools/recontar.py`, com os números de referência com e sem a regra
- [ ] T022 [P] Em `models/regra-de-contagem.md`, uma linha sob "Duas ideias" dizendo que a segunda ideia (um livro, um contorno) também é aplicada pelo app na contagem, desde a 009, com o limiar da sessão
- [ ] T023 Rodar `/speckit-analyze` e conferir que cada FR (001–010) e SC (001–006) tem tarefa e verificação

---

## Dependencies & Execution Order

### Phase Dependencies

- **Fase 1 (régua)**: sem dependência. **Portão de entrada**: se a T003 não passar, a regra não vai para o app.
- **Fase 2 (peças)**: depois da T003. A T005, a T006 e a T007 vêm antes da T008; a T008 vem antes da T009 e da T010.
- **US1 (fase 3)**: depois da fase 2.
- **US2 (fase 4)**: depois da fase 2. A T016 usa o `MaskCover` da T007 e não depende da T011. Os portões da T019 rodam melhor depois da US1, porque o pacote tem de bater com a tela já com a regra.
- **Polish (fase 5)**: depois dos portões das histórias.

### Within Each User Story

- US1: T011 → T012 → portões T013, T014, T015 (build Release no CI entre eles).
- US2: T016 → T017; T018 em paralelo; portão T019 por último.

### Parallel Opportunities

- T001 e T002: arquivos diferentes, os dois em Python.
- T005, T006 e T007: TS, TS e um arquivo Swift novo.
- T018 em paralelo com T016 e T017.
- T020, T021 e T022.

---

## Parallel Example: Phase 2

```text
Task: "T005 coverThreshold e coverMs em modules/vizi-vision/src/ViziVision.types.ts"
Task: "T006 DEFAULT_SESSION.coverThreshold = 0.8 em src/camera/useSession.ts e src/bench/runBenchmark.ts"
Task: "T007 MaskCover.swift em modules/vizi-vision/ios/"
```

## Parallel Example: User Story 2

```text
Task: "T016–T017 covered, coveredBy, coverage e thresholds.cover em CollectionTrace.swift"
Task: "T018 zip-format.md da 008"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Fase 1: a régua com a regra passa no portão (T003), sem uma linha de Swift.
2. Fase 2: as peças compilam e a contagem não muda.
3. Fase 3: liga a regra; portões no aparelho.
4. **Parar e validar**: com a US1 pronta, o app já conta cada livro uma vez. A US2 só melhora a medição.

### Incremental Delivery

1. Fase 1 → os números a bater estão gravados.
2. Fase 2 → build igual ao da 008, com `coverMs` na telemetria.
3. US1 → a contagem melhora no app (o MVP).
4. US2 → o pacote da coleta explica a contagem e permite revisar o limiar sem coletar de novo.

---

## Notes

- O modelo do app não muda (FR-010). Trocar o modelo é decisão do autor, com um "sim".
- Nada de commit sem o "sim" do autor, e nunca dados ou pesos no git.
- O build depende do CI (sem Mac). Cada portão no aparelho exige um build Release novo.
