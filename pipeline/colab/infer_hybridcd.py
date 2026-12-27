"""FOTBCD に、変化を直接見つけるモデル（HybridSiam-CD）をかけて、変化の確率を保存する（NVIDIA の GPU か、Mac の GPU で実行する）。

今の方式（前後の写真で別々に建物を見つけて比べる）と比べる試し。アプリの推論は変えていない。
モデル: FOTBCD の作者の基準モデル（github abdelpy/FOTBCD-datasets。コードは MIT）。土台は DINOv3（衛星写真版の ViT-L）と ResNet34。
  - 組み立てのコード（model.py）は、版とハッシュを固定して Colab に取得する（2026-12-27 に全文を読んだ版）。
  - 重みは作者の Google Drive から取得し、大きさとハッシュを照合する。weights_only=True で読むので、重みの中のコードは動かない。
  - 重みの利用条件は書かれていない。中に DINOv3（DINOv3 License）を含む。
  - 学習は 25 県で、val・test の 3 県は入っていない。ただし、作者は val の成績で版を選んでいる（val の値は少し有利に出る）。
入力: 作者の評価（dataset.py・evaluate.py）と同じ。512 px を 256 px の 4 枚に切り、0〜1 にしてから ImageNet の平均と標準偏差で正規化する。
出力: 変化（新築か取り壊し）の確率。新築と取り壊しは区別しない（採点の pipeline/evaluate_change.py が、後の写真の建物と重ねる）。
条件は infer_flairhub.py と同じ native（0.2 m/px のまま）と lowres（256 px に縮小して 512 px に戻す）。
出力: <条件>/{番号}_change_512.npy（float16）と <条件>/meta.json。
アプリの写真（IGN の配信タイル）で測るときは、組の升目に並べ直した画像の tar（fotbcd_tiles --photos）を Colab へ送り、
その記録を colab_source(PART, photos=記録) で渡す。条件は ign_tiles の 1 つ（拡大は、並べ直すときに済んでいる）。val だけ。
アプリの地区そのもの（正解は無い）は、記録に areas（番号の順の地区 id）を入れて渡す。FOTBCD の組とは、出力の置き場と記録の dataset を分ける。

PART は setup・data・infer（流れは infer_flairhub.py と同じ。実行役は colab_source(PART) の文字列を実行する）。
先頭に行が付くので、このファイルでは from __future__ を使わない。
test は 1 回だけ使う（ADR 0015）。colab_source(PART, "test") と書いたときだけ動く（条件は infer_fotbcd.py と同じ）。
"""

import importlib.metadata
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import time
from pathlib import Path

try:
    import infer_fotbcd as base  # Colab: colab_source が先に読み込む
except ModuleNotFoundError:
    from pipeline.colab import infer_fotbcd as base

CODE = {
    "repo": "abdelpy/FOTBCD-datasets",
    "revision": "26daefbaec07b5bdd49ee65a84f4113c1913b108",
    "file": "model.py",
    "bytes": 14_421,
    "sha256": "cacddf945e3e4f4f052aa9d8c9ad0da64ce7cd429699190608380b5b73035515",
}
WEIGHTS = {
    "source": "Google Drive（FOTBCD-release/checkpoints/fotbcd/best.pth）",
    "drive_id": "1xa6P2Dk6Cp3DJZ6wLnF7JTg2lmYS2dOo",
    "bytes": 1_317_507_030,  # 配布元にハッシュの公開が無いので、2026-12-27 に取得した物の値で固定する
    "sha256": "01fde316902691e7c97dfb468570611870f916de6e1e70aaf671caea10610eed",
}
ENCODER = "vit_large_patch16_dinov3.sat493m"
TIMM_VERSION = "1.0.20"  # 作者の environment.yml の版
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
CONDITIONS = {"native": None, "lowres": 256}  # 値は、一度縮小するときの一辺（infer_flairhub.py と同じ）
IMAGE_PX = base.IMAGE_PX
TILE_PX = 256
BATCH = 8  # 組の数（1 組は 256 px の 4 枚）
CODE_PATH = "/content/hybridcd_model.py"
WEIGHTS_PATH = "/content/hybridcd_best.pth"
OUT_DIR = "/content/hybridcd_probs"
PHOTOS_TAR = "/content/hybridcd_photos.tar"


def job_of(split="val", photos=None):
    """(画像の tar, 出力の置き場, 条件)。photos は、アプリの写真の tar の記録（fotbcd_tiles --photos が書く JSON）。"""
    dataset = base.dataset_of(split)
    if photos is None:
        tar_path, out_dir, _ = base.work_paths(split, OUT_DIR, "")  # 詰める処理は無い（実行役が持ち帰る）
        return tar_path, out_dir, CONDITIONS
    if split == "val" and "areas" in photos:
        return PHOTOS_TAR, f"{OUT_DIR}_areas", {photos["condition"]: None}
    if split != "val" or photos["dataset"]["sha256"] != dataset["sha256"]:
        raise ValueError("アプリの写真で測るのは、val の組だけ")
    return PHOTOS_TAR, f"{OUT_DIR}_photos", {photos["condition"]: None}


