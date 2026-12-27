"""変化のモデルの推論スクリプト（pipeline/colab/infer_hybridcd.py）。モデルは偽物で、torch も GPU も通信も使わない。

偽の推論は「前後の赤の差」を変化の確率にする。片方だけに描いた白い矩形が、変化になる。
"""

from __future__ import annotations

import itertools
import json
import sys
import tarfile

import numpy as np
import pytest

from pipeline import evaluate_change as ec
from pipeline.colab import infer_flairhub as flair
from pipeline.colab import infer_fotbcd as inf
from pipeline.colab import infer_hybridcd as hy

from .test_infer_fotbcd import make_tar, png

PAIRS = 2
TOTAL = PAIRS * 2  # × 条件
RECT = (200, 100, 330, 300)  # 256 px の切れ目をまたぐ


def red_change(before, after):
    red = [(x[..., 0] * hy.STD[0] + hy.MEAN[0]) for x in (before, after)]
    return np.clip(np.abs(red[1] - red[0]), 0, 1)


def changed_tar(tmp_path):
    return make_tar(
        tmp_path / "val-000000.tar",
        images={
            "000000000.before.png": png([]),
            "000000000.after.png": png([RECT]),
            "000000001.before.png": png([]),
            "000000001.after.png": png([]),
        },
    )


def test_colab_source_loads_the_shared_script_first(monkeypatch):
    monkeypatch.delitem(sys.modules, "infer_fotbcd", raising=False)
    code = compile(hy.colab_source("unknown"), "colab", "exec")  # from __future__ があると、ここで落ちる
    try:
        with pytest.raises(ValueError, match="PART"):
            exec(code, {"__name__": "__main__"})
        assert sys.modules["infer_fotbcd"].DATASET == inf.DATASET
    finally:
        sys.modules.pop("infer_fotbcd", None)


def test_the_test_split_is_put_in_the_source_only_when_asked():
    line = "\nSPLIT = 'test'\n"
    assert line in hy.colab_source("infer", "test") and line not in hy.colab_source("infer")
    with pytest.raises(ValueError, match="SPLIT"):
        hy.colab_source("infer", "train")


PHOTOS = {"bytes": 3, "sha256": "0" * 64, "pairs": 1, "condition": "ign_tiles", "dataset": {"sha256": inf.DATASET["sha256"]}}


def test_app_photos_have_their_own_tar_folder_and_condition():
    assert hy.job_of("val", PHOTOS) == (hy.PHOTOS_TAR, f"{hy.OUT_DIR}_photos", {"ign_tiles": None})
    assert f"\nPHOTOS = {PHOTOS!r}\n" in hy.colab_source("infer", photos=PHOTOS)
    assert "\nPHOTOS = {" not in hy.colab_source("infer")


def test_app_photos_are_only_for_the_pairs_of_val():
    with pytest.raises(ValueError, match="val の組だけ"):
        hy.colab_source("infer", "test", PHOTOS)
    with pytest.raises(ValueError, match="val の組だけ"):
        hy.colab_source("infer", photos={**PHOTOS, "dataset": {"sha256": inf.TEST_DATASET["sha256"]}})


def test_app_areas_are_kept_apart_from_the_pairs_of_fotbcd():
    areas = {**PHOTOS, "areas": ["z18-132739-90287"], "dataset": {"name": "TownScan", "split": "app"}}
    assert hy.job_of("val", areas) == (hy.PHOTOS_TAR, f"{hy.OUT_DIR}_areas", {"ign_tiles": None})
    with pytest.raises(ValueError):
        hy.job_of("test", areas)


def test_a_tar_that_differs_from_its_record_is_not_used(tmp_path, monkeypatch, capsys):
    tar = tmp_path / "photos.tar"
    monkeypatch.setattr(hy, "PHOTOS_TAR", str(tar))
    for content in (None, b"xyz"):
        if content:
            tar.write_bytes(content)
        with pytest.raises(RuntimeError, match="送り直す"):
            hy.run_part("data", photos=PHOTOS)
    hy.run_part("data", photos={**PHOTOS, "sha256": inf.sha256_file(tar)})
    assert capsys.readouterr().out.startswith("DATA {")


