"""合成データ → 後処理 の通しのテスト（外部通信なし）。契約（docs/spec-prototype.md §4）の形と、置いた建物の期待どおりの分類を確かめる。"""

import json
import re
import shutil

import pytest
from shapely.geometry import Point, shape

from pipeline import evaluate, geo, make_synthetic_run, run_postprocess, tilemath

CREATED = "2026-01-01T00:00:00+00:00"


def _ref(root):
    return root / "reference" / make_synthetic_run.REFERENCE_FILE


def _ign(street, citycode):
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"street": street, "citycode": citycode}}]}


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    res = make_synthetic_run.make_synthetic_run(root, created=CREATED)
    out = root / "run1" / "out"
    load = lambda name: json.loads((out / name).read_text(encoding="utf-8"))  # noqa: E731
    return {"root": root, "out": out, "res": res, "truth": res["truth"], "load": load}


def test_all_contract_files_are_written(synth):
    names = {p.name for p in synth["out"].iterdir()}
    assert names == {"run.json", "areas.json", "buildings_2014.geojson", "buildings_2024.geojson", "candidates.geojson", "eval.json", "panels.geojson"}
    # 入力の側（backend の画像切り出し・ローダーのテストが使う）
    root = synth["root"]
    for year in (2014, 2024):
        for x, y, *_ in make_synthetic_run.SYNTH_TILES:
            assert (root / "tiles" / str(year) / f"{x}_{y}.png").is_file()
    assert (root / "run1" / "colab" / "meta.json").is_file() and (root / "run1" / "truth.json").is_file()


def test_run_json_marks_synthetic_clearly(synth):
    run = synth["load"]("run.json")
    assert run["kind"] == "synthetic" and run["created"] == CREATED
    assert run["run_id"] == "synthetic-run1" and run["run_id"] != "run1"  # 実データの run_id と衝突しない
    assert isinstance(run["model"], str) and isinstance(run["notes"], str) and "合成" in run["notes"]
    p = run["params"]
    assert p["scale"] in evaluate.DEFAULT_SCALES and p["threshold"] in evaluate.DEFAULT_THRESHOLDS
    assert p["diff"] == {"kiban_ov_max": 0.25, "min_area_m2": 20.0, "omission_ov_2014_min": 0.5, "new_ov_2014_max": 0.1, "new_p90_max": 0.2, "drop_present_before": False}
    assert p["diff_thresholds_status"] == "unverified_initial_values"
    assert p["reference"]["file"] == "buildings.geojson" and p["reference"]["load"]["kept"] > 0
    assert run["tiles"] == [a["id"] for a in synth["load"]("areas.json")]  # 地区 id の配列


def test_areas_json(synth):
    areas = synth["load"]("areas.json")
    assert len(areas) == 2
    for a in areas:
        assert set(a) == {"id", "z", "x", "y", "bbox", "centroid", "name", "ward", "municipality", "name_source"}
        assert a["id"] == tilemath.area_id(a["z"], a["x"], a["y"])
        w, s, e, n = a["bbox"]
        assert (w, s, e, n) == pytest.approx(tilemath.tile_bbox_lonlat(a["z"], a["x"], a["y"]), abs=1e-7)
        assert w < a["centroid"][0] < e and s < a["centroid"][1] < n
        assert "合成" in a["name"] and a["name_source"] == "synthetic"
    assert [a["ward"] for a in areas] == ["ナンテール", "シャトネ・マラブリー"]


def _candidate_at(cands, center):
    pt = Point(*center)
    hits = [f for f in cands if shape(f["geometry"]).contains(pt)]
    assert len(hits) <= 1
    return hits[0] if hits else None


