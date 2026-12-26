"""屋根の太陽光パネルを、2024 年の建物と結びつける（仕様 §5.1）。外部へは通信しない。

入力は pipeline/colab/infer_panels_app.py の出力（パネルの確率 512×512 と meta.json）。run_postprocess --panels が使う。
  芯: 確率 0.9 以上のつながりで、2 m² 以上のもの。「ある・ない」は芯だけで決める。
  形: 芯を含む、確率 0.5 以上のつながり。面積と枠に使う（芯だけでは実物より小さくなるため）。
  境: 建物は地区ごとに数えるので、地区の境で切れた 1 棟を 2 回数えることがある。その組を記録する（数は変えない）。
このアプリの写真での精度は測っていない。

枠を重ねた画像（左が写真、右が枠つき）:
  python -m pipeline.panels data/townscan/fr3/out data/townscan/pv1/colab data/townscan/fr3/overlay
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import shapely
from PIL import ImageDraw

from . import geo, tilemath, vectorize
from .colab import infer_panels_app as app

CORE_THRESHOLD = 0.9  # 芯の 2 つの値は、BDAPPV の val で選んだ設定（仕様 §6.3）
MIN_CORE_M2 = 2.0
SHAPE_THRESHOLD = 0.5  # 配布元の設定
SPLIT_GAP_M = 1.0  # 地区の境で切れた建物とみなす、境からの隙間。建物の形は簡略化（0.3 m）で縁から少し離れる
PANEL_BUILDING_COLOR = (0, 255, 0)


def load_meta(folder, kind: str) -> dict:
    """推論の記録。パネルの推論でないものと、解析結果と種類（実データ・合成）が違うものは止める。"""
    path = Path(folder) / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    if meta.get("target") != "solar_panel":
        raise ValueError(f"パネルの推論の出力ではない: {path}")
    if meta.get("kind", "real") != kind:
        raise ValueError(f"パネルの推論の kind={meta.get('kind', 'real')!r} と、解析結果の kind={kind!r} が違う: {path}")
    return meta


def _blobs(prob, threshold: float, min_px: int = 1) -> list:
    """つながり（4 近傍）ごとの形。画素座標。"""
    return [geo.polygonal(c.polygon) for c in vectorize.components(prob >= threshold) if c.polygon.area >= min_px]


def find_panels(prob, z: int, x: int, y: int, buildings: Sequence[vectorize.Building], candidate_ids: Mapping[int, str]) -> list[tuple]:
    """地区 1 つのパネル [(lon/lat の形, properties)]。パネルがある建物を番号の順に 1 件ずつ、そのあとに建物の外の形。

    buildings は 2024 年の建物（vectorize_tile の順）、candidate_ids は {buildings の中の番号: 候補の id}。
    """
    p = vectorize.as_prob_array(prob)
    size = p.shape[0]
    min_px = vectorize.min_blob_px(z, x, y, size, MIN_CORE_M2)
    to_merc = tilemath.tile_transform(z, x, y, size)
    cores = _blobs(p, CORE_THRESHOLD, min_px)
    shapes = [s for s in _blobs(p, SHAPE_THRESHOLD) if any(s.contains(c.representative_point()) for c in cores)]

    def panel(shape_px, building: int | None) -> tuple:
        lonlat = shapely.orient_polygons(geo.merc_to_lonlat_geom(geo.affine_geom(shape_px, to_merc)))
        return lonlat, {
            "area_id": tilemath.area_id(z, x, y),
            "building": building,
            "candidate_id": candidate_ids.get(building),
            "area_m2": round(geo.area_m2(lonlat), 2),
            "prob_mean": round(float(vectorize.values_covering_px(p, shape_px).mean()), 4),
        }

    found, outside = [], shapes
    for n, b in enumerate(buildings):
        outline = geo.affine_geom(b.geom_merc, ~to_merc)
        if sum(c.intersection(outline).area for c in cores) < min_px:
            continue
        found.append(panel(geo.polygonal(shapely.union_all(shapes).intersection(outline)), n))
        outside = [s for s in outside if s.intersection(outline).area == 0]
    return found + [panel(s, None) for s in outside]


def count_panels(features: Sequence[dict]) -> dict:
    """パネルがある建物の数と、建物の外の形の数。"""
    buildings = sum(f["properties"]["building"] is not None for f in features)
    return {"buildings": buildings, "outside": len(features) - buildings}


def _spans_on_edge(geom, axis: int, edge: float, gap: float) -> list[tuple[float, float]]:
    """形のうち、辺（axis=0 なら x=edge、1 なら y=edge）から gap 以内の部分の、辺に沿った範囲 [(始まり, 終わり)]。"""
    bounds = list(geom.bounds)
    bounds[axis], bounds[axis + 2] = edge - gap, edge + gap
    parts = shapely.get_parts(shapely.clip_by_rect(geom, *bounds))
    return [(p.bounds[1 - axis], p.bounds[3 - axis]) for p in parts if not p.is_empty]


def find_split(with_panels: Mapping[tuple[int, int, int], Sequence]) -> list[list[str]]:
    """同じ建物が地区の境で切れて、2 回数えられた組 [[地区 id, 地区 id]]。西と東、または北と南の順。

    with_panels は {(z, x, y): パネルがある建物の形（EPSG:3857）}。辺を共有する 2 地区の建物が、どちらもその辺から SPLIT_GAP_M 以内にあり、
    辺に沿った範囲が重なれば 1 組とする。
    """
    pairs = []
    for (z, x, y), here in sorted(with_panels.items()):
        _, south, east, _ = tilemath.tile_bounds_3857(z, x, y)
        gap = SPLIT_GAP_M / math.cos(math.radians(tilemath.tile_center_lonlat(z, x, y)[1]))  # 地上の m → EPSG:3857 の m
        for neighbor, axis, edge in (((z, x + 1, y), 0, east), ((z, x, y + 1), 1, south)):
            for a in here:
                for b in with_panels.get(neighbor, ()):
                    spans_b = _spans_on_edge(b, axis, edge, gap)
                    if any(lo < hi_b and lo_b < hi for lo, hi in _spans_on_edge(a, axis, edge, gap) for lo_b, hi_b in spans_b):
                        pairs.append([tilemath.area_id(z, x, y), tilemath.area_id(*neighbor)])
    return pairs


def run_params(meta: dict, features: Sequence[dict], split: list[list[str]]) -> dict:
    """run.json の params.panels。この項目が無い解析結果は、パネルを調べていない（0 件とは違う）。"""
    return {
        **{k: meta[k] for k in ("model", "model_revision", "model_sha256")},
        "core_threshold": CORE_THRESHOLD,
        "min_core_m2": MIN_CORE_M2,
        "shape_threshold": SHAPE_THRESHOLD,
        **count_panels(features),
        "split": split,
    }


def overlay(run_out, colab_dir, image_dir, log: Callable[[str], None] = print) -> int:
    """地区ごとに、左に写真、右に同じ写真と枠（緑がパネルのある建物、黄がほかの建物、赤がパネル）を並べた画像を書く。"""
    out = Path(image_dir)
    out.mkdir(parents=True, exist_ok=True)
    areas, buildings, panels = (
        json.loads((Path(run_out) / name).read_text(encoding="utf-8")) for name in ("areas.json", "buildings_2024.geojson", "panels.geojson")
    )
    for area in areas:
        x, y = area["x"], area["y"]
        view = app.photo_twice(colab_dir, x, y)
        draw = ImageDraw.Draw(view)
        found = [f for f in panels["features"] if f["properties"]["area_id"] == area["id"]]
        with_panel = {f["properties"]["building"] for f in found}
        in_area = [f for f in buildings["features"] if f["properties"]["area_id"] == area["id"]]
        for n, f in enumerate(in_area):
            color, width = (PANEL_BUILDING_COLOR, 3) if n in with_panel else (app.BUILDING_COLOR, 1)
            app.outline_lonlat(draw, f["geometry"], x, y, color, width)
        for f in found:
            app.outline_lonlat(draw, f["geometry"], x, y, app.PANEL_COLOR, 2)
        view.save(out / f"overlay_{x}_{y}.png")
        n = count_panels(found)
        log(f"{area['id']}: パネルのある建物 {n['buildings']}/{len(in_area)}・建物の外 {n['outside']}")
    return len(areas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="パネルのある建物の枠を、写真に重ねた画像を作る")
    ap.add_argument("run_out", help="後処理の出力（例: data/townscan/fr3/out）")
    ap.add_argument("colab", help="パネルの推論の出力（例: data/townscan/pv1/colab）")
    ap.add_argument("images", help="画像の保存先")
    a = ap.parse_args(argv)
    print(f"重ねた画像: {overlay(a.run_out, a.colab, a.images)} 枚 → {a.images}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
