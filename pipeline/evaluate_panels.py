"""BDAPPV の IGN の分で、パネルの分割モデルを測る CLI（指標の定義は仕様 §6.3）。外部へは通信しない。

保存した推論の結果（pipeline/colab/infer_bdappv.py の出力）から、コマンド 1 つで同じ数字を出す。
閾値と面積の下限は val だけで選び、test は選んだ値でだけ測る。このアプリの写真でのパネルの精度ではない。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from rasterio.features import rasterize

from . import evaluate, vectorize
from .colab import infer_bdappv as inf

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data" / "bdappv"
SPLITS = tuple(inf.SPLITS)
GSD_M = 0.2  # BDAPPV の IGN の写真の 1 画素（論文の値）
THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
MIN_AREAS_M2 = (0, 1, 2, 4, 8, 16)
Setting = tuple[float, float]  # (閾値, 面積の下限 m²)
PUBLISHED_SETTING: Setting = (0.5, 0)  # 配布元の評価と同じ
PUBLISHED_BATCH = 8
PUBLISHED_TEST = {"iou": 0.735, "f1": 0.844}  # 配布ページの、IGN の test の値（ADR 0017）
SELECTED_BY = "写真ごとのパネルの有無の F1（val）"

EXAMPLES = {"false_positive": 24, "false_negative": 12, "count": 12}  # 画像に残す誤りの例の数
SHEET_ROWS = 6  # 画像 1 枚に 2 列 × 6 行
CAPTION_PX = 16
PREDICTED_COLOR = (255, 0, 0)
REFERENCE_COLOR = (0, 255, 255)


@dataclass(frozen=True)
class Blobs:
    """1 枚の写真を 1 つの閾値で切った塊。塊ごとの画素の数と、そのうち正解と重なる画素の数。"""

    pixels: np.ndarray
    hits: np.ndarray


@dataclass(frozen=True)
class Photo:
    key: str
    has_mask: bool
    ref_pixels: int
    ref_blobs: int
    blobs: dict[float, Blobs]


@dataclass(frozen=True)
class Measured:
    """1 枚の写真の、1 つの設定での数。"""

    has_mask: bool
    n_ref: int
    n_pred: int
    tp: int
    fp: int
    fn: int

    @property
    def error_kind(self) -> str | None:
        if not self.has_mask:
            return "false_positive" if self.n_pred else None
        if not self.n_pred:
            return "false_negative"
        return "count" if self.n_pred != self.n_ref else None


# ---- 読み込み ----

def load_meta(folder) -> dict:
    meta = json.loads((Path(folder) / "meta.json").read_text(encoding="utf-8"))
    if meta.get("target") != "bdappv_ign":
        raise ValueError(f"BDAPPV の推論の出力ではない: {folder}")
    return meta


def load_levels(folder, split: str, key: str) -> np.ndarray:
    """パネルの確率（0〜100 の整数）。大きさか値が違えば、壊れた推論として止める。"""
    path = inf.output_path(folder, split, key, "prob")
    with Image.open(path) as img:
        a = np.asarray(img)
    if a.shape != (inf.IMAGE_PX, inf.IMAGE_PX) or a.dtype != np.uint8 or a.max() > inf.LEVELS:
        raise ValueError(f"確率の画像の形か値が違う: {a.shape} {a.dtype} 最大 {a.max()}: {path.name}")
    return a


def load_reference(folder, split: str, sample: dict) -> np.ndarray:
    """正解のマスク。マスクの無い写真は、全部「パネルなし」。"""
    if not sample["has_mask"]:
        return np.zeros((inf.IMAGE_PX, inf.IMAGE_PX), dtype=bool)
    path = inf.output_path(folder, split, sample["id"], "mask")
    return inf.load_mask(path.read_bytes(), path.name)


# ---- 数える ----

def at_least(levels: np.ndarray, threshold: float) -> np.ndarray:
    return levels >= round(threshold * inf.LEVELS)


def min_pixels(min_area_m2: float) -> int:
    return max(1, round(min_area_m2 / GSD_M**2))


def find_blobs(mask: np.ndarray, reference: np.ndarray) -> Blobs:
    """塊（4 近傍。アプリの後処理と同じつながり方）ごとの数。"""
    parts = vectorize.components(mask) if mask.any() else []
    if not parts:
        return Blobs(np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64))
    labels = rasterize([(p.polygon, n + 1) for n, p in enumerate(parts)], out_shape=mask.shape, fill=0, dtype="int32")
    size = len(parts) + 1
    return Blobs(np.bincount(labels.ravel(), minlength=size)[1:], np.bincount(labels[reference], minlength=size)[1:])


def read_photo(key: str, has_mask: bool, levels: np.ndarray, reference: np.ndarray, thresholds: Sequence[float]) -> Photo:
    ref_blobs = len(vectorize.components(reference)) if reference.any() else 0
    blobs = {t: find_blobs(at_least(levels, t), reference) for t in thresholds}
    return Photo(key, has_mask, int(reference.sum()), ref_blobs, blobs)


def measure(photo: Photo, setting: Setting) -> Measured:
    """面積の下限より小さい塊を捨てて数える。正解の塊は捨てない。"""
    threshold, min_area_m2 = setting
    blobs = photo.blobs[threshold]
    kept = blobs.pixels >= min_pixels(min_area_m2)
    tp, predicted = int(blobs.hits[kept].sum()), int(blobs.pixels[kept].sum())
    return Measured(photo.has_mask, photo.ref_blobs, int(kept.sum()), tp, predicted - tp, photo.ref_pixels - tp)


# ---- 指標 ----

def batch_mean(measured: Sequence[Measured], batch: int = PUBLISHED_BATCH) -> dict:
    """束ごとに画素を足して IoU・F1 を出し、束の値を平均する（配布元の評価と同じ計算。端数の束も 1 つと数える）。"""
    ious, f1s = [], []
    for i in range(0, len(measured), batch):
        group = measured[i : i + batch]
        tp, fp, fn = (sum(getattr(m, k) for m in group) for k in ("tp", "fp", "fn"))
        ious.append(tp / (tp + fp + fn) if tp + fp + fn else 0.0)
        f1s.append(2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0.0)
    if not ious:
        return {"iou": None, "f1": None, "batches": 0}
    return {"iou": round(float(np.mean(ious)), 4), "f1": round(float(np.mean(f1s)), 4), "batches": len(ious)}


def pixel_total(measured: Sequence[Measured]) -> dict:
    return evaluate.pixel_metrics(*(sum(getattr(m, k) for m in measured) for k in ("tp", "fp", "fn")))


def presence_counts(measured: Sequence[Measured]) -> tuple[int, int, int, int]:
    """(正しくあり, 誤ってあり, 見落とし, 正しくなし)"""
    pairs = [(m.has_mask, m.n_pred > 0) for m in measured]
    return pairs.count((True, True)), pairs.count((False, True)), pairs.count((True, False)), pairs.count((False, False))


def presence_metrics(measured: Sequence[Measured]) -> dict:
    tp, fp, fn, tn = presence_counts(measured)
    ratio = evaluate._ratio
    return {
        "accuracy": ratio(tp + tn, tp + fp + fn + tn),
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def count_metrics(measured: Sequence[Measured]) -> dict:
    def mae(group):
        return evaluate._ratio(sum(abs(m.n_pred - m.n_ref) for m in group), len(group))

    return {
        "mae": mae(measured),
        "mae_with_mask": mae([m for m in measured if m.has_mask]),
        "mae_without_mask": mae([m for m in measured if not m.has_mask]),
        "n_ref": sum(m.n_ref for m in measured),
        "n_pred": sum(m.n_pred for m in measured),
    }


def summarize(measured: Sequence[Measured]) -> dict:
    with_mask = [m for m in measured if m.has_mask]
    return {
        "pixels": {
            "with_mask_batch_mean": batch_mean(with_mask),
            "with_mask": pixel_total(with_mask),
            "all_photos": pixel_total(measured),
        },
        "presence": presence_metrics(measured),
        "count": count_metrics(measured),
    }


def choose_setting(photos: Sequence[Photo], settings: Sequence[Setting]) -> Setting:
    """有無の F1（丸める前の値）が最大の設定。同点は 閾値が 0.5 に近い → 閾値が小さい → 面積の下限が小さい。"""

    def key(setting):
        tp, fp, fn, _ = presence_counts([measure(p, setting) for p in photos])
        f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else -1.0
        return (-f1, round(abs(setting[0] - 0.5), 6), *setting)

    return min(settings, key=key)


def _sweep_row(photos: Sequence[Photo], setting: Setting) -> dict:
    s = summarize([measure(p, setting) for p in photos])
    names = ("accuracy", "precision", "recall", "f1", "false_positive_rate")
    return {
        "threshold": setting[0],
        "min_area_m2": setting[1],
        **{f"presence_{n}": s["presence"][n] for n in names},
        "count_mae": s["count"]["mae"],
        "pixel_iou_with_mask": s["pixels"]["with_mask"]["iou"],
    }


# ---- 誤りの例 ----

def pick_examples(photos: Sequence[Photo], measured: Sequence[Measured]) -> dict[str, list[tuple[Photo, Measured]]]:
    """誤りの種類ごとの例。結果の良し悪しで選ばないよう、番号のハッシュの順に取る。"""
    picked = {}
    for kind, limit in EXAMPLES.items():
        wrong = [(p, m) for p, m in zip(photos, measured) if m.error_kind == kind]
        picked[kind] = sorted(wrong, key=lambda pm: hashlib.sha256(pm[0].key.encode()).hexdigest())[:limit]
    return picked


def _outline(draw, polygon, left: int, top: int, color, width: int) -> None:
    for ring in (polygon.exterior, *polygon.interiors):
        draw.line([(left + c, top + r) for c, r in ring.coords], fill=color, width=width)


def draw_example(folder, split: str, photo: Photo, m: Measured, setting: Setting) -> Image.Image:
    """左に写真、右に同じ写真と枠（赤が予測、水色が正解）。"""
    side = inf.IMAGE_PX
    with Image.open(inf.output_path(folder, split, photo.key, "photo")) as img:
        view = img.convert("RGB")
    cell = Image.new("RGB", (side * 2, side + CAPTION_PX))
    cell.paste(view, (0, CAPTION_PX))
    cell.paste(view, (side, CAPTION_PX))
    draw = ImageDraw.Draw(cell)
    reference = load_reference(folder, split, {"id": photo.key, "has_mask": photo.has_mask})
    if reference.any():
        for part in vectorize.components(reference):
            _outline(draw, part.polygon, side, CAPTION_PX, REFERENCE_COLOR, 2)
    mask = at_least(load_levels(folder, split, photo.key), setting[0])
    if mask.any():
        for part in vectorize.components(mask):
            if part.polygon.area >= min_pixels(setting[1]):
                _outline(draw, part.polygon, side, CAPTION_PX, PREDICTED_COLOR, 1)
    area = (m.tp + m.fp) * GSD_M**2
    draw.text((4, 2), f"{photo.key}  predicted {m.n_pred} ({area:.0f} m2)  reference {m.n_ref}", fill=(255, 255, 255))
    return cell


def write_examples(folder, split: str, out_dir, photos, measured, setting: Setting) -> dict[str, int]:
    """誤りの種類ごとに、例を並べた画像を書く。前の画像は消してから書く。戻り値は、例の数。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for kind in EXAMPLES:
        for old in out.glob(f"{kind}_*.png"):
            old.unlink()
    picked = pick_examples(photos, measured)
    per_sheet = SHEET_ROWS * 2
    for kind, items in picked.items():
        for start in range(0, len(items), per_sheet):
            cells = [draw_example(folder, split, p, m, setting) for p, m in items[start : start + per_sheet]]
            width, height = cells[0].size
            sheet = Image.new("RGB", (width * 2, height * ((len(cells) + 1) // 2)))
            for n, cell in enumerate(cells):
                sheet.paste(cell, (width * (n % 2), height * (n // 2)))
            sheet.save(out / f"{kind}_{start // per_sheet + 1:02d}.png")
    return {kind: len(items) for kind, items in picked.items()}


# ---- 評価 ----

def chosen_on_val(settings_path, meta: dict) -> Setting:
    """val の結果のファイルから、選んだ設定を読む。別のモデルか、データの別の版で選んだ値なら止める。"""
    path = Path(settings_path)
    if not path.is_file():
        raise FileNotFoundError(f"val の結果が無い。先に --split val を流す（test の結果で設定を選ばない）: {path}")
    val = json.loads(path.read_text(encoding="utf-8"))
    if val["dataset"]["split"] != "val":
        raise ValueError(f"val の結果ではない: {path}")
    if (val["inference"]["model_sha256"], val["dataset"]["revision"]) != (meta["model_sha256"], meta["data"]["revision"]):
        raise ValueError(f"設定を選んだときと、モデルかデータの版が違う: {path}")
    return val["chosen"]["threshold"], val["chosen"]["min_area_m2"]


def _notes(split: str, setting: Setting) -> list[str]:
    notes = [
        "BDAPPV の写真の値。このアプリの写真でのパネルの精度ではない（未測定）。",
        "マスクの無い写真は、設備の登録がある場所の写真で、見た人がパネルを確かめられなかったもの。見落とされたパネルが混ざりうる。",
        "マスクのある写真が約半分で、街の屋根よりずっと多い。適合率と正解率は、街ではこの値より下がりうる。",
        "隣り合う設備は 1 つの塊にまとまるので、設備の数は少なめに出うる（正解も予測も）。",
        "束の並びは番号の順で、配布元の評価と同じとは限らない。",
    ]
    if split == "val":
        notes.insert(0, "調整に使ったデータの値。val は、設定の選択と、配布元の学習を止める判断に使われた。")
        if setting[0] in (THRESHOLDS[0], THRESHOLDS[-1]) or setting[1] == MIN_AREAS_M2[-1]:
            notes.insert(1, "選んだ値が、試した範囲の端にある。範囲の外に、もっと良い値がありうる。")
    return notes


def result_path(out_dir, split: str) -> Path:
    return Path(out_dir) / f"eval_{split}.json"


def check_not_measured_with_another(path: Path, setting: Setting) -> None:
    """前に test を測った設定と違えば止める（test の結果を見て、設定を選び直さない）。同じ設定の計算し直しはよい。"""
    if path.is_file():
        before = json.loads(path.read_text(encoding="utf-8"))["chosen"]
        if (before["threshold"], before["min_area_m2"]) != setting:
            raise ValueError(f"test は、もう別の設定で測ってある: {before}（今回は 閾値 {setting[0]}・下限 {setting[1]} m²）: {path}")


def evaluate_split(folder, split: str, out_dir, log: Callable[[str], None] = print) -> dict:
    """推論の出力から、結果の JSON（仕様 §6.3）と誤りの例の画像を out_dir に書く。

    val は設定を選ぶ。test は、val の結果で選んだ設定でだけ測る。
    """
    if split not in SPLITS:
        raise ValueError(f"split は {SPLITS} のどれか: {split!r}")
    meta = load_meta(folder)
    samples = [s for s in meta["samples"] if s["split"] == split]
    if not samples:
        raise ValueError(f"{split} の写真が無い: {folder}")
    fixed = None
    if split == "test":
        fixed = chosen_on_val(result_path(out_dir, "val"), meta)
        check_not_measured_with_another(result_path(out_dir, "test"), fixed)  # 測る前に止める
    thresholds = THRESHOLDS if fixed is None else sorted({PUBLISHED_SETTING[0], fixed[0]})
    photos = []
    for n, s in enumerate(samples, 1):
        photos.append(read_photo(s["id"], s["has_mask"], load_levels(folder, split, s["id"]), load_reference(folder, split, s), thresholds))
        if n % 500 == 0:
            log(f"{split}: {n}/{len(samples)} 枚")

    settings = [(t, a) for t in THRESHOLDS for a in MIN_AREAS_M2]
    chosen = fixed or choose_setting(photos, settings)
    measured = [measure(p, chosen) for p in photos]
    published = {
        "threshold": PUBLISHED_SETTING[0],
        "min_area_m2": PUBLISHED_SETTING[1],
        **summarize([measure(p, PUBLISHED_SETTING) for p in photos]),
    }
    if split == "test":
        published["reported_by_publisher"] = PUBLISHED_TEST
    with_mask = sum(s["has_mask"] for s in samples)
    result = {
        "dataset": {
            "name": "BDAPPV",
            "provider": "ign",
            "split": split,
            "departments": meta["splits"][split],
            "repo": meta["data"]["repo"],
            "revision": meta["data"]["revision"],
            "photos": len(samples),
            "with_mask": with_mask,
            "without_mask": len(samples) - with_mask,
        },
        "used_for_tuning": split == "val",
        "protocol": {
            "gsd_m": GSD_M,
            "blobs": "4-connected pixels, probability >= threshold",
            "batch": PUBLISHED_BATCH,
            "thresholds": list(THRESHOLDS),
            "min_areas_m2": list(MIN_AREAS_M2),
        },
        **({"sweep": [_sweep_row(photos, s) for s in settings]} if fixed is None else {}),
        "chosen": {"threshold": chosen[0], "min_area_m2": chosen[1], "selected_by": SELECTED_BY},
        "overall": summarize(measured),
        "published_setting": published,
        "errors": {kind: sum(m.error_kind == kind for m in measured) for kind in EXAMPLES},
        "inference": {k: v for k, v in meta.items() if k not in ("samples", "splits", "data")},
        "notes": _notes(split, chosen),
    }
    errors_dir = Path(out_dir) / f"errors_{split}"
    shown = write_examples(folder, split, errors_dir, photos, measured, chosen)
    log(f"誤りの例の画像: {shown} → {errors_dir}")
    out = result_path(out_dir, split)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"書き出し: {out}")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", choices=SPLITS, required=True)
    ap.add_argument("--probs", default=DATA_DIR / "ign", help="推論の出力のフォルダ（既定 data/bdappv/ign）")
    ap.add_argument("--out", default=DATA_DIR, help="結果の置き場（既定 data/bdappv）")
    a = ap.parse_args(argv)
    result = evaluate_split(a.probs, a.split, a.out)
    chosen, published = result["chosen"], result["published_setting"]
    for title, setting, m in (("選んだ設定", chosen, result["overall"]), ("配布元と同じ設定", published, published)):
        batch, presence = m["pixels"]["with_mask_batch_mean"], m["presence"]
        print(
            f"{title}（閾値 {setting['threshold']}・下限 {setting['min_area_m2']} m²）: "
            f"画素の IoU {batch['iou']}・F1 {batch['f1']}（マスクのある写真・束の平均） / "
            f"有無の正解率 {presence['accuracy']}・適合率 {presence['precision']}・再現率 {presence['recall']}・"
            f"パネルの無い写真で「ある」と答えた割合 {presence['false_positive_rate']} / 設備の数の誤差 {m['count']['mae']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
