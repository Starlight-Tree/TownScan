"""アプリの地区の写真にパネルの分割モデルをかけるスクリプト（pipeline/colab/infer_panels_app.py。plan の §4.2 の段 1）。

モデルとタイルの取得は偽物で、torch も GPU も通信も使わない。偽の推論は、正規化を戻した「赤の値を、パネルの確率にする」。
"""

from __future__ import annotations

import io
import json
import re
import sys

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Polygon, mapping

from pipeline import tilemath
from pipeline.colab import infer_flairhub_app as photos
from pipeline.colab import infer_panels_app as app

X, Y = 132739, 90287
AREAS = [{"x": X, "y": Y}, {"x": 132672, "y": 90168}]  # 番号の順ではない（渡した順が残ることを見る）
# アプリの 12 地区（ADR 0015。z18 の番号）
TWELVE = [
    (132739, 90287), (132672, 90168), (132693, 90124), (132705, 90274), (132706, 90273), (132727, 90287),
    (132744, 90254), (132673, 90167), (132696, 90265), (132706, 90274), (132724, 90256), (132738, 90249),
]  # fmt: skip


def png(color=(0, 0, 0), size=256):
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), color).save(buffer, format="PNG")
    return buffer.getvalue()


def tile_numbers(url):
    row, col = re.search(r"TILEROW=(\d+)&TILECOL=(\d+)$", url).groups()
    return int(col), int(row)


def fake_fetch(url):
    """地区の北東の 1 枚（x が奇数・y が偶数）だけが赤い。"""
    x, y = tile_numbers(url)
    return png((255, 0, 0) if (x % 2, y % 2) == (1, 0) else (0, 0, 0))


def red(batch):
    return np.clip(batch[..., 0] * app.STD[0] + app.MEAN[0], 0, 1)


def infer_all(out, **kwargs):
    kwargs = {"fetch": fake_fetch, "sleep": lambda _: None, **kwargs}
    records = app.run_infer(AREAS, out, kwargs.pop("predict", red), **kwargs)
    app.write_meta(out, {"device": "fake"}, AREAS, records)
    return records


# ---- タイルの番号と並べ方 ----

def test_child_tiles_by_hand():
    # z19 の番号は z18 の 2 倍と、それに 1 を足したもの。132739 × 2 = 265478、90287 × 2 = 180574
    assert app.child_tiles(X, Y) == [
        (265478, 180574, 0, 0),
        (265479, 180574, 256, 0),
        (265478, 180575, 0, 256),
        (265479, 180575, 256, 256),
    ]


def test_twelve_areas_need_48_different_tiles():
    tiles = {(tx, ty) for x, y in TWELVE for tx, ty, _, _ in app.child_tiles(x, y)}
    assert len(tiles) == 48
    # 西の端 132672 × 2、東の端 132744 × 2 + 1、北の端 90124 × 2、南の端 90287 × 2 + 1
    assert (min(x for x, _ in tiles), max(x for x, _ in tiles)) == (265344, 265489)
    assert (min(y for _, y in tiles), max(y for _, y in tiles)) == (180248, 180575)


def test_each_child_tile_lies_where_it_is_pasted():
    for tx, ty, left, top in app.child_tiles(X, Y):
        west, south, east, north = tilemath.tile_bbox_lonlat(19, tx, ty)
        assert tilemath.lonlat_to_pixel(18, X, Y, west, north, 512) == pytest.approx((left, top), abs=1e-3)
        assert tilemath.lonlat_to_pixel(18, X, Y, east, south, 512) == pytest.approx((left + 256, top + 256), abs=1e-3)


def test_photo_is_made_of_the_z19_tiles_of_2024():
    urls = []

    def fetch(url):
        urls.append(url)
        x, y = tile_numbers(url)
        return png((100 * (x - 265478), 100 * (y - 180574), 50))

    photo, records = app.fetch_photo(X, Y, fetch=fetch, sleep=lambda _: None)
    assert all("LAYER=ORTHOIMAGERY.ORTHOPHOTOS2024&" in u and "TILEMATRIXSET=PM_6_19&TILEMATRIX=19&" in u for u in urls)
    assert photo.size == (512, 512)
    corners = {(c, r): photo.getpixel((c, r)) for c in (0, 255, 256, 511) for r in (0, 255, 256, 511)}
    assert all(color == (100 * (c >= 256), 100 * (r >= 256), 50) for (c, r), color in corners.items())
    assert [(r["z"], r["x"], r["y"]) for r in records] == [(19, tx, ty) for tx, ty, _, _ in app.child_tiles(X, Y)]


