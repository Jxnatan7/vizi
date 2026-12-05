"""Releitura simulada: imagens no formato que o app entrega ao modelo, com marcação.

O app relê a prateleira recortada, em pé, encaixada num quadrado de 640 com fundo
preto. O dataset do Roboflow tem esses recortes, mas girados 90° em 2 de cada 3
cópias e cortados em 0–30%. Este script:

1. acha, para cada cópia de treino, onde ela cai no original em alta resolução
   (vizi-pacote-2026-10-23), casando pontos (SIFT + RANSAC);
2. leva as marcações de todas as cópias para o original e junta as do mesmo livro,
   ficando com a mais inteira;
3. gera imagens novas, sempre em pé, 640×640 com preto em volta:
   - recorte: o recorte original inteiro (o que o app relê);
   - perto:   pedaços do recorte, como numa captura de perto;
   - faixa:   cada fileira de livros das fotos inteiras, recortada e encaixada.

Só usa fontes do treino: nada de validação, teste ou das leituras da régua.

Uso (na raiz do projeto, com o ambiente ativado):
    python TREINO-LOCAL\\sintetico.py --saida treino\\dataset-sim
"""
import argparse
import random
import re
import shutil
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
LIMPO = RAIZ / "treino" / "dataset-limpo"
PACOTE = RAIZ / "vizi-pacote-2026-10-23"
SIDE = 640
WORK = 1600          # lado maior do original para casar pontos e juntar marcações


def base_of(name):
    return name.split(".rf.")[0]


def original_of(base):
    return PACOTE / re.sub(r"_jpg$", ".jpg", base)


def captura_of(base):
    m = re.match(r"(.+?_c\d{4})_", base)
    return m.group(1) if m else base


def read_polys(lbl):
    out = []
    for line in lbl.read_text().splitlines():
        v = line.split()
        if len(v) >= 7:
            out.append(np.array(v[1:], np.float64).reshape(-1, 2))
    return out


