# Contrato: a regra de cobertura

O que muda nas fronteiras: as opções da sessão (TS → nativo), a telemetria
(nativo → TS) e o formato da coleta. Nada mais atravessa.

## `SessionOptions` (`modules/vizi-vision/src/ViziVision.types.ts`)

```ts
export type SessionOptions = {
  confidenceThreshold: number;
  iouThreshold: number;
  /** Fração da silhueta de uma detecção que, dentro da silhueta de outra mais
   *  confiante, a tira da leitura. (0, 1]. 1 desliga na prática. Spec 009. */
  coverThreshold: number;
  band: BandPolicy;
  // … o resto como está
};
```

- Valor de partida em `DEFAULT_SESSION` (`src/camera/useSession.ts`): **0,8**
  (R63).
- Nativo: `@Field var coverThreshold: Double = -1` em `SessionOptions`
  (`ViziVisionModule.swift`). Fora de (0, 1], `startSession` rejeita com
  `coverThreshold inválido: <valor>`.
- O `SessionCoordinator` guarda o valor, como o `iouThreshold`. A foto e a
  releitura leem o da sessão em curso.
- `BenchmarkOptions` ganha o mesmo campo, para o benchmark medir com e sem a
  regra.

## Telemetria

A amostra de 2 Hz ganha um campo:

| Campo | Significado |
|---|---|
| `coverMs` | mediana do tempo da regra por inferência, em ms, na janela da amostra |

O `decodeMs` continua medindo só o `Decode`. O `e2eMs` passa a incluir a regra,
porque ela fica entre a inferência e a publicação.

## Coleta — mudanças no [formato](../../008-coleta-treino/contracts/zip-format.md)

Continua `format: 1`. Pacote sem `thresholds.cover` é de antes da regra: lá
ninguém está coberto.

### `thresholds`

```json
{ "confidence": 0.25, "appearance": 0.3, "recorded": 0.05, "iou": 0.7, "cover": 0.8 }
```

### Detecção

```json
{ "anchor": 7211, "score": 0.38, "box": [361.2, 233.0, 21.4, 176.0],
  "coef": ["… 32 números"],
  "exists": true, "covered": true, "coveredBy": 3086, "coverage": 0.91,
  "inCore": true, "counted": false }
```

| Campo | Significado |
|---|---|
| `covered` | `exists`, e pelo menos `thresholds.cover` da sua silhueta está dentro da silhueta de outra detecção `exists` de `score` maior |
| `coveredBy` | só com `covered`: a âncora de quem cobre mais. Quem cobre pode estar coberto também |
| `coverage` | só com `covered`: a fração coberta por `coveredBy`, de 0 a 1 |

A silhueta é a da seção "Máscaras", sem mudança: `coef · protos` em 160×160,
recortada à caixa dividida por 4 (`floor` no início, `ceil` no fim), positiva
onde o logit passa de zero. A fração é `|A ∩ B| / |A|`, com A a silhueta de
quem pode sair. Uma silhueta vazia nunca é coberta.

Mudam de significado, para incluir a regra:

| Campo | Antes | Agora |
|---|---|---|
| `shown` | `exists ∧ inBand ∧ score ≥ appearance` | `exists ∧ ¬covered ∧ inBand ∧ score ≥ appearance` |
| `counted` | entrou na contagem | o mesmo; agora nunca é `true` com `covered` |

### Refazer a contagem

| Leitura | Conta quem | Tem de dar |
|---|---|---|
| quadro da marca | `exists ∧ ¬covered ∧ inBand` | `frameCount` |
| foto | `exists ∧ ¬covered ∧ inBand` | `result.count`, quando `countSource` é `photo` |
| releitura | `exists ∧ ¬covered ∧ inCore` | `result.count`, quando `countSource` é `reread` |

Uma checagem séria refaz `covered` a partir de `coef`, `box`, dos protótipos e
de `thresholds.cover`, em vez de confiar na marca. Com `cover` diferente, ela
diz quanto a contagem teria dado com outro limiar.

### Versões

Linha nova na tabela:

| Spec | O que mudou, ainda na versão 1 |
|---|---|
| 009 | `thresholds.cover`; `covered`, `coveredBy` e `coverage` na detecção; `shown` e `counted` excluem as cobertas |