def test_planted_buildings_get_the_expected_classes(synth):
    cands = synth["load"]("candidates.geojson")["features"]
    expected = 0
    for t in synth["truth"]:
        hit = _candidate_at(cands, t["center"])
        if t["expected_class"] is None:
            assert hit is None, f"{t['name']} は候補にならないはず: {t['role']}"
            continue
        expected += 1
        assert hit is not None, f"{t['name']} が候補に無い: {t['role']}"
        assert (hit["properties"]["class"], hit["properties"]["reason"]) == (t["expected_class"], t["expected_reason"]), t["name"]
        assert hit["properties"]["area_id"] == t["area_id"]
    assert len(cands) == expected == 7


def test_candidates_geojson_matches_contract(synth):
    fc = synth["load"]("candidates.geojson")
    assert fc["type"] == "FeatureCollection"
    areas = {a["id"]: a for a in synth["load"]("areas.json")}
    by_area = {}
    for f in fc["features"]:
        assert re.fullmatch(r"c-\d+-\d+-\d+", f["id"])
        assert f["geometry"]["type"] == "Polygon"
        p = f["properties"]
        assert set(p) == {"area_id", "class", "area_m2", "bbox", "centroid", "evidence", "reason"}
        assert set(p["evidence"]) == {"prob_2024_mean", "ov_2014", "prob_2014_p90", "ov_kiban", "edge_touch"}
        a = areas[p["area_id"]]
        assert f["id"].startswith(f"c-{a['x']}-{a['y']}-")
        assert p["evidence"]["ov_kiban"] < 0.25 and p["area_m2"] >= 20.0  # 入口の条件
        assert isinstance(p["evidence"]["edge_touch"], bool) and p["reason"] != "edge"
        # geometry は area の範囲の中
        minx, miny, maxx, maxy = shape(f["geometry"]).bounds
        eps = 1e-7  # 書き出しの丸め
        assert a["bbox"][0] - eps <= minx and maxx <= a["bbox"][2] + eps and a["bbox"][1] - eps <= miny and maxy <= a["bbox"][3] + eps
        by_area.setdefault(p["area_id"], []).append(f)
    # id の連番は 1 から、面積の大きい順
    for feats in by_area.values():
        ns = [int(f["id"].rsplit("-", 1)[1]) for f in feats]
        assert ns == list(range(1, len(feats) + 1))
        areas_m2 = [f["properties"]["area_m2"] for f in feats]
        assert areas_m2 == sorted(areas_m2, reverse=True)
    assert len({f["id"] for f in fc["features"]}) == len(fc["features"])


def test_evidence_values_for_known_buildings(synth):
    cands = synth["load"]("candidates.geojson")["features"]
    truth = {t["name"]: t for t in synth["truth"]}
    ev = lambda name: _candidate_at(cands, truth[name]["center"])["properties"]["evidence"]  # noqa: E731
    assert ev("A_new")["ov_2014"] == 0.0 and ev("A_new")["prob_2014_p90"] < 0.2
    assert ev("A_omit")["ov_2014"] > 0.9 and ev("A_omit")["prob_2014_p90"] > 0.8
    assert 0.2 <= ev("A_unc")["prob_2014_p90"] < 0.5 and ev("A_unc")["ov_2014"] == 0.0  # 2014 の確率が弱く出ている
    assert ev("A_edge")["edge_touch"] is True and ev("B_edge")["edge_touch"] is True  # 縁に接することは根拠に残る
    assert ev("A_edge")["ov_2014"] == 0.0 and ev("B_edge")["ov_2014"] > 0.9  # 分類は 2014 年との比較で決まる


