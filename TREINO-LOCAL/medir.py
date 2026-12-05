"""Compara modelos .pt pela mesma régua usada desde 24/10/2026.

1) As 27 leituras de 20/10 com gabarito (truth.json):
   - marcas (m0001…): square.jpg, conta score >= 0,30 com a caixa dentro da faixa;
   - capturas (c0001…): reread-square.jpg, conta score >= 0,25 com a caixa no núcleo.
   NMS 0,7 e conf 0,25 — a regra do app (bate com os `counted` gravados em 933/941).
2) As 50 fotos de teste do dataset-limpo: contagem (score >= 0,25) contra as marcações.

Uso (na raiz do projeto, com o ambiente ativado):
    python TREINO-LOCAL\\medir.py --raiz . --teste treino\\dataset-limpo\\test MODELO.pt [MODELO2.pt ...]

Roda em CPU ou GPU (`--device 0`). Os números de referência estão no GUIA.md.

`--cobertura L` (spec 009 do app, desligada por padrão): antes da faixa e das bordas, tira toda
detecção cuja silhueta tem fração >= L dentro da silhueta de outra de score maior. A silhueta é a
do app (MaskCompose): coeficientes x protótipos em 160x160, recortada à caixa / 4 (floor no início,
ceil no fim), positiva onde o logit passa de zero. Silhueta vazia nunca é coberta.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from ultralytics import YOLO


def guardar_coeficientes():
    """Faz cada Results guardar os coeficientes, os protótipos e as caixas na entrada do modelo,
    alinhados com r.boxes (a Ultralytics descarta detecções de máscara vazia depois)."""
    from ultralytics.models.yolo.segment.predict import SegmentationPredictor
    original = SegmentationPredictor.construct_result
    if getattr(original, "_vizi", False):
        return

    def construct_result(self, pred, img, orig_img, img_path, proto):
        coef = pred[:, 6:].detach().float().cpu().numpy()
        caixas = pred[:, :4].detach().float().cpu().numpy()  # pixels da entrada, antes de escalar
        dados = pred[:, 4:6].detach().float().cpu().numpy()
        r = original(self, pred, img, orig_img, img_path, proto)
        if tuple(img.shape[2:]) != (640, 640) or orig_img.shape[:2] != (640, 640):
            raise SystemExit("--cobertura só vale para imagens 640x640 (sem letterbox)")
        idx = []
        for linha in r.boxes.data.cpu().numpy() if len(r.boxes) else []:
            # a caixa da Results passou por scale_boxes (corta na borda); a junção é pela confiança
            # e, entre empates, pela caixa mais próxima
            dist = np.abs(caixas - linha[:4]).sum(1) + 1e6 * (np.abs(dados - linha[4:6]) > 1e-6).any(1)
            idx.append(int(dist.argmin()))
        r.vizi = (coef[idx], caixas[idx], proto.detach().float().cpu().numpy())
        return r

    construct_result._vizi = True
    SegmentationPredictor.construct_result = construct_result


def cobertas(r, limiar):
    """Índices (em r.boxes) das detecções que a regra de cobertura tira."""
    if len(r.boxes) < 2:
        return set()
    coef, caixas, proto = r.vizi
    lg = (coef @ proto.reshape(proto.shape[0], -1)).reshape(-1, 160, 160)
    scores = r.boxes.conf.cpu().numpy()
    rects, mascaras, areas = [], [], []
    for i, (x1, y1, x2, y2) in enumerate(caixas):
        a, b = max(0, int(x1 / 4)), max(0, int(y1 / 4))
        c, d = min(160, math.ceil(x2 / 4)), min(160, math.ceil(y2 / 4))
        m = np.zeros((160, 160), bool)
        if c > a and d > b:
            m[b:d, a:c] = lg[i, b:d, a:c] > 0
        rects.append((a, b, c, d)); mascaras.append(m); areas.append(int(m.sum()))
    fora = set()
    for i in range(len(caixas)):
        if not areas[i]:
            continue
        a, b, c, d = rects[i]
        for j in range(len(caixas)):
            if j == i or scores[j] <= scores[i]:
                continue
            e, f, g, h = rects[j]
            x0, y0, x1, y1 = max(a, e), max(b, f), min(c, g), min(d, h)
            if x1 <= x0 or y1 <= y0:
                continue
            inter = (mascaras[i][y0:y1, x0:x1] & mascaras[j][y0:y1, x0:x1]).sum()
            if inter / areas[i] >= limiar:
                fora.add(i)
                break
    return fora


def in_band(box, band):
    x, y, w, h = [v / 640 for v in box]
    lo, hi = band["center"] - band["thickness"] / 2, band["center"] + band["thickness"] / 2
    a, l = (y, h) if band["mode"] == "horizontal" else (x, w)
    return l > 0 and max(0.0, min(a + l, hi) - max(a, lo)) / l >= band["membership"]


def in_core(box, core, membership):
    x, y, w, h = box
    cx, cy, cw, ch = core
    ov = max(0.0, min(x + w, cx + cw) - max(x, cx)) * max(0.0, min(y + h, cy + ch) - max(y, cy))
    return ov / (w * h) >= membership


def leituras(raiz: Path):
    out = []
    for sessao in sorted(raiz.glob("vizi-coleta-2026-10-20*/*/items")):
        for it in sorted(p for p in sessao.iterdir() if p.is_dir() and not p.name.startswith(".")):
            t = it / "truth.json"
            if not t.exists():
                continue
            truth = json.loads(t.read_text(encoding="utf-8"))
            if truth.get("skipped") or truth.get("count") is None:
                continue
            item = json.loads((it / "item.json").read_text(encoding="utf-8"))
            out.append((it.name, it, item, truth["count"]))
    return out


def n_marcacoes(img: Path):
    lbl = img.parent.parent / "labels" / (img.stem + ".txt")
    if not lbl.exists():
        return 0
    return sum(1 for linha in lbl.read_text().splitlines() if linha.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=".", help="raiz do projeto, onde estão as pastas vizi-coleta-2026-10-20*")
    ap.add_argument("--teste", required=True, help="pasta test do dataset-limpo (com images/ e labels/)")
    ap.add_argument("--device", default="cpu", help="cpu ou 0 (a GPU)")
    ap.add_argument("--cobertura", type=float, default=None,
                    help="limiar da regra de cobertura da spec 009 (ex.: 0.8); desligada por padrão")
    ap.add_argument("modelos", nargs="+")
    a = ap.parse_args()
    if a.cobertura is not None:
        if not 0 < a.cobertura <= 1:
            raise SystemExit(f"--cobertura inválida: {a.cobertura}")
        guardar_coeficientes()

    raiz, teste = Path(a.raiz), Path(a.teste)
    itens = leituras(raiz)
    fotos = sorted((teste / "images").glob("*.jpg"))
    if len(itens) != 27:
        print(f"AVISO: achei {len(itens)} leituras com gabarito, a régua tem 27")
    if len(fotos) != 50:
        print(f"AVISO: achei {len(fotos)} fotos de teste, a régua tem 50")

    kw = dict(imgsz=640, conf=0.25, iou=0.7, verbose=False, max_det=300, device=a.device)
    for m in a.modelos:
        model = YOLO(m)
        erro = exatas = 0
        confs, linhas = [], []
        for nome, it, item, real in itens:
            if item["kind"] == "mark":
                img, limiar = it / "square.jpg", item["thresholds"]["appearance"]
            else:
                img, limiar = it / "reread-square.jpg", item["thresholds"]["confidence"]
            r = model.predict(str(img), **kw)[0]
            fora = cobertas(r, a.cobertura) if a.cobertura is not None else set()
            n = 0
            for k, ((x1, y1, x2, y2), s) in enumerate(zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())):
                box = [x1, y1, x2 - x1, y2 - y1]
                if s < limiar or k in fora:
                    continue
                if item["kind"] == "mark":
                    ok = in_band(box, item["band"])
                else:
                    rr = item["reread"]
                    ok = in_core(box, rr["core"], rr["membership"])
                if ok:
                    n += 1
                    confs.append(s)
            erro += abs(n - real)
            exatas += n == real
            linhas.append(f"{nome}:{n}/{real}")
        terro, tconfs = 0, []
        for img in fotos:
            r = model.predict(str(img), **kw)[0]
            fora = cobertas(r, a.cobertura) if a.cobertura is not None else set()
            terro += abs(len(r.boxes) - len(fora) - n_marcacoes(img))
            tconfs += [s for k, s in enumerate(r.boxes.conf.tolist()) if k not in fora]
        print(f"\n== {m}" + (f"  (cobertura {a.cobertura})" if a.cobertura is not None else ""))
        print(f"leituras 20/10: exatas {exatas}/{len(itens)}, erro médio {erro / max(1, len(itens)):.2f}, "
              f"confiança média {sum(confs) / max(1, len(confs)):.2f}")
        print(f"teste dataset ({len(fotos)} fotos): erro médio {terro / max(1, len(fotos)):.2f}, "
              f"confiança média {sum(tconfs) / max(1, len(tconfs)):.2f}")
        print("  " + " ".join(linhas))


if __name__ == "__main__":
    main()
