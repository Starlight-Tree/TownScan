"""タイルの確率を FOTBCD の組の升目に並べ直す処理（pipeline/fotbcd_tiles.py。仕様 §6.1）と、組を絞る指定。

座標の期待値は、Lambert-93 の原点の定義（東経 3 度・北緯 46.5 度が X=700000・Y=6600000）から手で計算した。
"""

from __future__ import annotations

import hashlib
import json
import tarfile

import numpy as np
import pytest
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from shapely.geometry import Polygon

from pipeline import colabio, compare_fotbcd, evaluate_change, evaluate_fotbcd as ev
from pipeline import fotbcd, fotbcd_tiles, tilemath
from pipeline.colab import infer_fotbcd, infer_hybridcd

from .test_fotbcd import doc, pair, write_tar

KEY = "000000000"
OLD, NEW = (120, 80, 200, 160), (300, 280, 380, 360)  # 80 px = 16 m 四方。NEW は、タイルの継ぎ目をまたぐ
# 原点を、画素 (256, 256) の中心に置いた組
ORIGIN_BOUNDS = {"minx": 700000 - 51.3, "miny": 6600000 - 51.1, "maxx": 700000 + 51.1, "maxy": 6600000 + 51.3}


def origin_pair():
    d = doc([])
    d["image"]["patch_bounds"] = ORIGIN_BOUNDS
    return fotbcd.parse_pair(KEY, d)


def _paint(p, x, y, rects):
    """組の画素の矩形を、タイル (x, y) の 512 px の配列に塗る（並べ直しとは逆向きに、頂点を経度・緯度へ直して塗る）。"""
    to_lonlat = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    minx, _, _, maxy = p.bounds
    shapes = []
    for x0, y0, x1, y1 in rects:
        ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        lonlat = [to_lonlat.transform(minx + c * 0.2, maxy - r * 0.2) for c, r in ring]
        shapes.append((Polygon([tilemath.lonlat_to_pixel(18, x, y, lon, lat, 512) for lon, lat in lonlat]), 1))
    return rasterize(shapes, out_shape=(512, 512), fill=0, dtype="uint8").astype(np.float32) * 0.9


def write_tiles(directory, p, before, after):
    directory.mkdir()
    for x, y in fotbcd_tiles.pair_tiles(p):
        for year, rects in ((2014, before), (2024, after)):
            np.save(colabio.prob_path(directory, year, x, y, 2.0), _paint(p, x, y, rects).astype(np.float16))
    (directory / "meta.json").write_text(json.dumps({"model": "dummy", "tiles": [1]}), encoding="utf-8")
    return directory


@pytest.fixture
def inputs(tmp_path):
    """組 0（県 92。タイルあり）と、組 1（県 13。タイルなし）。"""
    docs = {KEY: doc([("UNCHANGED", OLD), ("NEW", NEW)]), "000000001": doc([], dep="13", years=("2014", "2023"))}
    tar = write_tar(tmp_path / "val-000000.tar", docs)
    p = fotbcd.read_pairs(tar)[0]
    return tar, write_tiles(tmp_path / "colab", p, [OLD], [OLD, NEW]), p


# ---- 座標 ----

def test_pixel_of_the_lambert93_origin_by_hand():
    cols, rows = fotbcd_tiles.world_pixels(origin_pair())
    # 1 周 = 2^18 × 512 = 134217728 画素
    # col = (180 + 3) / 360 × 134217728 = 68227345.07
    # row = (1 − asinh(tan 46.5°) / π) / 2 × 134217728 = 47479961.23
    assert (cols[256, 256], rows[256, 256]) == (68227345, 47479961)


def test_grid_starts_at_the_north_west_and_keeps_the_ground_scale():
    cols, rows = fotbcd_tiles.world_pixels(origin_pair())
    # 100 画素 = 20 m。北緯 46.5 度のタイルの 1 画素は、地上で約 0.206 m → 約 97 画素
    assert cols[256, 356] - cols[256, 256] == pytest.approx(97.4, abs=1)  # 右が東
    assert rows[356, 256] - rows[256, 256] == pytest.approx(97.4, abs=1)  # 下が南


def test_tiles_of_the_origin_pair_by_hand():
    # 画素 (256, 256) は、タイル (133256, 92734) の中の (273, 153)
    # 組の端は、そこから左・上へ約 250 画素（左は中に収まり、上は 1 枚はみ出す）、右・下へ約 249 画素（右は 1 枚はみ出し、下は収まる）
    assert fotbcd_tiles.pair_tiles(origin_pair()) == [(133256, 92733), (133256, 92734), (133257, 92733), (133257, 92734)]


# ---- 並べ直し ----

