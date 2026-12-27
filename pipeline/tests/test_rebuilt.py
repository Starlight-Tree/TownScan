"""建て替えの候補（仕様 §5.3・ADR 0021）。モデルの出力は、手で塗った偽物。"""

import json

import numpy as np
import pytest

from pipeline import diff, make_synthetic_run, rebuilt, run_postprocess, tilemath, vectorize
from pipeline.diff import CLASS_OMISSION, Decision, DiffParams, classify

from .helpers import TILE, prob_with_rects

AREA = tilemath.area_id(*TILE)
LAYERS = {"2014": "L2014", "2024": "L2024"}
PRESENT = dict(area_m2=100.0, ov_kiban=0.0, ov_2014=0.6, prob_2014_p90=0.9, params=DiffParams(drop_present_before=True))


def write_change(folder, areas, layers=LAYERS, **changes):
    """areas は {地区 id: 「変わった」と見た画素座標（256 px）の矩形の一覧}。"""
    folder.mkdir(parents=True)
    for n, rects in enumerate(areas.values()):
        np.save(folder / f"{n:09d}_change_512.npy", prob_with_rects(rects, scale=2.0).astype(np.float16))
    meta = {
        "model": "HybridSiam-CD",
        "code": {"revision": "r"},
        "weights": {"sha256": "w"},
        "device": "fake",
        "photos": {"areas": list(areas), "layers": layers},
        **changes,
    }
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


@pytest.mark.parametrize(
    "share, expected",
    [
        (None, Decision(None, diff.DROP_PRESENT_BEFORE)),  # 調べていない
        (0.0, Decision(None, diff.DROP_PRESENT_BEFORE)),
        (0.2999, Decision(None, diff.DROP_PRESENT_BEFORE)),
        (0.3, Decision(CLASS_OMISSION, "rebuilt")),  # 境界を含む
        (1.0, Decision(CLASS_OMISSION, "rebuilt")),
    ],
)
def test_only_dropped_buildings_that_changed_come_back(share, expected):
    assert classify(**PRESENT, change_share=share) == expected


@pytest.mark.parametrize("ov_2014, p90, reason", [(0.0, 0.0, "new_absent_2014"), (0.3, 0.9, "ambiguous")])
def test_the_change_never_moves_the_other_candidates(ov_2014, p90, reason):
    for share in (None, 0.0, 1.0):
        assert classify(**{**PRESENT, "ov_2014": ov_2014, "prob_2014_p90": p90}, change_share=share).reason == reason


def test_a_small_building_stays_dropped():
    assert classify(**{**PRESENT, "area_m2": 19.99}, change_share=1.0) == Decision(None, diff.DROP_SMALL)


def test_the_share_is_measured_on_the_building(tmp_path):
    a, b, c = (20, 20, 60, 40), (100, 20, 140, 40), (180, 20, 220, 40)
    buildings = vectorize.vectorize_tile(prob_with_rects([a, b, c]), *TILE)
    # a は全体、b は左の 1/4、c は変わっていない。建物の外の変化は数えない
    meta = write_change(tmp_path / "c", {"z18-1-1": [(0, 0, 256, 256)], AREA: [a, (100, 20, 110, 40), (0, 100, 256, 200)]})
    got = rebuilt.shares(tmp_path / "c", meta, *TILE, buildings)
    by_left = [share for _, share in sorted(zip((x.geom_lonlat.centroid.x for x in buildings), got))]
    assert by_left == pytest.approx([1.0, 0.25, 0.0], abs=0.03)


def test_rebuilt_candidates_have_the_share_and_no_first_year():
    rect = (100, 100, 140, 130)
    buildings = vectorize.vectorize_tile(prob_with_rects([rect]), *TILE)
    params = DiffParams(drop_present_before=True)
    build = lambda **kw: diff.build_candidates(*TILE, buildings, buildings, prob_with_rects([rect]), [], params, **kw)  # noqa: E731
    assert build()[0] == [] and build(change_shares=[0.1])[0] == []
    cands, stats = build(change_shares=[0.8], mid_buildings={2018: buildings, 2021: buildings})
    evidence = cands[0]["properties"]["evidence"]
    assert (evidence["change_share"], evidence["ov_2018"], evidence["first_year"]) == (0.8, 1.0, None)
    assert (cands[0]["properties"]["class"], cands[0]["properties"]["reason"], stats[CLASS_OMISSION]) == (CLASS_OMISSION, "rebuilt", 1)
    with pytest.raises(ValueError, match="建物の数"):
        build(change_shares=[])


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"model": "other"}, "HybridSiam-CD"),
        ({"photos": {"layers": LAYERS}}, "アプリの地区"),
        ({"kind": "synthetic"}, "kind="),
        ({"photos": {"areas": [AREA], "layers": {"2014": "x"}}}, "写真が"),
        ({"photos": {"areas": ["z18-1-1"], "layers": LAYERS}}, "無い地区"),
    ],
)
def test_a_different_inference_is_not_mixed_in(tmp_path, changes, message):
    write_change(tmp_path / "c", {AREA: []}, **changes)
    with pytest.raises(ValueError, match=message):
        rebuilt.load_meta(tmp_path / "c", "real", LAYERS, [AREA])


def test_a_run_only_gains_the_rebuilt_candidates(tmp_path):
    make_synthetic_run.make_synthetic_run(tmp_path, created="2026-01-01T00:00:00+00:00")
    colab = tmp_path / "run1" / "colab"
    layers = json.loads((colab / "meta.json").read_text(encoding="utf-8")).get("layers")

    def run(name, folder=None):
        out = tmp_path / name
        run_postprocess.run_postprocess(tmp_path, "run1", out_dir=out, run_id="r", created="2026-01-01T00:00:00+00:00", fixed=(1.0, 0.5), rebuilt_dir=folder, log=lambda _: None)
        return {p.name: json.loads(p.read_text(encoding="utf-8")) for p in out.iterdir()}

    before = run("before")
    areas = [a["id"] for a in before["areas.json"]]
    everything = [(0, 0, 256, 256)]
    write_change(tmp_path / "none", dict.fromkeys(areas, []), layers, kind="synthetic")
    write_change(tmp_path / "all", {a: everything for a in areas}, layers, kind="synthetic")
    none, every = run("none_out", tmp_path / "none"), run("all_out", tmp_path / "all")
    params = none["run.json"]["params"].pop("rebuilt")
    assert params == {"model": "HybridSiam-CD", "code_revision": "r", "weights_sha256": "w", "change_threshold": 0.5, "share_min": 0.3, "device": "fake"}
    assert none == before  # 調べて 0 件なら、増えるのは記録だけ

    shape = lambda run_: [(f["geometry"], f["properties"]) for f in run_["candidates.geojson"]["features"]]  # noqa: E731
    added = [c for c in shape(every) if c not in shape(before)]
    assert added and all(p["reason"] == "rebuilt" and p["evidence"]["change_share"] == 1.0 for _, p in added)
    assert [c for c in shape(every) if c not in added] == shape(before)
    dropped = sum(s.get("present_before", 0) for s in before["run.json"]["stats"].values())
    assert len(added) == dropped
    assert every["buildings_2024.geojson"] == before["buildings_2024.geojson"]


def test_rebuilt_needs_a_run_that_drops_present_buildings(tmp_path):
    with pytest.raises(ValueError, match="--fixed"):
        run_postprocess.run_postprocess(tmp_path, "run1", reference_path=tmp_path / "r", rebuilt_dir=tmp_path / "c", log=lambda _: None)
