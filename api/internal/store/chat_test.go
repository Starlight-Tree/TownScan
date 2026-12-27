package store

import (
	"context"
	"slices"
	"strings"
	"testing"
	"time"

	"townscan/api/internal/pyjson"
)

// チャットのツールが使う問い合わせ（chat.go）。DB を使うテストは、TEST_DATABASE_URL が無いと skip する（scripts/test-go.sh は設定する）。

// seedChatData は、2 つの run に、地区と候補を入れる。r1 が対象で、r2 は、混ざらないことを確かめるためのもの。
func seedChatData(t *testing.T, s *Store) (a1, a2 string) {
	t.Helper()
	seedRun(t, s, "r1", "synthetic", "2026-11-24T03:00:00Z", "m")
	seedRun(t, s, "r2", "real", "2026-11-23T03:00:00Z", "m")
	a1 = seedArea(t, s, "r1", 1, 1, "試験町", "中央区", nil)
	a2 = seedArea(t, s, "r1", 2, 1, "仮想町", "東区", nil)
	b1 := seedArea(t, s, "r2", 1, 1, "別の run", "北区", nil)
	g, ev := `{"type":"Polygon","coordinates":[]}`, `{}`
	seedCandidate(t, s, "r1", a1, "c-1-1-1", "confirmed_new", 300.5, g, ev)
	seedCandidate(t, s, "r1", a1, "c-1-1-2", "existing_omission", 100, g, ev)
	seedCandidate(t, s, "r1", a1, "c-1-1-3", "uncertain", 100, g, ev) // 同じ面積は、id の昇順
	seedCandidate(t, s, "r1", a2, "c-2-1-1", "confirmed_new", 50.25, g, ev)
	seedCandidate(t, s, "r1", a2, "c-2-1-2", "confirmed_new", 400, g, ev)
	seedCandidate(t, s, "r2", b1, "c-9-9-9", "confirmed_new", 9999, g, ev)
	return a1, a2
}

func TestCountByClassSplitsUncertainByReason(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, _ := seedChatData(t, s) // a1 の未判定は c-1-1-3 の 1 件
	for _, c := range []struct{ id, reason string }{{"c-1-1-3", "edge"}, {"c-1-1-4", "ambiguous"}, {"c-1-1-5", "edge"}, {"c-1-1-6", "something_new"}} {
		if c.id != "c-1-1-3" {
			seedCandidate(t, s, "r1", a1, c.id, "uncertain", 10, `{}`, `{}`)
		}
		exec(t, s, "UPDATE candidates SET reason = $1 WHERE run_id = 'r1' AND id = $2", c.reason, c.id)
	}
	got, err := s.CountByClass(ctx, "r1", Filter{AreaIDs: []string{a1}})
	want := ClassCounts{ConfirmedNew: 1, ExistingOmission: 1, Uncertain: 4, UncertainEdge: 2, UncertainReview: 1}
	if err != nil || got != want {
		t.Errorf("理由ごと: %+v, %v; 期待 %+v", got, err, want)
	}
}

func TestCountByClass(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, a2 := seedChatData(t, s)
	cases := []struct {
		name string
		run  string
		f    Filter
		want ClassCounts
	}{
		{"全部", "r1", Filter{}, ClassCounts{ConfirmedNew: 3, ExistingOmission: 1, Uncertain: 1}},
		{"1 地区", "r1", Filter{AreaIDs: []string{a1}}, ClassCounts{ConfirmedNew: 1, ExistingOmission: 1, Uncertain: 1}},
		{"2 地区", "r1", Filter{AreaIDs: []string{a1, a2}}, ClassCounts{ConfirmedNew: 3, ExistingOmission: 1, Uncertain: 1}},
		{"分類", "r1", Filter{Class: "confirmed_new"}, ClassCounts{ConfirmedNew: 3}}, // 分類の外は 0
		{"地区と分類", "r1", Filter{AreaIDs: []string{a2}, Class: "uncertain"}, ClassCounts{}},
		{"空の地区の一覧（nil ではない）は、何にも合わない", "r1", Filter{AreaIDs: []string{}}, ClassCounts{}},
		{"知らない地区", "r1", Filter{AreaIDs: []string{"z18-9-9"}}, ClassCounts{}},
		{"知らない分類", "r1", Filter{Class: "bogus"}, ClassCounts{}},
		{"別の run は混ざらない", "r2", Filter{}, ClassCounts{ConfirmedNew: 1}},
		{"知らない run", "none", Filter{}, ClassCounts{}},
	}
	for _, c := range cases {
		got, err := s.CountByClass(ctx, c.run, c.f)
		if err != nil || got != c.want {
			t.Errorf("%s: %+v, %v; 期待 %+v", c.name, got, err, c.want)
		}
	}
	if c := (ClassCounts{ConfirmedNew: 3, ExistingOmission: 1, Uncertain: 2}); c.Sum() != 6 || c.Of("uncertain") != 2 || c.Of("existing_omission") != 1 || c.Of("confirmed_new") != 3 || c.Of("total") != 0 {
		t.Errorf("ClassCounts = %+v", c)
	}
}

