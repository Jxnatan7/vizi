# Feature Specification: Uma detecção por livro

**Feature Branch**: `mobile/009-uma-deteccao-por-livro`

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "009 — Uma detecção por livro (remoção de duplicatas por máscara). O modelo às vezes produz duas detecções no mesmo livro e o NMS por caixa (IoU 0,7) não as remove, porque as caixas de lombadas finas e inclinadas se sobrepõem pouco em caixa e muito em máscara. Regra: depois do NMS, descartar a instância cuja máscara está ≥80% dentro da máscara de uma instância de score maior; antes da regra da faixa e da regra das bordas; igual no ao vivo, na captura, na releitura e no traço da coleta. Não troca o modelo. Limiar vem do TypeScript. Fora do escopo: retreino, falsos positivos em veio de madeira, caixas que pegam vários livros." Nas respostas antes desta spec (04/12/2026): livro cortado na borda da foto não conta; lombada muito fina conta como qualquer outra; prepare a spec.

> **Marco de produto, vindo da medição.** A régua do treino local
> (`TREINO-LOCAL/medir.py`) mostrou que o erro de contagem é todo para mais, e
> que a maior parte dele é o mesmo livro contado duas vezes. Quatro treinos
> novos não mudaram isso. Uma regra de contagem muda: com o modelo de hoje,
> **11 → 16** leituras exatas de 27.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Cada livro conta uma vez (Priority: P1)

A pessoa aponta para uma prateleira — ao vivo, ou captura. Quando o modelo vê o
mesmo livro duas vezes, com duas caixas e duas silhuetas quase iguais, só a
mais confiante fica: aparece uma caixa, uma máscara, e o livro conta 1. É a
segunda ideia da regra de contagem (`models/regra-de-contagem.md`): um livro
físico é uma contagem e um contorno.

**Why this priority**: é o pedido, e é quase todo o erro medido. Sem isto, a
contagem passa da verdadeira justamente nas prateleiras cheias de lombadas
finas, onde a pessoa menos consegue conferir de olho.

**Independent Test**: repassar as 27 leituras de 20/10, com o que o app gravou
delas, pela regra nova, e comparar com o gabarito de cada uma.

**Acceptance Scenarios**:

1. **Given** duas detecções no mesmo livro, uma com a silhueta 80% ou mais
   dentro da outra, mais confiante, **When** o app conta, **Then** só a mais
   confiante conta e aparece.
2. **Given** dois livros vizinhos encostados, cada um com a sua silhueta,
   **When** o app conta, **Then** os dois contam, mesmo com as caixas muito
   sobrepostas — a regra olha a silhueta, não a caixa.
3. **Given** uma lombada muito fina entre duas grossas, com a silhueta própria,
   **When** o app conta, **Then** ela conta 1, como as outras.
4. **Given** a mesma prateleira ao vivo e depois capturada, **When** o
   resultado aparece, **Then** as duas leituras aplicaram a mesma regra.

---

### User Story 2 - A coleta mostra o que a regra tirou (Priority: P2)

No modo coleta, cada detecção que a regra descartou fica gravada como
descartada, com quem a cobriu. Quem mede depois sabe por que o número caiu, e
pode repassar a régua com outro limiar sem coletar de novo.

**Why this priority**: o resultado já vale sem isto. Mas o limiar de 0,8 saiu
de 27 leituras, e vai ser revisto com coletas novas; sem o registro, cada
revisão precisaria de uma coleta nova.

**Independent Test**: coletar uma prateleira com duplicatas conhecidas e
conferir, no pacote exportado, que cada descartada aponta a detecção que a
cobriu.

**Acceptance Scenarios**:

1. **Given** uma leitura com uma duplicata, **When** a coleta grava o item,
   **Then** a duplicata aparece como não contada, com o motivo e a detecção que
   a cobriu.
2. **Given** um pacote exportado, **When** a régua roda sobre ele, **Then** ela
   reproduz a contagem que o app mostrou.

---

### Edge Cases

- **A mais confiante está fora da faixa.** A regra roda antes da faixa e das
  bordas, sobre todas as detecções. Uma duplicata dentro da faixa coberta por
  uma detecção fora dela sai do mesmo jeito: as duas são o mesmo livro, e o
  livro é contado ou não pela detecção que ficou.
- **Uma caixa grande que pega vários livros**, mais confiante que os livros de
  dentro. Cada livro de dentro tem a silhueta inteira dentro dela e sairia.
  Por isso a cobertura é medida pela silhueta de quem sai, e não por caixa —
  e a régua de 20/10 não piorou em nenhum item. Tratar a caixa que pega vários
  livros fica fora desta spec.