def test_input_is_normalized_with_the_imagenet_values_by_hand():
    photo = Image.new("RGB", (512, 512), (255, 0, 51))
    got = app.model_input(photo)
    assert got.shape == (512, 512, 3) and got.dtype == np.float32
    # (1 − 0.485) / 0.229 = 2.2489、(0 − 0.456) / 0.224 = −2.0357、(0.2 − 0.406) / 0.225 = −0.9156
    assert got[0, 0] == pytest.approx([2.2489, -2.0357, -0.9156], abs=1e-4)


# ---- 推論と保存 ----

def test_each_area_is_saved_in_the_given_order(tmp_path):
    waits = []
    records = infer_all(tmp_path, sleep=waits.append)
    assert [r["x"] for r in records] == [265478, 265479, 265478, 265479, 265344, 265345, 265344, 265345]
    assert waits == [photos.INTERVAL_S] * 8
    prob = np.load(tmp_path / f"panel_2024_{X}_{Y}.npy")
    assert prob.shape == (512, 512) and prob.dtype == np.float16
    assert prob[:256, 256:].min() == 1  # 北東の 1 枚だけ
    assert np.count_nonzero(prob) == 256 * 256
    assert Image.open(tmp_path / f"photo_2024_{X}_{Y}.png").getpixel((511, 0)) == (255, 0, 0)
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert (meta["areas"], len(meta["tiles"]), meta["target"]) == (AREAS, 8, "solar_panel")


def test_bad_tile_or_failed_fetch_stops_before_saving(tmp_path):
    with pytest.raises(ValueError, match="タイルの大きさ"):
        app.run_infer(AREAS, tmp_path, red, fetch=lambda _: png(size=512), sleep=lambda _: None)

    def broken(url):
        raise OSError("down")

    waits = []
    with pytest.raises(OSError):
        app.run_infer(AREAS, tmp_path, red, fetch=broken, sleep=waits.append)
    assert waits == [photos.INTERVAL_S]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bad", [lambda x: x[..., 0], lambda x: np.full(x.shape[:3], np.nan), lambda x: x[0, ..., 0]])
def test_broken_predictions_are_not_saved(tmp_path, bad):
    with pytest.raises(ValueError, match="推論の出力"):
        app.run_infer(AREAS, tmp_path, bad, fetch=fake_fetch, sleep=lambda _: None)
    assert not list(tmp_path.iterdir())


def test_no_areas_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="TILES"):
        app.run_infer([], tmp_path, red)


def test_only_the_auxiliary_weights_are_dropped():
    state = {"backbone.conv1.weight": 1, "classifier.4.weight": 2, "aux_classifier.4.weight": 3, "other": 4}
    assert app.used_weights(state) == {"backbone.conv1.weight": 1, "classifier.4.weight": 2, "other": 4}