func TestCandidateIDs(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, a2 := seedChatData(t, s)
	cases := []struct {
		name  string
		f     Filter
		limit int
		want  []string
	}{
		{"面積の降順・同じなら id の昇順", Filter{}, 100, []string{"c-2-1-2", "c-1-1-1", "c-1-1-2", "c-1-1-3", "c-2-1-1"}},
		{"件数の上限", Filter{}, 2, []string{"c-2-1-2", "c-1-1-1"}},
		{"上限 0", Filter{}, 0, []string{}},
		{"地区", Filter{AreaIDs: []string{a2}}, 100, []string{"c-2-1-2", "c-2-1-1"}},
		{"分類", Filter{Class: "existing_omission"}, 100, []string{"c-1-1-2"}},
		{"地区と分類", Filter{AreaIDs: []string{a1, a2}, Class: "confirmed_new"}, 2, []string{"c-2-1-2", "c-1-1-1"}},
		{"合うものが無い", Filter{AreaIDs: []string{}}, 100, []string{}},
	}
	for _, c := range cases {
		got, err := s.CandidateIDs(ctx, "r1", c.f, c.limit)
		if err != nil || !slices.Equal(got, c.want) || got == nil {
			t.Errorf("%s: %v, %v; 期待 %v", c.name, got, err, c.want)
		}
	}
	// 空でも、JSON の [] になる（null にならない）
	if got, _ := s.CandidateIDs(ctx, "none", Filter{}, 10); got == nil || len(got) != 0 {
		t.Errorf("run が無い = %#v", got)
	}
}

func TestAreaUnionBBox(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, a2 := seedChatData(t, s)
	// 地区の箱を、地区ごとに変える（西・南・東・北）
	exec(t, s, "UPDATE areas SET west = 130.50, south = 32.50, east = 130.60, north = 32.60 WHERE run_id = 'r1' AND id = $1", a1)
	exec(t, s, "UPDATE areas SET west = 130.55, south = 32.40, east = 130.80, north = 32.55 WHERE run_id = 'r1' AND id = $1", a2)
	b, err := s.AreaUnionBBox(ctx, "r1", nil)
	if err != nil || b == nil || *b != [4]pyjson.Float{130.50, 32.40, 130.80, 32.60} {
		t.Errorf("全地区 = %v, %v", b, err)
	}
	if b, _ := s.AreaUnionBBox(ctx, "r1", []string{a1}); b == nil || *b != [4]pyjson.Float{130.50, 32.50, 130.60, 32.60} {
		t.Errorf("1 地区 = %v", b)
	}
	if b, _ := s.AreaUnionBBox(ctx, "r1", []string{a2, a1}); b == nil || *b != [4]pyjson.Float{130.50, 32.40, 130.80, 32.60} {
		t.Errorf("2 地区 = %v", b)
	}
	// 地区が 1 つも無い（知らない id・空の一覧・run が無い）→ nil
	for name, ids := range map[string][]string{"知らない id": {"z18-9-9"}, "空の一覧": {}} {
		if b, err := s.AreaUnionBBox(ctx, "r1", ids); b != nil || err != nil {
			t.Errorf("%s = %v, %v", name, b, err)
		}
	}
	if b, err := s.AreaUnionBBox(ctx, "none", nil); b != nil || err != nil {
		t.Errorf("run が無い = %v, %v", b, err)
	}
	// 別の run の地区は混ざらない
	if b, _ := s.AreaUnionBBox(ctx, "r2", nil); b == nil || *b != [4]pyjson.Float{130.5, 32.5, 130.75, 32.75} {
		t.Errorf("r2 = %v", b)
	}
}

