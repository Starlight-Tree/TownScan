"""BDAPPV の IGN の写真（検証用とテスト用）に、屋根の太陽光パネルの分割モデルをかける（Colab の T4 で実行する。plan の §4.2 の段 2・仕様 §6.3）。

モデル・組み立て・正規化は infer_panels_app.py（段 1）と同じ。写真は 400×400 px（0.2 m/px）のまま入れる。
データ: Hugging Face の gabrielkasmi/bdappv の ign/（作者の配布。検証用とテスト用の parquet 4 個だけ。学習用と Google の写真は取らない）。
区分: 配布元が分けたもの（列 split）。県の一覧・枚数・マスクの数を、配布元の値と照合する。
出力: {val|test}_{番号}_prob.png（パネルの確率を 1% 刻みで切り捨てた 0〜100）・_mask.png（正解。ある写真だけ）・_photo.jpg・meta.json。
  全画素の確率が残るので、閾値は 0.01 刻みで選び直せる。

実行役は colab_source(PART) の文字列を、順に実行する（1 回の実行は約 300 秒まで）。先頭に行が付くので、このファイルでは from __future__ を使わない。
  PART=setup : モデルの重みの取得と読み込み（GPU が無ければ止める）
  PART=data  : parquet の取得。時間の上限で区切るので、remaining が 0 になるまで繰り返す
  PART=list  : 区分の枚数と、使うマスクの全部を確かめる。想定と違えば止める
  PART=infer : 推論。時間の上限で区切って保存するので、remaining が 0 になるまで繰り返す
  PART=pack  : 出力を tar と、ハッシュの一覧にする
取り出したあとは、手元で照合して展開する（repo の直下で）:
  python3 -B -m pipeline.colab.infer_bdappv unpack <取り出したフォルダ> data/bdappv/ign
"""

import io
import json
import os
import re
import sys
import time
from collections import Counter, namedtuple
from pathlib import Path

try:
    import infer_panels_app as panels  # Colab: colab_source が先に読み込む
except ModuleNotFoundError:
    from pipeline.colab import infer_panels_app as panels

base = panels.base

DATASET = {"repo": "gabrielkasmi/bdappv", "revision": "b25145710c114dca17ea340d660c0a760f05d2f3"}
# 区分ごとのファイル（大きさと SHA-256 は、2026-12-26 に Hugging Face の API で確認）
FILES = {
    "val": (
        {"file": "ign/validation-00000-of-00002.parquet", "bytes": 438_116_323, "sha256": "d584d490e8bf4d74eb338e19d2422645988726847ab973b5728820e65b39cd3e"},
        {"file": "ign/validation-00001-of-00002.parquet", "bytes": 437_969_029, "sha256": "1dc4b5159a7841ac6d92237999d0409b94fc3b352ff6c4a7d8945bac19de25e6"},
    ),
    "test": (
        {"file": "ign/test-00000-of-00002.parquet", "bytes": 347_552_108, "sha256": "58a4404d27a8da51dd34a9610b0018616a66b516c0fdd91a32120eb4a171666c"},
        {"file": "ign/test-00001-of-00002.parquet", "bytes": 345_113_786, "sha256": "e9760e9e682c8379783a068a32f9fb466fcbf78160c85537822d2502ad1b2c55"},
    ),
}  # fmt: skip
# 県と枚数は配布元の README、マスクの数は配布元の統計（datasets-server）の値（2026-12-26 に確認）
SPLITS = {
    "val": {"departments": (3, 9, 11, 23, 44, 47, 52, 54, 59, 66, 72, 82, 88, 92), "photos": 3206, "with_mask": 1357},
    "test": {"departments": (2, 4, 6, 15, 16, 32, 38, 42, 51, 64, 67, 85, 91), "photos": 2593, "with_mask": 1239},
}
INDEX_COLUMNS = ("identifiant", "split", "departement", "has_mask")
IMAGE_COLUMNS = ("identifiant", "image", "mask")
IMAGE_PX = 400
LEVELS = 100  # 確率 1.0 を表す整数
JPEG_QUALITY = 75
BATCH = 8
DATA_DIR = "/content/bdappv"
OUT_DIR = "/content/bdappv_ign"
PACK_DIR = "/content/bdappv_pack"
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_OUTPUT_RE = re.compile(r"^((val|test)_[A-Za-z0-9_-]+_(prob\.png|mask\.png|photo\.jpg)|meta\.json)$")

