"""変化のモデルを使った新築の候補の採点（pipeline/evaluate_change.py）。期待値は、矩形の座標から手で数えた値。

座標は組の画素（512 px・0.2 m/px）。48 px の正方形は 92.16 m²。
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from pipeline import evaluate_change as ec
from pipeline import evaluate_fotbcd as ev
from pipeline.colab import infer_fotbcd

from .test_fotbcd import doc, pair, prob, write_tar

OLD = (40, 40, 88, 88)
NEW = (200, 200, 248, 248)
NEXT_TO_OLD = (88, 40, 136, 88)  # OLD の右に、すき間なく建った新築
EDGE = (464, 300, 512, 348)


def count(p, *, before, after, change, view="overall", method="intersect", threshold=0.5):
    c = ec.pair_counts(p, prob(before), prob(after), prob(change), 0.6)[(view, method, threshold)]
    return c["tp"], c["n_ref"], c["n_pred"]


def test_a_changed_building_is_a_candidate_in_every_method():
    p = pair([("UNCHANGED", OLD), ("NEW", NEW)])
    seen = dict(before=[OLD], after=[OLD, NEW], change=[NEW])
    assert count(p, **seen, method=ec.CURRENT, threshold=None) == (1, 1, 1)
    assert count(p, **seen) == (1, 1, 1)
    assert count(p, **seen, method="building") == (1, 1, 1)


def test_change_without_a_building_afterwards_is_not_a_candidate():
    p = pair([("DEMOLISHED", NEW)])
    for method in ec.METHODS:
        assert count(p, before=[NEW], after=[], change=[NEW], method=method) == (0, 0, 0)


def test_a_new_building_attached_to_an_old_one_is_cut_out_only_by_intersect():
    p = pair([("UNCHANGED", OLD), ("NEW", NEXT_TO_OLD)])
    seen = dict(before=[OLD], after=[OLD, NEXT_TO_OLD], change=[NEXT_TO_OLD])
    assert count(p, **seen) == (1, 1, 1)
    assert count(p, **seen, method=ec.CURRENT, threshold=None)[0] == 0
    # 2 棟が 1 つの塊になる。半分が変化なので候補にはなるが、形は 2 棟分のまま
    assert count(p, **seen, method="building")[1:] == (1, 1)


def test_a_rebuilt_building_is_found_by_change_but_not_by_the_current_method():
    p = pair([("DEMOLISHED", NEW), ("NEW", NEW)])
    seen = dict(before=[NEW], after=[NEW], change=[NEW])
    assert count(p, **seen, method=ec.CURRENT, threshold=None) == (0, 1, 0)
    assert count(p, **seen) == (1, 1, 1)


def test_the_change_threshold_is_applied():
    p = pair([("NEW", NEW)])
    c = ec.pair_counts(p, prob([]), prob([NEW]), prob([(NEW, 0.55)]), 0.6)
    for method in ec.METHODS:
        assert [c[("overall", method, t)]["tp"] for t in ec.CHANGE_THRESHOLDS] == [1, 1, 1, 0, 0]


def test_edge_buildings_count_only_in_the_with_edge_view():
    p = pair([("NEW", EDGE)])
    seen = dict(before=[], after=[EDGE], change=[EDGE])
    for method in ec.METHODS:
        assert count(p, **seen, method=method) == (0, 0, 0)
        assert count(p, **seen, method=method, view=ev.WITH_EDGE) == (1, 1, 1)


def test_a_candidate_inside_an_excluded_reference_is_not_a_false_alarm():
    # 正解は端に接するので数えない。変化が端の手前で止まった候補も、誤りに数えない
    p = pair([("NEW", EDGE)])
    assert count(p, before=[], after=[EDGE], change=[(464, 300, 500, 348)]) == (0, 0, 0)


def test_every_method_uses_the_same_references():
    p = pair([("NEW", NEW), ("NEW", EDGE), ("UNCHANGED", OLD)])
    counts = ec.pair_counts(p, prob([OLD]), prob([OLD, EDGE]), prob([NEW]), 0.6)
    for view, expected in (("overall", 1), (ev.WITH_EDGE, 2)):
        assert {c["n_ref"] for (v, _, _), c in counts.items() if v == view} == {expected}


def test_change_pixels_count_new_and_demolished():
    p = pair([("NEW", NEW), ("DEMOLISHED", OLD), ("UNCHANGED", NEXT_TO_OLD)])
    assert dict(ec.pixel_counts(p, prob([NEW, NEXT_TO_OLD]))) == {"tp": 48 * 48, "fp": 48 * 48, "fn": 48 * 48}


# ---- CLI ----

EXCLUDE = [("13", "000000001")]


def make_inputs(tmp_path, name="val-000000.tar"):
    docs = {
        "000000000": doc([("NEW", NEW)]),
        "000000001": doc([("NEW", NEW)], dep="13"),
        "000000002": doc([("NEW", NEW)], dep="29"),
    }
    tar = write_tar(tmp_path / name, docs)
    buildings, change = tmp_path / "buildings", tmp_path / "change"
    for d in (buildings, change):
        d.mkdir()
        meta = {"dataset": {"sha256": ev._sha256(tar)}, "condition": "lowres"}
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    for key in ("000000000", "000000002"):
        np.save(ev.prob_path(buildings, key, "before", 512), prob([]).astype(np.float16))
        np.save(ev.prob_path(buildings, key, "after", 512), prob([NEW]).astype(np.float16))
        np.save(ec.change_path(change, key), prob([NEW] if key == "000000000" else []).astype(np.float16))
    return tar, buildings, change


def test_command_writes_the_result(tmp_path, monkeypatch, capsys):
    tar, buildings, change = make_inputs(tmp_path)
    monkeypatch.setitem(ec.compare.__kwdefaults__, "exclude", EXCLUDE)
    out = tmp_path / "out" / "change.json"
    argv = ["--tar", tar, "--buildings", buildings, "--building-threshold", 0.6, "--change", change, "--out", out]
    assert ec.main([str(a) for a in argv]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["dataset"]["pairs"] == 2
    assert result["methods"]["current"]["overall"]["recall"] == 1.0
    assert result["methods"]["intersect"]["overall"]["recall"] == 0.5
    by_dep = result["methods"]["intersect"]["by_dep"]
    assert {d: [m[view]["tp"] for view in ec.VIEWS] for d, m in by_dep.items()} == {"29": [0, 0], "92": [1, 1]}
    assert result["change_pixels"]["iou"] == 0.5
    assert len(result["sweep"]) == len(ec.METHODS) * len(ec.CHANGE_THRESHOLDS)
    assert "intersect（overall）: 新築の再現率 0.5" in capsys.readouterr().out


def run(tar, buildings, change, threshold=0.6, **kwargs):
    return ec.compare(tar, buildings, change, threshold, **{"exclude": EXCLUDE, "log": lambda _: None, **kwargs})


def list_for(tar, tmp_path, monkeypatch, sha256=None):
    listed = {"dataset": {"sha256": sha256 or ev._sha256(tar)}, "exclude": [":".join(e) for e in EXCLUDE]}
    path = tmp_path / "overlap_test.json"
    path.write_text(json.dumps(listed), encoding="utf-8")
    monkeypatch.setattr(ec, "TEST_OVERLAP", path)


def test_a_tar_of_the_other_split_stops(tmp_path):
    inputs = make_inputs(tmp_path, name="test-000000.tar")
    with pytest.raises(ValueError, match="取り違え"):
        run(*inputs)


def test_test_gives_the_same_counts_without_the_sweep_and_only_once(tmp_path, monkeypatch, capsys):
    (tmp_path / "val").mkdir(), (tmp_path / "test").mkdir()
    val = run(*make_inputs(tmp_path / "val"))
    tar, buildings, change = make_inputs(tmp_path / "test", name="test-000000.tar")
    list_for(tar, tmp_path, monkeypatch)
    out = tmp_path / "change_test.json"
    argv = ["--split", "test", "--tar", tar, "--buildings", buildings, "--building-threshold", 0.6, "--change", change, "--out", out]
    argv = [str(a) for a in argv]
    assert ec.main(argv) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert (result["dataset"]["split"], result["dataset"]["pairs"], result["used_for_tuning"]) == ("test", 2, False)
    assert result["methods"] == val["methods"] and "sweep" in val and "sweep" not in result
    capsys.readouterr()
    with pytest.raises(SystemExit):
        ec.main(argv)
    assert "上書きしない" in capsys.readouterr().err


def test_test_accepts_only_the_threshold_decided_on_val(tmp_path):
    with pytest.raises(ValueError, match="val で決めた値だけ"):
        run(*make_inputs(tmp_path, name="test-000000.tar"), threshold=0.5, split="test")


def test_the_excluded_pairs_of_test_must_come_from_the_same_tar(tmp_path, monkeypatch):
    inputs = make_inputs(tmp_path, name="test-000000.tar")
    list_for(inputs[0], tmp_path, monkeypatch, sha256="0" * 64)
    with pytest.raises(ValueError, match="別の tar"):
        run(*inputs, split="test", exclude=None)


def test_the_committed_list_is_for_the_test_tar_that_is_inferred():
    keys = ec.excluded_pairs("test", infer_fotbcd.TEST_DATASET["sha256"])
    assert len(keys) == 12 and {dep for dep, _ in keys} == {"13", "29", "92"}


def test_missing_outputs_stop(tmp_path):
    tar, buildings, change = make_inputs(tmp_path)
    ec.change_path(change, "000000002").unlink()
    with pytest.raises(FileNotFoundError, match="000000002_change"):
        run(tar, buildings, change)


@pytest.mark.parametrize(("update", "message"), [({"condition": "native"}, "条件が違う"), ({"dataset": {"sha256": "0" * 64}}, "別の tar")])
def test_outputs_from_another_condition_or_tar_stop(tmp_path, update, message):
    tar, buildings, change = make_inputs(tmp_path)
    meta = json.loads((change / "meta.json").read_text(encoding="utf-8"))
    (change / "meta.json").write_text(json.dumps({**meta, **update}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        run(tar, buildings, change)


@pytest.mark.parametrize("bad", [np.zeros((256, 256)), np.full((512, 512), 1.5), np.full((512, 512), np.nan)])
def test_broken_change_arrays_stop(tmp_path, bad):
    np.save(ec.change_path(tmp_path, "000000000"), bad)
    with pytest.raises(ValueError, match="変化の確率"):
        ec.load_change(tmp_path, "000000000")


def test_one_department_can_be_measured_on_val_but_not_on_test(tmp_path, monkeypatch, capsys):
    tar, buildings, change = make_inputs(tmp_path)
    result = run(tar, buildings, change, dep="92")
    assert (result["dataset"]["dep"], result["dataset"]["pairs"]) == ("92", 1)
    assert list(result["methods"]["intersect"]["by_dep"]) == ["92"]
    assert "dep" not in run(tar, buildings, change)["dataset"]
    argv = ["--split", "test", "--tar", tar, "--buildings", buildings, "--building-threshold", 0.6, "--change", change]
    with pytest.raises(SystemExit):
        ec.main([str(a) for a in [*argv, "--dep", "92", "--out", tmp_path / "x.json"]])
    assert "--dep は val だけ" in capsys.readouterr().err