// 質問の文字列から作った値は、必ずパラメーターで渡る。SQL の断片として解釈されない。
func TestChatQueriesTreatInputAsValuesNotSQL(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	seedChatData(t, s)
	evil := []string{"'; DROP TABLE candidates; --", "z18-1-1' OR '1'='1", `"; DELETE FROM areas; --`, "') OR 1=1 --", "\x00", "$1", "%", "ANY('{}')"}
	for _, e := range evil {
		if c, err := s.CountByClass(ctx, "r1", Filter{AreaIDs: []string{e}}); err != nil && !strings.Contains(e, "\x00") || c != (ClassCounts{}) {
			t.Errorf("CountByClass(%q) = %+v, %v", e, c, err)
		}
		if c, err := s.CountByClass(ctx, "r1", Filter{Class: e}); err != nil && !strings.Contains(e, "\x00") || c != (ClassCounts{}) {
			t.Errorf("CountByClass(class=%q) = %+v, %v", e, c, err)
		}
		if ids, err := s.CandidateIDs(ctx, e, Filter{AreaIDs: []string{e}, Class: e}, 5); err != nil && !strings.Contains(e, "\x00") || len(ids) != 0 {
			t.Errorf("CandidateIDs(%q) = %v, %v", e, ids, err)
		}
		if b, err := s.AreaUnionBBox(ctx, "r1", []string{e}); err != nil && !strings.Contains(e, "\x00") || b != nil {
			t.Errorf("AreaUnionBBox(%q) = %v, %v", e, b, err)
		}
	}
	// 表も行も、そのまま
	var n int
	if err := s.pool.QueryRow(ctx, "SELECT (SELECT count(*) FROM candidates) + (SELECT count(*) FROM areas) + (SELECT count(*) FROM runs)").Scan(&n); err != nil || n != 6+3+2 {
		t.Errorf("行の数 = %d, %v", n, err)
	}
}

func TestChatQueriesReportAnUnreachableDatabaseAsUnavailable(t *testing.T) {
	s := testStore(t)
	seedChatData(t, s)
	s.Close()
	ctx := context.Background()
	if _, err := s.CountByClass(ctx, "r1", Filter{}); !isUnavailable(err) {
		t.Errorf("CountByClass: %v", err)
	}
	if _, err := s.CandidateIDs(ctx, "r1", Filter{}, 1); !isUnavailable(err) {
		t.Errorf("CandidateIDs: %v", err)
	}
	if _, err := s.AreaUnionBBox(ctx, "r1", nil); !isUnavailable(err) {
		t.Errorf("AreaUnionBBox: %v", err)
	}
	if _, err := s.CountPanels(ctx, "r1", nil); !isUnavailable(err) {
		t.Errorf("CountPanels: %v", err)
	}
	if _, err := s.GetAreaPanels(ctx, "r1", "z18-1-1"); !isUnavailable(err) {
		t.Errorf("GetAreaPanels: %v", err)
	}
}

// seedPanel は、建物 1 棟（building が false なら建物の外の形）と、そのパネルを入れる。形は、取り違えを見分けられるように name を入れる。
func seedPanel(t *testing.T, s *Store, runID, areaID string, building bool, area float64, name string) {
	t.Helper()
	var id any
	if building {
		var n int64
		if err := s.pool.QueryRow(context.Background(), "INSERT INTO buildings (run_id, area_id, year, area_m2, geom) VALUES ($1, $2, 2024, 100, $3::jsonb) RETURNING id",
			runID, areaID, `{"building":"`+name+`"}`).Scan(&n); err != nil {
			t.Fatal(err)
		}
		id = n
	}
	exec(t, s, "INSERT INTO panels (run_id, area_id, building_id, area_m2, prob_mean, geom) VALUES ($1, $2, $3, $4, 0.9, $5::jsonb)", runID, areaID, id, area, `{"panel":"`+name+`"}`)
}

