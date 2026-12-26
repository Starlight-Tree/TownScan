"""パネルの評価（pipeline/evaluate_panels.py。仕様 §6.3）。値は手計算。

写真は 400×400 px・0.2 m/px なので、1 m² は 25 画素。確率は 0〜100 の整数。
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

from pipeline import evaluate_panels as ev
from pipeline.colab import infer_bdappv as inf


def rects(*items):
    """(x0, y0, x1, y1, 値) を塗った 400×400 の確率。"""
    a = np.zeros((400, 400), dtype=np.uint8)
    for x0, y0, x1, y1, value in items:
        a[y0:y1, x0:x1] = value
    return a


def photo(levels, truth=(), *, key="P", has_mask=None):
    reference = rects(*((*r, 1) for r in truth)) == 1
    return ev.read_photo(key, bool(truth) if has_mask is None else has_mask, levels, reference, ev.THRESHOLDS)


def m(has_mask=True, n_ref=0, n_pred=0, tp=0, fp=0, fn=0):
    return ev.Measured(has_mask, n_ref, n_pred, tp, fp, fn)


# ---- 塊 ----

def test_blobs_by_hand():
    levels = rects((10, 10, 20, 20, 90), (100, 100, 110, 110, 50), (110, 110, 114, 114, 50), (300, 300, 310, 310, 49))
    p = photo(levels, truth=[(15, 10, 25, 20)])
    blobs = p.blobs[0.5]
    # 角だけで接する 2 つは別の塊（4 近傍）。50 は 0.5 に入り、49 は入らない
    assert sorted(zip(blobs.pixels.tolist(), blobs.hits.tolist())) == [(16, 0), (100, 0), (100, 50)]
    assert (p.ref_pixels, p.ref_blobs) == (100, 1)
    assert p.blobs[0.9].pixels.tolist() == [100] and len(p.blobs[0.4].pixels) == 4


def test_a_hole_is_not_counted_as_panel():
    levels = rects((10, 10, 20, 20, 90), (12, 12, 18, 18, 0))
    blobs = photo(levels, truth=[(12, 12, 18, 18)]).blobs[0.5]
    assert (blobs.pixels.tolist(), blobs.hits.tolist()) == ([64], [0])  # 100 − 36


def test_small_blobs_are_dropped_from_the_prediction_only():
    levels = rects((10, 10, 20, 20, 90), (100, 100, 105, 105, 90), (200, 200, 204, 206, 90))
    p = photo(levels, truth=[(10, 10, 20, 20), (300, 300, 302, 302)])
    # 塊は 100・25・24 画素。1 m² = 25 画素ちょうどは残す
    assert ev.measure(p, (0.5, 0)) == m(n_ref=2, n_pred=3, tp=100, fp=49, fn=4)
    assert ev.measure(p, (0.5, 1)) == m(n_ref=2, n_pred=2, tp=100, fp=25, fn=4)
    assert ev.measure(p, (0.5, 4)) == m(n_ref=2, n_pred=1, tp=100, fp=0, fn=4)
    assert ev.measure(p, (0.5, 8)) == m(n_ref=2, n_pred=0, tp=0, fp=0, fn=104)


# ---- 指標 ----

def test_pixels_are_averaged_by_batches_like_the_publisher():
    # 束 1（8 枚）: tp 80・fp 10・fn 10 → IoU 0.8・F1 160/180。束 2（端数の 1 枚）: tp 10・fp 30・fn 0 → IoU 0.25・F1 20/50
    measured = [m(tp=10, fp=10)] + [m(tp=10)] * 6 + [m(tp=10, fn=10)] + [m(tp=10, fp=30)]
    assert ev.batch_mean(measured) == {"iou": 0.525, "f1": 0.6444, "batches": 2}
    # 全画素で 1 回: tp 90・fp 40・fn 10 → 90/140・180/230
    total = ev.pixel_total(measured)
    assert (total["iou"], total["f1"]) == (0.6429, 0.7826)
    assert ev.batch_mean([m(fn=0)]) == {"iou": 0.0, "f1": 0.0, "batches": 1}
    assert ev.batch_mean([]) == {"iou": None, "f1": None, "batches": 0}


def test_presence_by_hand():
    measured = [m(True, n_pred=1), m(True, n_pred=3), m(True), m(False, n_pred=2)] + [m(False)] * 4
    got = ev.presence_metrics(measured)
    assert (got["tp"], got["fp"], got["fn"], got["tn"]) == (2, 1, 1, 4)
    assert (got["accuracy"], got["precision"], got["recall"], got["f1"]) == (0.75, 0.6667, 0.6667, 0.6667)
    assert got["false_positive_rate"] == 0.2  # マスクの無い 5 枚のうち 1 枚
    assert ev.presence_metrics([m(False)])["recall"] is None


def test_count_error_by_hand():
    measured = [m(True, n_ref=2, n_pred=5), m(True, n_ref=1, n_pred=0), m(False, n_pred=1), m(False)]
    # |5−2| + |0−1| + 1 + 0 = 5、4 枚で割る
    assert ev.count_metrics(measured) == {"mae": 1.25, "mae_with_mask": 2.0, "mae_without_mask": 0.5, "n_ref": 3, "n_pred": 6}


def test_only_photos_with_a_mask_enter_the_publisher_metric():
    s = ev.summarize([m(True, 1, 1, tp=10), m(False, 0, 1, fp=30)])
    assert s["pixels"]["with_mask_batch_mean"]["iou"] == 1.0 and s["pixels"]["with_mask"]["iou"] == 1.0
    assert s["pixels"]["all_photos"]["iou"] == 0.25


# ---- 設定の選択 ----

def test_the_setting_is_chosen_by_presence():
    truth = [(10, 10, 30, 30)]
    photos = [
        photo(rects((10, 10, 30, 30, 65)), truth),  # 閾値 0.7 からは見落とす
        photo(rects((50, 50, 70, 70, 55))),  # 閾値 0.6 からは消える
        photo(rects((50, 50, 58, 58, 95))),  # 64 画素。4 m²（100 画素）からは消える
    ]
    settings = [(t, a) for t in ev.THRESHOLDS for a in ev.MIN_AREAS_M2]
    assert ev.choose_setting(photos, settings) == (0.6, 4)  # 4・8・16 m² は同点で、小さい方


def test_ties_prefer_the_threshold_nearest_to_half():
    photos = [photo(rects((10, 10, 30, 30, 95)), [(10, 10, 30, 30)])]
    settings = [(t, a) for t in reversed(ev.THRESHOLDS) for a in ev.MIN_AREAS_M2]
    assert ev.choose_setting(photos, settings) == (0.5, 0)
    assert ev.choose_setting(photos, [(0.6, 0), (0.4, 0)]) == (0.4, 0)


# ---- 全体 ----

RECT = (100, 100, 120, 120)  # 400 画素 = 16 m²
CASES = {  # 番号: (確率, 正解があるか)
    "HIT": (rects((*RECT, 95)), True),
    "MISS": (rects((*RECT, 45)), True),
    "TWO": (rects((*RECT, 95), (200, 200, 220, 220, 95)), True),
    "CLEAN": (rects(), False),
    "WRONG": (rects((300, 300, 330, 330, 95)), False),
}


def make_folder(folder, cases=CASES, splits=("val", "test"), **meta):
    folder.mkdir(parents=True)
    samples = []
    for split in splits:
        for key, (levels, has_mask) in cases.items():
            Image.fromarray(levels).save(inf.output_path(folder, split, key, "prob"))
            Image.new("RGB", (400, 400), (90, 90, 90)).save(inf.output_path(folder, split, key, "photo"))
            if has_mask:
                Image.fromarray(rects((*RECT, 255))).save(inf.output_path(folder, split, key, "mask"))
            samples.append({"split": split, "id": key, "departement": 92, "has_mask": has_mask})
    base = {
        "target": "bdappv_ign",
        "model_sha256": "aa",
        "data": {"repo": "x/y", "revision": "bb"},
        "splits": {"val": [92], "test": [2]},
        "samples": samples,
    }
    (folder / "meta.json").write_text(json.dumps({**base, **meta}), encoding="utf-8")
    return folder


def run(folder, split, out):
    return ev.main(["--split", split, "--probs", str(folder), "--out", str(out)])


def test_val_then_test_and_the_same_command_gives_the_same_file(tmp_path, capsys):
    folder, out = make_folder(tmp_path / "ign"), tmp_path / "result"
    assert run(folder, "val", out) == 0
    val = json.loads((out / "eval_val.json").read_text(encoding="utf-8"))
    assert val["used_for_tuning"] is True and len(val["sweep"]) == 7 * 6
    # 閾値 0.4 なら MISS も見つかる（tp 3・fp 1）。0.5 では tp 2・fp 1・fn 1
    assert val["chosen"] == {"threshold": 0.4, "min_area_m2": 0, "selected_by": ev.SELECTED_BY}
    assert val["overall"]["presence"]["recall"] == 1.0
    published = val["published_setting"]
    assert (published["presence"]["accuracy"], published["presence"]["false_positive_rate"]) == (0.6, 0.5)
    # HIT 400・TWO 400 が当たり、TWO の 400 が余分、MISS の 400 が見落とし → 800 / 1600
    assert published["pixels"]["with_mask"]["iou"] == 0.5
    assert published["count"]["mae"] == 0.6  # MISS 1・TWO 1・WRONG 1 を 5 枚で
    assert "reported_by_publisher" not in published
    assert val["errors"] == {"false_positive": 1, "false_negative": 0, "count": 1}

    assert run(folder, "test", out) == 0
    first = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    test = json.loads(first["eval_test.json"])
    assert test["used_for_tuning"] is False and "sweep" not in test
    assert test["chosen"] == val["chosen"]
    assert test["published_setting"]["reported_by_publisher"] == {"iou": 0.735, "f1": 0.844}
    assert any("未測定" in n for n in test["notes"]) and not any("調整に使った" in n for n in test["notes"])

    assert run(folder, "val", out) == 0 and run(folder, "test", out) == 0
    assert {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()} == first
    assert "パネルの無い写真で「ある」と答えた割合 0.5" in capsys.readouterr().out


def test_test_needs_the_setting_chosen_on_val(tmp_path, monkeypatch):
    folder, out = make_folder(tmp_path / "ign"), tmp_path / "result"
    monkeypatch.setattr(ev, "load_levels", None)  # 測り始めたら落ちる
    with pytest.raises(FileNotFoundError, match="先に --split val"):
        run(folder, "test", out)
    monkeypatch.undo()

    run(folder, "val", out)
    run(folder, "test", out)
    path = out / "eval_val.json"
    val = json.loads(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(ev, "load_levels", None)
    path.write_text(json.dumps({**val, "chosen": {**val["chosen"], "threshold": 0.7}}), encoding="utf-8")
    with pytest.raises(ValueError, match="もう別の設定で測ってある"):
        run(folder, "test", out)
    path.write_text(json.dumps({**val, "inference": {"model_sha256": "other"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="モデルかデータの版が違う"):
        run(folder, "test", out)
    path.write_text(json.dumps({**val, "dataset": {**val["dataset"], "split": "test"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="val の結果ではない"):
        run(folder, "test", out)


def test_val_never_reads_the_test_photos(tmp_path):
    folder = make_folder(tmp_path / "ign")
    for path in folder.glob("test_*"):
        path.unlink()
    assert run(folder, "val", tmp_path / "result") == 0


def test_broken_or_missing_outputs_stop(tmp_path):
    folder, out = make_folder(tmp_path / "ign", splits=("val",)), tmp_path / "result"
    target = inf.output_path(folder, "val", "HIT", "prob")
    Image.fromarray(rects((0, 0, 5, 5, 101))).save(target)
    with pytest.raises(ValueError, match="形か値"):
        run(folder, "val", out)
    target.unlink()
    with pytest.raises(FileNotFoundError):
        run(folder, "val", out)
    assert not (out / "eval_val.json").exists()
    with pytest.raises(ValueError, match="BDAPPV の推論の出力ではない"):
        run(make_folder(tmp_path / "other", target="solar_panel"), "val", out)


def test_a_setting_at_the_edge_of_the_range_is_noted():
    edge = "範囲の端"
    assert any(edge in n for n in ev._notes("val", (0.9, 0))) and any(edge in n for n in ev._notes("val", (0.5, 16)))
    assert not any(edge in n for n in ev._notes("val", (0.5, 0)))  # 下限 0 は、これより下が無い


# ---- 誤りの例の画像 ----

def test_error_images_show_the_photo_and_both_outlines(tmp_path):
    folder, out = make_folder(tmp_path / "ign", splits=("val",)), tmp_path / "result"
    run(folder, "val", out)
    errors = out / "errors_val"
    assert sorted(p.name for p in errors.iterdir()) == ["count_01.png", "false_positive_01.png"]

    def box(name, color):
        a = np.asarray(Image.open(errors / name))
        rows, cols = np.nonzero((a == color).all(axis=2))
        return (cols.min(), rows.min(), cols.max(), rows.max()) if len(rows) else None

    # 右の写真は x が 400 から、y は見出しの 16 画素の下から始まる
    assert box("false_positive_01.png", ev.PREDICTED_COLOR) == pytest.approx((700, 316, 730, 346), abs=1)
    assert box("false_positive_01.png", ev.REFERENCE_COLOR) is None
    assert box("count_01.png", ev.REFERENCE_COLOR) == pytest.approx((500, 116, 520, 136), abs=2)
    assert box("count_01.png", ev.PREDICTED_COLOR) == pytest.approx((500, 116, 620, 236), abs=1)
    left = np.asarray(Image.open(errors / "count_01.png"))[16:, :400]
    assert (left == 90).all()


def test_examples_are_limited_and_do_not_depend_on_the_result():
    n = ev.EXAMPLES["false_positive"] + 5
    photos = [photo(rects((0, 0, 5 + i, 5, 95)), key=f"K{i}") for i in range(n)]
    measured = [ev.measure(p, (0.5, 0)) for p in photos]
    picked = ev.pick_examples(photos, measured)
    keys = [p.key for p, _ in picked["false_positive"]]
    assert len(keys) == n - 5 and picked["false_negative"] == [] == picked["count"]
    backwards = ev.pick_examples(photos[::-1], measured[::-1])["false_positive"]
    assert keys == [p.key for p, _ in backwards] and keys != sorted(keys)
