"""ローダー（pipeline.load）: 検査・冪等性・置き換え・ロールバック・日本語のエラー。"""

from __future__ import annotations

import json
from datetime import timedelta

import psycopg
import pytest

from pipeline import load
from pipeline.db import apply_schema
from pipeline.load import LoadError, main, read_run_dir, write_run
from conftest import FIXTURE_RUN

TABLES = ("runs", "areas", "buildings", "candidates", "metrics", "panels")


def current_run(conn) -> dict:
    """現在の run = 最新の created_at（同時刻なら run_id の大きい方）。Go の API の選び方と同じ。"""
    return conn.execute("SELECT run_id, kind, notes FROM runs ORDER BY created_at DESC, run_id DESC LIMIT 1").fetchone()


def counts(conn) -> dict[str, int]:
    return {t: conn.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in TABLES}


def edit_json(path, fn):
    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def add_panels(run_dir) -> None:
    """合成データの写しに、パネルの結果（仕様 §5.1）を足す。形は、結びつく建物の形をそのまま使う（取り違えを、形で見分ける）。"""
    load_json = lambda name: json.loads((run_dir / name).read_text(encoding="utf-8"))  # noqa: E731
    areas = [a["id"] for a in load_json("areas.json")]
    buildings = load_json("buildings_2024.geojson")["features"]

    def panel(area_id, building, candidate_id=None):
        in_area = [f for f in buildings if f["properties"]["area_id"] == area_id]
        props = {"area_id": area_id, "building": building, "candidate_id": candidate_id, "area_m2": 12.5, "prob_mean": 0.8}
        return {"type": "Feature", "properties": props, "geometry": in_area[building or 0]["geometry"]}

    features = [
        panel(areas[0], 0),
        panel(areas[0], 3, "c-226249-105759-2"),
        panel(areas[2], 4),
        panel(areas[1], None),
    ]
    text = json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False)
    (run_dir / "panels.geojson").write_text(text, encoding="utf-8")
    params = {
        "model": "synthetic", "model_revision": "n/a", "model_sha256": "n/a",
        "core_threshold": 0.9, "min_core_m2": 2.0, "shape_threshold": 0.5, "buildings": 3, "outside": 1,
        "split": [[areas[0], areas[2]]],
    }  # fmt: skip
    edit_json(run_dir / "run.json", lambda d: d["params"].update({"panels": params}))


@pytest.fixture
def panel_run(fixture_run):
    add_panels(fixture_run)
    return fixture_run


# ---- DB なし（ファイルの検査） ----

def test_fixture_is_valid_and_counts():
    parsed = read_run_dir(FIXTURE_RUN)
    assert parsed.kind == "synthetic"
    assert parsed.counts == {"areas": 3, "buildings": 24, "candidates": 9}


def test_missing_file_is_reported_in_japanese(fixture_run):
    (fixture_run / "buildings_2014.geojson").unlink()
    with pytest.raises(LoadError, match=r"必要なファイルがありません.*buildings_2014\.geojson"):
        read_run_dir(fixture_run)


def test_missing_directory(tmp_path):
    with pytest.raises(LoadError, match="ディレクトリがありません"):
        read_run_dir(tmp_path / "nothing")


def test_broken_json(fixture_run):
    (fixture_run / "areas.json").write_text("[{", encoding="utf-8")
    with pytest.raises(LoadError, match=r"JSON として読めません: areas\.json"):
        read_run_dir(fixture_run)


def test_empty_file(fixture_run):
    (fixture_run / "eval.json").write_text("", encoding="utf-8")
    with pytest.raises(LoadError, match=r"JSON として読めません: eval\.json"):
        read_run_dir(fixture_run)


def test_nan_is_rejected(fixture_run):
    text = (fixture_run / "eval.json").read_text(encoding="utf-8").replace('"f1": 0.76', '"f1": NaN')
    (fixture_run / "eval.json").write_text(text, encoding="utf-8")
    with pytest.raises(LoadError, match="NaN"):
        read_run_dir(fixture_run)


def test_bad_class_names_the_file_and_field(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0]["properties"].update({"class": "確定"}))
    with pytest.raises(LoadError) as e:
        read_run_dir(fixture_run)
    msg = str(e.value)
    assert "candidates.geojson" in msg and "features[0].properties.class" in msg and "confirmed_new" in msg