func TestPanelsAreCountedPerBuildingAndDrawnPerArea(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, a2 := seedChatData(t, s)
	seedPanel(t, s, "r1", a2, true, 300.25, "p1")
	seedPanel(t, s, "r1", a1, true, 10.5, "p2")
	seedPanel(t, s, "r1", a1, true, 20.25, "p3")
	seedPanel(t, s, "r1", a1, false, 999, "out") // 建物の外は、数にも面積にも写真の枠にも入れない
	seedPanel(t, s, "r2", "z18-1-1", true, 5000, "other")
	for _, c := range []struct {
		name string
		run  string
		ids  []string
		want []PanelCount
	}{
		{"全地区", "r1", nil, []PanelCount{{a1, 2, 30.75}, {a2, 1, 300.25}}},
		{"1 地区", "r1", []string{a2}, []PanelCount{{a2, 1, 300.25}}},
		{"空の地区の一覧（nil ではない）", "r1", []string{}, []PanelCount{}},
		{"SQL の断片は、値として扱う", "r1", []string{"' OR '1'='1"}, []PanelCount{}},
		{"知らない run", "none", nil, []PanelCount{}},
	} {
		if got, err := s.CountPanels(ctx, c.run, c.ids); err != nil || !slices.Equal(got, c.want) {
			t.Errorf("%s: %+v, %v; 期待 %+v", c.name, got, err, c.want)
		}
	}

	got, err := s.GetAreaPanels(ctx, "r1", a1)
	if err != nil || got == nil || got.TileX != 1 || got.TileY != 1 || len(got.Buildings) != 2 || len(got.Panels) != 2 {
		t.Fatalf("GetAreaPanels = %+v, %v", got, err)
	}
	for i, name := range []string{"p2", "p3"} { // 建物とパネルは、同じ番号が 1 組
		if string(got.Buildings[i]) != `{"building": "`+name+`"}` || string(got.Panels[i]) != `{"panel": "`+name+`"}` {
			t.Errorf("%d 番目 = %s / %s", i, got.Buildings[i], got.Panels[i])
		}
	}
	exec(t, s, "DELETE FROM panels WHERE area_id = $1", a2)
	if got, err := s.GetAreaPanels(ctx, "r1", a2); err != nil || got == nil || got.TileX != 2 || len(got.Buildings) != 0 {
		t.Errorf("パネルの無い地区 = %+v, %v", got, err)
	}
	if got, err := s.GetAreaPanels(ctx, "r1", "z18-9-9"); err != nil || got != nil {
		t.Errorf("無い地区 = %+v, %v", got, err)
	}
}

