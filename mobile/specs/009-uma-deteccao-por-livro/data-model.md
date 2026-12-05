# Data Model: Uma detecção por livro

Nada persiste no app. Os dados vivem uma inferência e, na coleta, vão para o
pacote.

## Cobertura (nativo, por inferência)

O que `MaskCover` devolve para cada instância que saiu do `Decode`.

| Campo | Tipo | Regra |
|---|---|---|
| `coveredBy` | índice da instância, ou nenhum | a de **maior fração** entre as de `score` maior com fração ≥ `coverThreshold`. Empate de fração: a de maior `score` |
| `coverage` | Float, 0…1 | `|A ∩ B| / |A|` com B = `coveredBy`; 0 quando nenhum |
| `area` | Int | pixels positivos da silhueta A em 160×160. 0 nunca é coberta |

**Validação**
- Só olha pares com `scoreB > scoreA`. Com empate de confiança, a ordem é a do
  NMS (`sorted` por confiança, depois índice), e uma das duas nunca é avaliada
  contra a outra: as duas não podem sair por causa uma da outra.
- Só olha pares cujas caixas se cruzam; o resto tem fração 0.
- 0 ou 1 instância: retorna tudo "nenhum", sem calcular silhueta.

**Transição.** Instância decodificada → coberta (sai de `RunResult.instances`,
fica no traço da coleta como `covered`) ou mantida (segue para faixa / bordas
como hoje).

## `coverThreshold` (política da sessão)

| Onde | Valor |
|---|---|
| TS, `DEFAULT_SESSION` | 0,8 |
| nativo, default do `@Field` | -1 (inválido de propósito) |
| validade | (0, 1]; fora disso `startSession` rejeita |
| quem lê | ao vivo, foto, releitura, traço da coleta — sempre o valor da sessão em curso |

## Detecção no traço da coleta

Campos novos e o significado completo: [contrato](./contracts/cover.md#detecção).

## Amostra de telemetria

`coverMs`, mediana na janela de 2 Hz: [contrato](./contracts/cover.md#telemetria).
