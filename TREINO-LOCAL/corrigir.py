"""Corrige as marcações do dataset-limpo e gera o dataset v4.

Trabalha por imagem de ORIGEM, não por cópia: as 10 cópias aumentadas de uma origem
são casadas entre si (SIFT + RANSAC, como no sintetico.py), as marcações de todas são
levadas para um único quadro de referência e juntadas, as correções são feitas uma vez
nesse quadro, e o resultado é projetado de volta em cada cópia. Assim toda cópia de uma
origem recebe exatamente a mesma correção.

Quadro de referência: o original em alta resolução (vizi-pacote-2026-10-23) quando
existe; senão, a cópia mais inteira e em pé. Validação e teste têm uma imagem só e são
corrigidos nela mesma.

Correções automáticas (no quadro de referência, comparando com o modelo do app):
- fragmento:  contorno minúsculo dentro de outro, ou que o modelo não vê → apagado;
- duplicata:  dois contornos no mesmo livro → fica o que o modelo confirma melhor;
- só caixa:   retângulo de marcação só com caixa → trocado pelo contorno do modelo,
              quando o modelo acha o mesmo livro.
O resto das suspeitas (sem modelo, sem marca, grande, grupo) vai para revisão visual.

Decisões da revisão: treino/revisao.json, aplicadas a cada execução:
    {"<origem>": {"apagar": [3, 7], "trocar": [5], "adicionar": ["b", "c"]}}
(números = contornos da prévia; letras = livros que o modelo vê e não têm contorno).

Saídas:
    treino/dataset-v4/        o dataset corrigido para treinar (mesmas imagens do limpo)
    treino/v4-fontes/         uma imagem por origem + marcação, para subir no Roboflow
    treino/v4-revisao/        prévias das origens que ainda têm suspeita + lista.csv

Uso (na raiz do projeto, com o ambiente ativado):
    python TREINO-LOCAL\\corrigir.py
"""
import argparse
import csv
import json
import shutil
import string
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from sintetico import (LIMPO, PACOTE, SIDE, WORK, Forma, base_of, gray_eq, merge, original_of,
                       read_polys, register)

RAIZ = Path(__file__).resolve().parent.parent
TREINO = RAIZ / "treino"
LETRAS = string.ascii_lowercase + string.ascii_uppercase


def contorno(mask):
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    c = cv2.approxPolyDP(c, 0.004 * cv2.arcLength(c, True), True).reshape(-1, 2)
    return c.astype(np.float64) if len(c) >= 3 else None


def parece_caixa(p):
    if len(p) != 4:
        return False
    w, h = np.ptp(p[:, 0]), np.ptp(p[:, 1])
    return w * h > 0 and abs(cv2.contourArea(p.astype(np.float32))) / (w * h) >= 0.97


def detectar(model, img):
    r = model.predict(img, imgsz=SIDE, conf=0.25, iou=0.7, max_det=300, verbose=False,
                      device="0", retina_masks=True)[0]
    dets = []
    if r.masks is not None:
        for m, s in zip(r.masks.data.cpu().numpy() > 0.5, r.boxes.conf.tolist()):
            c = contorno(m)
            if c is not None:
                dets.append((Forma(c, -1), s))
    return dets


