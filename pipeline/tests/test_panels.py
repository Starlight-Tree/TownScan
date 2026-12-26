"""パネルと建物の結びつけ（pipeline/panels.py。仕様 §5.1）。値は手計算。

確率は 512×512。北緯 48.764 度の z18・512 px は 0.1968 m/px なので、1 画素は 0.03873 m²、2 m² は 52 画素。
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import box

from pipeline import geo, panels, tilemath, vectorize
from pipeline.colab import infer_panels_app as app

TILE = (18, 132739, 90287)
AREA_ID = "z18-132739-90287"
PX_M2 = 0.03873
CORE, WEAK = 0.95, 0.7


def paint(*items):
    """(x0, y0, x1, y1, 確率) を順に塗った 512×512。"""
    a = np.zeros((512, 512), dtype=np.float32)
    for x0, y0, x1, y1, value in items:
        a[y0:y1, x0:x1] = value
    return a


def find(prob, *building_rects, candidates=None):
    buildings = vectorize.vectorize_tile(paint(*((*r, 0.9) for r in building_rects)), *TILE)
    assert len(buildings) == len(building_rects)
    return panels.find_panels(prob, *TILE, buildings, candidates or {})


def summary(found):
    """(建物の番号, 面積を画素の数に直したもの)"""
    return [(p["building"], round(p["area_m2"] / PX_M2)) for _, p in found]


BIG = (100, 100, 300, 300)  # 40,000 画素。面積の大きい順なので番号は 0
SMALL = (320, 100, 420, 200)  # 10,000 画素。番号は 1


def test_one_panel_on_one_building_by_hand():
    prob = paint((120, 120, 140, 132, WEAK), (125, 121, 135, 131, CORE))  # 形 20×12、芯 10×10
    ((geometry, props),) = find(prob, BIG, SMALL, candidates={0: "c-132739-90287-1"})
    assert (props["area_id"], props["building"], props["candidate_id"]) == (AREA_ID, 0, "c-132739-90287-1")
    assert props["area_m2"] == pytest.approx(240 * PX_M2, rel=0.002)  # 9.30 m²
    assert props["prob_mean"] == pytest.approx((100 * CORE + 140 * WEAK) / 240, abs=1e-4)
    west, north = tilemath.pixel_to_lonlat(*TILE, 120, 120, 512)
    east, south = tilemath.pixel_to_lonlat(*TILE, 140, 132, 512)
    assert geometry.bounds == pytest.approx((west, south, east, north), abs=1e-9)


def test_only_the_core_decides_and_it_needs_two_square_metres():
    # 芯 52 画素（2.01 m²）は入り、51 画素（1.98 m²）は入らない
    assert summary(find(paint((120, 120, 140, 140, WEAK), (120, 120, 133, 124, CORE)), BIG)) == [(0, 400)]
    assert find(paint((120, 120, 140, 140, WEAK), (120, 120, 137, 123, CORE)), BIG) == []
    # 小さい芯がいくつあっても、足さない
    assert find(paint((120, 120, 160, 160, WEAK), (120, 120, 125, 130, CORE), (140, 120, 145, 130, CORE)), BIG) == []
    # ちょうど 0.9（推論の出力と同じ float32）は芯に入る
    assert summary(find(paint((120, 120, 140, 140, WEAK), (120, 120, 133, 124, np.float32(0.9))), BIG)) == [(0, 400)]
    # 0.9 に届かない所は、広くても芯にしない
    assert find(paint((120, 120, 200, 200, 0.89)), BIG) == []


def test_the_shape_is_everything_at_half_or_more_joined_to_the_core():
    prob = paint((120, 120, 140, 140, 0.5), (140, 120, 150, 140, 0.49), (120, 120, 130, 130, CORE), (200, 200, 220, 220, WEAK))
    # 0.5 ちょうどは形に入り、0.49 は入らない。離れた芯の無い塊は捨てる
    assert summary(find(prob, BIG)) == [(0, 400)]
    hole = paint((120, 120, 140, 140, CORE), (125, 125, 135, 135, 0))
    assert summary(find(hole, BIG)) == [(0, 300)]


def test_a_shape_over_two_buildings_is_judged_for_each():
    # 建物の間は x = 300〜320。形は x = 280〜340・10 画素の高さ
    both = paint((280, 150, 340, 160, WEAK), (280, 150, 290, 160, CORE), (330, 150, 340, 160, CORE))
    assert summary(find(both, BIG, SMALL)) == [(0, 200), (1, 200)]  # 間の 200 画素は、どちらにも入れない
    # 芯が大きい方にだけある。もう一方の建物にかかる部分は数えない
    one = paint((280, 150, 340, 160, WEAK), (280, 150, 290, 160, CORE))
    assert summary(find(one, BIG, SMALL)) == [(0, 200)]


def test_a_core_across_the_wall_counts_only_the_part_inside():
    # 芯 10×10 のうち、建物の中が 60 画素なら入る。50 画素では足りず、形の全体を建物の外にする
    assert summary(find(paint((294, 150, 304, 160, CORE)), BIG)) == [(0, 60)]
    assert summary(find(paint((295, 150, 305, 160, CORE)), BIG)) == [(None, 100)]
    # 2 つの芯がまたがるときは、建物の中の分を足す（30 + 30 画素）
    assert summary(find(paint((297, 150, 307, 160, CORE), (297, 200, 307, 210, CORE)), BIG)) == [(0, 60)]


def test_shapes_off_the_buildings_are_kept_apart():
    prob = paint((400, 400, 420, 410, WEAK), (400, 400, 410, 410, CORE), (120, 120, 130, 130, CORE), (450, 450, 460, 460, CORE))
    found = find(prob, BIG)
    assert summary(found) == [(0, 100), (None, 200), (None, 100)]
    assert [p["candidate_id"] for _, p in found] == [None] * 3
    assert panels.count_panels([{"properties": p} for _, p in found]) == {"buildings": 1, "outside": 2}
    assert summary(find(prob)) == [(None, 100), (None, 200), (None, 100)]  # 建物が 1 棟も無い地区


def test_panels_of_one_building_become_one_record():
    prob = paint((120, 120, 130, 130, CORE), (200, 200, 220, 210, CORE))
    ((geometry, props),) = find(prob, BIG)
    assert geometry.geom_type == "MultiPolygon" and len(geometry.geoms) == 2
    assert all(g.exterior.is_ccw for g in geometry.geoms)  # GeoJSON の輪の向き
    assert props["area_m2"] == pytest.approx(300 * PX_M2, rel=0.002)
    assert props["area_m2"] == pytest.approx(geo.area_m2(geometry), abs=0.01)


def test_no_panels_at_all():
    assert find(paint(), BIG) == []


# ---- 推論の出力の読み込み ----

def _write_meta(folder, **changes):
    meta = {"target": "solar_panel", "model": "m", "model_revision": "r", "model_sha256": "s", **changes}
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def test_the_input_must_be_a_panel_inference_of_the_same_kind(tmp_path):
    _write_meta(tmp_path)
    assert panels.load_meta(tmp_path, "real")["model"] == "m"
    with pytest.raises(ValueError, match="kind"):
        panels.load_meta(tmp_path, "synthetic")
    _write_meta(tmp_path, kind="synthetic")
    with pytest.raises(ValueError, match="kind"):
        panels.load_meta(tmp_path, "real")
    _write_meta(tmp_path, target="bdappv_ign")
    with pytest.raises(ValueError, match="パネルの推論の出力ではない"):
        panels.load_meta(tmp_path, "real")


@pytest.mark.parametrize(
    "bad, message", [(np.zeros((256, 256)), "大きさ"), (np.full((512, 512), 1.5), "0〜1 の外"), (np.full((512, 512), np.nan), "0〜1 の外")]
)
def test_broken_probabilities_are_refused(tmp_path, bad, message):
    np.save(tmp_path / "panel_2024_1_2.npy", bad)
    with pytest.raises(ValueError, match=message):
        app.load_prob(tmp_path, 1, 2)


def test_run_params_record_the_model_the_setting_and_the_numbers():
    meta = {"target": "solar_panel", "model": "m", "model_revision": "r", "model_sha256": "s", "device": "T4"}
    assert panels.run_params(meta, [], [["z18-1-1", "z18-2-1"]]) == {
        "model": "m", "model_revision": "r", "model_sha256": "s",
        "core_threshold": 0.9, "min_core_m2": 2.0, "shape_threshold": 0.5,
        "buildings": 0, "outside": 0, "split": [["z18-1-1", "z18-2-1"]],
    }  # fmt: skip


# ---- 地区の境で切れた建物 ----

EAST, SOUTH, DIAGONAL = (18, TILE[1] + 1, TILE[2]), (18, TILE[1], TILE[2] + 1), (18, TILE[1] + 1, TILE[2] + 1)


def split(*placed):
    """(地区, 512×512 の画素の矩形 x0, y0, x1, y1) を、パネルがある建物として置く。1 画素は 0.1968 m なので、1 m は 5.08 画素。"""
    with_panels = {}
    for tile, rect in placed:
        with_panels.setdefault(tile, []).append(geo.affine_geom(box(*rect), tilemath.tile_transform(*tile, 512)))
    return panels.find_split(with_panels)


def test_buildings_touching_across_a_shared_edge_are_one_pair():
    west_east = [["z18-132739-90287", "z18-132740-90287"]]
    assert split((TILE, (400, 100, 512, 200)), (EAST, (0, 150, 90, 260))) == west_east  # 辺の上の 150〜200 が重なる
    assert split((EAST, (0, 150, 90, 260)), (TILE, (400, 100, 512, 200))) == west_east  # 渡す順に依らない
    assert split((TILE, (100, 400, 200, 512)), (SOUTH, (150, 0, 260, 90))) == [["z18-132739-90287", "z18-132739-90288"]]
    # 簡略化で縁から離れても、1 m 以内（5 画素 = 0.98 m）なら 1 組。6 画素（1.18 m）は離れている
    assert split((TILE, (400, 100, 507, 200)), (EAST, (5, 100, 90, 200))) == west_east
    assert split((TILE, (400, 100, 506, 200)), (EAST, (0, 100, 90, 200))) == []
    assert split((TILE, (400, 100, 512, 200)), (EAST, (6, 100, 90, 200))) == []


def test_buildings_apart_along_the_edge_or_only_at_a_corner_are_not_a_pair():
    assert split((TILE, (400, 100, 512, 200)), (EAST, (0, 210, 90, 300))) == []  # 同じ辺に接するが、範囲が離れている
    assert split((TILE, (400, 100, 512, 200)), (EAST, (0, 200, 90, 300))) == []  # 角だけで接する
    assert split((TILE, (400, 400, 512, 512)), (DIAGONAL, (0, 0, 90, 90))) == []  # 斜めの地区は、辺を共有しない
    assert split((TILE, (100, 100, 200, 200)), (EAST, (100, 100, 200, 200))) == []
    # 辺から離れた所の範囲は見ない: L 字の建物が辺に接するのは 100〜120 だけ
    l_shape = box(400, 100, 512, 120).union(box(400, 100, 420, 300))
    placed = {t: [geo.affine_geom(g, tilemath.tile_transform(*t, 512))] for t, g in ((TILE, l_shape), (EAST, box(0, 200, 90, 300)))}
    assert panels.find_split(placed) == []
    assert panels.find_split({}) == panels.find_split({TILE: [], EAST: []}) == []


def test_every_split_building_is_its_own_pair():
    pairs = split((TILE, (400, 100, 512, 200)), (TILE, (400, 300, 512, 400)), (EAST, (0, 100, 90, 200)), (EAST, (0, 300, 90, 400)))
    assert pairs == [["z18-132739-90287", "z18-132740-90287"]] * 2


# ---- 枠を重ねた画像 ----

def test_overlay_marks_the_buildings_with_panels(tmp_path):
    _, x, y = TILE

    def feature(rect, **props):
        x0, y0, x1, y1 = rect
        ring = [list(tilemath.pixel_to_lonlat(*TILE, c, r, 512)) for c, r in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
        return {"type": "Feature", "properties": {"area_id": AREA_ID, **props}, "geometry": {"type": "Polygon", "coordinates": [ring]}}

    run, colab, out = tmp_path / "run", tmp_path / "colab", tmp_path / "overlay"
    run.mkdir()
    colab.mkdir()
    Image.new("RGB", (512, 512), (90, 90, 90)).save(colab / f"photo_2024_{x}_{y}.png")
    (run / "areas.json").write_text(json.dumps([{"id": AREA_ID, "x": x, "y": y}]), encoding="utf-8")
    (run / "buildings_2024.geojson").write_text(json.dumps({"features": [feature(BIG), feature(SMALL)]}), encoding="utf-8")
    (run / "panels.geojson").write_text(json.dumps({"features": [feature((340, 120, 360, 130), building=1)]}), encoding="utf-8")
    lines = []
    assert panels.overlay(run, colab, out, log=lines.append) == 1
    assert lines == [f"{AREA_ID}: パネルのある建物 1/2・建物の外 0"]
    view = np.asarray(Image.open(out / f"overlay_{x}_{y}.png"))

    def bounds(color):
        rows, cols = np.nonzero((view == color).all(axis=2))
        return cols.min(), rows.min(), cols.max(), rows.max()

    # 右の写真は 1024 から始まり、2 倍
    assert bounds(app.BUILDING_COLOR) == pytest.approx((1224, 200, 1624, 600), abs=2)  # BIG
    assert bounds(panels.PANEL_BUILDING_COLOR) == pytest.approx((1664, 200, 1864, 400), abs=2)  # SMALL
    assert bounds(app.PANEL_COLOR) == pytest.approx((1704, 240, 1744, 260), abs=2)
    assert (view[:, :1024] == 90).all()  # 左は写真のまま