def test_unknown_area_in_candidates(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0]["properties"].update({"area_id": "z18-1-1"}))
    with pytest.raises(LoadError, match="areas.json に無い地区"):
        read_run_dir(fixture_run)


def test_unknown_area_in_buildings(fixture_run):
    edit_json(fixture_run / "buildings_2024.geojson", lambda d: d["features"][0]["properties"].update({"area_id": "z18-1-1"}))
    with pytest.raises(LoadError, match=r"(?s)buildings_2024\.geojson.*areas.json に無い地区"):
        read_run_dir(fixture_run)


def test_evidence_must_have_the_contract_keys(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0]["properties"]["evidence"].pop("ov_kiban"))
    with pytest.raises(LoadError, match=r"evidence\.ov_kiban"):
        read_run_dir(fixture_run)


def test_evidence_edge_touch_must_be_boolean(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0]["properties"]["evidence"].update({"edge_touch": 1}))
    with pytest.raises(LoadError, match=r"evidence\.edge_touch"):
        read_run_dir(fixture_run)


def test_non_string_area_id_is_a_clear_error_not_a_crash(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0]["properties"].update({"area_id": ["x"]}))
    with pytest.raises(LoadError, match="areas.json に無い地区"):
        read_run_dir(fixture_run)
    edit_json(fixture_run / "buildings_2014.geojson", lambda d: d["features"][0]["properties"].update({"area_id": {"a": 1}}))
    with pytest.raises(LoadError, match="areas.json に無い地区"):
        read_run_dir(fixture_run)


def test_wrong_top_level_types(fixture_run):
    (fixture_run / "areas.json").write_text("{}", encoding="utf-8")
    with pytest.raises(LoadError, match="areas.json"):
        read_run_dir(fixture_run)


def test_duplicate_candidate_id(fixture_run):
    def dup(d):
        d["features"][1]["id"] = d["features"][0]["id"]

    edit_json(fixture_run / "candidates.geojson", dup)
    with pytest.raises(LoadError, match="重複"):
        read_run_dir(fixture_run)


def test_bad_candidate_id_format(fixture_run):
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"][0].update({"id": "../etc/passwd"}))
    with pytest.raises(LoadError, match=r"c-\{x\}-\{y\}-\{n\}"):
        read_run_dir(fixture_run)


def test_bad_kind_is_required(fixture_run):
    edit_json(fixture_run / "run.json", lambda d: d.update({"kind": "fake"}))
    with pytest.raises(LoadError, match="kind"):
        read_run_dir(fixture_run)
    edit_json(fixture_run / "run.json", lambda d: d.pop("kind"))
    with pytest.raises(LoadError, match="kind"):
        read_run_dir(fixture_run)


def test_run_id_with_sql_is_rejected(fixture_run):
    edit_json(fixture_run / "run.json", lambda d: d.update({"run_id": "x'; DROP TABLE runs;--"}))
    with pytest.raises(LoadError, match="run_id"):
        read_run_dir(fixture_run)


def test_geometry_out_of_range(fixture_run):
    edit_json(fixture_run / "candidates.geojson",
              lambda d: d["features"][0]["geometry"]["coordinates"][0].__setitem__(0, [999, 0]))
    with pytest.raises(LoadError, match="座標が不正"):
        read_run_dir(fixture_run)


def test_area_id_must_match_xyz(fixture_run):
    edit_json(fixture_run / "areas.json", lambda d: d[0].update({"x": 1}))
    with pytest.raises(LoadError, match="一致しません"):
        read_run_dir(fixture_run)


def test_many_problems_are_summarised(fixture_run):
    def break_all(d):
        for f in d["features"]:
            f["properties"].update({"class": "x", "reason": "y"})

    edit_json(fixture_run / "candidates.geojson", break_all)
    with pytest.raises(LoadError) as e:
        read_run_dir(fixture_run)
    assert "ほか 8 件" in str(e.value)  # 18 件の問題のうち、最初の 10 件と残りの件数を出す


