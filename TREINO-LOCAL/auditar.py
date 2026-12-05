"""Verificador de marcações: aponta as imagens do dataset com marcação suspeita.

Para cada imagem de origem (no treino, uma das 10 cópias do Roboflow: a mais inteira e em
pé), procura:

- duplicata:   dois contornos no mesmo livro (IoU ≥ 0,5, ou um ≥ 80% dentro do outro);
- grupo:       um contorno que engole dois ou mais outros;
- grande:      um contorno muito maior que os livros da mesma imagem (caixa, estojo, grupo);
- fragmento:   um contorno minúsculo;
- só caixa:    retângulo reto vindo de uma marcação só com caixa (contorno impreciso);
- sem modelo:  um contorno que o modelo do app não reconhece como livro (não-livro marcado?);
- sem marca:   um livro que o modelo vê com confiança e que não tem contorno (livro esquecido?).

As duas últimas são dicas: o modelo também erra. Quem decide é a regra de contagem.

Gera treino/auditoria/: index.html (abre no navegador), auditoria.csv e as imagens com os
contornos coloridos.

Uso (na raiz do projeto, com o ambiente ativado):
    python TREINO-LOCAL\\auditar.py [--modelo train-limpo\\best-limpo.pt]
"""
import argparse
import csv
import html
import shutil
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
LIMPO = RAIZ / "treino" / "dataset-limpo"
SIDE = 640

CORES = {  # BGR
    "duplicata": (0, 0, 255), "grupo": (255, 0, 255), "grande": (0, 128, 255),
    "fragmento": (255, 255, 0), "só caixa": (200, 200, 200), "sem modelo": (0, 0, 180),
    "sem marca": (0, 255, 255),
}
PESO = {"duplicata": 3, "grupo": 3, "grande": 2, "sem modelo": 2, "sem marca": 2, "fragmento": 1, "só caixa": 0.5}


def base_of(name):
    return name.split(".rf.")[0]


def read_polys(lbl):
    out = []
    if lbl.exists():
        for line in lbl.read_text().splitlines():
            v = line.split()
            if len(v) >= 7:
                out.append(np.array(v[1:], np.float64).reshape(-1, 2) * SIDE)
    return out


def mask_of(p):
    m = np.zeros((SIDE, SIDE), np.uint8)
    cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1)
    return m.astype(bool)


def is_box(p):
    if len(p) != 4:
        return False
    xs, ys = np.unique(np.round(p[:, 0], 1)), np.unique(np.round(p[:, 1], 1))
    return len(xs) == 2 and len(ys) == 2


def upright(polys):
    if not polys:
        return 0
    return sum(1 for p in polys if np.ptp(p[:, 1]) > np.ptp(p[:, 0])) / len(polys)


def escolher(copias):
    """Uma cópia por origem: em pé (a maioria dos livros mais alta que larga) e com mais contornos."""
    def chave(img):
        ps = read_polys(img.parent.parent / "labels" / (img.stem + ".txt"))
        return (upright(ps) >= 0.5, len(ps))
    return max(copias, key=chave)


def auditar(img, model, device):
    polys = read_polys(img.parent.parent / "labels" / (img.stem + ".txt"))
    ms = [mask_of(p) for p in polys]
    areas = np.array([m.sum() for m in ms], float)
    flags = defaultdict(set)
    n = len(polys)
    if n:
        mediana = np.median(areas)
        for i in range(n):
            if areas[i] < 40:
                flags[i].add("fragmento")
            if is_box(polys[i]):
                flags[i].add("só caixa")
            if n >= 4 and areas[i] > 6 * mediana:
                flags[i].add("grande")
        dentro = defaultdict(int)
        for i in range(n):
            for j in range(i + 1, n):
                inter = (ms[i] & ms[j]).sum()
                if not inter:
                    continue
                iou = inter / (areas[i] + areas[j] - inter)
                peq = min(areas[i], areas[j])
                if iou >= 0.5 or inter / max(1, peq) >= 0.8:
                    k = i if areas[i] <= areas[j] else j
                    flags[k].add("duplicata")
                if inter / max(1, areas[j]) >= 0.6:
                    dentro[i] += 1
                if inter / max(1, areas[i]) >= 0.6:
                    dentro[j] += 1
        for i, c in dentro.items():
            if c >= 2:
                flags[i].add("grupo")

    r = model.predict(str(img), imgsz=SIDE, conf=0.25, iou=0.7, max_det=300, verbose=False,
                      device=device, retina_masks=True)[0]
    dets = []
    if r.masks is not None:
        dm = r.masks.data.cpu().numpy() > 0.5
        dets = list(zip(dm, r.boxes.conf.tolist()))
    usados = set()
    for i, m in enumerate(ms):
        melhor = 0.0
        for k, (d, s) in enumerate(dets):
            inter = (m & d).sum()
            if inter:
                iou = inter / (m.sum() + d.sum() - inter)
                if iou > melhor:
                    melhor = iou
                if iou >= 0.3:
                    usados.add(k)
        if melhor < 0.3 and areas[i] >= 40:
            flags[i].add("sem modelo")
    faltando = []
    for k, (d, s) in enumerate(dets):
        if k in usados or s < 0.6:
            continue
        cobre = max(((d & m).sum() / max(1, d.sum()) for m in ms), default=0)
        if cobre < 0.3:
            faltando.append((d, s))
    return polys, flags, faltando


