"""前後の写真を見比べるモデル（HybridSiam-CD）で、建て替えの候補を拾う（仕様 §5.3・ADR 0021）。外部へは通信しない。

今の方式は、2014 年の写真でも見つけた建物を「もとからある建物」として候補から外す。同じ場所で建て替わった建物も、ここで外れる。
外した建物のうち、面積の SHARE_MIN 以上を、このモデルが「変わった」と見た物だけを、建て替えの候補に戻す（決めるのは diff.classify）。
入力は pipeline/colab/infer_hybridcd.py の出力（アプリの地区を渡したもの。{番号}_change_512.npy と meta.json。番号は meta の photos.areas の順）。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from . import diff, evaluate_change, geo, tilemath, vectorize

CHANGE_THRESHOLD = evaluate_change.CHANGE_THRESHOLD  # 作者の評価と同じ 0.5
MODEL = "HybridSiam-CD"


def load_meta(folder, kind: str, layers: dict, area_ids: Sequence[str]) -> dict:
    """推論の記録。別のモデル・種類・写真のものと、地区が足りないものは止める。"""
    path = Path(folder) / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    photos = meta.get("photos") or {}
    if meta.get("model") != MODEL or "areas" not in photos:
        raise ValueError(f"アプリの地区に {MODEL} をかけた出力ではない: {path}")
    if meta.get("kind", "real") != kind:
        raise ValueError(f"変化の推論の kind={meta.get('kind', 'real')!r} と、解析結果の kind={kind!r} が違う: {path}")
    if photos.get("layers") != layers:
        raise ValueError(f"変化の推論の写真が、建物の抽出の写真と違う: {photos.get('layers')} と {layers}（{path}）")
    missing = sorted(set(area_ids) - set(photos["areas"]))
    if missing:
        raise ValueError(f"変化の推論に無い地区がある: {'・'.join(missing)}（{path}）")
    return meta


def shares(folder, meta: dict, z: int, x: int, y: int, buildings: Sequence[vectorize.Building]) -> list[float]:
    """2024 年の建物ごとの、面積のうち「変わった」と見た画素が覆う割合（丸めた値。分類はこの値で決める）。"""
    number = meta["photos"]["areas"].index(tilemath.area_id(z, x, y))
    change = evaluate_change.load_change(folder, f"{number:09d}")
    changed = diff.cover_of([c.polygon for c in vectorize.components(change >= CHANGE_THRESHOLD)])
    to_px = ~tilemath.tile_transform(z, x, y, change.shape[0])
    return [round(diff.overlap_fraction(geo.affine_geom(b.geom_merc, to_px), changed), 4) for b in buildings]


def run_params(meta: dict) -> dict:
    """run.json の params.rebuilt。この項目が無い解析結果は、建て替えを調べていない（0 件とは違う）。"""
    return {
        "model": meta["model"],
        "code_revision": meta["code"]["revision"],
        "weights_sha256": meta["weights"]["sha256"],
        "change_threshold": CHANGE_THRESHOLD,
        "share_min": diff.REBUILT_SHARE_MIN,
        "device": meta.get("device"),
    }