def colab_source(part, split="val", photos=None):
    """Colab で 1 回に実行するソース。infer_fotbcd.py をモジュールとして読み込み、PART（要るときは SPLIT・PHOTOS も）を置いて、このファイルを続ける。"""
    job_of(split, photos)  # 流せない分割なら、Colab へ送る前に止める
    here = Path(__file__).resolve()
    shared = (here.parent / "infer_fotbcd.py").read_text(encoding="utf-8")
    return (
        "import sys, types\n"
        "_shared = types.ModuleType('infer_fotbcd')\n"
        f"exec(compile({shared!r}, 'infer_fotbcd', 'exec'), _shared.__dict__)\n"
        "sys.modules['infer_fotbcd'] = _shared\n"
        f"PART = {part!r}\n"
        + ("" if split == "val" else f"SPLIT = {split!r}\n")
        + ("" if photos is None else f"PHOTOS = {photos!r}\n")
        + here.read_text(encoding="utf-8")
    )


def output_name(key):
    return f"{key}_change_{IMAGE_PX}.npy"


def load_image(tf, member, low_px):
    """画像 → (512, 512, 3) の float32（正規化済み）。low_px があれば、その一辺に縮小してから 512 に戻す。"""
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(tf.extractfile(member).read())).convert("RGB")
    if img.size != (IMAGE_PX, IMAGE_PX):
        raise ValueError(f"画像の大きさが違う: {img.size}: {member.name}")
    if low_px:
        img = img.resize((low_px, low_px), Image.BICUBIC).resize((IMAGE_PX, IMAGE_PX), Image.BICUBIC)
    return (np.asarray(img, dtype=np.float32) / 255.0 - np.array(MEAN, np.float32)) / np.array(STD, np.float32)


def to_tiles(images):
    """(N, 512, 512, C) → (N×4, 256, 256, C)。作者の評価と同じ、重ならない 4 枚（左上・右上・左下・右下の順）。"""
    n, h, w, c = images.shape
    rows, cols = h // TILE_PX, w // TILE_PX
    tiles = images.reshape(n, rows, TILE_PX, cols, TILE_PX, c).transpose(0, 1, 3, 2, 4, 5)
    return tiles.reshape(n * rows * cols, TILE_PX, TILE_PX, c)


def from_tiles(tiles):
    """to_tiles の逆（確率は 1 チャンネル）。(N×4, 256, 256) → (N, 512, 512)。"""
    side = IMAGE_PX // TILE_PX
    n = len(tiles) // (side * side)
    return tiles.reshape(n, side, side, TILE_PX, TILE_PX).transpose(0, 1, 3, 2, 4).reshape(n, IMAGE_PX, IMAGE_PX)


def run_infer(tar_path, out_dir, predict, *, conditions=CONDITIONS, batch=BATCH, budget_s=base.BUDGET_S, clock=time.monotonic):
    """まだ無い出力を推論して保存する。predict は 前と後の (M, 256, 256, 3) の正規化済み → (M, 256, 256) の変化の確率。

    時間の上限を超えたら、次の束を始めずに戻る（1 回の呼び出しで、少なくとも 1 束は進む）。
    """
    import numpy as np

    out = Path(out_dir)
    start = clock()
    done = 0
    with tarfile.open(tar_path, "r:") as tf:
        members = base.image_members(tf)
        keys = sorted({key for key, _ in members})
        todo = {}
        for condition in conditions:
            (out / condition).mkdir(parents=True, exist_ok=True)
            todo[condition] = [k for k in keys if not (out / condition / output_name(k)).is_file()]
        pending = sum(len(v) for v in todo.values())
        batches = ((c, todo[c][i : i + batch]) for c in conditions for i in range(0, len(todo[c]), batch))
        for condition, items in batches:
            if done and clock() - start >= budget_s:
                break
            before, after = (
                to_tiles(np.stack([load_image(tf, members[(k, side)], conditions[condition]) for k in items]))
                for side in base.SIDES
            )
            probs = np.asarray(predict(before, after))
            if probs.shape != before.shape[:3]:
                raise ValueError(f"推論の出力の形が違う: {probs.shape}")
            if not (np.isfinite(probs).all() and probs.min() >= 0 and probs.max() <= 1):
                raise ValueError("推論の出力が 0〜1 の外か、NaN がある")
            for key, p in zip(items, from_tiles(probs)):
                base._save(out / condition / output_name(key), p.astype(np.float16))
            done += len(items)
    return {
        "done": done,
        "remaining": pending - done,
        "total": len(keys) * len(conditions),
        "seconds": round(clock() - start, 1),
    }