def corrigir(polys, dets):
    """Correções automáticas. Devolve [(Forma, origem)] e o registro do que mudou."""
    fs = [Forma(p, 0) for p in polys]
    fs = [f for f in fs if f.a > 0]
    mudou = defaultdict(int)

    def melhor(f):
        return max((f.iou(d) for d, _ in dets), default=0.0)

    conf = [melhor(f) for f in fs]
    grandes = [f.a for f in fs if f.a >= 60]
    med = float(np.median(grandes)) if grandes else 0.0
    vivo = [True] * len(fs)
    for i, f in enumerate(fs):
        dentro = any(j != i and f.inter(o) / f.a >= 0.5 and o.a > f.a for j, o in enumerate(fs))
        if med and f.a < 0.2 * med and (dentro or conf[i] < 0.3):
            vivo[i] = False; mudou["fragmento apagado"] += 1
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            if not (vivo[i] and vivo[j]):
                continue
            inter = fs[i].inter(fs[j])
            if not inter:
                continue
            iou = inter / (fs[i].a + fs[j].a - inter)
            if iou >= 0.5 or inter / min(fs[i].a, fs[j].a) >= 0.8:
                k = i if (conf[i], fs[i].a) < (conf[j], fs[j].a) else j
                vivo[k] = False; mudou["duplicata apagada"] += 1
    out = []
    for i, f in enumerate(fs):
        if not vivo[i]:
            continue
        if parece_caixa(f.p):
            cand = [(f.iou(d), d) for d, _ in dets]
            iou, d = max(cand, key=lambda t: t[0], default=(0, None))
            if iou >= 0.5:
                out.append((Forma(d.p, 0), "modelo")); mudou["caixa trocada pelo modelo"] += 1
                continue
        out.append((f, "marcação"))
    return out, mudou


def suspeitas(itens, dets):
    fs = [f for f, _ in itens]
    grandes = [f.a for f in fs if f.a >= 60]
    med = float(np.median(grandes)) if grandes else 0.0
    flags = defaultdict(set)
    for i, f in enumerate(fs):
        if max((f.iou(d) for d, _ in dets), default=0) < 0.3:
            flags[i].add("sem modelo")
        if len(fs) >= 4 and med and f.a > 6 * med:
            flags[i].add("grande")
        if sum(1 for j, o in enumerate(fs) if j != i and f.inter(o) / o.a >= 0.6) >= 2:
            flags[i].add("grupo")
        if parece_caixa(f.p):
            flags[i].add("só caixa")
    faltam = []
    for k, (d, s) in enumerate(dets):
        if s >= 0.6 and max((d.inter(f) / d.a for f in fs), default=0) < 0.3:
            faltam.append(k)
    return flags, faltam


def projetar(polys, M_copia_ref):
    """Leva polígonos do quadro de referência para a cópia 640 (inversa da afim) e recorta."""
    Minv = cv2.invertAffineTransform(M_copia_ref)
    out = []
    for p in polys:
        q = p @ Minv[:, :2].T + Minv[:, 2]
        inteiro = abs(cv2.contourArea(q.astype(np.float32)))
        m = np.zeros((SIDE, SIDE), np.uint8)
        cv2.fillPoly(m, [np.round(q).astype(np.int32)], 1)
        vis = int(m.sum())
        if vis < 30 or inteiro <= 0 or vis / inteiro < 0.1:
            continue
        c = q if vis / inteiro > 0.995 else contorno(m)
        if c is not None:
            out.append(np.clip(c, 0, SIDE))
    return out


def escrever_yolo(caminho, polys, w, h):
    linhas = ["0 " + " ".join(f"{x / w:.6f} {y / h:.6f}" for x, y in p) for p in polys]
    caminho.write_text("\n".join(linhas) + ("\n" if linhas else ""))


