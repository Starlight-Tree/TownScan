"""2 時点の差分と 3 分類（仕様 §5）。

入口: 2024 年の建物の塊 c のうち、正解の建物データに載っていないもの（ov_kiban < kiban_ov_max。建物データを使わないときは全部）。
  ov_kiban・kiban_ov_max・in_kiban の kiban は以前の参照データの名前の名残。DB・API・run.json の項目名なので変えていない。
  面積が min_area_m2 未満は捨てる。残りは 2014 年の確率で確かめる:
    existing_omission : ov_2014 >= omission_ov_2014_min（旧写真に既にある。建物データの描き漏れ。モデルが両年で同じ誤検出をした場合も入る）
    confirmed_new     : ov_2014 <= new_ov_2014_max かつ prob_2014_p90 < new_p90_max（2014 のモデルが c の範囲に何も見ていない）
    uncertain         : 上のどちらでもない（reason=ambiguous）
  タイルの縁に接する塊も同じ決まりで分ける（面積と重なりは、見えている部分の値）。縁に接するかは根拠の edge_touch に残す。
  reason=edge は前の決まりの解析結果にだけある（ローダーが読めるように REASONS に残す）。
閾値は未検証の初期値（正解データで確かめていない）。run.json の params に残す。
根拠の数字は丸めた値で分類する（出力した evidence から分類を再現できるように）。
建て替えを調べたとき（仕様 §5.3）は、外した建物のうち、前後の写真を見比べるモデルが「変わった」と見た物を existing_omission（画面の「建て替えの候補」）にする。
間の年（2018・2021 年）を渡すと、モデルが最初に見つけた年を根拠に足す（仕様 §5.2。候補の決め方と分類には使わない）。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from collections.abc import Mapping, Sequence
from typing import NamedTuple

import numpy as np
from shapely.ops import unary_union

from . import geo, tilemath, vectorize

CLASS_NEW = "confirmed_new"
CLASS_OMISSION = "existing_omission"
CLASS_UNCERTAIN = "uncertain"
CLASSES = (CLASS_NEW, CLASS_OMISSION, CLASS_UNCERTAIN)
REASONS = ("new_absent_2014", "present_2014", "rebuilt", "ambiguous", "edge", "small")

# 候補にならない（捨てる）理由。candidates.geojson には出ない
DROP_IN_KIBAN = "in_kiban"
DROP_SMALL = "small"
DROP_PRESENT_BEFORE = "present_before"

LAST_YEAR = 2024  # 候補を取り出す写真の年
REBUILT_SHARE_MIN = 0.3  # 外した建物の面積のこれ以上が「変わった」なら、建て替えの候補（ADR 0021。12 地区の値を見てから決めた）
MID_PRESENT_OV_MIN = 0.5  # 間の年の抽出が候補をこれ以上覆えば、その年に見つけたとする（omission_ov_2014_min の既定と同じ値。ADR 0020）


@dataclass(frozen=True)
class DiffParams:
    kiban_ov_max: float = 0.25  # ov_kiban がこれ未満なら、建物データに載っていないとみなす（入口）
    min_area_m2: float = 20.0  # これ未満は捨てる
    omission_ov_2014_min: float = 0.5  # ov_2014 がこれ以上 → existing_omission
    new_ov_2014_max: float = 0.10  # ov_2014 がこれ以下 かつ
    new_p90_max: float = 0.20  # prob_2014_p90 がこれ未満 → confirmed_new
    # 差し引く建物データが無いとき True。前の写真でも検出した建物（existing_omission に当たるもの）は、もとからある建物として候補にしない
    drop_present_before: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class Decision(NamedTuple):
    cls: str | None  # None = 候補にしない
    reason: str


def classify(
    *,
    area_m2: float,
    ov_kiban: float,
    ov_2014: float,
    prob_2014_p90: float,
    change_share: float | None = None,
    params: DiffParams = DiffParams(),
) -> Decision:
    """根拠の数字から分類を決める（純粋な関数）。cls が None のときは候補にしない（reason が捨てる理由）。

    change_share は、前後の写真を見比べるモデルが「変わった」と見た面積の割合。None なら、建て替えを調べていない。
    """
    if ov_kiban >= params.kiban_ov_max:
        return Decision(None, DROP_IN_KIBAN)
    if area_m2 < params.min_area_m2:
        return Decision(None, DROP_SMALL)
    if ov_2014 >= params.omission_ov_2014_min:
        if params.drop_present_before:
            if change_share is not None and change_share >= REBUILT_SHARE_MIN:
                return Decision(CLASS_OMISSION, "rebuilt")
            return Decision(None, DROP_PRESENT_BEFORE)
        return Decision(CLASS_OMISSION, "present_2014")
    if ov_2014 <= params.new_ov_2014_max and prob_2014_p90 < params.new_p90_max:
        return Decision(CLASS_NEW, "new_absent_2014")
    return Decision(CLASS_UNCERTAIN, "ambiguous")


def overlap_fraction(geom, cover) -> float:
    """geom の面積のうち、cover が覆う割合（0〜1）。同じ座標系のジオメトリを渡す。"""
    if cover is None or cover.is_empty or geom.is_empty or geom.area <= 0:
        return 0.0
    return float(min(1.0, geom.intersection(cover).area / geom.area))


def cover_of(geoms_m: Sequence):
    """ジオメトリ群の和（なければ None）。壊れたものは直してから足す。"""
    fixed = [g for g in (geo.polygonal(g) for g in geoms_m) if g is not None]
    return unary_union(fixed) if fixed else None


def evidence_vs_2014(geom_m, geom_merc, cover_2014, prob_2014: np.ndarray, z: int, x: int, y: int) -> tuple[float, float]:
    """塊 1 つの、2014 年側の根拠 (ov_2014, prob_2014_p90)。丸めた値（分類はこの値で決める）。

    build_candidates と、評価の診断（既存の建物が 2014 年の抽出でどう見えるか）が同じ計算を使うために、ここに 1 つだけ置く。
    cover_2014 は cover_of(2014 年の建物の geom_m)、prob_2014 は vectorize.as_prob_array を通した配列。
    """
    ov_2014 = round(overlap_fraction(geom_m, cover_2014), 4)
    return ov_2014, p90_of(vectorize.values_in_polygon_merc(prob_2014, geom_merc, z, x, y))


def p90_of(values: np.ndarray) -> float:
    """確率の値の 90 パーセンタイル（丸めた値。値が無ければ 0）。FOTBCD の評価も同じ計算を使う。"""
    return round(float(np.percentile(values, 90)), 4) if values.size else 0.0


def first_year(ov_by_year: Mapping[int, float]) -> int | None:
    """モデルが最初に見つけた年 = そこから LAST_YEAR まで続けて見つけている、いちばん古い年。途中が抜けていれば None（決められない）。

    ov_by_year は {間の年: その年の建物が候補を覆う割合}。
    """
    first = LAST_YEAR
    for year in sorted(ov_by_year, reverse=True):
        if ov_by_year[year] < MID_PRESENT_OV_MIN:
            break
        first = year
    gap = any(ov >= MID_PRESENT_OV_MIN for year, ov in ov_by_year.items() if year < first)
    return None if gap else first


def build_candidates(
    z: int,
    x: int,
    y: int,
    buildings_2024: Sequence[vectorize.Building],
    buildings_2014: Sequence[vectorize.Building],
    prob_2014: np.ndarray,
    kiban_lonlat: Sequence,
    params: DiffParams = DiffParams(),
    mid_buildings: Mapping[int, Sequence[vectorize.Building]] | None = None,
    change_shares: Sequence[float] | None = None,
) -> tuple[list[dict], dict]:
    """地区 1 つの候補。戻り値は (候補のリスト, 数え上げ)。候補は {"building": buildings_2024 の中の番号, "geometry": lon/lat のポリゴン, "properties": {...}}。

    id は number_candidates で振る。prob_2014 は 2014 年の確率の配列（建物を取り出した倍率と同じもの）。
    mid_buildings（{間の年: 建物}）を渡すと、根拠に ov_{年} と first_year を足す。None なら調べていない（項目を持たない）。
    change_shares（buildings_2024 と同じ順の、「変わった」と見た割合）を渡すと、建て替えの候補も拾い、その根拠に change_share を足す。
    建て替えの候補は、間の年に見つけた建物が前の建物かもしれないので、first_year を None（決められない）にする。
    """
    if change_shares is not None and len(change_shares) != len(buildings_2024):
        raise ValueError(f"変化の割合の数が、建物の数と違う: {len(change_shares)} と {len(buildings_2024)}")
    cover_kiban = cover_of([geo.lonlat_to_metric_geom(g) for g in kiban_lonlat])
    cover_2014 = cover_of([b.geom_m for b in buildings_2014])
    p2014 = vectorize.as_prob_array(prob_2014)
    mid_covers = {year: cover_of([b.geom_m for b in found]) for year, found in sorted((mid_buildings or {}).items())}
    stats = {"buildings_2024": len(buildings_2024), "in_kiban": 0, "dropped_small": 0, "candidates": 0, **{c: 0 for c in CLASSES}}

    cands = []
    for n, b in enumerate(buildings_2024):
        ov_kiban = round(overlap_fraction(b.geom_m, cover_kiban), 4)
        ov_2014, p90 = evidence_vs_2014(b.geom_m, b.geom_merc, cover_2014, p2014, z, x, y)
        area = round(b.area_m2, 2)
        share = None if change_shares is None else change_shares[n]
        d = classify(area_m2=area, ov_kiban=ov_kiban, ov_2014=ov_2014, prob_2014_p90=p90, change_share=share, params=params)
        if d.cls is None:
            key = {DROP_IN_KIBAN: "in_kiban", DROP_SMALL: "dropped_small", DROP_PRESENT_BEFORE: "present_before"}[d.reason]
            stats[key] = stats.get(key, 0) + 1
            continue
        is_rebuilt = d.reason == "rebuilt"
        ov_mid = {year: round(overlap_fraction(b.geom_m, cover), 4) for year, cover in mid_covers.items()}
        minx, miny, maxx, maxy = b.geom_lonlat.bounds
        c = b.geom_lonlat.centroid
        cands.append(
            {
                "building": n,
                "geometry": b.geom_lonlat,
                "properties": {
                    "area_id": tilemath.area_id(z, x, y),
                    "class": d.cls,
                    "area_m2": area,
                    "bbox": [round(minx, 7), round(miny, 7), round(maxx, 7), round(maxy, 7)],
                    "centroid": [round(c.x, 7), round(c.y, 7)],
                    "evidence": {
                        "prob_2024_mean": round(b.prob_mean, 4),
                        "ov_2014": ov_2014,
                        "prob_2014_p90": p90,
                        "ov_kiban": ov_kiban,
                        "edge_touch": bool(b.edge_touch),
                        **({**{f"ov_{year}": ov for year, ov in ov_mid.items()}, "first_year": None if is_rebuilt else first_year(ov_mid)} if ov_mid else {}),
                        **({"change_share": share} if is_rebuilt else {}),
                    },
                    "reason": d.reason,
                },
            }
        )
        stats[d.cls] += 1
    stats["candidates"] = len(cands)
    return cands, stats


def number_candidates(x: int, y: int, cands: list[dict]) -> list[dict]:
    """面積の大きい順（同じなら位置の順）に並べ、id = c-{x}-{y}-{n}（n は 1 から）を振る。"""
    ordered = sorted(cands, key=lambda c: (-c["properties"]["area_m2"], *c["properties"]["centroid"]))
    for n, c in enumerate(ordered, start=1):
        c["id"] = f"c-{x}-{y}-{n}"
    return ordered