Sample = namedtuple("Sample", "split id departement has_mask")


def colab_source(part):
    shared = ("infer_fotbcd", "infer_flairhub", "infer_flairhub_app", "infer_panels_app")
    return panels.photos.bundle(__file__, shared, part, ())


# ---- 取得と読み込み ----

def local_path(data_dir, spec):
    return Path(data_dir) / Path(spec["file"]).name


def fetch_files(data_dir, *, download=base.download, budget_s=base.BUDGET_S, clock=time.monotonic):
    """parquet を順に取得する。大きさと SHA-256 が合うものは取り直さない（照合は download がする）。

    時間の上限を超えたら、次のファイルを始めずに戻る（1 回の呼び出しで、少なくとも 1 つは取得する）。
    """
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    start = clock()
    specs = [spec for files in FILES.values() for spec in files]
    fetched = checked = 0
    for spec in specs:
        if fetched and clock() - start >= budget_s:
            break
        url = base.hf_url({**DATASET, **spec}, "datasets/")
        fetched += download(url, local_path(data_dir, spec), nbytes=spec["bytes"], sha256=spec["sha256"])
        checked += 1
    return {"fetched": fetched, "remaining": len(specs) - checked, "seconds": round(clock() - start, 1)}


def read_rows(path, columns, batch):
    """parquet の行を、batch 行ずつの dict の一覧で返す（全部を一度に読み込まない）。pyarrow は Colab に入っている。"""
    import pyarrow.parquet as pq

    for rows in pq.ParquetFile(path).iter_batches(batch_size=batch, columns=list(columns)):
        yield rows.to_pylist()


def _rows(data_dir, split, columns, batch):
    for spec in FILES[split]:
        path = local_path(data_dir, spec)
        if not path.is_file():
            raise FileNotFoundError(f"データが無い。先に PART=data を remaining 0 まで実行する: {path}")
        yield from read_rows(path, columns, batch)


def read_index(data_dir):
    """検証用とテスト用の写真の一覧（区分・番号の順）と、区分ごとの数。配布元の値と違えば止める。"""
    samples, seen = [], set()
    for split, spec in SPLITS.items():
        for rows in _rows(data_dir, split, INDEX_COLUMNS, 1000):
            for row in rows:
                key, department = row["identifiant"], row["departement"]
                if not _ID_RE.fullmatch(key or "") or key in seen:
                    raise ValueError(f"写真の番号が、使えない形か、重なっている: {key!r}")
                if row["split"] != split or department not in spec["departments"]:
                    raise ValueError(f"区分か県が、配布元の説明と違う: {key}（{split} のファイルに {row['split']}・{department} 県）")
                seen.add(key)
                samples.append(Sample(split, key, department, bool(row["has_mask"])))
    counts = Counter(s.split for s in samples) + Counter(f"{s.split}_with_mask" for s in samples if s.has_mask)
    expected = {name: n for split, spec in SPLITS.items() for name, n in ((split, spec["photos"]), (f"{split}_with_mask", spec["with_mask"]))}
    if dict(counts) != expected:
        raise ValueError(f"区分ごとの枚数が、配布元の値と違う: {dict(counts)}（期待 {expected}）")
    order = list(SPLITS)
    return sorted(samples, key=lambda s: (order.index(s.split), s.id)), dict(counts)