def test_every_pixel_takes_the_value_of_its_own_tile():
    p = origin_pair()
    values = {t: n / 10 for n, t in enumerate(fotbcd_tiles.pair_tiles(p), start=1)}
    out = fotbcd_tiles.resample(p, lambda x, y: np.full((512, 512), values[(x, y)], dtype=np.float32))
    assert out.shape == (512, 512)
    # 左上・左下・右上・右下（タイルは x・y の順）
    assert [out[0, 0], out[-1, 0], out[0, -1], out[-1, -1]] == pytest.approx([0.1, 0.2, 0.3, 0.4])


def test_buildings_painted_on_the_tiles_come_back_to_the_same_place():
    p = pair([("UNCHANGED", OLD), ("NEW", NEW)])
    out = fotbcd_tiles.resample(p, lambda x, y: _paint(p, x, y, [OLD, NEW]))
    truth = compare_fotbcd.truth_mask(p.refs("after"))
    found = out > 0.5
    assert (found & truth).sum() / (found | truth).sum() > 0.97
    ys, xs = np.nonzero(found[:240, :240])
    assert (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1) == pytest.approx(OLD, abs=1)


# ---- コマンド ----

def test_commands_measure_the_app_tiles_end_to_end(inputs, tmp_path):
    tar, colab, _ = inputs
    probs, out = tmp_path / "probs", tmp_path / "eval.json"
    assert fotbcd_tiles.main(["--tar", str(tar), "--colab", str(colab), "--out", str(probs), "--dep", "92"]) == 0
    assert sorted(f.name for f in probs.iterdir()) == [f"{KEY}_after_512.npy", f"{KEY}_before_512.npy", "meta.json"]
    argv = ["--split", "val", "--tar", str(tar), "--probs", str(probs), "--fixed", "1.0,0.6", "--dep", "92", "--out", str(out)]
    assert ev.main(argv) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert (r["dataset"]["dep"], r["dataset"]["pairs"], list(r["by_dep"])) == ("92", 1, ["92"])
    assert (r["inference"]["model"], r["inference"]["condition"], r["inference"]["arrays"]) == ("dummy", "ign_tiles", 2)
    assert "tiles" not in r["inference"]
    extraction, new = r["overall"]["extraction"], r["overall"]["new_building"]
    assert (extraction["before"]["tp"], extraction["before"]["fp"], extraction["before"]["fn"]) == (1, 0, 0)
    assert (extraction["after"]["tp"], extraction["after"]["fp"], extraction["after"]["fn"]) == (2, 0, 0)
    assert (new["tp"], new["n_ref"], new["n_pred"]) == (1, 1, 1)  # 前の年のタイルに無い建物だけが、新築の候補になる


def _convert(inputs, out, **kw):
    return fotbcd_tiles.convert(inputs[0], inputs[1], out, log=lambda _: None, **kw)


def test_missing_tile_stops_before_writing(inputs, tmp_path):
    x, y = fotbcd_tiles.pair_tiles(inputs[2])[0]
    colabio.prob_path(inputs[1], 2014, x, y, 2.0).unlink()
    with pytest.raises(FileNotFoundError, match=f"1 個足りない（例: prob_2014_{x}_{y}_s200.npy"):
        _convert(inputs, tmp_path / "probs", dep="92")
    assert not (tmp_path / "probs").exists()


def test_pairs_without_tiles_are_not_skipped(inputs, tmp_path):
    with pytest.raises(FileNotFoundError, match="prob_2023_"):  # 県 13 の組の後の年
        _convert(inputs, tmp_path / "probs")
    assert _convert(inputs, tmp_path / "probs", exclude=[("13", "000000001")])["arrays"] == 2


def test_missing_meta_or_used_output_folder_stops(inputs, tmp_path):
    used = tmp_path / "used"
    used.mkdir()
    (used / "x.npy").write_bytes(b"")
    with pytest.raises(FileExistsError):
        _convert(inputs, used, dep="92")
    (inputs[1] / "meta.json").unlink()
    with pytest.raises(FileNotFoundError, match="meta.json"):
        _convert(inputs, tmp_path / "probs", dep="92")


# ---- 要るタイルの一覧 ----

