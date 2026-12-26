"""FOTBCD で、変化を直接見つけるモデルを新築の候補に使ったときの値を、今の方式と比べる CLI（仕様 §6.1）。外部へは通信しない。

変化のモデルの出力は「変わった（新築か取り壊し）」の 1 種類なので、後の写真の建物（今のモデルの出力）と重ねて新築の候補にする:
  intersect（主） : 後の建物の画素 かつ 変化の画素を、あらためて塊にする。もとの建物とつながった新築も切り出せる
  building（参考）: 後の写真の建物 1 つを、面積の半分以上が変化なら候補にする。形は今の方式と同じ
今の方式（current）は evaluate_fotbcd と同じ計算。3 つとも、同じ正解（今の方式の除外で残ったもの）で数える。
変化の閾値は、作者の評価と同じ 0.5 を見出しの値にする（結果を見る前に決めた）。val では、ほかの閾値も sweep に参考として残す。
test は 1 回だけ使う（ADR 0015）。--split test と書いたときだけ動き、閾値は val で決めた値だけ、外す組は推論の前に決めた一覧だけを使う。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from . import compare_fotbcd, diff, evaluate, evaluate_fotbcd as ev, fotbcd, vectorize

CHANGE_THRESHOLD = 0.5
CHANGE_THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7)
CHANGED_MIN = 0.5  # building: 建物の面積のこの割合以上が変化なら候補
METHODS = ("intersect", "building")
CURRENT = "current"
CHANGE_LABELS = ("NEW", "DEMOLISHED")
BUILDING_THRESHOLDS = {"native": 0.7, "lowres": 0.6}  # 写真の条件 → 今の方式の閾値（val で決めた値。test はこれ以外を受け付けない）
TEST_OVERLAP = Path(__file__).with_name("flairhub_overlap_test.json")
VIEWS = {"overall": True, ev.WITH_EDGE: False}  # 出力の名前 → 端に接するものを除くか


def change_path(change_dir, key: str) -> Path:
    return Path(change_dir) / f"{key}_change_{fotbcd.SIZE_PX}.npy"


def load_change(change_dir, key: str) -> np.ndarray:
    path = change_path(change_dir, key)
    a = np.load(path, allow_pickle=False).astype(np.float32)
    if a.shape != (fotbcd.SIZE_PX, fotbcd.SIZE_PX) or not (np.isfinite(a).all() and a.min() >= 0 and a.max() <= 1):
        raise ValueError(f"変化の確率の大きさが違うか、0〜1 の外か、NaN がある: {path.name}")
    return a


NOTES = {
    "val": [
        "調整に使ったデータの値。変化のモデルは、作者が val の成績で版を選んでいるので、少し有利に出る。",
        "見出しの変化の閾値 0.5 は、結果を見る前に決めた。sweep は参考で、選び直しには使っていない。",
    ],
    "test": [
        "調整に使っていないデータの値。閾値は val で、外す組は推論の前に決めた。この結果を見て設定を変えない。",
        "人が選んだ組で、無作為の標本ではない。県は val と同じ 3 つなので、別の地域の実力は示さない。",
    ],
}


def _count(new_refs: Sequence, candidates: Sequence) -> dict[str, int]:
    return {"n_ref": len(new_refs), "n_pred": len(candidates), "tp": evaluate.match_objects(candidates, new_refs)}


def _candidates(preds: Sequence[ev.Predicted], dropped_refs: Sequence[fotbcd.Footprint], *, drop_edge: bool) -> list:
    """塊のうち、端・小さいもの・数えない正解と半分以上重なるものを除いた形。"""
    kinds = [ev._seed_kind(p, p.area_m2, drop_edge) for p in preds]
    kept, _ = ev._drop(preds, kinds, dropped_refs)
    return [p.geom for p in kept]


def pair_counts(
    pair: fotbcd.Pair,
    before: np.ndarray,
    after: np.ndarray,
    change: np.ndarray,
    building_threshold: float,
    thresholds: Sequence[float] = CHANGE_THRESHOLDS,
) -> dict[tuple, Counter]:
    """1 組の数。キーは (view, 方式, 変化の閾値)。今の方式の閾値は None。"""
    before_preds = ev.predict_buildings(before, building_threshold)
    after_preds = ev.predict_buildings(after, building_threshold)
    cover_before = diff.cover_of([p.geom for p in before_preds])
    refs = pair.refs("after")
    cut = {t: ev.predict_buildings(np.where(change >= t, after, 0.0), building_threshold) for t in thresholds}
    cover = {t: diff.cover_of([c.polygon for c in vectorize.components(change >= t)]) for t in thresholds}

    out = {}
    for view, drop_edge in VIEWS.items():
        kept_refs, kept_preds, _, _ = ev.exclude(refs, after_preds, drop_edge=drop_edge)
        kept_ids = {id(r) for r in kept_refs}
        dropped_refs = [r for r in refs if id(r) not in kept_ids]
        new_refs = [r.geom for r in kept_refs if r.label == "NEW"]
        current = [p.geom for p in kept_preds if ev.classify_after(p, cover_before, before) == diff.CLASS_NEW]
        out[(view, CURRENT, None)] = Counter(_count(new_refs, current))
        for t in thresholds:
            out[(view, "intersect", t)] = Counter(
                _count(new_refs, _candidates(cut[t], dropped_refs, drop_edge=drop_edge))
            )
            changed = [p.geom for p in kept_preds if _changed_share(p.geom, cover[t]) >= CHANGED_MIN]
            out[(view, "building", t)] = Counter(_count(new_refs, changed))
    return out


def _changed_share(geom, cover_px) -> float:
    """建物の面積のうち、変化の画素が覆う割合。cover_px は画素の座標なので、建物の側を画素に直す。"""
    from shapely import affinity

    return diff.overlap_fraction(affinity.scale(geom, 1 / fotbcd.GSD_M, 1 / fotbcd.GSD_M, origin=(0, 0)), cover_px)


def pixel_counts(pair: fotbcd.Pair, change: np.ndarray) -> Counter:
    """変化の画素の tp・fp・fn（除外なし）。配布元の公表値（test の IoU）と桁が合うかを見るためのもの。"""
    truth = compare_fotbcd.truth_mask([f for f in pair.footprints if f.label in CHANGE_LABELS])
    pred = change >= CHANGE_THRESHOLD
    tp = int(np.count_nonzero(pred & truth))
    return Counter(tp=tp, fp=int(np.count_nonzero(pred)) - tp, fn=int(np.count_nonzero(truth)) - tp)


def _metrics(c: Counter) -> dict:
    m = evaluate.object_metrics(c["tp"], c["n_pred"] - c["tp"], c["n_ref"] - c["tp"])
    return {"recall": m["recall"], "precision": m["precision"], "f1": m["f1"], **{k: c[k] for k in ("tp", "n_ref", "n_pred")}}


def summarize(per_pair: Sequence[tuple[str, dict[tuple, Counter]]], *, sweep: bool = True) -> dict:
    """(県, 1 組の数) の並び → 見出しの値（全体・県ごと・併記）と、閾値ごとの参考の値（sweep）。"""

    def total(key: tuple, dep: str | None = None) -> dict:
        c = Counter()
        for d, counts in per_pair:
            if dep in (None, d):
                c.update(counts[key])
        return _metrics(c)

    deps = sorted({d for d, _ in per_pair})
    headline = {CURRENT: None, **dict.fromkeys(METHODS, CHANGE_THRESHOLD)}
    result = {
        "methods": {
            name: {
                **{view: total((view, name, t)) for view in VIEWS},
                "by_dep": {dep: {view: total((view, name, t), dep) for view in VIEWS} for dep in deps},
            }
            for name, t in headline.items()
        }
    }
    if sweep:
        result["sweep"] = [
            {"method": name, "change_threshold": t, **{view: total((view, name, t)) for view in VIEWS}}
            for name in METHODS
            for t in CHANGE_THRESHOLDS
        ]
    return result


def excluded_pairs(split: str, sha256: str) -> list[tuple[str, str]]:
    """FLAIR-HUB の学習・検証と重なる組（県, 番号）。test は、同じ tar から作った一覧だけを使う。"""
    if split == "val":
        return [(dep, key) for dep, keys in compare_fotbcd.OVERLAP_KEYS.items() for key in keys]
    listed = json.loads(TEST_OVERLAP.read_text(encoding="utf-8"))
    if listed["dataset"]["sha256"] != sha256:
        raise ValueError(f"外す組の一覧（{TEST_OVERLAP.name}）は、別の tar から作られている")
    return [tuple(item.split(":")) for item in listed["exclude"]]


def compare(
    tar_path,
    buildings_dir,
    change_dir,
    building_threshold: float,
    *,
    split: str = "val",
    dep: str | None = None,
    exclude=None,
    log: Callable[[str], None] = print,
) -> dict:
    """入力が全部そろい、両方とも同じ tar・同じ条件から作られていることを確かめてから、計算を始める。"""
    tar_path = Path(tar_path)
    if split not in ev.SPLITS:
        raise ValueError(f"split は {ev.SPLITS} のどれか: {split!r}")
    if not tar_path.name.startswith(f"{split}-"):
        raise ValueError(f"tar の名前が、分割 {split} で始まらない（分割の取り違えを防ぐ）: {tar_path.name}")
    sha256 = ev._sha256(tar_path)
    pairs = fotbcd.select_pairs(
        fotbcd.read_pairs(tar_path), dep=dep, exclude=excluded_pairs(split, sha256) if exclude is None else exclude
    )
    missing = ev.missing_probs(buildings_dir, pairs, [fotbcd.SIZE_PX])
    missing += [p.name for p in (change_path(change_dir, pair.key) for pair in pairs) if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"推論の出力が {len(missing)} 個足りない（例: {', '.join(missing[:3])}）")
    metas = {"buildings": ev.load_meta(buildings_dir, sha256), "change": ev.load_meta(change_dir, sha256)}
    conditions = {name: (meta or {}).get("condition") for name, meta in metas.items()}
    if len(set(conditions.values())) != 1:
        raise ValueError(f"建物と変化で、写真の条件が違う: {conditions}")
    if split == "test" and building_threshold != (fixed := BUILDING_THRESHOLDS[conditions["buildings"]]):
        raise ValueError(f"test の建物の閾値は、val で決めた値だけ: {conditions['buildings']} は {fixed}（指定は {building_threshold}）")

    thresholds = CHANGE_THRESHOLDS if split == "val" else (CHANGE_THRESHOLD,)
    per_pair, pixels = [], Counter()
    for pair in pairs:
        before, after = (ev.load_prob_file(buildings_dir, pair.key, side, fotbcd.SIZE_PX) for side in fotbcd.SIDES)
        change = load_change(change_dir, pair.key)
        per_pair.append((pair.dep, pair_counts(pair, before, after, change, building_threshold, thresholds)))
        pixels.update(pixel_counts(pair, change))
    log(f"{split}: {len(pairs)} 組を数えた")
    return {
        "dataset": {
            "name": "FOTBCD",
            "split": split,
            "file": tar_path.name,
            "sha256": sha256,
            "pairs": len(pairs),
            **({"dep": dep} if dep else {}),
        },
        "used_for_tuning": split == "val",
        "protocol": {
            "building_threshold": building_threshold,
            "change_threshold": CHANGE_THRESHOLD,
            "changed_min": CHANGED_MIN,
            "iou_match": evaluate.IOU_MATCH,
            "min_area_m2": ev.DIFF_PARAMS.min_area_m2,
            "references": "今の方式の除外で残った正解を、全部の方式で使う",
        },
        **summarize(per_pair, sweep=split == "val"),
        "change_pixels": evaluate.pixel_metrics(pixels["tp"], pixels["fp"], pixels["fn"]),
        "inference": metas,
        "notes": NOTES[split],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", choices=ev.SPLITS, default="val", help="既定は val。test は 1 回だけ使う")
    ap.add_argument("--tar", required=True, help="FOTBCD の tar")
    ap.add_argument("--buildings", required=True, help="建物の確率のフォルダ（infer_flairhub の条件ごと）")
    ap.add_argument("--building-threshold", type=float, required=True, help="今の方式の閾値（lowres は 0.6、native は 0.7）")
    ap.add_argument("--change", required=True, help="変化の確率のフォルダ（infer_hybridcd の条件ごと）")
    ap.add_argument("--dep", metavar="県", help="この県の組だけを使う（val だけ。アプリの写真で測るとき）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.dep and a.split != "val":
        ap.error("--dep は val だけ（test は、決めた組の全部で 1 回だけ測る）")
    out = Path(a.out)
    if a.split == "test" and out.exists():
        ap.error(f"test の結果がもうある（1 回だけ。上書きしない）: {out}")
    result = compare(a.tar, a.buildings, a.change, a.building_threshold, split=a.split, dep=a.dep)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"書き出し: {out}\n変化の画素の IoU: {result['change_pixels']['iou']}")
    for name, m in result["methods"].items():
        for view in VIEWS:
            v = m[view]
            print(f"{name}（{view}）: 新築の再現率 {v['recall']}・精度 {v['precision']}・F1 {v['f1']}（{v['tp']}/{v['n_ref']} 件・候補 {v['n_pred']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