def _image_bytes(row, column, sample):
    """画像の列の中身。マスクは、has_mask と食い違えば止める。"""
    data = (row[column] or {}).get("bytes")
    wanted = column == "image" or sample.has_mask
    if bool(data) != wanted:
        raise ValueError(f"{column} の列の中身が、has_mask と合わないか、無い: {sample.id}")
    return data


def load_photo(data, name):
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    if img.size != (IMAGE_PX, IMAGE_PX):
        raise ValueError(f"写真の大きさが違う: {img.size}: {name}")
    return img


def load_mask(data, name):
    """正解のマスク → (400, 400) の bool。0 と 255 のほかの値があれば止める。"""
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("L")
    if img.size != (IMAGE_PX, IMAGE_PX):
        raise ValueError(f"マスクの大きさが違う: {img.size}: {name}")
    a = np.asarray(img)
    if not np.isin(a, (0, 255)).all():
        raise ValueError(f"マスクの値が 0 と 255 だけではない: {np.unique(a)[:10].tolist()}: {name}")
    return a == 255


def list_dataset(data_dir):
    """区分の枚数と、使うマスクの全部を、推論の前に確かめる。"""
    samples, counts = read_index(data_dir)
    of = {s.id: s for s in samples}
    empty = []
    for split in SPLITS:
        for rows in _rows(data_dir, split, ("identifiant", "mask"), 100):
            for row in rows:
                data = _image_bytes(row, "mask", of[row["identifiant"]])
                if data and not load_mask(data, row["identifiant"]).any():
                    empty.append(row["identifiant"])
    return {"counts": counts, "empty_masks": empty}


# ---- 推論と保存 ----

def to_levels(prob):
    """確率 → 1% 刻みで切り捨てた整数。0.01 の倍数の閾値 t では、値 >= 100t が、確率 >= t と同じになる。"""
    import numpy as np

    return np.floor(np.asarray(prob, dtype=np.float64) * LEVELS).astype(np.uint8)


def output_path(out_dir, split, key, kind):
    return Path(out_dir) / f"{split}_{key}_{kind}.{'jpg' if kind == 'photo' else 'png'}"


def _save_image(path, img, **options):
    """書きかけのファイルを、出力の名前で残さない。"""
    tmp = Path(f"{path}.tmp")
    img.save(tmp, format="JPEG" if path.suffix == ".jpg" else "PNG", **options)
    os.replace(tmp, path)


def _infer_batch(items, out, predict):
    """(Sample, 行) の束を推論して保存する。"""
    import numpy as np
    from PIL import Image

    photos = [load_photo(_image_bytes(row, "image", s), s.id) for s, row in items]
    masks = [_image_bytes(row, "mask", s) for s, row in items]
    probs = np.asarray(predict(np.stack([panels.model_input(p) for p in photos])))
    if probs.shape != (len(items), IMAGE_PX, IMAGE_PX):
        raise ValueError(f"推論の出力の形が違う: {probs.shape}")
    if not (np.isfinite(probs).all() and probs.min() >= 0 and probs.max() <= 1):
        raise ValueError("推論の出力が 0〜1 の外か、NaN がある")
    for (s, _), photo, mask, prob in zip(items, photos, masks, probs):
        _save_image(output_path(out, s.split, s.id, "photo"), photo, quality=JPEG_QUALITY)
        if mask:
            _save_image(output_path(out, s.split, s.id, "mask"), Image.fromarray(load_mask(mask, s.id).astype(np.uint8) * 255))
        # 確率は最後に書く。これがあれば、その写真は済み
        _save_image(output_path(out, s.split, s.id, "prob"), Image.fromarray(to_levels(prob)), optimize=True)


