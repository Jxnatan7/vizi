"""Refaz a contagem de um pacote de coleta pelo FORMAT.md, e compara com o que a tela mostrou.

Spec 009, T002. Para cada item com gabarito (`truth.json`), refaz a partir dos números gravados:
  - a silhueta de cada detecção (seção "Máscaras": coef · protos em 160×160, recortada à caixa / 4,
    floor no início, ceil no fim, positiva onde o logit passa de zero);
  - `inBand` (marca e foto) e `inCore` (releitura) a partir de `box`, `band` e `reread.core`;
  - `covered` (regra de cobertura) com `thresholds.cover` ou com `--cobertura`.

Conta pela tabela "Refazer a contagem" e compara:
  - refeito × mostrado: `frameCount` na marca, `result.count` na captura. Tem de bater sempre com a
    regra que o app usou (sem `--cobertura`).
  - visto × verdade: o que aparece na tela (marca: também `score ≥ appearance`; captura: o que conta)
    contra `truth.json`. É a régua de 24/10 sobre os números do aparelho.

Uso (lê dados de fora: rode com -I):
    python -I mobile\\tools\\recontar.py vizi-coleta-2026-10-20T10-18-38 [--cobertura 0.8]
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np


def in_band(box, band):
    if band["mode"] == "off":
        return True
    x, y, w, h = [v / 640 for v in box]
    lo, hi = band["center"] - band["thickness"] / 2, band["center"] + band["thickness"] / 2
    a, l = (y, h) if band["mode"] == "horizontal" else (x, w)
    return l > 0 and max(0.0, min(a + l, hi) - max(a, lo)) / l >= band["membership"]


def in_core(box, core, membership):
    x, y, w, h = box
    cx, cy, cw, ch = core
    ov = max(0.0, min(x + w, cx + cw) - max(x, cx)) * max(0.0, min(y + h, cy + ch) - max(y, cy))
    return w * h > 0 and ov / (w * h) >= membership


def silhuetas(dets, protos):
    P = protos.reshape(protos.shape[0], -1)
    out = []
    for d in dets:
        lg = (np.asarray(d["coef"], np.float32) @ P).reshape(160, 160)
        x, y, w, h = d["box"]
        a, b = max(0, int(x / 4)), max(0, int(y / 4))
        c, e = min(160, math.ceil((x + w) / 4)), min(160, math.ceil((y + h) / 4))
        m = np.zeros((160, 160), bool)
        if c > a and e > b:
            m[b:e, a:c] = lg[b:e, a:c] > 0
        out.append(((a, b, c, e), m, int(m.sum())))
    return out


def cobertas(dets, protos, limiar):
    """Índices das detecções cobertas (entre as `exists`), com quem cobre e a fração."""
    if limiar is None or len(dets) < 2:
        return {}
    sil = silhuetas(dets, protos)
    out = {}
    for i, d in enumerate(dets):
        (a, b, c, e), mi, area = sil[i]
        if not area:
            continue
        melhor = None
        for j, dj in enumerate(dets):
            if j == i or dj["score"] <= d["score"]:
                continue
            (f, g, h, k), mj, _ = sil[j]
            x0, y0, x1, y1 = max(a, f), max(b, g), min(c, h), min(e, k)
            if x1 <= x0 or y1 <= y0:
                continue
            frac = (mi[y0:y1, x0:x1] & mj[y0:y1, x0:x1]).sum() / area
            if frac >= limiar and (melhor is None or (frac, dj["score"]) > (melhor[1], dets[melhor[0]]["score"])):
                melhor = (j, frac)
        if melhor:
            out[i] = melhor
    return out


def itens(pasta: Path):
    for t in sorted(pasta.glob("*/items/*/truth.json")):
        truth = json.loads(t.read_text(encoding="utf-8"))
        if truth.get("skipped") or truth.get("count") is None:
            continue
        yield t.parent, json.loads((t.parent / "item.json").read_text(encoding="utf-8")), truth["count"]


def recontar(it, item, cobertura):
    th = item["thresholds"]
    limiar = cobertura if cobertura is not None else th.get("cover")
    if item["kind"] == "mark":
        leitura, mostrado = item, item["frameCount"]
        dentro = lambda d: in_band(d["box"], item["band"])
        visto_extra = lambda d: d["score"] >= th["appearance"]
    else:
        fonte = item["result"]["countSource"]
        mostrado = item["result"]["count"]
        if fonte == "reread":
            leitura, rr = item["reread"], item["reread"]
            dentro = lambda d: in_core(d["box"], rr["core"], rr["membership"])
        else:
            leitura = item["photoRead"]
            dentro = lambda d: in_band(d["box"], item["band"])
        visto_extra = lambda d: True
    dets = [d for d in leitura["detections"] if d["score"] >= th["confidence"]]
    protos = np.fromfile(it / leitura["protos"], "<f2").astype(np.float32).reshape(32, 160, 160)
    cob = cobertas(dets, protos, limiar)
    conta = [i for i, d in enumerate(dets) if i not in cob and dentro(d)]
    refeito = len(conta)
    visto = sum(1 for i in conta if visto_extra(dets[i]))
    # o que o app gravou de cobertura, quando gravou, contra o refeito
    difcob = 0
    if cobertura is None and "cover" in th:
        gravado = {i for i, d in enumerate(dets) if d.get("covered")}
        difcob = len(gravado ^ set(cob))
    return refeito, mostrado, visto, difcob


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta", nargs="+", help="pastas vizi-coleta-*")
    ap.add_argument("--cobertura", type=float, default=None,
                    help="refaz com este limiar em vez do gravado (o mostrado deixa de valer como referência)")
    a = ap.parse_args()
    if a.cobertura is not None and not 0 < a.cobertura <= 1:
        raise SystemExit(f"--cobertura inválida: {a.cobertura}")
    n = exatas = erro = diverge = difcob = 0
    linhas = []
    for pasta in a.pasta:
        for it, item, real in itens(Path(pasta)):
            refeito, mostrado, visto, dc = recontar(it, item, a.cobertura)
            n += 1
            exatas += visto == real
            erro += abs(visto - real)
            diverge += refeito != mostrado
            difcob += dc
            marca = "" if refeito == mostrado or a.cobertura is not None else "  <- DIFERE DO MOSTRADO"
            linhas.append(f"{it.name}: refeito {refeito} / mostrado {mostrado} / visto {visto} / verdade {real}{marca}")
    print("\n".join(linhas))
    if not n:
        raise SystemExit("nenhum item com gabarito nas pastas dadas")
    print(f"\n{n} itens · visto × verdade: exatas {exatas}/{n}, erro médio {erro / n:.2f}")
    if a.cobertura is None:
        print(f"refeito × mostrado: {n - diverge}/{n} batem" + (f" · coberturas divergentes: {difcob}" if difcob else ""))
    else:
        print(f"(com --cobertura {a.cobertura}: o mostrado é o do app sem esse limiar)")


if __name__ == "__main__":
    main()