def test_list_covers_the_pairs_once_for_each_year(tmp_path):
    """原点の組が 3 つ。0 と 1 は同じ場所で 2014・2024 年、2 は県 13 で 2014・2023 年。"""
    docs = {}
    for key, dep, after in (("000000000", "92", "2024"), ("000000001", "92", "2024"), ("000000002", "13", "2023")):
        docs[key] = doc([], dep=dep, years=("2014", after))
        docs[key]["image"]["patch_bounds"] = ORIGIN_BOUNDS
    tar = write_tar(tmp_path / "val-000000.tar", docs)
    places = [(133256, 92733), (133256, 92734), (133257, 92733), (133257, 92734)]  # 上の test_tiles_of_the_origin_pair_by_hand

    out = tmp_path / "tiles.json"
    assert fotbcd_tiles.main(["--tar", str(tar), "--dep", "92", "--exclude", "92:000000001", "--list", str(out)]) == 0
    listed = json.loads(out.read_text(encoding="utf-8"))
    assert [(t["x"], t["y"], t["year"]) for t in listed["tiles"]] == [(x, y, year) for x, y in places for year in (2014, 2024)]
    assert (listed["pairs"], listed["places"], listed["z"]) == (1, 4, 18)
    assert (listed["dep"], listed["excluded_keys"]) == ("92", ["000000001"])

    everything = fotbcd_tiles.list_tiles(tar)
    assert (everything["pairs"], everything["places"], len(everything["tiles"])) == (3, 4, 12)  # 4 か所 × 2014・2023・2024 年


def test_listed_tiles_are_exactly_what_the_conversion_needs(inputs, tmp_path):
    tar, colab, _ = inputs
    listed = fotbcd_tiles.list_tiles(tar, dep="92")["tiles"]
    names = {colabio.prob_path(colab, t["year"], t["x"], t["y"], 2.0).name for t in listed}
    assert names == {f.name for f in colab.glob("prob_*.npy")}


@pytest.mark.parametrize("extra", [[], ["--colab", "c"], ["--out", "o"], ["--colab", "c", "--out", "o", "--list", "l.json"]])
def test_list_and_conversion_are_separate_commands(tmp_path, extra, capsys):
    with pytest.raises(SystemExit):
        fotbcd_tiles.main(["--tar", str(tmp_path / "val-x.tar"), *extra])
    assert "--list だけ" in capsys.readouterr().err


# ---- 写真を並べ直す（変化を直接見つけるモデルの入力） ----

def write_photos(directory, p, before, after):
    """タイルの写真（256 px）。建物は白、ほかは黒。"""
    for x, y in fotbcd_tiles.pair_tiles(p):
        for year, rects in ((2014, before), (2024, after)):
            white = (_paint(p, x, y, rects)[::2, ::2] > 0.5).astype(np.uint8) * 255
            Image.fromarray(np.repeat(white[..., None], 3, axis=2)).save(fotbcd_tiles.photo_path(directory, year, x, y))


def photos_tar(inputs, out, **kw):
    return fotbcd_tiles.convert_photos(inputs[0], inputs[1], out, log=lambda _: None, **{"dep": "92", **kw})


def test_a_photo_is_enlarged_in_the_same_way_as_the_app(tmp_path):
    small = Image.fromarray(np.random.default_rng(0).integers(0, 256, (256, 256, 3), dtype=np.uint8))
    small.save(fotbcd_tiles.photo_path(tmp_path, 2024, 1, 2))
    large = fotbcd_tiles.load_photo(tmp_path, 2024, 1, 2)
    np.testing.assert_array_equal(large, np.asarray(small.resize((512, 512), Image.BICUBIC)))
    small.resize((512, 512)).save(fotbcd_tiles.photo_path(tmp_path, 2014, 1, 2))
    with pytest.raises(ValueError, match="写真の大きさが違う"):
        fotbcd_tiles.load_photo(tmp_path, 2014, 1, 2)


def test_photos_come_back_to_the_same_place_and_the_tar_is_reproducible(inputs, tmp_path):
    write_photos(inputs[1], inputs[2], [OLD], [OLD, NEW])
    record = photos_tar(inputs, tmp_path / "a.tar")
    assert record["sha256"] == photos_tar(inputs, tmp_path / "b.tar")["sha256"]
    assert record == {**json.loads((tmp_path / "a.tar.json").read_text(encoding="utf-8")), "file": "a.tar"}
    data = (tmp_path / "a.tar").read_bytes()
    assert (record["bytes"], record["sha256"], record["pairs"]) == (len(data), hashlib.sha256(data).hexdigest(), 1)
    with tarfile.open(tmp_path / "a.tar") as tf:
        assert tf.getnames() == [f"{KEY}.before.png", f"{KEY}.after.png"]
        after = np.asarray(Image.open(tf.extractfile(f"{KEY}.after.png")))
    assert after.shape == (512, 512, 3)
    found, truth = after[..., 0] > 127, compare_fotbcd.truth_mask(inputs[2].refs("after"))
    assert (found & truth).sum() / (found | truth).sum() > 0.95


def test_a_missing_photo_or_an_existing_tar_stops(inputs, tmp_path):
    with pytest.raises(FileNotFoundError, match="タイルの写真が"):
        photos_tar(inputs, tmp_path / "a.tar")
    assert not (tmp_path / "a.tar").exists()
    write_photos(inputs[1], inputs[2], [], [])
    photos_tar(inputs, tmp_path / "a.tar")
    with pytest.raises(FileExistsError):
        photos_tar(inputs, tmp_path / "a.tar")