def run_infer(data_dir, out_dir, predict, *, batch=BATCH, budget_s=base.BUDGET_S, clock=time.monotonic):
    """まだ無い出力を推論して保存する。predict は (N, 400, 400, 3) の正規化済み → (N, 400, 400) のパネルの確率。

    時間の上限を超えたら、次の束を始めずに戻る（1 回の呼び出しで、少なくとも 1 束は進む）。戻り値は (進み, 写真の一覧)。
    """
    start = clock()
    samples, _ = read_index(data_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    of = {s.id: s for s in samples}
    todo = {s.id for s in samples if not output_path(out, s.split, s.id, "prob").is_file()}
    total = len(todo)
    for split in SPLITS:
        if not any(of[key].split == split for key in todo):
            continue  # 済んだ区分は、読み直さない
        for rows in _rows(data_dir, split, IMAGE_COLUMNS, batch):
            items = [(of[row["identifiant"]], row) for row in rows if row["identifiant"] in todo]
            if not items:
                continue
            if len(todo) < total and clock() - start >= budget_s:
                break
            _infer_batch(items, out, predict)
            todo -= {s.id for s, _ in items}
    progress = {"done": total - len(todo), "remaining": len(todo), "total": len(samples), "seconds": round(clock() - start, 1)}
    return progress, samples


def write_meta(out_dir, environment, samples):
    meta = {
        "target": "bdappv_ign",
        "model": panels.MODEL["repo"],
        "model_revision": panels.MODEL["revision"],
        "model_file": panels.MODEL["file"],
        "model_sha256": panels.MODEL["sha256"],
        "architecture": "torchvision deeplabv3_resnet101 (1 output)",
        "probability": f"sigmoid, floor(p * {LEVELS})",
        "normalization": {"input": "RGB 0-1", "mean": list(panels.MEAN), "std": list(panels.STD)},
        "resize": "none",
        "batch": BATCH,
        "data": {**DATASET, "files": [spec for files in FILES.values() for spec in files]},
        "splits": {split: list(spec["departments"]) for split, spec in SPLITS.items()},
        "samples": [s._asdict() for s in samples],
        **environment,
    }
    Path(out_dir, "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def pack(out_dir, pack_dir):
    """出力を tar にする。写真 1 枚につき、確率・写真・（あれば）マスクがそろっていなければ止める。"""
    meta_path = Path(out_dir, "meta.json")
    if not meta_path.is_file():
        raise ValueError("meta.json が無い。推論（PART=infer）が remaining 0 になっていない")
    samples = json.loads(meta_path.read_text(encoding="utf-8"))["samples"]
    expected = sum(2 + s["has_mask"] for s in samples) + 1
    return base.pack(out_dir, pack_dir, output_re=_OUTPUT_RE, expected=expected)


def unpack(pack_dir, dest_dir):
    return base.unpack(pack_dir, dest_dir, output_re=_OUTPUT_RE)


def run_part(part):
    if part == "setup":
        panels.run_part("setup", ())
    elif part == "data":
        print("DATA", json.dumps(fetch_files(DATA_DIR)))
    elif part == "list":
        print("LIST", json.dumps(list_dataset(DATA_DIR), ensure_ascii=False))
    elif part == "infer":
        predict, environment = panels._load_predict()
        Path(OUT_DIR, "meta.json").unlink(missing_ok=True)  # 途中で止まったときに、前の meta.json で詰めない
        progress, samples = run_infer(DATA_DIR, OUT_DIR, predict)
        if progress["remaining"] == 0:
            write_meta(OUT_DIR, environment, samples)
        print("INFER", json.dumps(progress))
    elif part == "pack":
        print("PACK", json.dumps(pack(OUT_DIR, PACK_DIR)))
    else:
        raise ValueError(f"PART は setup・data・list・infer・pack のどれか: {part!r}")


def cli(argv):
    if len(argv) == 3 and argv[0] == "unpack":
        print(f"展開した: {unpack(argv[1], argv[2])} ファイル → {argv[2]}")
        return 0
    print("使い方: python3 -B -m pipeline.colab.infer_bdappv unpack <取り出したフォルダ> <展開先>", file=sys.stderr)
    return 2


if "PART" in globals():  # Colab: colab_source が置く
    run_part(globals()["PART"])
elif __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:]))
