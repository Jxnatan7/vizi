"""Treino local do vizi-seg (YOLOv8n-seg) — ajuste fino a partir do modelo do app.

Uso (na raiz do projeto, com o ambiente ativado):
    python TREINO-LOCAL\\treinar.py validar  --modelo train-limpo\\best-limpo.pt
    python TREINO-LOCAL\\treinar.py treinar  --nome vizi-seg-fino-local
    python TREINO-LOCAL\\treinar.py retomar  --nome vizi-seg-fino-local
    python TREINO-LOCAL\\treinar.py adotar   --pesos C:\\caminho\\last.pt --nome vizi-seg-limpo-fino

- validar: a nota (mAP) de um .pt nas 101 fotos de validação.
- treinar: ajuste fino — a receita do GUIA.md, seção 6.
- retomar: continua de runs\\<nome>\\weights\\last.pt depois de uma queda.
- adotar:  prepara um last.pt vindo de outro lugar (Colab) para retomar aqui:
           troca os caminhos do Colab pelos desta máquina dentro do arquivo.

O `if __name__ == "__main__"` é obrigatório no Windows: os workers do
carregador de dados são processos novos que reimportam este arquivo.
"""
import argparse
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "treino" / "dataset-limpo" / "data.yaml"
RUNS = RAIZ / "treino" / "runs"


def validar(a):
    from ultralytics import YOLO
    m = YOLO(a.modelo).val(data=str(DADOS), split="val", imgsz=640, batch=a.batch, device=a.device,
                           plots=False, verbose=False)
    print(f"caixa mAP50-95 {m.box.map:.3f} · máscara mAP50-95 {m.seg.map:.3f}")


def treinar(a):
    from ultralytics import YOLO
    model = YOLO(a.modelo)
    model.train(
        data=str(a.dados),
        epochs=a.epocas,
        patience=a.paciencia,
        imgsz=640,              # o app sempre entrega 640 — não mudar
        batch=a.batch,          # 8 cabe com folga na RTX 3060 de 6 GB; -1 = automático
        device=a.device,
        cache="disk",           # ~4,1 GB no disco, uma vez
        workers=a.workers,
        optimizer="AdamW",
        lr0=a.lr0,              # baixa: o modelo já está ajustado
        lrf=0.1,
        cos_lr=True,
        warmup_epochs=0,        # sem aquecimento: ele desajusta um modelo pronto
        project=str(RUNS),
        name=a.nome,
        exist_ok=False,
    )


def retomar(a):
    from ultralytics import YOLO
    last = RUNS / a.nome / "weights" / "last.pt"
    YOLO(str(last)).train(resume=True)


def adotar(a):
    import torch
    destino = RUNS / a.nome / "weights"
    destino.mkdir(parents=True, exist_ok=True)
    ckpt = torch.load(a.pesos, map_location="cpu", weights_only=False)
    args = ckpt["train_args"]
    args.update(data=str(DADOS), project=str(RUNS), name=a.nome, save_dir=str(RUNS / a.nome),
                device=a.device, workers=a.workers, batch=a.batch)
    torch.save(ckpt, destino / "last.pt")
    print(f"época salva: {ckpt.get('epoch')} de {args.get('epochs')} · pronto em {destino / 'last.pt'}")
    print("se a época for -1, o otimizador foi removido (treino terminado): use 'treinar' com --modelo")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument("--device", default="0")
    comum.add_argument("--batch", type=int, default=8)
    comum.add_argument("--workers", type=int, default=4)

    p = sub.add_parser("validar", parents=[comum]); p.add_argument("--modelo", required=True); p.set_defaults(f=validar)
    p = sub.add_parser("treinar", parents=[comum])
    p.add_argument("--modelo", default=str(RAIZ / "train-limpo" / "best-limpo.pt"))
    p.add_argument("--nome", required=True)
    p.add_argument("--epocas", type=int, default=60)
    p.add_argument("--paciencia", type=int, default=30)
    p.add_argument("--lr0", type=float, default=0.0002)
    p.add_argument("--dados", default=str(DADOS), help="data.yaml (padrão: o dataset-limpo)")
    p.set_defaults(f=treinar)
    p = sub.add_parser("retomar", parents=[comum]); p.add_argument("--nome", required=True); p.set_defaults(f=retomar)
    p = sub.add_parser("adotar", parents=[comum])
    p.add_argument("--pesos", required=True); p.add_argument("--nome", required=True); p.set_defaults(f=adotar)

    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