def previa(img, itens, flags, dets, faltam, destino):
    im = img.copy()
    k = 1000 / max(im.shape[:2])
    im = cv2.resize(im, (round(im.shape[1] * k), round(im.shape[0] * k)))
    for i, (f, _) in enumerate(itens):
        cor = (0, 0, 255) if flags.get(i) else (0, 200, 0)
        pts = np.round(f.p * k).astype(np.int32)
        cv2.polylines(im, [pts], True, cor, 2 if flags.get(i) else 1)
        x, y = pts.min(0)
        cv2.putText(im, str(i + 1), (int(x) + 2, int(y) + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, cor, 1)
    for n, kk in enumerate(faltam):
        d = dets[kk][0]
        pts = np.round(d.p * k).astype(np.int32)
        cv2.polylines(im, [pts], True, (0, 255, 255), 2)
        x, y = pts.min(0)
        cv2.putText(im, LETRAS[n], (int(x) + 2, int(y) + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
    cv2.imwrite(str(destino), im, [cv2.IMWRITE_JPEG_QUALITY, 85])
    caixa = lambda p: [float(v) for v in (*(p.min(0) * k), *(p.max(0) * k))]
    pontos = {str(i + 1): {"caixa": caixa(f.p), "flags": sorted(flags[i])} for i, (f, _) in enumerate(itens) if flags.get(i, set()) - {"só caixa"}}
    pontos.update({LETRAS[n]: {"caixa": caixa(dets[kk][0].p), "flags": ["sem marca"]} for n, kk in enumerate(faltam)})
    destino.with_suffix(".json").write_text(json.dumps(pontos), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default=str(RAIZ / "train-limpo" / "best-limpo.pt"))
    a = ap.parse_args()
    from ultralytics import YOLO
    model = YOLO(a.modelo)
    revisao = {}
    rv = TREINO / "revisao.json"
    if rv.exists():
        revisao = json.loads(rv.read_text(encoding="utf-8"))

    for d in ("dataset-v4", "v4-fontes", "v4-revisao"):
        if (TREINO / d).exists():
            shutil.rmtree(TREINO / d)
    for s in ("train", "valid", "test"):
        for sub in ("images", "labels"):
            (TREINO / "dataset-v4" / s / sub).mkdir(parents=True)
            (TREINO / "v4-fontes" / s / sub).mkdir(parents=True)
    (TREINO / "v4-revisao").mkdir()
    shutil.copy(LIMPO / "data.yaml", TREINO / "dataset-v4" / "data.yaml")

    sift = cv2.SIFT_create(nfeatures=4000)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    total = defaultdict(int)
    lista = []

    for split in ("train", "valid", "test"):
        grupos = defaultdict(list)
        for p in (LIMPO / split / "images").glob("*.jpg"):
            grupos[base_of(p.name)].append(p)
        for base, copias in sorted(grupos.items()):
            nome = base.replace("_jpg", "").replace("_jpeg", "")
            cv2.setRNGSeed(0)   # o RANSAC sorteia: sem semente, a numeração da revisão mudaria
            copias = sorted(copias)
            orig_path = original_of(base)
            full, s = None, 1.0
            if split == "train" and orig_path.exists():
                full = cv2.imread(str(orig_path))
                H, W = full.shape[:2]
                s = WORK / max(H, W)
                ref = cv2.resize(full, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA)
            elif split == "train":
                def chave(img):
                    ps = read_polys(img.parent.parent / "labels" / (img.stem + ".txt"))
                    em_pe = sum(1 for p in ps if np.ptp(p[:, 1]) > np.ptp(p[:, 0])) / max(1, len(ps))
                    return (em_pe >= 0.5, len(ps))
                ref = cv2.imread(str(max(copias, key=chave)))
            else:
                ref = cv2.imread(str(copias[0]))

            # 1. casar as cópias com a referência e juntar as marcações
            casadas, polys = [], []
            if split == "train":
                kd = sift.detectAndCompute(gray_eq(ref), None)
                for idx, cp in enumerate(copias):
                    M = register(sift, matcher, kd, cv2.imread(str(cp)))
                    if M is None:
                        continue
                    casadas.append((cp, M))
                    for p in read_polys(cp.parent.parent / "labels" / (cp.stem + ".txt")):
                        polys.append(((p * SIDE) @ M[:, :2].T + M[:, 2], len(casadas) - 1))
                if len(casadas) < 2:
                    total["origens sem casar (marcações mantidas)"] += 1
                    for cp in copias:
                        shutil.copy(cp, TREINO / "dataset-v4" / split / "images" / cp.name)
                        shutil.copy(cp.parent.parent / "labels" / (cp.stem + ".txt"),
                                    TREINO / "dataset-v4" / split / "labels" / (cp.stem + ".txt"))
                    continue
                juntas = merge(polys, len(casadas))
            else:
                casadas = [(copias[0], np.float64([[1, 0, 0], [0, 1, 0]]))]
                juntas = [p * SIDE for p in read_polys(copias[0].parent.parent / "labels" / (copias[0].stem + ".txt"))]

            # 2. correções automáticas
            dets = detectar(model, ref)
            itens, mudou = corrigir(juntas, dets)
            for k, v in mudou.items():
                total[k] += v

            # 3. decisões da revisão
            dec = revisao.get(nome, {})
            flags, faltam = suspeitas(itens, dets)
            if dec:
                apagar = {i - 1 for i in dec.get("apagar", [])}
                trocar = {i - 1 for i in dec.get("trocar", [])}
                novos = []
                for i, (f, o) in enumerate(itens):
                    if i in apagar:
                        total["revisão: apagado"] += 1
                        continue
                    if i in trocar:
                        cand = max(((f.iou(d), d) for d, _ in dets), key=lambda t: t[0], default=(0, None))
                        if cand[1] is not None:
                            novos.append((Forma(cand[1].p, 0), "modelo")); total["revisão: trocado"] += 1
                            continue
                    novos.append((f, o))
                for letra in dec.get("adicionar", []):
                    n = LETRAS.index(letra)
                    if n < len(faltam):
                        novos.append((dets[faltam[n]][0], "modelo")); total["revisão: adicionado"] += 1
                itens = novos
                flags, faltam = {}, []

            final = [f.p for f, _ in itens]
            total["origens"] += 1
            total["contornos finais"] += len(final)

            # 4. projetar em cada cópia
            for cp, M in casadas:
                shutil.copy(cp, TREINO / "dataset-v4" / split / "images" / cp.name)
                escrever_yolo(TREINO / "dataset-v4" / split / "labels" / (cp.stem + ".txt"), projetar(final, M), SIDE, SIDE)
            if split == "train":
                for cp in copias:
                    if all(cp != c for c, _ in casadas):
                        total["cópias sem casar (descartadas)"] += 1

            # 5. a imagem de origem para o Roboflow
            fonte = TREINO / "v4-fontes" / split
            if full is not None:
                shutil.copy(orig_path, fonte / "images" / orig_path.name)
                escrever_yolo(fonte / "labels" / (orig_path.stem + ".txt"), [p / s for p in final], full.shape[1], full.shape[0])
            else:
                cv2.imwrite(str(fonte / "images" / f"{nome}.jpg"), ref, [cv2.IMWRITE_JPEG_QUALITY, 95])
                escrever_yolo(fonte / "labels" / f"{nome}.txt", final, ref.shape[1], ref.shape[0])

            # 6. prévia, se ainda há suspeita
            n_flags = sum(1 for v in flags.values() if v - {"só caixa"})
            if n_flags or faltam:
                previa(ref, itens, flags, dets, faltam, TREINO / "v4-revisao" / f"{nome}.jpg")
                resumo = defaultdict(int)
                for v in flags.values():
                    for f in v:
                        resumo[f] += 1
                lista.append({"origem": nome, "split": split, "contornos": len(final),
                              "suspeitos": n_flags, "sem marca": len(faltam),
                              "detalhe": ", ".join(f"{k} {v}" for k, v in sorted(resumo.items())),
                              "suspeitos_ids": " ".join(str(i + 1) for i, v in sorted(flags.items()) if v - {"só caixa"})})
        print(f"{split}: {len(grupos)} origens", flush=True)

    lista.sort(key=lambda r: -(r["suspeitos"] + r["sem marca"]))
    if lista:
        with open(TREINO / "v4-revisao" / "lista.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(lista[0]), delimiter=";")
            w.writeheader(); w.writerows(lista)
    print("\nresumo:", dict(total))
    print(f"origens para revisar: {len(lista)}")


if __name__ == "__main__":
    main()