def test_naive_created_is_treated_as_jst(fixture_run):
    edit_json(fixture_run / "run.json", lambda d: d.update({"created": "2026-11-24T12:00:00"}))
    assert read_run_dir(fixture_run).created_at.utcoffset() == timedelta(hours=9)


def test_notes_list_is_joined(fixture_run):
    edit_json(fixture_run / "run.json", lambda d: d.update({"notes": ["一", "二"]}))
    assert read_run_dir(fixture_run).notes == "一\n二"


def test_a_run_without_panels_is_read_as_not_checked(capsys):
    assert read_run_dir(FIXTURE_RUN).panels is None
    assert main(["--run", str(FIXTURE_RUN), "--check"]) == 0
    assert "パネル" not in capsys.readouterr().out


def test_a_run_with_panels_is_checked_and_counted(panel_run, capsys):
    parsed = read_run_dir(panel_run)
    assert [(row[1], row[2], row[3]) for row in parsed.panels] == [
        ("z18-226249-105759", 0, None),
        ("z18-226249-105759", 3, "c-226249-105759-2"),
        ("z18-226249-105760", 4, None),
        ("z18-226250-105759", None, None),
    ]
    assert main(["--run", str(panel_run), "--check"]) == 0
    assert "パネルのある建物 3・建物の外のパネル 1" in capsys.readouterr().out


def test_zero_panels_is_not_the_same_as_not_checked(panel_run):
    edit_json(panel_run / "panels.geojson", lambda d: d["features"].clear())
    edit_json(panel_run / "run.json", lambda d: d["params"]["panels"].update({"buildings": 0, "outside": 0, "split": []}))
    assert read_run_dir(panel_run).panels == []


@pytest.mark.parametrize(
    "index, change, message",
    [
        (0, {"building": 5}, r"buildings_2024\.geojson の z18-226249-105759 に無い番号"),  # 5 棟なので 0〜4
        (0, {"building": -1}, "無い番号"),
        (0, {"building": 1.0}, "無い番号"),
        (0, {"building": True}, "無い番号"),
        (0, {"building": 3}, "重複"),
        (0, {"area_id": "z18-1-1"}, "areas.json に無い地区"),
        (0, {"area_id": ["x"]}, "areas.json に無い地区"),
        (0, {"candidate_id": "c-226249-105759-9"}, "無い候補"),
        (0, {"candidate_id": "c-226250-105759-1"}, "無い候補"),  # ほかの地区の候補
        (0, {"candidate_id": 1}, "無い候補"),
        (3, {"candidate_id": "c-226250-105759-1"}, "建物の外のパネル"),
        (0, {"area_m2": None}, r"area_m2: 数値"),
        (0, {"prob_mean": "0.8"}, r"prob_mean: 数値"),
    ],
)
def test_broken_panel_properties_are_refused(panel_run, index, change, message):
    edit_json(panel_run / "panels.geojson", lambda d: d["features"][index]["properties"].update(change))
    with pytest.raises(LoadError, match=rf"(?s)panels\.geojson が仕様.*{message}"):
        read_run_dir(panel_run)


def test_broken_panel_files_are_refused(panel_run):
    edit_json(panel_run / "panels.geojson", lambda d: d["features"][0].update({"geometry": {"type": "Point", "coordinates": [0, 0]}}))
    with pytest.raises(LoadError, match=r"features\[0\]\.geometry"):
        read_run_dir(panel_run)
    (panel_run / "panels.geojson").write_text("{}", encoding="utf-8")
    with pytest.raises(LoadError, match="FeatureCollection"):
        read_run_dir(panel_run)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"buildings": 4}, r"params\.panels\.buildings: panels\.geojson の数（3）"),
        ({"outside": 0}, r"params\.panels\.outside: panels\.geojson の数（1）"),
        ({"model_sha256": None}, "model_sha256"),
        ({"core_threshold": "0.9"}, "core_threshold"),
        ({"split": None}, r"params\.panels\.split: 地区の境で切れた建物の組の配列"),
        ({"split": ["z18-226249-105759"]}, r"params\.panels\.split\[0\]"),
        ({"split": [["z18-226249-105759", "z18-226249-105759"]]}, r"split\[0\]: .*別々の 2 地区"),
        ({"split": [["z18-226249-105759", "z18-226250-105759"]]}, r"split\[0\]"),  # 建物の外の形だけの地区
        ({"split": [["z18-226249-105759", "z18-226249-105760"], [["z18-1-1"], "z18-2-2"]]}, r"split\[1\]"),
    ],
)
def test_panel_params_must_match_the_file(panel_run, change, message):
    edit_json(panel_run / "run.json", lambda d: d["params"]["panels"].update(change))
    with pytest.raises(LoadError, match=message):
        read_run_dir(panel_run)


