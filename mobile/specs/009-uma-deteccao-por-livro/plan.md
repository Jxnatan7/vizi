# Implementation Plan: Uma detecção por livro

**Branch**: `mobile/009-uma-deteccao-por-livro` | **Date**: 2026-12-04 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/009-uma-deteccao-por-livro/spec.md`

## Summary

Depois do NMS por caixa, uma segunda supressão, por silhueta: sai a detecção
cuja silhueta está pelo menos 80% dentro da silhueta de outra mais confiante.

O lugar certo já existe. Toda leitura do app — ao vivo, foto, releitura,
benchmark — passa pelo `InferenceEngine.run(on:)`. Aplicada ali, a regra chega a
tudo que vem depois sem mudar nenhum consumidor. A faixa, as bordas, a
geometria, o desenho e a contagem só recebem quem ficou (R61).

A única outra porta é a coleta, que decodifica o tensor cru de novo a 0,05. Ali
a mesma função marca as cobertas em vez de tirá-las. Como só uma detecção mais
confiante cobre, a lista gravada, filtrada, continua igual à do app (R61).

A regra foi medida antes de existir, de dois jeitos (R63):
- **com o modelo do app**, simulado no computador: 11 → 16 leituras exatas;
- **com o que o próprio iPhone gravou em 20/10** (modelo de 14/09): 7 → 10.

## Technical Context

**Language/Version**: Swift 5.9+ no nativo; TypeScript 6 na política; Python 3.12
nas ferramentas de medição.

**Primary Dependencies**: Core ML, já no projeto. (O `cblas_sgemm` do Accelerate ficou de reserva: a silhueta é calculada só dentro de cada caixa — R62.)
**Nenhuma dependência nova.**

**Storage**: nenhum no app. A coleta ganha campos na detecção e um limiar no
item, sem mudar a versão do formato (R64).

**Testing**: régua no computador (`TREINO-LOCAL/medir.py --cobertura`), repasse
das coletas (`mobile/tools/recontar.py`) e o aparelho em Release, pelo
[quickstart](./quickstart.md). Não há teste de Swift no projeto, nem Mac (R65).

**Target Platform**: iOS, iPhone 14 Plus, iOS 26.5.

**Project Type**: app móvel — Expo com módulo nativo local.

**Performance Goals**: a regra abaixo de 1 ms por inferência, e os 60 fps do
marco 3 intactos (SC-005, R62).

**Constraints**: nenhuma silhueta atravessa (princípio II); limiar em TS
(princípio IV); a regra roda na fila da câmera, nunca no desenho (princípio I).

**Scale/Scope**:
- ~180 linhas de Swift: um arquivo novo, cinco tocados;
- ~15 de TypeScript;
- ~120 de Python: uma opção na régua e um script novo;
- o formato da coleta atualizado.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Princípio | Aplicabilidade | Veredito |
|-----------|----------------|----------|
| **I. O desenho nunca espera a inferência** | A regra roda dentro do `run`, na fila da câmera, antes de publicar. O `CADisplayLink` continua lendo o último resultado publicado. O `MaskCompose` não é tocado e não divide buffer com a regra (R62). | ✅ |
| **II. Dado grande não cruza a fronteira** | Silhuetas e protótipos nascem e morrem no nativo. Atravessam um número de ida (`coverThreshold`) e um de volta (`coverMs`). | ✅ |
| **III. Zero re-render de React no caminho quente** | Nada novo no React. A contagem ao vivo continua indo pelo `BandRenderer`, no nativo. | ✅ |
| **IV. Substrato nativo, política em JavaScript** | `coverThreshold` vem em `SessionOptions`; o nativo não tem valor próprio (default inválido, sessão recusada) (R63). | ✅ |
| **V. Portão mensurável** | SC-001 a SC-006 são numéricos e têm um procedimento cada no quickstart. | ✅ |

**Nenhuma violação.** Revisto depois da fase 1, no fim de
[research.md](./research.md#r66--o-que-não-muda).

**A restrição do modelo continua intacta.** O mesmo `.mlpackage`, a mesma
entrada 640×640, os mesmos protótipos 160×160. Nada muda no export, e o modelo do
app continua o `best-limpo` (FR-010).

## Project Structure

### Documentation (this feature)

```text
specs/009-uma-deteccao-por-livro/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # R61–R66
├── data-model.md
├── quickstart.md
├── contracts/
│   └── cover.md         # SessionOptions, telemetria e o formato da coleta
├── checklists/
│   └── requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code

```text
mobile/modules/vizi-vision/ios/
├── MaskCover.swift          # novo — silhuetas em 160×160 (só dentro de cada caixa), frações
│                            #        entre pares que se cruzam, quem cobre quem
├── InferenceEngine.swift    # run(on:) recebe coverThreshold, chama MaskCover
│                            # depois do Decode, tira as cobertas; coverMs no
│                            # RunResult
├── SessionCoordinator.swift # guarda coverThreshold; repassa ao run; coverMs na
│                            # amostra de telemetria
├── CollectionTrace.swift    # decode a 0,05 marca covered/coveredBy/coverage;
│                            # counted e shown excluem as cobertas; cover nos
│                            # thresholds
└── ViziVisionModule.swift   # SessionOptions.coverThreshold e BenchmarkOptions,
                             # validação no startSession; foto e releitura
                             # passam o valor da sessão

mobile/modules/vizi-vision/src/
└── ViziVision.types.ts      # coverThreshold em SessionOptions e
                             # BenchmarkOptions; coverMs na telemetria

mobile/src/
├── camera/useSession.ts     # DEFAULT_SESSION.coverThreshold = 0.8
└── bench/runBenchmark.ts    # o mesmo campo no benchmark

mobile/specs/008-coleta-treino/contracts/
└── zip-format.md            # o FORMAT.md da coleta: campos, contagem, versões

mobile/tools/
└── recontar.py              # novo — refaz a contagem de um pacote pelo FORMAT

TREINO-LOCAL/
└── medir.py                 # --cobertura L, desligado por padrão
```

**Structure Decision**: a regra fica num arquivo próprio, como a regra das
bordas ficou no `Reread.swift` da 006. Ela entra no único ponto por onde toda
leitura passa e na única porta que decodifica por fora (a coleta). Nenhum
consumidor — faixa, bordas, `ShelfGeometry`, overlay, `MaskCompose` — precisa
saber que ela existe.

## Quatro decisões técnicas que o plano fixa

**A função marca, quem chama decide.** `MaskCover` devolve quem cobriu cada
instância e quanto. O `run` tira as cobertas; a coleta as grava como cobertas.
Uma regra só, duas consequências, e nenhuma chance de as duas divergirem (R61).

**A silhueta é a que o app desenha.** Mesmo produto de coeficientes por
protótipos, mesmo recorte à caixa, mesmo limite no zero, em 160×160. É também a
fórmula que o formato da coleta publica. Por isso a régua fora do aparelho refaz
a decisão do app exatamente (R62).

**Conta duplicada, não buffer compartilhado.** A regra faz a sua própria conta na
fila da câmera, em vez de reaproveitar o do `MaskCompose`, que roda no thread do
desenho e só para os membros da faixa. Custa menos de 1 ms e mantém o desenho
sem trava (R62).

**0,8 de partida, gravado em cada item.** É o único limiar medido que não piora
nenhuma leitura com o modelo do app. O 0,6 tira mais erro e fica como candidato
para as coletas novas, que vão dizer se vale a troca (R63).

## Complexity Tracking

> Sem violações da constituição. Nada a justificar.