def write_meta(out_dir, environment, total, dataset=base.DATASET, *, conditions=CONDITIONS, photos=None):
    """条件ごとの meta.json。total は run_infer の total（条件の全部の合計）。"""
    for condition, low_px in conditions.items():
        meta = {
            "model": "HybridSiam-CD",
            "code": CODE,
            "weights": WEIGHTS,
            "encoder": ENCODER,
            "probability": "sigmoid of 1 output (change: new or demolished)",
            "normalization": {"input": "RGB 0-1", "mean": list(MEAN), "std": list(STD)},
            "tiles": f"{TILE_PX} px, no overlap",
            "condition": condition,
            "resize": f"PIL BICUBIC 512 -> {low_px} -> 512 px" if low_px else "none",
            "sizes": [IMAGE_PX],
            "batch": BATCH,
            "dataset": dataset,
            "arrays": total // len(conditions),
            **({} if photos is None else {"photos": photos}),
            **environment,
        }
        Path(out_dir, condition, "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def _installed(package):
    """入っている版。無ければ None。"""
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _load_predict():
    """GPU にモデルを読み込んで、predict と、記録する実行環境を返す。"""
    import numpy as np
    import timm
    import torch

    device, device_name = base.pick_device(torch)
    if timm.__version__ != TIMM_VERSION:
        raise RuntimeError(f"版が違う: timm {timm.__version__}。新しいランタイムで PART=setup から実行する")
    for path, spec in ((CODE_PATH, CODE), (WEIGHTS_PATH, WEIGHTS)):
        if not base._matches(path, spec["bytes"], spec["sha256"]):
            raise RuntimeError(f"{Path(path).name} が無いか、違う。先に PART=setup を実行する")

    spec = importlib.util.spec_from_file_location("hybridcd_model", CODE_PATH)
    code = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(code)
    model = code.HybridChangeDetector(encoder_name=ENCODER, pretrained=False)
    checkpoint = torch.load(WEIGHTS_PATH, map_location="cpu", weights_only=True)
    model.load_state_dict(checkpoint.get("model", checkpoint), strict=True)
    model.to(device).eval()

    def tensor(tiles):
        return torch.from_numpy(np.ascontiguousarray(tiles.transpose(0, 3, 1, 2))).to(device)

    def predict(before, after):
        with torch.no_grad(), torch.amp.autocast("cuda", enabled=device == "cuda"):  # 作者の評価と同じ半精度。Mac は、ふつうの精度
            logits = model(tensor(before), tensor(after))
        return torch.sigmoid(logits.float())[:, 0].cpu().numpy()

    environment = {"torch": torch.__version__, "timm": timm.__version__, "device": device_name}
    return predict, environment


def run_part(part, split="val", photos=None):
    dataset = base.dataset_of(split)
    tar_path, out_dir, conditions = job_of(split, photos)
    if part == "setup":
        if _installed("timm") != TIMM_VERSION:  # Mac では、専用のフォルダに入れた物を先に見せるので、入れ直さない
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", f"timm=={TIMM_VERSION}"], check=True)
        code_url = f"https://raw.githubusercontent.com/{CODE['repo']}/{CODE['revision']}/{CODE['file']}"
        base.download(code_url, CODE_PATH, nbytes=CODE["bytes"], sha256=CODE["sha256"])
        # confirm=t は、大きいファイルをブラウザで取るときの「ウイルスを調べられない」の確認に当たる（中身はハッシュで照合する）
        drive_url = f"https://drive.usercontent.google.com/download?id={WEIGHTS['drive_id']}&export=download&confirm=t"
        base.download(drive_url, WEIGHTS_PATH, nbytes=WEIGHTS["bytes"], sha256=WEIGHTS["sha256"])
        _, environment = _load_predict()
        print("SETUP", json.dumps(environment, ensure_ascii=False))
    elif part == "data" and photos is not None:
        if not base._matches(tar_path, photos["bytes"], photos["sha256"]):
            raise RuntimeError("アプリの写真の tar が無いか、記録と違う。実行役が送り直す")
        print("DATA", json.dumps({"pairs": photos["pairs"], "bytes": photos["bytes"], "sha256": "ok"}))
    elif part == "data":
        base.run_part("data", split)
    elif part == "infer":
        predict, environment = _load_predict()
        result = run_infer(tar_path, out_dir, predict, conditions=conditions)
        if photos is not None and "areas" in photos:
            dataset = photos["dataset"]
        if result["remaining"] == 0:
            write_meta(out_dir, environment, result["total"], dataset, conditions=conditions, photos=photos)
        print("INFER", json.dumps(result))
    else:
        raise ValueError(f"PART は setup・data・infer のどれか: {part!r}")


if "PART" in globals():  # Colab: colab_source が置く
    run_part(globals()["PART"], globals().get("SPLIT", "val"), globals().get("PHOTOS"))