def test_a_panel_run_made_before_the_split_was_recorded_is_refused(panel_run, capsys):
    edit_json(panel_run / "run.json", lambda d: d["params"]["panels"].pop("split"))
    assert main(["--run", str(panel_run), "--check"]) == 1
    assert "run_postprocess を流し直してください" in capsys.readouterr().err


def test_panels_need_both_the_file_and_the_params(panel_run):
    (panel_run / "panels.geojson").rename(panel_run / "kept.geojson")
    with pytest.raises(LoadError, match=r"panels\.geojson がありません"):
        read_run_dir(panel_run)
    (panel_run / "kept.geojson").rename(panel_run / "panels.geojson")
    edit_json(panel_run / "run.json", lambda d: d["params"].pop("panels"))
    with pytest.raises(LoadError, match=r"params\.panels がありません"):
        read_run_dir(panel_run)


def add_mid_years(run_dir) -> None:
    """合成データの写しに、間の年の根拠（仕様 §5.2）を足す。1 件目は「決められない」。"""
    edit_json(run_dir / "run.json", lambda d: d["params"].update({"mid_years": {"years": [2018, 2021], "present_ov_min": 0.5, "layers": {}}}))

    def fill(d):
        for i, f in enumerate(d["features"]):
            f["properties"]["evidence"].update({"ov_2018": 0.6, "ov_2021": 0.1 if i == 0 else 0.9, "first_year": None if i == 0 else 2018})

    edit_json(run_dir / "candidates.geojson", fill)


def test_a_run_with_the_years_between_keeps_the_first_year(fixture_run):
    add_mid_years(fixture_run)
    evidence = [row[-2].obj for row in read_run_dir(fixture_run).candidates]
    assert [e["first_year"] for e in evidence[:2]] == [None, 2018]
    assert (evidence[1]["ov_2018"], evidence[1]["ov_2021"]) == (0.6, 0.9)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda e: e.pop("first_year"), "first_year"),
        (lambda e: e.update(first_year=2014), "2018 / 2021 / 2024 か null"),
        (lambda e: e.update(first_year="2018"), "2018 / 2021 / 2024 か null"),
        (lambda e: e.pop("ov_2021"), "ov_2021"),
        (lambda e: e.update(ov_2018=None), "ov_2018"),
    ],
)
def test_broken_first_years_are_refused(fixture_run, change, message):
    add_mid_years(fixture_run)
    edit_json(fixture_run / "candidates.geojson", lambda d: change(d["features"][1]["properties"]["evidence"]))
    with pytest.raises(LoadError, match=message):
        read_run_dir(fixture_run)


def test_the_first_year_needs_the_params(fixture_run):
    add_mid_years(fixture_run)
    edit_json(fixture_run / "run.json", lambda d: d["params"].pop("mid_years"))
    with pytest.raises(LoadError, match="params.mid_years"):
        read_run_dir(fixture_run)


@pytest.mark.parametrize("years", [None, [], [2021, 2018], [2018, 2018], [2014, 2021], [2018, 2024], ["2018"]])
def test_broken_years_between_are_refused(fixture_run, years):
    add_mid_years(fixture_run)
    edit_json(fixture_run / "run.json", lambda d: d["params"]["mid_years"].update(years=years))
    with pytest.raises(LoadError, match="mid_years"):
        read_run_dir(fixture_run)


def add_rebuilt(run_dir) -> None:
    """合成データの写しの 1 件目を、建て替えの候補（仕様 §5.3）にする。"""
    edit_json(run_dir / "run.json", lambda d: d["params"].update({"rebuilt": {"model": "HybridSiam-CD", "share_min": 0.3}}))

    def fill(d):
        props = d["features"][0]["properties"]
        props.update({"class": "existing_omission", "reason": "rebuilt"})
        props["evidence"]["change_share"] = 0.6

    edit_json(run_dir / "candidates.geojson", fill)