@pytest.mark.parametrize("have, installs", [(hy.TIMM_VERSION, 0), ("1.0.12", 1), (None, 1)])
def test_timm_is_installed_only_when_the_version_differs(monkeypatch, have, installs):
    calls = []
    monkeypatch.setattr(hy, "_installed", lambda _: have)
    monkeypatch.setattr(hy.subprocess, "run", lambda command, **_: calls.append(command[-1]))
    monkeypatch.setattr(hy.base, "download", lambda *_, **__: None)
    monkeypatch.setattr(hy, "_load_predict", lambda: (None, {}))
    hy.run_part("setup")
    assert calls == [f"timm=={hy.TIMM_VERSION}"] * installs


def test_a_missing_package_has_no_version():
    assert hy._installed("no-such-package-townscan") is None


def test_downloads_are_pinned():
    for spec in (hy.CODE, hy.WEIGHTS):
        assert spec["bytes"] > 0 and len(spec["sha256"]) == 64


def test_conditions_are_the_same_as_the_building_model():
    assert hy.CONDITIONS == flair.CONDITIONS


def test_tiles_are_four_crops_in_the_order_of_the_authors_and_go_back():
    image = np.arange(2 * 512 * 512).reshape(2, 512, 512, 1)
    tiles = hy.to_tiles(image)
    assert tiles.shape == (8, 256, 256, 1)
    np.testing.assert_array_equal(tiles[1], image[0, :256, 256:])  # 右上
    np.testing.assert_array_equal(tiles[6], image[1, 256:, :256])  # 2 枚目の左下
    np.testing.assert_array_equal(hy.from_tiles(tiles[..., 0]), image[..., 0])


def test_inputs_are_normalized_from_0_1(tmp_path):
    tar = make_tar(tmp_path / "one.tar", images={"000000000.before.png": png([(0, 0, 512, 512)])})
    with tarfile.open(tar, "r:") as tf:
        white = hy.load_image(tf, inf.image_members(tf)[("000000000", "before")], None)
    assert white.shape == (512, 512, 3) and white.dtype == np.float32
    np.testing.assert_allclose(white[0, 0], (1 - np.array(hy.MEAN)) / np.array(hy.STD), rtol=1e-6)


def test_change_is_saved_at_the_right_place_and_readable_by_the_evaluator(tmp_path):
    out = tmp_path / "out"
    result = hy.run_infer(changed_tar(tmp_path), out, red_change)
    assert (result["done"], result["remaining"], result["total"]) == (TOTAL, 0, TOTAL)
    hy.write_meta(out, {"device": "fake"}, result["total"])
    x0, y0, x1, y1 = RECT
    expected = np.zeros((512, 512), dtype=bool)
    expected[y0:y1, x0:x1] = True
    np.testing.assert_array_equal(ec.load_change(out / "native", "000000000") >= 0.5, expected)
    lowres = ec.load_change(out / "lowres", "000000000") >= 0.5
    assert np.count_nonzero(lowres != expected) < 0.05 * expected.sum()
    assert not (ec.load_change(out / "native", "000000001") >= 0.5).any()
    for condition in hy.CONDITIONS:
        meta = json.loads((out / condition / "meta.json").read_text(encoding="utf-8"))
        assert (meta["condition"], meta["arrays"], meta["dataset"]) == (condition, PAIRS, inf.DATASET)


def test_a_run_over_the_budget_stops_and_resumes(tmp_path):
    tar, out = changed_tar(tmp_path), tmp_path / "out"
    clock = itertools.count(step=100).__next__
    first = hy.run_infer(tar, out, red_change, batch=1, budget_s=50, clock=clock)
    assert (first["done"], first["remaining"]) == (1, TOTAL - 1)
    second = hy.run_infer(tar, out, red_change)
    assert (second["done"], second["remaining"]) == (TOTAL - 1, 0)
    assert sum(1 for _ in out.glob("*/*.npy")) == TOTAL


@pytest.mark.parametrize("bad", [lambda b, a: b[..., 0] + 9, lambda b, a: np.zeros((1, 256, 256))])
def test_broken_predictions_are_not_saved(tmp_path, bad):
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="推論の出力"):
        hy.run_infer(changed_tar(tmp_path), out, bad)
    assert not list(out.glob("*/*.npy"))
