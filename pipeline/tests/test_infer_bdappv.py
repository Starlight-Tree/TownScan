"""BDAPPV の IGN の写真に、パネルの分割モデルをかけるスクリプト（pipeline/colab/infer_bdappv.py。仕様 §6.3）。

モデルは偽物で、torch も GPU も通信も使わない。偽の推論は、正規化を戻した「赤の値を、パネルの確率にする」。
parquet の読み込みは、pyarrow がある環境（Colab と同じ）でだけ、本物の形を通す。ほかのテストは、行をそのまま渡す。
"""

from __future__ import annotations

import io
import json
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pipeline.colab import infer_bdappv as app
from pipeline.colab import infer_panels_app as panels

RED = (255, 0, 0)
RECT = (100, 50, 140, 80)  # x0, y0, x1, y1。40×30 = 1,200 画素
VAL_1, VAL_2, TEST_1, TEST_2 = (app.local_path("", spec).name for split in ("val", "test") for spec in app.FILES[split])


def png(rect=None, *, size=400, mode="RGB", color=RED):
    img = Image.new(mode, (size, size))
    if rect:
        x0, y0, x1, y1 = rect
        ImageDraw.Draw(img).rectangle((x0, y0, x1 - 1, y1 - 1), fill=color)
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return buffer.getvalue()


def mask_png(rect=RECT, value=255, **kwargs):
    return png(rect, mode="L", color=value, **kwargs)


def row(key, split, department, mask=None, **changes):
    """配布元の parquet の 1 行。画像は {"bytes", "path"} の形で入っている。"""
    base = {
        "identifiant": key,
        "image": {"bytes": png(RECT), "path": f"{key}.png"},
        "mask": {"bytes": mask, "path": f"{key}.png"} if mask else None,
        "has_mask": mask is not None,
        "split": split,
        "surface": 20.0,
        "departement": department,
    }
    return {**base, **changes}


def tables(**changes):
    """ファイルごとの行。番号の順ではない並びも混ぜる。changes は「番号 → 変える列」。"""
    found = {
        VAL_1: [row("VAL-B", "val", 92)],
        VAL_2: [row("VAL-A", "val", 3, mask_png())],
        TEST_1: [row("TEST1", "test", 2, mask_png()), row("TEST2", "test", 91)],
        TEST_2: [],
    }
    for rows in found.values():
        for r in rows:
            r.update(changes.get(r["identifiant"].replace("-", "_"), {}))
    return found


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    """枚数の期待を小さな表に合わせ（県の分け方は本物）、行を直接渡す。戻り値は、表を置いてフォルダを返す関数。"""
    small = {split: {**spec, "photos": 2, "with_mask": 1} for split, spec in app.SPLITS.items()}
    monkeypatch.setattr(app, "SPLITS", small)
    stored = {}

    def read_rows(path, columns, batch):
        rows = [{c: r[c] for c in columns} for r in stored[path.name]]
        for i in range(0, len(rows), batch):
            yield rows[i : i + batch]

    monkeypatch.setattr(app, "read_rows", read_rows)

    def put(found=None):
        stored.update(found or tables())
        folder = tmp_path / "data"
        folder.mkdir(exist_ok=True)
        for name in stored:
            (folder / name).touch()
        return folder

    return put


def red(batch):
    return np.clip(batch[..., 0] * panels.STD[0] + panels.MEAN[0], 0, 1)


def infer_all(data_dir, out, **kwargs):
    progress, samples = app.run_infer(data_dir, out, kwargs.pop("predict", red), **kwargs)
    if progress["remaining"] == 0:
        app.write_meta(out, {"device": "fake"}, samples)
    return progress


# ---- 区分 ----

def test_the_published_split_adds_up():
    val, test = app.SPLITS["val"], app.SPLITS["test"]
    assert (len(val["departments"]), len(test["departments"])) == (14, 13)
    assert not set(val["departments"]) & set(test["departments"])
    assert val["photos"] + test["photos"] == 17_325 - 11_526  # IGN の写真の全部から、学習用を引いた数
    assert sum(spec["bytes"] for files in app.FILES.values() for spec in files) == 1_568_751_246


def test_photos_are_listed_by_split_and_id(dataset):
    samples, counts = app.read_index(dataset())
    assert [tuple(s) for s in samples] == [
        ("val", "VAL-A", 3, True),
        ("val", "VAL-B", 92, False),
        ("test", "TEST1", 2, True),
        ("test", "TEST2", 91, False),
    ]
    assert counts == {"val": 2, "val_with_mask": 1, "test": 2, "test_with_mask": 1}