def test_buildings_geojson_properties_and_area_in_6670(synth):
    for year in (2014, 2024):
        fc = synth["load"](f"buildings_{year}.geojson")
        assert fc["features"], year
        for f in fc["features"]:
            assert set(f["properties"]) == {"area_id", "area_m2", "prob_mean"}
            g = shape(f["geometry"])
            assert g.is_valid and g.geom_type == "Polygon"
            # 書き出しで座標を 1 cm 程度に丸めるぶんの差は許す
            assert f["properties"]["area_m2"] == pytest.approx(geo.area_m2(g), abs=0.5 + 1e-3 * g.area)
            assert 0 <= f["properties"]["prob_mean"] <= 1
    # 候補は 2024 年の建物の中から出る
    b23 = {json.dumps(f["geometry"]) for f in synth["load"]("buildings_2024.geojson")["features"]}
    assert all(json.dumps(f["geometry"]) in b23 for f in synth["load"]("candidates.geojson")["features"])
    # 2014 年には新築が無い（2024 年だけの建物の分、少ない）
    assert len(synth["load"]("buildings_2014.geojson")["features"]) < len(synth["load"]("buildings_2024.geojson")["features"])


def test_eval_json_matches_contract(synth):
    e = synth["load"]("eval.json")
    for key in ("reference", "split", "sweep", "chosen", "holdout", "tune", "per_area", "excluded_edge_objects", "new_building_recall", "notes"):
        assert key in e
    assert e["new_building_recall"] is None
    assert len(e["split"]["tune"]) == 1 and len(e["split"]["holdout"]) == 1 and not set(e["split"]["tune"]) & set(e["split"]["holdout"])
    assert len(e["sweep"]) == 15 and all("tune_object_f1" in r for r in e["sweep"])
    for part in (e["tune"], e["holdout"], e["overall"]):
        assert set(part) == {"pixel", "object"}
        assert {"iou", "precision", "recall", "f1"} <= set(part["pixel"]) and {"f1", "precision", "recall"} <= set(part["object"])
    run = synth["load"]("run.json")
    assert (e["chosen"]["scale"], e["chosen"]["threshold"]) == (run["params"]["scale"], run["params"]["threshold"])
    assert isinstance(e["reference"], str) and "合成データの建物" in e["reference"]
    assert isinstance(e["excluded_edge_objects"], dict) and all(isinstance(v, int) for v in e["excluded_edge_objects"].values())
    # 全体の物体数は、地区ごとの合計
    assert e["overall"]["object"]["n_ref"] == sum(a["n_ref"] for a in e["per_area"])
    assert e["overall"]["object"]["n_pred"] == sum(a["n_pred"] for a in e["per_area"])
    assert e["excluded_edge_objects"]["prediction"] == sum(a["excluded_pred"] for a in e["per_area"])
    # 地区ごとの行は平ら（画面が表にそのまま出す）
    assert all(not isinstance(v, (dict, list)) for a in e["per_area"] for v in a.values())
    # 合成の置き方: 調整用の地区には「建物データにだけある建物」が 1 棟 → 物体の取りこぼしが 1（n_ref 3・一致 2）。
    # 評価用の地区は「見逃し」が 1（n_ref 2・一致 1）。B_edge（縁に接する予測）は外れる
    tune_area = next(a for a in e["per_area"] if a["split"] == "tune")
    hold_area = next(a for a in e["per_area"] if a["split"] == "holdout")
    assert tune_area["n_ref"] == 3 and e["tune"]["object"]["tp"] == 2 and e["tune"]["object"]["fn"] == 1
    assert hold_area["n_ref"] == 2 and e["holdout"]["object"]["tp"] == 1 and e["holdout"]["object"]["fn"] == 1
    assert hold_area["excluded_pred"] == 1