def test_one_run_reports_that_nothing_remains(tmp_path, monkeypatch, capsys):
    """実行役は、remaining が 0 になるまで infer を繰り返す。パネルは 1 回で全部流す。"""
    run_infer = app.run_infer
    monkeypatch.setattr(app, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(app, "_load_predict", lambda: (red, {"device": "Apple M3 (MPS)"}))
    monkeypatch.setattr(app, "run_infer", lambda *a: run_infer(*a, fetch=fake_fetch, sleep=lambda _: None))
    app.run_part("infer", AREAS)
    label, line = capsys.readouterr().out.strip().split(" ", 1)
    progress = json.loads(line)
    assert (label, progress["done"], progress["remaining"], progress["tiles"]) == ("INFER", 2, 0, 8)
    assert progress["seconds"] >= 0
    assert json.loads((tmp_path / "out" / "meta.json").read_text(encoding="utf-8"))["device"] == "Apple M3 (MPS)"


# ---- 取り出し ----

def test_pack_and_unpack_give_back_the_same_files(tmp_path):
    out = tmp_path / "out"
    infer_all(out)
    assert app.pack(out, tmp_path / "pack")["files_total"] == 5  # 2 地区 × 2 つと meta.json
    assert app.cli(["unpack", str(tmp_path / "pack"), str(tmp_path / "back")]) == 0
    assert sorted(p.name for p in (tmp_path / "back").iterdir()) == sorted(p.name for p in out.iterdir())
    assert all((tmp_path / "back" / p.name).read_bytes() == p.read_bytes() for p in out.iterdir())
    assert app.cli([]) == 2


def test_pack_needs_finished_and_complete_outputs(tmp_path):
    out = tmp_path / "out"
    app.run_infer(AREAS, out, red, fetch=fake_fetch, sleep=lambda _: None)
    with pytest.raises(ValueError, match="meta.json"):
        app.pack(out, tmp_path / "pack")
    infer_all(out)
    (out / f"photo_2024_{X}_{Y}.png").unlink()
    with pytest.raises(ValueError, match="出力の数"):
        app.pack(out, tmp_path / "pack")


def test_colab_source_loads_the_shared_scripts_first(monkeypatch):
    shared = ("infer_fotbcd", "infer_flairhub", "infer_flairhub_app")
    for name in shared:
        monkeypatch.delitem(sys.modules, name, raising=False)
    code = compile(app.colab_source("unknown", [{**AREAS[0], "val_new": 7}]), "colab", "exec")
    scope = {"__name__": "__main__"}
    try:
        with pytest.raises(ValueError, match="PART は setup・infer・pack"):
            exec(code, scope)
        assert scope["TILES"] == [AREAS[0]]
        assert scope["photos"] is sys.modules["infer_flairhub_app"]
        assert scope["MODEL"] == app.MODEL
    finally:
        for name in shared:
            sys.modules.pop(name, None)


# ---- 枠を重ねた画像 ----

def test_overlay_draws_panels_and_buildings_beside_the_photo(tmp_path):
    src, out = tmp_path / "colab", tmp_path / "overlay"
    src.mkdir()
    prob = np.zeros((512, 512), dtype=np.float16)
    prob[100:150, 300:340] = 0.5  # 40×50 画素のパネル。閾値ちょうどは入れる
    prob[200:210, 200:210] = 0.49
    np.save(src / f"panel_2024_{X}_{Y}.npy", prob)
    Image.new("RGB", (512, 512), (90, 90, 90)).save(src / f"photo_2024_{X}_{Y}.png")
    (src / "meta.json").write_text(json.dumps({"areas": AREAS[:1]}), encoding="utf-8")

    def building(area_id, x0, y0, x1, y1):
        ring = [tilemath.pixel_to_lonlat(18, X, Y, c, r, 512) for c, r in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        return {"type": "Feature", "properties": {"area_id": area_id}, "geometry": mapping(Polygon(ring))}

    features = [building(f"z18-{X}-{Y}", 280, 80, 400, 180), building("z18-1-1", 20, 20, 60, 60)]
    (tmp_path / "buildings.geojson").write_text(json.dumps({"features": features}), encoding="utf-8")

    lines = []
    assert app.overlay(src, tmp_path / "buildings.geojson", out, log=lines.append) == 1
    view = Image.open(out / f"overlay_{X}_{Y}.png")
    assert view.size == (2048, 1024)

    def box(color):
        rows, cols = np.nonzero((np.asarray(view) == color).all(axis=2))
        return cols.min(), rows.min(), cols.max(), rows.max()

    # 右の写真は 1024 から始まり、2 倍。パネルの左上は (1024 + 300 × 2, 100 × 2)
    assert box(app.PANEL_COLOR) == pytest.approx((1624, 200, 1704, 300), abs=1)
    assert box(app.BUILDING_COLOR) == pytest.approx((1584, 160, 1824, 360), abs=1)  # 別の地区の建物は描かない
    assert (np.asarray(view)[:, :1024] == 90).all()  # 左は写真のまま
    # 北緯 48.764 度の z18・512 px は 0.29858 × cos(48.764°) = 0.1968 m/px。2,000 画素 = 77.5 m²
    assert lines == [f"z18-{X}-{Y}: パネルの塊 1 個・約 77 m²（閾値 0.5）"]