def gray_eq(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    return cv2.createCLAHE(2.0, (8, 8)).apply(g)


def register(sift, matcher, kd_o, copy_img):
    """Afim que leva pixels da cópia 640 ao original reduzido. None se não casar."""
    kp, des = sift.detectAndCompute(gray_eq(copy_img), None)
    if des is None or len(kp) < 20:
        return None
    kp_o, des_o = kd_o
    pares = matcher.knnMatch(des, des_o, k=2)
    bons = [m for m, n in (p for p in pares if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(bons) < 25:
        return None
    a = np.float32([kp[m.queryIdx].pt for m in bons])
    b = np.float32([kp_o[m.trainIdx].pt for m in bons])
    M, inl = cv2.estimateAffine2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=4.0, maxIters=5000)
    if M is None or inl.sum() < 25 or inl.mean() < 0.3:
        return None
    return M


def poly_mask(poly, shape):
    m = np.zeros(shape, np.uint8)
    cv2.fillPoly(m, [np.round(poly).astype(np.int32)], 1)
    return m.astype(bool)


class Forma:
    """Um polígono com a máscara só na caixa dele (rápido para comparar)."""

    def __init__(self, p, copia):
        self.p, self.copia = p, copia
        self.x0, self.y0 = np.floor(p.min(0)).astype(int)
        x1, y1 = np.ceil(p.max(0)).astype(int)
        self.m = np.zeros((y1 - self.y0 + 1, x1 - self.x0 + 1), np.uint8)
        cv2.fillPoly(self.m, [np.round(p - [self.x0, self.y0]).astype(np.int32)], 1)
        self.m = self.m.astype(bool)
        self.a = int(self.m.sum())

    def inter(self, o):
        x0, y0 = max(self.x0, o.x0), max(self.y0, o.y0)
        x1 = min(self.x0 + self.m.shape[1], o.x0 + o.m.shape[1])
        y1 = min(self.y0 + self.m.shape[0], o.y0 + o.m.shape[0])
        if x1 <= x0 or y1 <= y0:
            return 0
        a = self.m[y0 - self.y0:y1 - self.y0, x0 - self.x0:x1 - self.x0]
        b = o.m[y0 - o.y0:y1 - o.y0, x0 - o.x0:x1 - o.x0]
        return int((a & b).sum())

    def iou(self, o):
        i = self.inter(o)
        return i / max(1, self.a + o.a - i)


def merge(polys, n_copias):
    """Junta as versões do mesmo livro vindas de cópias diferentes.

    Agrupa por IoU ≥ 0,5; de cada grupo fica a versão mais parecida com as outras
    (a mediana). Depois aceita os grupos do mais visto para o menos visto, recusando
    um pedaço de livro já aceito e um contorno que engole dois ou mais livros aceitos.
    Com 4+ cópias casadas, exige que o livro apareça em pelo menos 2.
    """
    formas = sorted((Forma(p, c) for p, c in polys), key=lambda f: -f.a)
    formas = [f for f in formas if f.a >= 30]
    grupos = []
    for f in formas:
        for g in grupos:
            if g[0].iou(f) >= 0.5:
                g.append(f)
                break
        else:
            grupos.append([f])
    cands = []
    for g in grupos:
        apoio = len({f.copia for f in g})
        amostra = g[:10]
        rep = max(amostra, key=lambda f: sum(f.iou(o) for o in amostra if o is not f))
        cands.append((apoio, rep))
    minimo = 2 if n_copias >= 4 else 1
    cands.sort(key=lambda t: (-t[0], -t[1].a))
    aceitos = []
    for apoio, f in cands:
        if apoio < minimo:
            continue
        if any(f.inter(o) / f.a >= 0.6 for o in aceitos):
            continue
        if sum(1 for o in aceitos if f.inter(o) / max(1, o.a) >= 0.6) >= 2:
            continue
        aceitos.append(f)
    return [f.p for f in aceitos]


def letterbox(img, polys_px, rect):
    """Recorta rect=(x0,y0,x1,y1) do original, encaixa em 640 com preto; devolve imagem e polígonos 640."""
    x0, y0, x1, y1 = [int(round(v)) for v in rect]
    crop = img[y0:y1, x0:x1]
    h, w = crop.shape[:2]
    k = SIDE / max(w, h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    ox, oy = (SIDE - nw) // 2, (SIDE - nh) // 2
    canvas = np.zeros((SIDE, SIDE, 3), np.uint8)
    canvas[oy:oy + nh, ox:ox + nw] = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA)
    content = np.zeros((SIDE, SIDE), bool)
    content[oy:oy + nh, ox:ox + nw] = True
    out = []
    for p in polys_px:
        q = (p - [x0, y0]) * k + [ox, oy]
        inteiro = abs(cv2.contourArea(q.astype(np.float32)))
        m = poly_mask(q, (SIDE, SIDE)) & content
        vis = m.sum()
        if vis < 60 or inteiro <= 0 or vis / inteiro < 0.15:
            continue
        cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(cs, key=cv2.contourArea)
        c = cv2.approxPolyDP(c, 0.004 * cv2.arcLength(c, True), True).reshape(-1, 2)
        if len(c) >= 3:
            out.append(c.astype(np.float64))
    return canvas, out


def rows_of(polys):
    """Agrupa os livros em fileiras pela sobreposição vertical das caixas."""
    boxes = sorted(((p[:, 1].min(), p[:, 1].max(), p) for p in polys), key=lambda t: (t[0] + t[1]) / 2)
    rows = []
    for t0, t1, p in boxes:
        for r in rows:
            ov = min(t1, r["y1"]) - max(t0, r["y0"])
            if ov > 0.5 * min(t1 - t0, r["y1"] - r["y0"]):
                r["y0"], r["y1"] = min(r["y0"], t0), max(r["y1"], t1)
                r["p"].append(p)
                break
        else:
            rows.append({"y0": t0, "y1": t1, "p": [p]})
    return [r for r in rows if len(r["p"]) >= 3]


def content_rect(img):
    nz = np.argwhere(img.max(axis=2) > 12)
    (y0, x0), (y1, x1) = nz.min(0), nz.max(0)
    return x0, y0, x1 + 1, y1 + 1


def save(dst, name, canvas, polys):
    cv2.imwrite(str(dst / "images" / f"{name}.jpg"), canvas, [cv2.IMWRITE_JPEG_QUALITY, 92])
    linhas = ["0 " + " ".join(f"{v / SIDE:.6f}" for v in p.reshape(-1)) for p in polys]
    (dst / "labels" / f"{name}.txt").write_text("\n".join(linhas) + ("\n" if linhas else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", required=True)
    ap.add_argument("--perto", type=int, default=2, help="pedaços de perto por recorte")
    ap.add_argument("--semente", type=int, default=0)
    a = ap.parse_args()
    rng = random.Random(a.semente)

    dst = Path(a.saida) / "train"
    if dst.parent.exists():
        shutil.rmtree(dst.parent)
    (dst / "images").mkdir(parents=True)
    (dst / "labels").mkdir(parents=True)

    proibidas = {captura_of(base_of(p.name)) for s in ("valid", "test") for p in (LIMPO / s / "images").glob("*.jpg")}
    copias = defaultdict(list)
    for p in (LIMPO / "train" / "images").glob("*.jpg"):
        copias[base_of(p.name)].append(p)

    sift = cv2.SIFT_create(nfeatures=4000)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    stats = defaultdict(int)
    for base, lista in sorted(copias.items()):
        orig_path = original_of(base)
        if not orig_path.exists():
            stats["sem original (fotos antigas)"] += 1
            continue
        if captura_of(base) in proibidas:
            stats["pulada: mesma captura da validação/teste"] += 1
            continue
        orig = cv2.imread(str(orig_path))
        H, W = orig.shape[:2]
        s = WORK / max(H, W)
        small = cv2.resize(orig, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA)
        kd_o = sift.detectAndCompute(gray_eq(small), None)
        polys = []
        ok = 0
        for cp in lista:
            M = register(sift, matcher, kd_o, cv2.imread(str(cp)))
            if M is None:
                continue
            for p in read_polys(cp.parent.parent / "labels" / (cp.stem + ".txt")):
                q = p * SIDE
                polys.append((q @ M[:, :2].T + M[:, 2], ok))
            ok += 1
        if ok < 3:
            stats["casou menos de 3 cópias (pulada)"] += 1
            continue
        polys = [p / s for p in merge(polys, ok)]   # de volta à resolução cheia
        stats["originais usados"] += 1
        nome = base.replace("_jpg", "")
        if "_recorte" in nome:
            canvas, ps = letterbox(orig, polys, (0, 0, W, H))
            save(dst, f"sim-recorte_{nome}", canvas, ps); stats["recorte"] += 1
            x0, y0, x1, y1 = content_rect(orig)
            for i in range(a.perto):
                fw = rng.uniform(0.35, 0.7) * (x1 - x0)
                fh = min(y1 - y0, fw * rng.uniform(0.6, 1.4))
                cx = rng.uniform(x0, x1 - fw); cy = rng.uniform(y0, y1 - fh)
                canvas, ps = letterbox(orig, polys, (cx, cy, cx + fw, cy + fh))
                if len(ps) >= 2:
                    save(dst, f"sim-perto{i}_{nome}", canvas, ps); stats["perto"] += 1
        else:
            for j, r in enumerate(rows_of(polys)):
                xs = np.concatenate([p[:, 0] for p in r["p"]])
                h = r["y1"] - r["y0"]
                m = rng.uniform(0.05, 0.15) * h
                rect = (max(0, xs.min() - m), max(0, r["y0"] - m), min(W, xs.max() + m), min(H, r["y1"] + m))
                canvas, ps = letterbox(orig, polys, rect)
                save(dst, f"sim-faixa{j}_{nome}", canvas, ps); stats["faixa"] += 1
        print(f"{nome}: {ok}/{len(lista)} cópias casadas, {len(polys)} livros", flush=True)
    print("\nresumo:", dict(stats))


if __name__ == "__main__":
    main()