def test_eval_json_optional_diagnostics(synth):
    """仕様 §6 の任意項目: year_compare・existing_absent_in_2014・excluded_edge_detail・reference_detail。既存の項目と食い違わない。"""
    e = synth["load"]("eval.json")
    # year_compare: 2014 年の側はトップレベルと同じ。評価の年（protocol.year）は 2014 のまま、比べる年を別に明示
    assert e["protocol"]["year"] == 2014 and e["protocol"]["compare_year"] == 2024
    yc = e["year_compare"]
    assert (yc["selected_on_year"], yc["compare_year"]) == (2014, 2024)
    assert yc["setting"] == {"scale": e["chosen"]["scale"], "threshold": e["chosen"]["threshold"]}
    assert yc["by_year"]["2014"] == {"tune": e["tune"], "holdout": e["holdout"], "overall": e["overall"]}
    assert set(yc["by_year"]["2024"]) == {"tune", "holdout", "overall"}
    # existing_absent_in_2014: 参照（縁を除く・20 m² 以上）の棟の数。割合は 棟数 / 全体
    a = e["existing_absent_in_2014"]
    assert a["params"]["min_area_m2"] == 20.0 and a["setting"] == yc["setting"]
    assert a["overall"]["n_buildings"] == a["tune"]["n_buildings"] + a["holdout"]["n_buildings"] > 0
    assert a["overall"]["absent"] + a["overall"]["present"] <= a["overall"]["n_buildings"]
    assert a["overall"]["absent_share"] == pytest.approx(a["overall"]["absent"] / a["overall"]["n_buildings"], abs=1e-4)
    # excluded_edge_detail は excluded_edge_objects の内訳
    d = e["excluded_edge_detail"]["overall"]
    assert sum(d["reference"].values()) == e["excluded_edge_objects"]["reference"]
    assert sum(d["prediction"].values()) == e["excluded_edge_objects"]["prediction"]
    # 参照の素性: 読み込んだファイルと棟数。いつのデータかは確かめていないと注記する
    r = e["reference_detail"]
    assert r["files"] == ["buildings.geojson"] and r["buildings_loaded_in_range"] > 0 and "合成" in r["name"]
    assert any("いつの測量・写真に基づくかは" in n for n in e["notes"])
    assert any("参照の時期（推定）" in n and "FP" in n and "FN" in n for n in e["notes"])


# ---- パネル（仕様 §5.1） ----

def test_planted_panels_are_tied_to_the_expected_buildings(synth):
    features = synth["load"]("panels.geojson")["features"]
    buildings, cands = synth["load"]("buildings_2024.geojson")["features"], synth["load"]("candidates.geojson")["features"]
    truth = {t["name"]: t for t in synth["truth"]}
    by_building = {}
    for f in features:
        p = f["properties"]
        assert set(p) == {"area_id", "building", "candidate_id", "area_m2", "prob_mean"}
        if p["building"] is not None:
            by_building[p["area_id"], p["building"]] = p
    names = []
    for name, t in truth.items():
        in_area = [b for b in buildings if b["properties"]["area_id"] == t["area_id"]]
        number = next((n for n, b in enumerate(in_area) if shape(b["geometry"]).contains(Point(*t["center"]))), None)
        panel = by_building.get((t["area_id"], number))
        assert (panel is not None) == t["expected_panel"], name
        if panel:
            names.append(name)
            hit = _candidate_at(cands, t["center"])
            assert panel["candidate_id"] == (hit["id"] if hit else None), name
    assert len(by_building) == len(names) == 4
    assert sum(p["candidate_id"] is None for p in by_building.values()) == 1  # 候補でない A_b1

    # 面積は、置いた矩形の画素の数 × 1 画素の面積
    x, y = make_synthetic_run.SYNTH_TILES[0][:2]
    px_m2 = tilemath.ground_resolution_m(18, tilemath.tile_center_lonlat(18, x, y)[1]) ** 2
    sizes = sorted(round(p["area_m2"] / px_m2) for p in by_building.values())
    # A_omit 14×6、A_unc 14×6（建物の縁はぼかしで 1 画素ほどずれる）、A_b1 16×12、A_new 16×12
    assert sizes == pytest.approx([84, 84, 192, 192], abs=7)
    (outside,) = [f["properties"] for f in features if f["properties"]["building"] is None]
    assert outside["candidate_id"] is None and outside["area_m2"] / px_m2 == pytest.approx(160, rel=0.01)  # 16×10
    # B_new2 の上の、芯の無い所は出ない
    assert {f["properties"]["area_id"] for f in features if f["properties"]["building"] is not None} == {truth["A_b1"]["area_id"]}
    params = synth["load"]("run.json")["params"]["panels"]
    assert (params["buildings"], params["outside"], params["core_threshold"]) == (4, 1, 0.9)
    assert params["split"] == []  # 2 地区は隣り合うが、境に接する建物（A_edge）にはパネルが無い
    assert synth["res"]["summary"]["panels"] == {"buildings": 4, "outside": 1}