@pytest.mark.parametrize(
    "found, message",
    [
        ({VAL_1: []}, "枚数が、配布元の値と違う"),
        ({TEST_2: [row("EXTRA", "test", 2)]}, "枚数が、配布元の値と違う"),
        ({VAL_1: [row("VAL-B", "val", 92, mask_png())]}, "枚数が、配布元の値と違う"),
        ({VAL_1: [row("VAL-A", "val", 92)]}, "重なっている"),
        ({VAL_1: [row("../x", "val", 92)]}, "使えない形"),
        ({VAL_1: [row("VAL-B", "test", 92)]}, "説明と違う"),
        ({VAL_1: [row("VAL-B", "val", 75)]}, "説明と違う"),
    ],
)
def test_an_unexpected_table_stops_before_the_inference(dataset, tmp_path, found, message):
    folder = dataset({**tables(), **found})
    with pytest.raises(ValueError, match=message):
        app.list_dataset(folder)
    called = []
    with pytest.raises(ValueError, match=message):
        app.run_infer(folder, tmp_path / "out", called.append)
    assert not called


def test_a_missing_file_says_which_part_to_run(dataset):
    folder = dataset()
    (folder / TEST_2).unlink()
    with pytest.raises(FileNotFoundError, match="PART=data"):
        app.read_index(folder)


def test_masks_must_be_0_or_255_and_empty_ones_are_reported(dataset):
    assert app.list_dataset(dataset())["empty_masks"] == []
    bad = (
        ({"bytes": mask_png(value=1)}, r"0 と 255 だけではない: \[0, 1\]"),
        ({"bytes": mask_png(size=200)}, "マスクの大きさ"),
        (None, "has_mask と合わない"),
    )
    for mask, message in bad:
        with pytest.raises(ValueError, match=message):
            app.list_dataset(dataset(tables(VAL_A={"mask": mask})))
    with pytest.raises(ValueError, match="has_mask と合わない"):
        app.list_dataset(dataset(tables(VAL_B={"mask": {"bytes": mask_png()}})))
    assert app.list_dataset(dataset(tables(VAL_A={"mask": {"bytes": mask_png(None)}})))["empty_masks"] == ["VAL-A"]


def test_the_real_file_format_is_read_in_batches(tmp_path):
    """Colab で使う読み方を、本物の parquet で通す（配布元と同じ、画像の列が bytes と path の組の形）。"""
    pa = pytest.importorskip("pyarrow", reason="pyarrow は Colab にだけ要る（手元の依存に入れていない）")
    import pyarrow.parquet as pq

    rows = [row("VAL-B", "val", 92), row("VAL-A", "val", 3, mask_png()), row("VAL-C", "val", 9)]
    pq.write_table(pa.Table.from_pylist(rows), tmp_path / "a.parquet")
    got = list(app.read_rows(tmp_path / "a.parquet", app.IMAGE_COLUMNS, 2))
    assert [len(batch) for batch in got] == [2, 1]
    assert [r for batch in got for r in batch] == [{c: r[c] for c in app.IMAGE_COLUMNS} for r in rows]


# ---- 推論と保存 ----

def test_levels_are_floored_so_that_thresholds_stay_exact():
    prob = np.array([0, 0.004, 0.29, 0.4999, 0.5, 0.7, 0.999, 1], dtype=np.float32)
    # float32 の 0.29 は 0.28999999…、0.7 は 0.69999998… なので、確率 >= 0.29・0.7 と同じく、下に入る
    assert app.to_levels(prob).tolist() == [0, 0, 28, 49, 50, 69, 99, 100]
    for t in (30, 50, 90):
        fine = np.linspace(0, 1, 100_001)
        assert np.array_equal(app.to_levels(fine) >= t, fine * 100 >= t)


def test_the_outputs_of_every_photo_are_saved(dataset, tmp_path):
    out = tmp_path / "out"
    assert infer_all(dataset(), out)["remaining"] == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "meta.json",
        "test_TEST1_mask.png", "test_TEST1_photo.jpg", "test_TEST1_prob.png",
        "test_TEST2_photo.jpg", "test_TEST2_prob.png",
        "val_VAL-A_mask.png", "val_VAL-A_photo.jpg", "val_VAL-A_prob.png",
        "val_VAL-B_photo.jpg", "val_VAL-B_prob.png",
    ]  # fmt: skip
    levels = np.asarray(Image.open(out / "val_VAL-B_prob.png"))
    assert levels.shape == (400, 400) and levels.dtype == np.uint8
    assert levels[50:80, 100:140].min() == 100 and np.count_nonzero(levels) == 1200
    assert np.array_equal(np.asarray(Image.open(out / "val_VAL-A_mask.png")) == 255, levels == 100)
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["samples"][1] == {"split": "val", "id": "VAL-B", "departement": 92, "has_mask": False}
    assert (meta["target"], meta["model_sha256"], meta["device"]) == ("bdappv_ign", panels.MODEL["sha256"], "fake")
    assert (meta["data"]["repo"], len(meta["data"]["files"])) == ("gabrielkasmi/bdappv", 4)