- **Silhueta vazia** (a máscara não passa de zero dentro da caixa). Não há o
  que comparar: a detecção não é descartada por esta regra.
- **Empate de confiança.** A ordem é a do NMS; nunca as duas saem.
- **Nenhuma duplicata.** A contagem fica igual à de hoje, detecção por detecção.
- **Livro cortado na borda da foto.** Não conta (regra de contagem, 04/12).
  Esta spec não muda isso: descartar caixas que encostam na borda foi testado e
  piorou a régua (15 de 27, apaga livros inteiros que só tocam a borda). O
  cortado continua sendo resolvido no enquadramento.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Depois da supressão por caixa, o app MUST descartar toda detecção
  cuja silhueta tenha pelo menos uma fração `L` da sua área dentro da silhueta
  de outra detecção de confiança maior.
- **FR-002**: A silhueta comparada MUST ser a que o app desenha: a máscara na
  resolução dos protótipos, recortada à caixa da detecção.
- **FR-003**: A regra MUST rodar antes da regra da faixa (ao vivo e captura) e
  antes da regra das bordas (releitura), sobre todas as detecções que passaram
  pela confiança mínima.
- **FR-004**: A regra MUST ser a mesma no ao vivo, na foto da captura, na
  releitura e no que a coleta grava: uma detecção descartada não conta e não
  aparece em nenhum deles.
- **FR-005**: `L` MUST vir do TypeScript, na política da sessão, como os outros
  limiares (princípio IV). O valor de partida é **0,8**. `L` = 1 desliga a regra
  na prática, para comparação.
- **FR-006**: A coleta MUST gravar cada detecção descartada como não contada,
  com o motivo e a detecção que a cobriu, sem mudar o formato das que contam.
- **FR-007**: O `FORMAT.md` da coleta MUST descrever o motivo novo, para a
  régua poder reproduzir a contagem a partir do pacote.
- **FR-008**: Nenhuma silhueta MUST atravessar a fronteira para o JavaScript
  (princípio II): o JavaScript recebe só as detecções que ficaram.
- **FR-009**: A regra MUST caber no tempo do frame ao vivo sem perder quadros
  (princípio I): o desenho nunca espera por ela.
- **FR-010**: O modelo do app MUST continuar o mesmo (`best-limpo`). Esta spec
  não troca pesos.

### Key Entities

- **Detecção descartada**: uma detecção que a regra tirou. Guarda quem a
  cobriu e a fração coberta. Não conta, não aparece, só existe no traço da
  coleta.
- **Limiar de cobertura (`L`)**: fração da silhueta de uma detecção que,
  coberta por outra mais confiante, a faz sair. Política da sessão.

## Success Criteria *(mandatory)*

### Measurable Outcomes

Medidos pela régua de 24/10 (as 27 leituras de 20/10 e as 50 fotos de teste),
com o modelo de hoje. Os números de partida foram simulados no computador com
máscaras na resolução do app.

- **SC-001**: Leituras exatas sobem de **11 para pelo menos 16** de 27.
- **SC-002**: Erro médio das leituras cai de **2,04 para no máximo 1,10**
  (simulado: 1,07).
- **SC-003**: Erro médio no teste cai de **3,26 para no máximo 2,35**
  (simulado: 2,30).
- **SC-004**: Nenhuma das 27 leituras fica mais longe do gabarito do que hoje.
- **SC-005**: Ao vivo, uma sessão de 1 minuto com a regra ligada mantém os
  60 fps e todos os frames processados, como nos marcos 2 e 3.
- **SC-006**: Repassar um pacote de coleta pela régua reproduz, item por item,
  a contagem que o app mostrou.

Na simulação, 10 itens melhoram e nenhum piora. Itens de referência (hoje →
com a regra / verdade): c0008 53→43 / 38, m0007 33→29 / 27, c0005 19→18 / 16,
c0007 29→26 / 26, m0006 28→26 / 26, c0006 18→16 / 16, m0004 3→2 / 2.

## Assumptions

- O limiar 0,8 é o de partida. Ele saiu de poucas leituras e vai ser revisto
  com as coletas novas; por isso é política e fica gravado (FR-005, FR-006).
- A supressão por caixa (IoU 0,7) continua como está. A regra nova vem depois
  dela, sem substituí-la.
- A régua pode ser repassada sem aparelho: a coleta de 20/10 já gravou, por
  item, as detecções com os coeficientes e os protótipos. O ao vivo (SC-005)
  precisa do aparelho.
- Fora do escopo, cada um com o seu caminho:
  - falsos positivos no veio da madeira (m0005): fotos de prateleira vazia,
    sem marcação, no próximo treino;
  - caixas que pegam vários livros: outra regra, depois desta medida;
  - retreino do modelo.