def test_without_panels_nothing_else_changes(synth, tmp_path):
    out = tmp_path / "out"
    summary = run_postprocess.run_postprocess(synth["root"], reference_path=_ref(synth["root"]), out_dir=out, created=CREATED, log=lambda m: None)
    assert "panels" not in summary
    names = {p.name for p in synth["out"].iterdir()}
    assert {p.name for p in out.iterdir()} == names - {"panels.geojson"}
    for name in names - {"panels.geojson", "run.json"}:
        assert (out / name).read_bytes() == (synth["out"] / name).read_bytes(), name
    with_panels = synth["load"]("run.json")
    del with_panels["params"]["panels"]
    assert json.loads((out / "run.json").read_text(encoding="utf-8")) == with_panels


def test_without_panels_a_folder_that_has_old_panels_is_refused(synth, tmp_path):
    out = tmp_path / "out"
    shutil.copytree(synth["out"], out)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in out.iterdir()}
    with pytest.raises(ValueError, match=r"panels\.geojson"):
        run_postprocess.run_postprocess(synth["root"], reference_path=_ref(synth["root"]), out_dir=out, created=CREATED, log=lambda m: None)
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in out.iterdir()} == before  # 何も書かず、消さない


def test_a_missing_panel_array_stops_before_writing(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    next((dst / "run1" / "panels").glob("*.npy")).unlink()
    with pytest.raises(FileNotFoundError):
        run_postprocess.run_postprocess(dst, reference_path=_ref(dst), panels_dir=dst / "run1" / "panels", log=lambda m: None)
    assert not (dst / "run1" / "out").exists()


def test_synthetic_run_is_reproducible(synth, tmp_path):
    again = make_synthetic_run.make_synthetic_run(tmp_path, created=CREATED)
    for name in ("candidates.geojson", "buildings_2024.geojson", "eval.json", "run.json", "areas.json", "panels.geojson"):
        assert (tmp_path / "run1" / "out" / name).read_text(encoding="utf-8") == (synth["out"] / name).read_text(encoding="utf-8"), name
    assert again["summary"]["candidates"] == 7


def test_postprocess_can_be_rerun_on_existing_input(synth, tmp_path):
    out = tmp_path / "other_out"
    summary = run_postprocess.run_postprocess(synth["root"], reference_path=_ref(synth["root"]), out_dir=out, created=CREATED, log=lambda m: None)
    assert summary["candidates"] == 7 and (out / "run.json").is_file()
    assert (out / "candidates.geojson").read_text(encoding="utf-8") == (synth["out"] / "candidates.geojson").read_text(encoding="utf-8")


def _copy_input(synth, tmp_path):
    dst = tmp_path / "in"
    shutil.copytree(synth["root"], dst, ignore=shutil.ignore_patterns("out"))
    return dst


def _assert_fallback_names(areas):
    for a in areas:
        assert a["name"] == f"地区 {a['x']}-{a['y']}" and a["name_source"] == "fallback"
        assert a["ward"] == "区不明" and a["municipality"] is None
        assert all(isinstance(a[k], str) and a[k] for k in ("name", "ward"))  # 画面は null を扱わない


def test_fallback_names_without_geocode_json(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    (dst / "run1" / "geocode.json").unlink()
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)
    areas = json.loads((dst / "run1" / "out" / "areas.json").read_text(encoding="utf-8"))
    assert len(areas) == 2
    _assert_fallback_names(areas)
    notes = json.loads((dst / "run1" / "out" / "run.json").read_text(encoding="utf-8"))["notes"]
    assert "代わりの名前" in notes and "2/2" in notes  # 代わりの名前を使ったことを記録に残す


def test_unexpected_geocode_responses_give_fallback_names(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    ids = [t["id"] for t in json.loads((dst / "run1" / "colab" / "meta.json").read_text(encoding="utf-8"))["tiles"]]
    (dst / "run1" / "geocode.json").write_text(json.dumps({ids[0]: {"unexpected": 1}, ids[1]: [1, 2]}), encoding="utf-8")
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)
    _assert_fallback_names(json.loads((dst / "run1" / "out" / "areas.json").read_text(encoding="utf-8")))


def test_partial_geocode_json_only_replaces_the_missing_area(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    ids = [t["id"] for t in json.loads((dst / "run1" / "colab" / "meta.json").read_text(encoding="utf-8"))["tiles"]]
    geo_path = dst / "run1" / "geocode.json"
    full = json.loads(geo_path.read_text(encoding="utf-8"))
    geo_path.write_text(json.dumps({ids[0]: full[ids[0]]}), encoding="utf-8")  # 2 枚目の応答が欠けた
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)
    first, second = json.loads((dst / "run1" / "out" / "areas.json").read_text(encoding="utf-8"))
    assert first["name_source"] == "synthetic" and "合成" in first["name"] and first["ward"] == "ナンテール"
    _assert_fallback_names([second])


def test_html_in_a_geocode_name_never_reaches_areas_json(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    ids = [t["id"] for t in json.loads((dst / "run1" / "colab" / "meta.json").read_text(encoding="utf-8"))["tiles"]]
    evil = "<img src=x onerror=alert(document.domain)>"
    (dst / "run1" / "geocode.json").write_text(
        json.dumps({ids[0]: _ign(evil, "92050"), ids[1]: _ign("a\nb" + "あ" * 100, "92019")}),
        encoding="utf-8",
    )
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)
    text = (dst / "run1" / "out" / "areas.json").read_text(encoding="utf-8")
    assert "<" not in text and "onerror" not in text
    first, second = json.loads(text)
    assert first["name"] == f"地区 {first['x']}-{first['y']}" and first["ward"] == "ナンテール"  # 市町村は固定の表から取れるので残る
    assert second["name"] == f"地区 {second['x']}-{second['y']}" and second["ward"] == "シャトネ・マラブリー"


def test_lone_surrogate_in_a_geocode_name_does_not_break_the_run(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    ids = [t["id"] for t in json.loads((dst / "run1" / "colab" / "meta.json").read_text(encoding="utf-8"))["tiles"]]
    (dst / "run1" / "geocode.json").write_text(
        json.dumps({ids[0]: _ign("a\ud800b", "92050"), ids[1]: _ign("Rue de la Paix", "92019")}),
        encoding="utf-8",
    )
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)  # UTF-8 で書けない文字が areas.json に届くと、ここで落ちる
    first, second = json.loads((dst / "run1" / "out" / "areas.json").read_text(encoding="utf-8"))
    assert first["name_source"] == "fallback" and second["name"] == "Rue de la Paix"


def test_without_fixed_values_the_reference_must_be_given(synth, tmp_path):
    assert _ref(synth["root"]).is_file()  # 置き場にあっても、黙っては使わない
    with pytest.raises(ValueError, match="--reference"):
        run_postprocess.run_postprocess(synth["root"], out_dir=tmp_path / "o", log=lambda m: None)
    assert not (tmp_path / "o").exists()


def test_a_reference_that_covers_none_of_the_tiles_is_an_error(synth, tmp_path):
    ring = [[2.28, 48.76], [2.2802, 48.76], [2.2802, 48.7602], [2.28, 48.76]]
    far = tmp_path / "far.geojson"
    far.write_text(
        json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}}]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="1 棟も無い"):
        run_postprocess.run_postprocess(synth["root"], reference_path=far, out_dir=tmp_path / "o", log=lambda m: None)
    assert not (tmp_path / "o").exists()