def test_a_rebuilt_candidate_is_loaded_with_its_share(fixture_run):
    add_rebuilt(fixture_run)
    row = read_run_dir(fixture_run).candidates[0]
    assert (row[3], row[-1], row[-2].obj["change_share"]) == ("existing_omission", "rebuilt", 0.6)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda p: p.update({"class": "uncertain"}), "existing_omission である必要"),
        (lambda p: p["evidence"].pop("change_share"), "change_share"),
        (lambda p: p.update(reason="present_2014"), "rebuilt の候補だけ"),
    ],
)
def test_broken_rebuilt_candidates_are_refused(fixture_run, change, message):
    add_rebuilt(fixture_run)
    edit_json(fixture_run / "candidates.geojson", lambda d: change(d["features"][0]["properties"]))
    with pytest.raises(LoadError, match=message):
        read_run_dir(fixture_run)


def test_a_rebuilt_candidate_needs_the_params(fixture_run):
    add_rebuilt(fixture_run)
    edit_json(fixture_run / "run.json", lambda d: d["params"].pop("rebuilt"))
    with pytest.raises(LoadError, match="params.rebuilt"):
        read_run_dir(fixture_run)


def test_cli_reports_error_and_returns_1(tmp_path, capsys):
    assert main(["--run", str(tmp_path / "none")]) == 1
    assert "エラー: ディレクトリがありません" in capsys.readouterr().err


def test_cli_check_does_not_need_db(capsys, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["--run", str(FIXTURE_RUN), "--check"]) == 0
    out = capsys.readouterr().out
    assert "検査に合格" in out and "合成データ" in out


def test_cli_without_database_url(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["--run", str(FIXTURE_RUN)]) == 1
    assert "DATABASE_URL" in capsys.readouterr().err


# ---- DB あり ----

def test_load_writes_all_tables(conn):
    write_run(conn, read_run_dir(FIXTURE_RUN))
    assert counts(conn) == {"runs": 1, "areas": 3, "buildings": 24, "candidates": 9, "metrics": 1, "panels": 0}
    run = current_run(conn)
    assert run["run_id"] == "synthetic-test" and run["kind"] == "synthetic"
    assert run["notes"] == "合成データ（テスト用）。実データではない"


def test_load_is_idempotent(conn):
    parsed = read_run_dir(FIXTURE_RUN)
    write_run(conn, parsed)
    first = counts(conn)
    ids_first = [r["id"] for r in conn.execute("SELECT id FROM candidates ORDER BY id").fetchall()]
    write_run(conn, parsed)
    write_run(conn, parsed)
    assert counts(conn) == first
    assert [r["id"] for r in conn.execute("SELECT id FROM candidates ORDER BY id").fetchall()] == ids_first


def test_reload_replaces_the_run(conn, fixture_run):
    write_run(conn, read_run_dir(fixture_run))
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"].pop(0))
    write_run(conn, read_run_dir(fixture_run))
    assert counts(conn)["candidates"] == 8
    assert counts(conn)["runs"] == 1


def test_panels_are_tied_to_the_numbered_buildings_and_not_doubled(conn, panel_run):
    write_run(conn, read_run_dir(FIXTURE_RUN))  # 先に別の行があり、建物の id が 1 から始まらない
    for _ in range(3):
        write_run(conn, read_run_dir(panel_run))
    assert counts(conn) == {"runs": 1, "areas": 3, "buildings": 24, "candidates": 9, "metrics": 1, "panels": 4}
    rows = conn.execute(
        "SELECT p.area_id, p.candidate_id, p.area_m2, p.prob_mean, b.year, b.area_id AS building_area, b.geom = p.geom AS same"
        " FROM panels p LEFT JOIN buildings b ON b.id = p.building_id ORDER BY p.id"
    ).fetchall()
    assert [(r["area_id"], r["candidate_id"], r["year"], r["building_area"], r["same"]) for r in rows] == [
        ("z18-226249-105759", None, 2024, "z18-226249-105759", True),
        ("z18-226249-105759", "c-226249-105759-2", 2024, "z18-226249-105759", True),
        ("z18-226249-105760", None, 2024, "z18-226249-105760", True),
        ("z18-226250-105759", None, None, None, None),
    ]
    assert {(r["area_m2"], r["prob_mean"]) for r in rows} == {(12.5, 0.8)}