def desenhar(img, polys, flags, faltando, destino):
    im = cv2.resize(cv2.imread(str(img)), (SIDE, SIDE))
    for i, p in enumerate(polys):
        cor = (0, 200, 0)
        fs = sorted(flags.get(i, ()), key=lambda f: -PESO[f])
        if fs:
            cor = CORES[fs[0]]
        cv2.polylines(im, [np.round(p).astype(np.int32)], True, cor, 2 if fs else 1)
        if fs:
            x, y = p.min(0).astype(int)
            cv2.putText(im, str(i + 1), (x + 2, max(12, y + 12)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, cor, 1)
    for d, s in faltando:
        cs, _ = cv2.findContours(d.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(im, cs, -1, CORES["sem marca"], 2)
    cv2.imwrite(str(destino), im, [cv2.IMWRITE_JPEG_QUALITY, 85])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default=str(RAIZ / "train-limpo" / "best-limpo.pt"))
    ap.add_argument("--device", default="0")
    ap.add_argument("--saida", default=str(RAIZ / "treino" / "auditoria"))
    a = ap.parse_args()
    from ultralytics import YOLO
    model = YOLO(a.modelo)

    saida = Path(a.saida)
    if saida.exists():
        shutil.rmtree(saida)
    (saida / "img").mkdir(parents=True)

    linhas = []
    for split in ("train", "valid", "test"):
        grupos = defaultdict(list)
        for p in (LIMPO / split / "images").glob("*.jpg"):
            grupos[base_of(p.name)].append(p)
        for base, copias in sorted(grupos.items()):
            img = escolher(copias) if len(copias) > 1 else copias[0]
            polys, flags, faltando = auditar(img, model, a.device)
            cont = defaultdict(int)
            for fs in flags.values():
                for f in fs:
                    cont[f] += 1
            cont["sem marca"] = len(faltando)
            nota = sum(PESO[f] * c for f, c in cont.items())
            arq = f"{split}_{base}.jpg"
            if nota >= 2:
                desenhar(img, polys, flags, faltando, saida / "img" / arq)
            linhas.append({"split": split, "origem": base.replace("_jpg", ".jpg").replace("_jpeg", ".jpeg"),
                           "contornos": len(polys), "nota": nota, "imagem": arq if nota >= 2 else "",
                           **{f: cont.get(f, 0) for f in PESO}})
        print(f"{split}: {len(grupos)} origens", flush=True)

    linhas.sort(key=lambda r: -r["nota"])
    with open(saida / "auditoria.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
        w.writeheader(); w.writerows(linhas)

    legenda = " ".join(f'<span style="border:2px solid rgb{tuple(reversed(c))};padding:1px 6px;margin:2px">{html.escape(k)}</span>'
                       for k, c in CORES.items())
    cards = []
    for r in linhas:
        if not r["imagem"]:
            continue
        resumo = ", ".join(f"{f} {r[f]}" for f in PESO if r[f])
        cards.append(f'<div class="c"><img src="img/{html.escape(r["imagem"])}" loading="lazy">'
                     f'<p><b>{html.escape(r["origem"])}</b><br>{r["split"]} · {r["contornos"]} contornos · nota {r["nota"]:g}<br>{html.escape(resumo)}</p></div>')
    (saida / "index.html").write_text(f"""<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8">
<title>Auditoria das marcações</title>
<style>body{{font:14px system-ui;margin:16px;background:#111;color:#eee}}.g{{display:flex;flex-wrap:wrap;gap:12px}}
.c{{width:420px;background:#222;padding:6px;border-radius:6px}}.c img{{width:100%}}p{{margin:4px 0;word-break:break-all}}</style>
<h1>Auditoria das marcações — {len(cards)} imagens para revisar, da mais suspeita para a menos</h1>
<p>Verde: contorno sem suspeita. Números: o contorno suspeito. Amarelo sem número: livro que o modelo vê e não tem contorno.</p>
<p>{legenda}</p><div class="g">{''.join(cards)}</div></html>""", encoding="utf-8")

    tot = defaultdict(int)
    for r in linhas:
        for f in PESO:
            tot[f] += r[f]
    print(f"\n{len(linhas)} origens auditadas, {len(cards)} para revisar")
    print("totais:", dict(tot))
    print("por split:", {s: sum(1 for r in linhas if r["split"] == s and r["imagem"]) for s in ("train", "valid", "test")})


if __name__ == "__main__":
    main()