def test_kind_conflict_is_refused(synth, tmp_path):
    with pytest.raises(ValueError, match="kind"):
        run_postprocess.run_postprocess(synth["root"], reference_path=_ref(synth["root"]), kind="real", out_dir=tmp_path / "o", log=lambda m: None)
    assert run_postprocess.resolve_kind({}, None) == "real"
    assert run_postprocess.resolve_kind({}, "synthetic") == "synthetic"
    assert run_postprocess.resolve_kind({"kind": "synthetic"}, "synthetic") == "synthetic"
    with pytest.raises(ValueError):
        run_postprocess.resolve_kind({"kind": "demo"}, None)
    assert run_postprocess.default_run_id("real", "run1") == "run1"
    assert run_postprocess.default_run_id("synthetic", "run1") == "synthetic-run1"


def test_tile_with_incomplete_arrays_is_skipped_with_a_note(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    colab = dst / "run1" / "colab"
    meta = json.loads((colab / "meta.json").read_text(encoding="utf-8"))
    x0, y0 = meta["tiles"][0]["x"], meta["tiles"][0]["y"]
    x_new = x0 + 10
    for f in list(colab.glob(f"prob_*_{x0}_{y0}_s*.npy")):
        shutil.copy(f, colab / f.name.replace(f"_{x0}_{y0}_", f"_{x_new}_{y0}_"))
    (colab / f"prob_2024_{x_new}_{y0}_s150.npy").unlink()  # 3 枚目のタイルは、1 つ欠ける
    meta["tiles"].append({"z": 18, "x": x_new, "y": y0, "id": tilemath.area_id(18, x_new, y0)})
    (colab / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)
    out = dst / "run1" / "out"
    assert len(json.loads((out / "areas.json").read_text(encoding="utf-8"))) == 2  # 欠けたタイルは地区にならない
    assert tilemath.area_id(18, x_new, y0) in json.loads((out / "run.json").read_text(encoding="utf-8"))["notes"]
    assert (out / "candidates.geojson").read_text(encoding="utf-8") == (synth["out"] / "candidates.geojson").read_text(encoding="utf-8")


def test_fewer_than_two_usable_tiles_is_an_error(synth, tmp_path):
    dst = _copy_input(synth, tmp_path)
    next((dst / "run1" / "colab").glob("prob_2024_*_s150.npy")).unlink()
    with pytest.raises(RuntimeError):  # 2 枚のうち 1 枚が欠けると、調整用と評価用に分けられない
        run_postprocess.run_postprocess(dst, reference_path=_ref(dst), log=lambda m: None)


def test_missing_reference_file_is_an_error(synth, tmp_path):
    with pytest.raises(FileNotFoundError):
        run_postprocess.run_postprocess(synth["root"], reference_path=tmp_path / "none.geojson", out_dir=tmp_path / "o", log=lambda m: None)


def test_cli_main_runs(synth, tmp_path, capsys):
    out = tmp_path / "cli_out"
    code = run_postprocess.main(
        ["--data-root", str(synth["root"]), "--run", "run1", "--reference", str(_ref(synth["root"])), "--out", str(out), "--created", CREATED, "--new-p90-max", "0.5", "--panels", str(synth["root"] / "run1" / "panels")]
    )
    assert code == 0
    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert printed["kind"] == "synthetic" and printed["candidates"] == 7 and printed["panels"] == {"buildings": 4, "outside": 1}
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["params"]["diff"]["new_p90_max"] == 0.5  # 閾値は引数で変えられ、run.json に残る
    # p90 の上限を 0.5 に緩めると、A_unc（2014 の確率が 0.25 前後）が新規側に入る
    classes = [f["properties"]["class"] for f in json.loads((out / "candidates.geojson").read_text(encoding="utf-8"))["features"]]
    assert classes.count("confirmed_new") == 5  # A_new・B_new1・B_new2・縁に接する A_edge と、A_unc


def test_make_synthetic_run_cli_without_postprocess(tmp_path, capsys):
    assert make_synthetic_run.main([str(tmp_path / "s"), "--no-postprocess"]) == 0
    assert (tmp_path / "s" / "run1" / "colab" / "meta.json").is_file() and not (tmp_path / "s" / "run1" / "out").exists()


# ---- 間の年（仕様 §5.2） ----

def _with_mid(synth, tmp_path, **changes):
    """入力の写しに、間の年の推論の出力を足す。2018 年は 2014 年と同じ、2021 年は 2024 年と同じ確率（候補はどれも 2021 年から）。"""
    dst = _copy_input(synth, tmp_path)
    colab, mid = dst / "run1" / "colab", dst / "mid1" / "colab"
    mid.mkdir(parents=True)
    for year, same_as in ((2018, 2014), (2021, 2024)):
        for path in colab.glob(f"prob_{same_as}_*.npy"):
            shutil.copy(path, mid / path.name.replace(str(same_as), str(year)))
    meta = json.loads((colab / "meta.json").read_text(encoding="utf-8"))
    meta.update({"layers": {"2018": "L2018", "2021": "L2021"}, **changes})
    (mid / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return dst, mid


def _run_mid(dst, mid):
    return run_postprocess.run_postprocess(
        dst, reference_path=_ref(dst), panels_dir=dst / "run1" / "panels", mid_dir=mid, created=CREATED, log=lambda m: None
    )


def test_years_between_only_add_the_first_year(synth, tmp_path):
    dst, mid = _with_mid(synth, tmp_path)
    _run_mid(dst, mid)
    out = dst / "run1" / "out"
    for name in ("areas.json", "buildings_2014.geojson", "buildings_2024.geojson", "panels.geojson", "eval.json"):
        assert (out / name).read_bytes() == (synth["out"] / name).read_bytes(), name
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["params"].pop("mid_years") == {"years": [2018, 2021], "present_ov_min": 0.5, "layers": {"2018": "L2018", "2021": "L2021"}}
    assert run == synth["load"]("run.json")
    found = json.loads((out / "candidates.geojson").read_text(encoding="utf-8"))
    for f in found["features"]:
        evidence = f["properties"]["evidence"]
        assert evidence.pop("ov_2018") == evidence["ov_2014"]
        assert evidence.pop("ov_2021") >= 0.99
        assert evidence.pop("first_year") == (2018 if f["properties"]["class"] == "existing_omission" else 2021)
    assert found == synth["load"]("candidates.geojson")


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"model": "other"}, "model が"),
        ({"normalization": "other"}, "normalization が"),
        ({"kind": "real"}, "kind="),
        ({"layers": {}}, "間の年は"),
        ({"layers": {"2014": "L2014", "2021": "L2021"}}, "間の年は"),
    ],
)
def test_a_different_inference_is_not_mixed_in(synth, tmp_path, changes, message):
    dst, mid = _with_mid(synth, tmp_path, **changes)
    with pytest.raises(ValueError, match=message):
        _run_mid(dst, mid)
    assert not (dst / "run1" / "out").exists()


def test_a_missing_array_or_record_of_the_years_between_stops_before_writing(synth, tmp_path):
    dst, mid = _with_mid(synth, tmp_path)
    for path in mid.glob("prob_2021_*.npy"):
        path.unlink()
    with pytest.raises(FileNotFoundError):
        _run_mid(dst, mid)
    (mid / "meta.json").unlink()
    with pytest.raises(ValueError, match="記録"):
        _run_mid(dst, mid)
    assert not (dst / "run1" / "out").exists()