// パネルがある候補: 候補に結びついた行（candidate_id）がある物だけ。絞り込み・地区ごとの数・地図の印・詳細が、同じ候補を指す。
func TestCandidatesWithPanels(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	a1, a2 := seedChatData(t, s)
	seedCandidate(t, s, "r2", "z18-1-1", "c-1-1-2", "confirmed_new", 10, `{}`, `{}`)
	seedPanel(t, s, "r1", a2, true, 12.5, "p1")
	seedPanel(t, s, "r1", a1, true, 178.09, "p2")
	seedPanel(t, s, "r1", a1, true, 20, "not-a-candidate")
	seedPanel(t, s, "r1", a1, false, 999, "out")
	seedPanel(t, s, "r2", "z18-1-1", true, 5000, "other") // 別の run の、同じ id の候補
	for name, id := range map[string]string{"p1": "c-2-1-1", "p2": "c-1-1-3", "other": "c-1-1-2"} {
		exec(t, s, "UPDATE panels SET candidate_id = $1 WHERE geom->>'panel' = $2", id, name)
	}

	for _, c := range []struct {
		name string
		f    Filter
		want string
	}{
		{"全部", Filter{WithPanels: true}, "c-1-1-3,c-2-1-1"},
		{"地区", Filter{AreaIDs: []string{a1}, WithPanels: true}, "c-1-1-3"},
		{"分類", Filter{Class: "confirmed_new", WithPanels: true}, "c-2-1-1"},
		{"地区と分類（合う物が無い）", Filter{AreaIDs: []string{a1}, Class: "confirmed_new", WithPanels: true}, ""},
	} {
		total, items, err := s.ListCandidates(ctx, "r1", c.f, SortAreaDesc, 50, 0)
		if err != nil || ids(items) != c.want || int(total) != len(items) {
			t.Errorf("%s: ListCandidates = %d %s, %v; 期待 %s", c.name, total, ids(items), err, c.want)
		}
		if got, err := s.CandidateIDs(ctx, "r1", c.f, 50); err != nil || strings.Join(got, ",") != c.want {
			t.Errorf("%s: CandidateIDs = %v, %v", c.name, got, err)
		}
		if n, err := s.CountByClass(ctx, "r1", c.f); err != nil || n.Sum() != total {
			t.Errorf("%s: CountByClass = %+v, %v", c.name, n, err)
		}
	}

	areas, err := s.ListAreas(ctx, "r1")
	if err != nil || len(areas) != 2 {
		t.Fatal(areas, err)
	}
	for i, want := range []string{
		`{"buildings":2,"candidates":{"confirmed_new":0,"existing_omission":0,"uncertain":1,"total":1}}`,
		`{"buildings":1,"candidates":{"confirmed_new":1,"existing_omission":0,"uncertain":0,"total":1}}`,
	} {
		if got := marshal(t, areas[i].Panels); got != want {
			t.Errorf("%s = %s, 期待 %s", areas[i].ID, got, want)
		}
	}
	if areas[0].Counts != (AreaCounts{ConfirmedNew: 1, ExistingOmission: 1, Uncertain: 1, Total: 3}) {
		t.Errorf("候補の数が、パネルで増えた: %+v", areas[0].Counts)
	}

	feats, err := s.CandidateFeatures(ctx, "r1", Filter{})
	if err != nil || len(feats) != 5 {
		t.Fatal(feats, err)
	}
	for _, f := range feats {
		if want := f.ID == "c-2-1-1" || f.ID == "c-1-1-3"; f.Properties.HasPanel == nil || *f.Properties.HasPanel != want {
			t.Errorf("%s: has_panel = %v, 期待 %v", f.ID, f.Properties.HasPanel, want)
		}
	}

	for id, want := range map[string]string{"c-1-1-3": `{"area_m2":178.09}`, "c-1-1-2": `null`} {
		c, err := s.GetCandidate(ctx, "r1", id)
		if err != nil || c == nil || marshal(t, c.Panel) != want {
			t.Errorf("%s: %+v, %v; 期待 %s", id, c, err, want)
		} else if c.Panel != nil && string(c.Panel.Geometry) != `{"panel": "p2"}` {
			t.Errorf("%s: 形 = %s", id, c.Panel.Geometry)
		}
	}

	// 形: 建物に結びついた物だけを、入れた順に
	panels, err := s.PanelFeatures(ctx, "r1")
	if want := `[{"type":"Feature","geometry":{"panel":"p1"},"properties":{"area_id":"z18-2-1","candidate_id":"c-2-1-1","area_m2":12.5}},` +
		`{"type":"Feature","geometry":{"panel":"p2"},"properties":{"area_id":"z18-1-1","candidate_id":"c-1-1-3","area_m2":178.09}},` +
		`{"type":"Feature","geometry":{"panel":"not-a-candidate"},"properties":{"area_id":"z18-1-1","candidate_id":null,"area_m2":20.0}}]`; err != nil || marshal(t, panels) != want {
		t.Errorf("PanelFeatures = %s, %v\n期待 %s", marshal(t, panels), err, want)
	}
	if panels, err := s.PanelFeatures(ctx, "none"); err != nil || panels == nil || len(panels) != 0 {
		t.Errorf("0 棟は空の配列: %#v, %v", panels, err)
	}
}

// 調べていない（params に panels が無い）ことは、表の行の数でなく、解析の記録で見分ける。
// 写真を見せる年は、間の年を調べた解析結果だけ 4 時点
func TestCurrentRunTellsThePhotoYears(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	seedRun(t, s, "r1", "real", "2026-01-01T00:00:00Z", "m")
	for params, want := range map[string][]int{
		`{}`: {2014, 2024},
		`{"mid_years": {"years": [2018, 2021], "present_ov_min": 0.5}}`: {2014, 2018, 2021, 2024},
	} {
		exec(t, s, "UPDATE runs SET params = $1::jsonb", params)
		run, err := s.CurrentRun(ctx)
		if err != nil || !slices.Equal(run.PhotoYears(), want) {
			t.Errorf("%s: %+v, %v", params, run, err)
		}
	}
	exec(t, s, `UPDATE runs SET params = '{"mid_years": {"years": "x"}}'::jsonb`)
	if _, err := s.CurrentRun(ctx); err == nil || isUnavailable(err) {
		t.Errorf("読めない記録: %v", err)
	}
}