def test_the_budget_stops_after_a_batch_and_the_next_call_continues(dataset, tmp_path):
    folder, out = dataset(), tmp_path / "out"
    seen = []

    def predict(batch):
        seen.append(len(batch))
        return red(batch)

    def go(**kwargs):
        progress = infer_all(folder, out, predict=predict, batch=2, **kwargs)
        return progress["done"], progress["remaining"], progress["total"]

    assert go(budget_s=0) == (1, 3, 4)
    assert not (out / "meta.json").exists()
    with pytest.raises(ValueError, match="remaining 0"):
        app.pack(out, tmp_path / "pack")
    before = (out / "val_VAL-B_prob.png").stat().st_mtime_ns
    assert go(budget_s=0) == (1, 2, 4)
    assert go(budget_s=0) == (2, 0, 4)
    assert seen == [1, 1, 2] and (out / "val_VAL-B_prob.png").stat().st_mtime_ns == before
    assert go() == (0, 0, 4) and len(seen) == 3


@pytest.mark.parametrize("bad", [lambda x: x[..., 0], lambda x: np.full(x.shape[:3], np.nan), lambda x: x[0, ..., 0]])
def test_broken_predictions_are_not_saved(dataset, tmp_path, bad):
    with pytest.raises(ValueError, match="推論の出力"):
        app.run_infer(dataset(), tmp_path / "out", bad)
    assert not list((tmp_path / "out").iterdir())


def test_a_photo_of_another_size_stops(dataset, tmp_path):
    folder = dataset(tables(VAL_B={"image": {"bytes": png(RECT, size=200)}}))
    with pytest.raises(ValueError, match="写真の大きさ"):
        app.run_infer(folder, tmp_path / "out", red)


# ---- 取得 ----

def test_only_missing_files_are_fetched_and_the_budget_splits_the_calls(tmp_path):
    calls, have = [], set()

    def download(url, dest, *, nbytes, sha256):
        calls.append((url, dest, nbytes, sha256))
        new = dest.name not in have
        have.add(dest.name)
        return new

    def go(**kwargs):
        calls.clear()
        progress = app.fetch_files(tmp_path / "data", download=download, **kwargs)
        return progress["fetched"], progress["remaining"]

    assert go(budget_s=0) == (1, 3)
    first = app.FILES["val"][0]
    revision = app.DATASET["revision"]
    assert calls == [(
        f"https://huggingface.co/datasets/gabrielkasmi/bdappv/resolve/{revision}/{first['file']}",
        tmp_path / "data" / VAL_1, first["bytes"], first["sha256"],
    )]  # fmt: skip
    assert go(budget_s=0) == (1, 2)  # 済んだ分は数えず、次の 1 つを取る
    assert go() == (2, 0)
    assert go(budget_s=0) == (0, 0) and len(calls) == 4  # 全部あれば、照合だけ


# ---- 取り出しと Colab ----

def test_pack_and_unpack_give_back_the_same_files(dataset, tmp_path):
    out = tmp_path / "out"
    infer_all(dataset(), out)
    assert app.pack(out, tmp_path / "pack")["files_total"] == 11  # 確率 4・写真 4・マスク 2・meta.json
    assert app.cli(["unpack", str(tmp_path / "pack"), str(tmp_path / "back")]) == 0
    assert {p.name: p.read_bytes() for p in (tmp_path / "back").iterdir()} == {p.name: p.read_bytes() for p in out.iterdir()}
    assert app.cli([]) == 2
    (out / "val_VAL-A_mask.png").unlink()
    with pytest.raises(ValueError, match="出力の数"):
        app.pack(out, tmp_path / "pack2")


def test_colab_source_loads_the_shared_scripts_first(monkeypatch):
    shared = ("infer_fotbcd", "infer_flairhub", "infer_flairhub_app", "infer_panels_app")
    for name in shared:
        monkeypatch.delitem(sys.modules, name, raising=False)
    source = app.colab_source("unknown")
    assert "time.sleep(" not in source  # 1 回の実行の中で待たない
    scope = {"__name__": "__main__"}
    try:
        with pytest.raises(ValueError, match="PART は setup・data・list・infer・pack"):
            exec(compile(source, "colab", "exec"), scope)
        assert scope["panels"] is sys.modules["infer_panels_app"]
        assert scope["panels"].MODEL == panels.MODEL
    finally:
        for name in shared:
            sys.modules.pop(name, None)
