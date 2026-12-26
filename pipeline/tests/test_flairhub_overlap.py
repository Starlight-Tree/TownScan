"""FLAIR-HUB の学習・検証と重なる組を出す道具（pipeline/flairhub_overlap.py。仕様 §6.1）。

GeoPackage は sqlite3 で作る合成の小さなもの。期待値は、矩形の座標から手で数えた値（1 組は 102.4 m 四方）。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from pipeline import evaluate_fotbcd as ev
from pipeline import flairhub_overlap as fo
from pipeline import fotbcd

from .test_fotbcd import doc, write_tar

X, Y, SIDE = 1000.0, 2000.0, 102.4  # 組 0 の左下
GEOM_COLUMNS = (fo.ID_COLUMN, *fo.BOUND_COLUMNS)


def square(dx=0.0, dy=0.0):
    """組 0 から (dx, dy) m ずらした、同じ大きさの範囲。"""
    return (X + dx, Y + dy, X + dx + SIDE, Y + dy + SIDE)


def make_gpkg(path, columns, rows, *, table="patches", epsg=2154):
    if path.exists():
        path.unlink()
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE gpkg_spatial_ref_sys (srs_id INTEGER, organization TEXT, organization_coordsys_id INTEGER)")
    db.execute("INSERT INTO gpkg_spatial_ref_sys VALUES (?, 'EPSG', ?)", (epsg, epsg))
    db.execute("CREATE TABLE gpkg_contents (table_name TEXT, srs_id INTEGER)")
    db.execute("INSERT INTO gpkg_contents VALUES (?, ?)", (table, epsg))
    db.execute(f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY, {", ".join(columns)})')
    db.executemany(f'INSERT INTO "{table}" ({", ".join(columns)}) VALUES ({", ".join("?" * len(columns))})', rows)
    db.commit()
    db.close()
    return path


# パッチ: 番号 → (分割の列の値, 範囲)。件数は学習 5・検証 1・test 2
PATCHES = {
    "same": ("A", square()),  # 組 0 とぴったり同じ
    "one-pixel": ("A", square(dx=1000 + SIDE - 0.2)),  # 組 1 の右の端 0.2 m だけ
    "touch": ("A", square(dx=2000 + SIDE)),  # 組 2 と縁が接するだけ
    "rounding": ("A", square(dx=2000, dy=SIDE - 1e-6)),  # 組 2 との重なりは丸めの誤差だけ
    "same-column": ("A", square(dx=2000, dy=5000)),  # 組 2 と x の範囲だけが同じ
    "quarter": ("B", square(dx=3000 + SIDE / 2, dy=SIDE / 2)),  # 組 3 の右上の 1/4
    "flair-test": ("C", square(dx=4000)),  # 組 4 と同じ場所の、FLAIR-HUB の test
    "far": ("C", square(dx=90000)),
}
COUNTS = {"train": 5, "val": 1, "test": 2}
PAIRS = {f"{i:09d}": (dep, square(dx=1000.0 * i)) for i, dep in enumerate(("92", "13", "13", "29", "92"))}
EXPECTED = ["92:000000000", "13:000000001", "29:000000003"]
RECORDED = {"92": ("000000000",), "13": ("000000001",), "29": ("000000003",)}


def write_split(path, patches=PATCHES):
    return make_gpkg(path, (fo.ID_COLUMN, fo.SPLIT_COLUMN), [(k, s) for k, (s, _) in patches.items()])


def write_geom(path, patches=PATCHES, **kw):
    return make_gpkg(path, GEOM_COLUMNS, [(k, *b) for k, (_, b) in patches.items()], **kw)


def make_inputs(tmp_path, name="val-000000.tar"):
    docs = {}
    for key, (dep, bounds) in PAIRS.items():
        docs[key] = doc([], dep=dep)
        docs[key]["image"]["patch_bounds"] = dict(zip(("minx", "miny", "maxx", "maxy"), bounds))
    return write_tar(tmp_path / name, docs), write_split(tmp_path / "split.gpkg"), write_geom(tmp_path / "geom.gpkg")


def run(inputs, split="val", recorded=RECORDED):
    return fo.overlap_report(*inputs, split, split_counts=COUNTS, recorded=recorded, log=lambda _: None)


def test_only_train_and_val_patches_that_really_overlap_exclude_a_pair(tmp_path):
    report = run(make_inputs(tmp_path))
    assert report["exclude"] == EXPECTED
    assert report["overlaps"] == [
        {"pair": "92:000000000", "patches": {"train": 1}, "largest_share": 1.0},
        {"pair": "13:000000001", "patches": {"train": 1}, "largest_share": 0.002},  # 0.2 / 102.4
        {"pair": "29:000000003", "patches": {"val": 1}, "largest_share": 0.25},
        {"pair": "92:000000004", "patches": {"test": 1}, "largest_share": 1.0},  # 学習に使われていないので、外さない
    ]
    assert report["dataset"]["pairs"] == len(PAIRS)
    assert report["flairhub"]["splits"] == {
        "train": {"value": "A", "patches": 5},
        "val": {"value": "B", "patches": 1},
        "test": {"value": "C", "patches": 2},
    }


@pytest.mark.parametrize("recorded", [{**RECORDED, "29": ()}, {**RECORDED, "92": ("000000000", "000000004")}])
def test_val_stops_when_the_result_differs_from_the_recorded_pairs(tmp_path, recorded):
    with pytest.raises(ValueError, match="記録済みの組"):
        run(make_inputs(tmp_path), recorded=recorded)


def test_test_split_is_not_compared_with_the_val_record(tmp_path):
    report = run(make_inputs(tmp_path, "test-000000.tar"), "test", recorded={})
    assert (report["dataset"]["split"], report["exclude"]) == ("test", EXPECTED)


def test_the_tar_of_another_split_stops(tmp_path):
    with pytest.raises(ValueError, match="分割の取り違え"):
        run(make_inputs(tmp_path), "test")


def test_split_sizes_must_match_the_model_card(tmp_path):
    inputs = make_inputs(tmp_path)
    with pytest.raises(ValueError, match="モデルカード"):
        fo.overlap_report(*inputs, "val", log=lambda _: None)  # 既定は本物の件数
    assert fo.SPLIT_COUNTS == {"train": 152_225, "val": 38_175, "test": 50_700}


@pytest.mark.parametrize(
    "geom, message",
    [
        ({"patches": {k: v for k, v in PATCHES.items() if k != "same"}}, "そろわない"),
        ({"patches": {**PATCHES, "extra": ("A", square())}}, "そろわない"),
        ({"patches": {**PATCHES, "same": ("A", (X, Y, None, Y + SIDE))}}, "数でない"),
        ({"patches": {**PATCHES, "same": ("A", (X + SIDE, Y, X, Y + SIDE))}}, "大きさの無い"),
        ({"epsg": 4326}, "座標系"),
    ],
)
def test_broken_patch_bounds_stop(tmp_path, geom, message):
    tar, split_gpkg, geom_gpkg = make_inputs(tmp_path)
    write_geom(geom_gpkg, **geom)
    with pytest.raises(ValueError, match=message):
        run((tar, split_gpkg, geom_gpkg))


def test_a_repeated_patch_id_stops(tmp_path):
    path = make_gpkg(tmp_path / "geom.gpkg", GEOM_COLUMNS, [("same", *square()), ("same", *square(dx=1))])
    with pytest.raises(ValueError, match="重なっている"):
        fo.read_patches(write_split(tmp_path / "split.gpkg"), path, split_counts=COUNTS)


def test_missing_columns_stop_and_show_what_is_there(tmp_path):
    path = make_gpkg(tmp_path / "split.gpkg", (fo.ID_COLUMN, "split_other"), [("same", "A")])
    with pytest.raises(ValueError, match="split_other"):
        fo.read_table(path, (fo.ID_COLUMN, fo.SPLIT_COLUMN))
    with pytest.raises(FileNotFoundError):
        fo.read_table(tmp_path / "none.gpkg", (fo.ID_COLUMN,))
    assert not (tmp_path / "none.gpkg").exists()


def test_command_writes_what_the_evaluator_takes(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(fo.overlap_report.__kwdefaults__, "split_counts", COUNTS)
    tar, split_gpkg, geom_gpkg = make_inputs(tmp_path, "test-000000.tar")
    out = tmp_path / "overlap.json"
    argv = ["--split", "test", "--tar", str(tar), "--split-gpkg", str(split_gpkg), "--geom-gpkg", str(geom_gpkg)]
    with pytest.raises(SystemExit):
        fo.main(argv)  # test は --out が必須
    assert fo.main([*argv, "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert f"--exclude {' '.join(EXPECTED)}" in capsys.readouterr().out
    exclude = [ev._exclude_arg(text) for text in written["exclude"]]
    kept = fotbcd.select_pairs(fotbcd.read_pairs(tar), exclude=exclude)
    assert [p.key for p in kept] == ["000000002", "000000004"]