def test_panels_are_replaced_when_the_run_is_loaded_without_them(conn, panel_run):
    write_run(conn, read_run_dir(panel_run))
    write_run(conn, read_run_dir(FIXTURE_RUN))
    assert counts(conn)["panels"] == 0 and counts(conn)["buildings"] == 24


def test_a_broken_panel_file_leaves_the_database_as_it_was(conn, db_url, panel_run, monkeypatch, capsys):
    write_run(conn, read_run_dir(panel_run))
    before = counts(conn)
    edit_json(panel_run / "panels.geojson", lambda d: d["features"][0]["properties"].update({"building": 99}))
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert main(["--run", str(panel_run)]) == 1
    assert "panels.geojson" in capsys.readouterr().err
    assert counts(conn) == before


def test_failure_in_the_middle_rolls_back_to_the_previous_state(conn, monkeypatch, fixture_run):
    write_run(conn, read_run_dir(fixture_run))
    before = counts(conn)
    edit_json(fixture_run / "candidates.geojson", lambda d: d["features"].pop(0))

    def boom(*_a, **_k):
        raise RuntimeError("途中で失敗")

    monkeypatch.setattr(load, "_insert_candidates", boom)
    with pytest.raises(RuntimeError):
        write_run(conn, read_run_dir(fixture_run))
    assert counts(conn) == before  # 古い run が消えていない


def test_latest_created_run_is_current(conn, fixture_run):
    write_run(conn, read_run_dir(FIXTURE_RUN))
    edit_json(fixture_run / "run.json", lambda d: d.update({"run_id": "synthetic-newer", "created": "2026-11-25T09:00:00+09:00"}))
    write_run(conn, read_run_dir(fixture_run))
    assert counts(conn)["runs"] == 2
    assert current_run(conn)["run_id"] == "synthetic-newer"
    # 同じ id の地区・候補が 2 つの run に共存できる（主キーが (run_id, id)）
    assert counts(conn)["candidates"] == 18


def test_quotes_and_sql_in_values_are_stored_verbatim(conn, fixture_run):
    nasty = "O'Hara'); DROP TABLE areas; --"
    edit_json(fixture_run / "areas.json", lambda d: d[0].update({"name": nasty}))
    write_run(conn, read_run_dir(fixture_run))
    assert counts(conn)["areas"] == 3
    assert conn.execute("SELECT name FROM areas WHERE name = %s", (nasty,)).fetchone()["name"] == nasty


def test_cli_loads_into_db(conn, db_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert main(["--run", str(FIXTURE_RUN)]) == 0
    assert "読み込みました" in capsys.readouterr().out
    assert counts(conn)["candidates"] == 9


def test_cli_db_unreachable(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none?connect_timeout=2")
    assert main(["--run", str(FIXTURE_RUN)]) == 1
    assert "DB に接続できません" in capsys.readouterr().err


def test_schema_can_be_applied_repeatedly(conn):
    apply_schema(conn)
    apply_schema(conn)


def test_class_check_constraint(conn, loaded):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO candidates (id, run_id, area_id, class, area_m2, west, south, east, north,"
            " centroid_lon, centroid_lat, geom, evidence, reason)"
            " SELECT 'c-1-1-1', run_id, id, 'bogus', 1, 0, 0, 1, 1, 0, 0, '{}', '{}', 'edge' FROM areas LIMIT 1"
        )


def test_committed_fixture_matches_the_generator(tmp_path):
    """dbtests/fixtures/synthetic_run は contract/synthetic.py の出力そのもの（手で直したら、ここで落ちる）。"""
    import synthetic

    synthetic.write_run(tmp_path)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == sorted(p.name for p in FIXTURE_RUN.iterdir())
    for name in names:
        assert (tmp_path / name).read_text(encoding="utf-8") == (FIXTURE_RUN / name).read_text(encoding="utf-8"), name