def test_the_change_model_is_compared_on_the_app_photos_end_to_end(inputs, tmp_path):
    tar, colab, p = inputs
    write_photos(colab, p, [OLD], [OLD, NEW])
    common = ["--tar", str(tar), "--colab", str(colab), "--dep", "92"]
    assert fotbcd_tiles.main([*common, "--out", str(tmp_path / "probs")]) == 0
    assert fotbcd_tiles.main([*common, "--photos", str(tmp_path / "photos.tar")]) == 0
    record = json.loads((tmp_path / "photos.tar.json").read_text(encoding="utf-8"))

    def red_change(before, after):
        return np.clip(np.abs(after[..., 0] - before[..., 0]) * infer_hybridcd.STD[0], 0, 1)

    change, conditions = tmp_path / "change", {record["condition"]: None}
    done = infer_hybridcd.run_infer(tmp_path / "photos.tar", change, red_change, conditions=conditions)
    assert (done["done"], done["remaining"]) == (1, 0)
    dataset = {**infer_fotbcd.DATASET, "sha256": ev._sha256(tar)}
    infer_hybridcd.write_meta(change, {}, done["total"], dataset, conditions=conditions, photos=record)
    out = tmp_path / "result.json"
    argv = ["--tar", tar, "--buildings", tmp_path / "probs", "--building-threshold", 0.6, "--change", change / "ign_tiles"]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(evaluate_change, "excluded_pairs", lambda split, sha256: [])
        assert evaluate_change.main([str(a) for a in [*argv, "--dep", "92", "--out", out]]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert (result["dataset"]["dep"], result["dataset"]["pairs"]) == ("92", 1)
    assert result["inference"]["change"]["photos"]["sha256"] == record["sha256"]
    for method in ("current", "intersect", "building"):
        m = result["methods"][method]["with_edge"]
        assert (m["tp"], m["n_ref"], m["n_pred"]) == (1, 1, 1), method


# ---- 組を絞る指定 ----

def _three():
    return [pair([]), pair([], key="000000001", dep="13"), pair([], key="000000002")]


def test_select_pairs_by_department_and_number():
    def keys(**kw):
        return [p.key[-1] for p in fotbcd.select_pairs(_three(), **kw)]

    assert keys() == ["0", "1", "2"]
    assert keys(dep="92") == ["0", "2"]
    assert keys(exclude=[("92", "000000002")]) == ["0", "1"]
    assert keys(dep="92", exclude=[("13", "000000001"), ("92", "000000000")]) == ["2"]


@pytest.mark.parametrize(
    "kw", [{"exclude": [("92", "000000009")]}, {"exclude": [("13", "000000000")]}, {"dep": "29"}, {"dep": "13", "exclude": [("13", "000000001")]}]
)
def test_wrong_number_wrong_department_or_nothing_left_stops(kw):
    with pytest.raises(ValueError):
        fotbcd.select_pairs(_three(), **kw)


def test_exclude_can_be_repeated_and_is_recorded(tmp_path):
    docs = {f"00000000{n}": doc([("UNCHANGED", OLD)]) for n in range(3)}
    tar = write_tar(tmp_path / "val-000000.tar", docs)
    np.save(tmp_path / "000000001_before_512.npy", np.zeros((512, 512), dtype=np.float16))
    np.save(tmp_path / "000000001_after_512.npy", np.zeros((512, 512), dtype=np.float16))
    base = ["--split", "val", "--tar", str(tar), "--probs", str(tmp_path), "--fixed", "1.0,0.6"]
    out = tmp_path / "eval.json"
    assert ev.main([*base, "--exclude", "92:000000002", "--exclude", "92:000000000", "--out", str(out)]) == 0
    dataset = json.loads(out.read_text(encoding="utf-8"))["dataset"]
    assert (dataset["pairs"], dataset["footprints"]["UNCHANGED"]) == (1, 1)
    assert dataset["excluded_keys"] == ["000000000", "000000002"] and "dep" not in dataset


@pytest.mark.parametrize("extra", [["--dep", "92"], ["--exclude", "92:000000000"], ["--exclude", "000000000", "--out", "x.json"]])
def test_narrowing_needs_an_output_path_and_a_department(tmp_path, extra, capsys):
    with pytest.raises(SystemExit):
        ev.main(["--split", "val", "--tar", str(tmp_path / "val-x.tar"), "--probs", str(tmp_path), *extra])
    assert "--out が必須" in (err := capsys.readouterr().err) or "県:番号" in err
