# Quickstart: verificar a 009

Três etapas, nesta ordem. As duas primeiras rodam no computador com Windows, no
ambiente do treino (`%USERPROFILE%\vizi-venv`), na raiz do projeto. A terceira
precisa do iPhone e de um build Release.

## 1. A régua com a regra (SC-001 a SC-004)

```powershell
python TREINO-LOCAL\medir.py --teste treino\dataset-limpo\test train-limpo\best-limpo.pt
python TREINO-LOCAL\medir.py --teste treino\dataset-limpo\test --cobertura 0.8 train-limpo\best-limpo.pt
```

- A primeira linha tem de repetir a referência do GUIA: 11/27, erro 2,04, teste
  3,26. Se não repetir, a opção nova mexeu no caminho sem a regra.
- A segunda tem de dar **pelo menos 16/27, erro até 1,10, teste até 2,35**.
- Compare as duas listas item por item: nenhum item pode ficar mais longe da
  verdade (SC-004).

Referência da simulação ([R63](./research.md#r63--o-limiar-de-partida)):
16/27, 1,07, 2,30.

## 2. Repassar o que o app gravou (SC-006)

```powershell
python -I mobile\tools\recontar.py vizi-coleta-2026-10-20T10-18-38
python -I mobile\tools\recontar.py vizi-coleta-2026-10-20T10-41-44
```

- **Antes do build**, sobre as coletas de 20/10: elas não têm `thresholds.cover`,
  e cada item tem de dar a contagem que a tela mostrou. Isso prova que o script
  refaz faixa, bordas e silhuetas como o app.
- Com `--cobertura 0.8`, sobre as mesmas coletas (modelo de 14/09, que estava
  no app): o "visto × verdade" vai de 7/27 e erro 3,70 para **10/27 e erro
  1,59**. (O R63 mostra 4,00 → 1,78 porque ali a marca contava tudo na faixa,
  sem o limiar de aparência que a tela usa.)
- **Depois do build**, sobre uma coleta nova: cada item tem de bater com a
  contagem mostrada, já com a regra, e cada `covered` refeito tem de bater com o
  gravado.

## 3. No aparelho, em Release

1. **Uma duplicata conhecida.** Uma prateleira com lombadas finas e
   inclinadas (a do c0008 serve). Antes do build, uma captura mostra duas
   máscaras num livro; depois, uma só, e a contagem cai junto.
2. **Livros encostados.** Dois livros iguais lado a lado continuam contando 2.
3. **Ao vivo, 1 minuto** (SC-005), com caixas e máscaras ligadas e a telemetria
   gravando:
   - frames processados = capturados, 60 fps do começo ao fim;
   - `coverMs` com mediana abaixo de 1 ms;
   - `e2eMs` sem subir mais que `coverMs` contra a linha de base do marco 3.
4. **A sessão com limiar inválido.** Um `coverThreshold` de 0 no TS: a sessão
   não abre e o erro diz o nome do campo.
5. **Uma coleta curta** (5 marcas, 3 capturas) para a etapa 2.

Anote os números nesta pasta, em `medicoes/`, como nas specs anteriores.