func TestCurrentRunTellsWhetherPanelsWereExamined(t *testing.T) {
	s := testStore(t)
	ctx := context.Background()
	seedRun(t, s, "r1", "real", "2026-01-01T00:00:00Z", "m")
	for _, c := range []struct {
		params string
		want   *Panels
	}{
		{`{}`, nil},
		{`{"z": 18, "colab": {"model": "x"}}`, nil},
		{`{"panels": {"model": "p", "buildings": 0, "split": []}}`, &Panels{Model: "p", Split: [][2]string{}}},
		{`{"panels": {"model": "p", "split": [["z18-1-1", "z18-2-1"]]}}`, &Panels{Model: "p", Split: [][2]string{{"z18-1-1", "z18-2-1"}}}},
		{`{"panels": {"model": "p"}}`, &Panels{Model: "p"}}, // split を記録する前に読み込んだ解析結果
		{`{"panels": {"model": "p", "model_revision": "r", "core_threshold": 0.9, "min_core_m2": 2.0, "shape_threshold": 0.5, "split": []}}`,
			&Panels{Model: "p", ModelRevision: "r", CoreThreshold: float(0.9), MinCoreM2: float(2), Split: [][2]string{}}},
	} {
		exec(t, s, "UPDATE runs SET params = $1::jsonb", c.params)
		run, err := s.CurrentRun(ctx)
		if err != nil || run == nil || marshal(t, run.Panels) != marshal(t, c.want) || run.Model != "m" {
			t.Errorf("%s: %+v, %v", c.params, run, err)
		}
	}
	exec(t, s, `UPDATE runs SET params = '{"panels": "x"}'::jsonb`)
	if _, err := s.CurrentRun(ctx); err == nil || isUnavailable(err) {
		t.Errorf("読めない記録: %v", err)
	}
}

func float(v float64) *pyjson.Float { f := pyjson.Float(v); return &f }

func isUnavailable(err error) bool {
	return err != nil && strings.Contains(err.Error(), "DB に接続できません")
}

// ---- 出どころ（チャットの結果に付ける） ----

func TestChatProvenance(t *testing.T) {
	synthetic := Run{RunID: "synthetic-test", Kind: "synthetic", CreatedAt: time.Date(2026, 11, 24, 3, 0, 0, 0, time.UTC), Model: "m"}
	real := Run{RunID: "run-1", Kind: "real", Model: ""}

	p := CandidateProvenanceWithNote(synthetic, "結果はすべて、写真から機械が見つけた候補です。")
	if p.Source != sourceCandidates || !slices.Equal(p.PhotoYears, []int{2014, 2024}) || p.Model != "m" || p.RunID != "synthetic-test" || p.RunKind != "synthetic" || p.Metric != "" ||
		p.Note != "合成データ（テスト用）です。実データではありません。 結果はすべて、写真から機械が見つけた候補です。" {
		t.Errorf("候補（合成）= %+v", p)
	}
	// 実データなら、合成データの注記は付かない。モデルが空なら「不明」
	p = CandidateProvenanceWithNote(real, "メモ")
	if p.Note != "メモ" || p.Model != "不明" || p.RunKind != "real" {
		t.Errorf("候補（実）= %+v", p)
	}
	// 年は、評価ファイルにある年（2014 以外もありうる）。書き換えても、元の表（photoYears）は変わらない
	p = AccuracyProvenanceForYear(real, 2024, true)
	if p.Source != "2024 年の写真での建物抽出の評価" || !slices.Equal(p.PhotoYears, []int{2024}) || p.Metric != "物体単位 F1・画素 IoU" ||
		p.Note != "数字は 2024 年の写真で測った値。分類の閾値は未検証の初期値。" {
		t.Errorf("精度 = %+v", p)
	}
	// 測っていなければ、測った年や数字があるとは言わない
	p = AccuracyProvenanceForYear(real, 2024, false)
	if p.Source != sourceUnmeasured || !slices.Equal(p.PhotoYears, []int{2024}) || p.Note != noteUnmeasured || strings.Contains(p.Note, "測った値") {
		t.Errorf("精度（未測定）= %+v", p)
	}
	// パネルは、2024 年の写真だけ。モデルは、建物のものでなくパネルのもの（元の run は変わらない）
	real.Model, real.Panels = "building-model", &Panels{Model: "panel-model"}
	p = PanelProvenance(real)
	if p.Source != "IGN（フランス国土地理院）の空中写真（BD ORTHO 2024 年）から太陽光パネルを検出した結果" || !slices.Equal(p.PhotoYears, []int{2024}) ||
		p.Model != "panel-model" || p.Note != "このアプリの写真での検出の正しさは測っていない。" || real.Model != "building-model" {
		t.Errorf("パネル = %+v", p)
	}
	p = CandidateProvenanceWithNote(synthetic, "")
	p.PhotoYears[0] = 1
	if !slices.Equal(photoYears, []int{2014, 2024}) {
		t.Errorf("共有の年の表が書き換わった: %v", photoYears)
	}
}
