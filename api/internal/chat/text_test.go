package chat

import (
	"context"
	"strings"
	"testing"

	"townscan/api/internal/pyjson"
	"townscan/api/internal/store"
)

// 返答文の文面（text.go）の単体テスト。結果の値だけが数字として文に出ること・数字の書式（3 桁区切り・小数 2 桁）・0 件の書き方を確かめる。

func TestCommas(t *testing.T) {
	for in, want := range map[int64]string{
		0: "0", 7: "7", 999: "999", 1000: "1,000", 12345: "12,345", 123456: "123,456", 1234567: "1,234,567",
		-1: "-1", -1000: "-1,000", -123456: "-123,456", 9223372036854775807: "9,223,372,036,854,775,807",
	} {
		if got := commas(in); got != want {
			t.Errorf("commas(%d) = %q, 期待 %q", in, got, want)
		}
	}
}

func TestRatioRoundsLikePython(t *testing.T) {
	for in, want := range map[float64]string{0.58: "0.58", 0.5: "0.50", 0: "0.00", 1: "1.00", 0.125: "0.12", 0.375: "0.38", 0.005: "0.01", 0.0049: "0.00", 0.7634: "0.76"} {
		if got := ratio(in); got != want {
			t.Errorf("ratio(%v) = %q, 期待 %q", in, got, want)
		}
	}
}

func TestRenderCount(t *testing.T) {
	f := newFakeData()
	for _, c := range []struct {
		name string
		args Args
		want string
	}{
		{"全分類", Args{}, "新しく建ったか、建て替わった可能性がある建物の候補は 9 件です。解析した 3 区画（各約 100 m 四方）のすべてにあり、どの区画も 3 件です。"},
		{"1 地区・1 分類", Args{AreaIDs: []string{a1}, Cls: "confirmed_new"}, "合成町で、モデルが 2014 年の写真では見つけていない候補は 1 件です（候補は全部で 3 件）。対象は、約 100 m 四方の区画です。"},
		{"未判定だけ", Args{Cls: "uncertain"}, "判定できていない候補は 2 件です（候補は全部で 9 件）。解析した 3 区画（各約 100 m 四方）のうち 2 区画にあり、どの区画も 1 件です。"},
		{"0 件", Args{AreaIDs: []string{a3}, Cls: "uncertain"}, "仮想町で、判定できていない候補はありません。対象は、約 100 m 四方の区画です。"},
	} {
		got := Render(callTool(t, f, "count_candidates", c.args))
		if got != c.want {
			t.Errorf("%s\n got  %s\n want %s", c.name, got, c.want)
		}
		for _, label := range []string{"未検出", "も検出", "未判定"} { // 分類の名前は本文に出さない
			if strings.Contains(got, label) {
				t.Errorf("%s: 分類の名前 %q がある: %s", c.name, label, got)
			}
		}
	}
	// 3 桁区切り
	big := CountResult{Type: "count", Total: 12345, Filter: FilterInfo{Scope: "全地区"}}
	if got := Render(big); !strings.Contains(got, "は 12,345 件です。") {
		t.Errorf("3 桁区切り = %s", got)
	}
	// scope が空・0 件。複数の地区の 0 件は、丁目や区の全体の話に読めないよう、数えた範囲を言う
	if got := Render(CountResult{Total: 0}); got != "新しく建ったか、建て替わった可能性がある建物の候補はありません。解析したのは、各約 100 m 四方の区画だけです。" {
		t.Errorf("scope が空 = %s", got)
	}
}

func TestRenderPanelCount(t *testing.T) {
	const (
		doubt  = "見まちがいや見落としがありえます（検出の正しさは測っていません）。"
		missed = "見落としがありえるので、パネルが無いとは言い切れません（検出の正しさは測っていません）。"
	)
	all, one := FilterInfo{Scope: "全地区"}, FilterInfo{AreaID: a1, Scope: "合成町"}
	ward := FilterInfo{AreaIDs: []string{a1, a2}, Scope: "中央区"}
	for _, c := range []struct {
		name string
		in   PanelCountResult
		want string
	}{
		{"全地区・境の 1 棟つき", PanelCountResult{Total: 8, AreasSearched: 12, AreasWith: 6, SplitBuildings: 1, Filter: all},
			"モデルが 2024 年の写真から太陽光パネルを見つけた建物は 8 棟です。解析した 12 区画（各約 100 m 四方）のうち、6 区画で見つけました。区画の境で切れた 1 棟は、両方の区画で数えています。" + doubt},
		{"全地区・境で切れた建物なし", PanelCountResult{Total: 1234, AreasSearched: 12, AreasWith: 6, Filter: all},
			"モデルが 2024 年の写真から太陽光パネルを見つけた建物は 1,234 棟です。解析した 12 区画（各約 100 m 四方）のうち、6 区画で見つけました。" + doubt},
		{"市町村・全部の区画で見つけた", PanelCountResult{Total: 3, AreasSearched: 2, AreasWith: 2, SplitBuildings: 1, Filter: ward},
			"中央区で、モデルが 2024 年の写真から太陽光パネルを見つけた建物は 3 棟です。解析した 2 区画（各約 100 m 四方）のすべてで見つけました。区画の境で切れた 1 棟は、両方の区画で数えています。" + doubt},
		{"1 地区", PanelCountResult{Total: 2, AreasSearched: 1, AreasWith: 1, Filter: one},
			"合成町で、モデルが 2024 年の写真から太陽光パネルを見つけた建物は 2 棟です。対象は、約 100 m 四方の区画です。" + doubt},
		{"1 地区・0 棟", PanelCountResult{AreasSearched: 1, Filter: one},
			"合成町で、モデルが 2024 年の写真から太陽光パネルを見つけた建物は 0 棟です。対象は、約 100 m 四方の区画です。" + missed},
		{"2 地区以上・0 棟", PanelCountResult{AreasSearched: 2, Filter: ward},
			"中央区で、モデルが 2024 年の写真から太陽光パネルを見つけた建物は 0 棟です。解析したのは 2 区画（各約 100 m 四方）です。" + missed},
	} {
		c.in.PhotoYear, c.in.TileSideM = 2024, 100
		if got := Render(c.in); got != c.want {
			t.Errorf("%s\n got  %s\n want %s", c.name, got, c.want)
		}
		if alone, ok := renderAlone(c.in); !ok || alone != c.want {
			t.Errorf("%s: 結果 1 件だけの回答の本文 = %q, %v", c.name, alone, ok)
		}
		if bad := findUnsupportedNumbers(c.want, genericOf([]Result{c.in})); len(bad) != 0 {
			t.Errorf("%s: 結果から出せない数字 %v", c.name, bad)
		}
	}
}

// パネルがある候補の件数の本文。もとの件数と並べ、検出の正しさを測っていないことを必ず言う
func TestRenderCountWithPanels(t *testing.T) {
	const (
		all    = "新しく建ったか、建て替わった可能性がある建物の候補"
		found  = "モデルが 2024 年の写真から太陽光パネルを見つけたのは"
		doubt  = "見まちがいや見落としがありえます（検出の正しさは測っていません）。"
		missed = "見落としがありえるので、パネルが無いとは言い切れません（検出の正しさは測っていません）。"
	)
	filter := func(f FilterInfo) FilterInfo { f.WithPanels = true; return f }
	everywhere, one := filter(FilterInfo{Scope: "全地区"}), filter(FilterInfo{AreaID: a1, Scope: "合成町"})
	ward := filter(FilterInfo{AreaIDs: []string{a1, a2}, Scope: "中央区"})
	rank := func(searched, with int) *AreaRanking {
		return &AreaRanking{Searched: searched, WithCandidates: with, Top: []AreaCount{{Name: "甲町", Count: 2}}}
	}
	for _, c := range []struct {
		name          string
		total, before int64
		split         int
		filter        FilterInfo
		ranking       *AreaRanking
		want          string
	}{
		{"全地区・境の 1 棟つき", 6, 33, 1, everywhere, rank(12, 5),
			all + " 33 件のうち、" + found + " 6 件です。解析した 12 区画（各約 100 m 四方）のうち、5 区画にあります。区画の境で切れた 1 棟は、両方の区画で数えています。" + doubt},
		{"境で切れた建物なし・3 桁区切り", 1234, 5678, 0, everywhere, rank(12, 5),
			all + " 5,678 件のうち、" + found + " 1,234 件です。解析した 12 区画（各約 100 m 四方）のうち、5 区画にあります。" + doubt},
		{"全部の区画", 3, 6, 0, ward, rank(2, 2), "中央区で、" + all + " 6 件のうち、" + found + " 3 件です。解析した 2 区画（各約 100 m 四方）のすべてにあります。" + doubt},
		{"1 地区", 2, 3, 0, one, nil, "合成町で、" + all + " 3 件のうち、" + found + " 2 件です。対象は、約 100 m 四方の区画です。" + doubt},
		{"1 地区・0 件", 0, 3, 0, one, nil, "合成町で、" + all + " 3 件のうち、" + found + " 0 件です。対象は、約 100 m 四方の区画です。" + missed},
		{"全地区・0 件", 0, 33, 0, everywhere, nil, all + " 33 件のうち、" + found + " 0 件です。解析したのは、各約 100 m 四方の区画だけです。" + missed},
		{"もとの候補が 0 件・1 地区", 0, 0, 0, one, nil, "合成町で、" + all + "はありません。対象は、約 100 m 四方の区画です。"},
		{"もとの候補が 0 件・全地区", 0, 0, 0, everywhere, nil, all + "はありません。解析したのは、各約 100 m 四方の区画だけです。"},
	} {
		r := CountResult{Type: "count", Total: c.total, BeforePanels: &c.before, SplitBuildings: &c.split, Filter: c.filter, Ranking: c.ranking, TileSideM: tileSideM,
			Provenance: store.CandidateProvenance(store.Run{Kind: "real"})}
		if got := Render(r); got != c.want {
			t.Errorf("%s\n got  %s\n want %s", c.name, got, c.want)
		}
		if alone, ok := renderAlone(r); !ok || alone != c.want {
			t.Errorf("%s: 結果 1 件だけの回答の本文 = %q, %v", c.name, alone, ok)
		}
		if bad := findUnsupportedNumbers(c.want, genericOf([]Result{r})); len(bad) != 0 {
			t.Errorf("%s: 結果から出せない数字 %v", c.name, bad)
		}
	}
	// 分類つき（ツールの結果から）。分類で絞る前の全体（overall）は、本文に書かない
	f := newFakeData()
	got := Render(callTool(t, f, "count_candidates", Args{Cls: "confirmed_new", WithPanels: true}))
	if want := "モデルが 2014 年の写真では見つけていない候補 4 件のうち、" + found + " 1 件です。解析した 3 区画（各約 100 m 四方）のうち、1 区画にあります。" + doubt; got != want {
		t.Errorf("分類つき\n got  %s\n want %s", got, want)
	}
}

func TestRankingText(t *testing.T) {
	area := func(name string, n int64) AreaCount { return AreaCount{Name: name, Count: n} }
	const side = "約 100 m 四方"
	for _, c := range []struct {
		name string
		in   AreaRanking
		want string
	}{
		{"1 位と 2 位", AreaRanking{12, 6, []AreaCount{area("甲町", 6), area("乙町", 4)}}, "解析した 12 区画（各約 100 m 四方）のうち 6 区画にあり、最も多いのは甲町の 6 件、次が乙町の 4 件です。"},
		{"1 位が同数", AreaRanking{12, 5, []AreaCount{area("甲町", 3), area("乙町", 3), area("丙町", 1)}}, "解析した 12 区画（各約 100 m 四方）のうち 5 区画にあり、最も多いのは甲町・乙町の各 3 件、次が丙町の 1 件です。"},
		{"1 位が 4 区画以上は名前を並べない", AreaRanking{12, 6, []AreaCount{area("甲", 2), area("乙", 2), area("丙", 2), area("丁", 2), area("戊", 1)}}, "解析した 12 区画（各約 100 m 四方）のうち 6 区画にあり、最も多い区画は 2 件です。"},
		{"2 位が 4 区画以上は 2 位を言わない", AreaRanking{12, 6, []AreaCount{area("甲町", 3), area("乙", 1), area("丙", 1), area("丁", 1), area("戊", 1)}}, "解析した 12 区画（各約 100 m 四方）のうち 6 区画にあり、最も多いのは甲町の 3 件です。"},
		{"1 区画だけ", AreaRanking{12, 1, []AreaCount{area("甲町", 2)}}, "解析した 12 区画（各約 100 m 四方）のうち、甲町の区画だけにあります。"},
	} {
		if got := rankingText(c.in, side); got != c.want {
			t.Errorf("%s\n got  %s\n want %s", c.name, got, c.want)
		}
	}
}

func TestRankAreas(t *testing.T) {
	area := func(id, name string, total, omit int64) store.Area {
		return store.Area{ID: id, Name: name, Counts: store.AreaCounts{ExistingOmission: omit, Total: total}}
	}
	areas := []store.Area{area("1", "丙町", 1, 0), area("2", "乙町", 4, 4), area("3", "甲町", 4, 1), area("4", "丁町", 2, 0), area("5", "戊町", 0, 0)}
	// 多い順（同数は名前順）で、2 番目に多い件数の地区まで
	if got := jsonOf(t, rankAreas(areas, nil, "")); got != `{"areas_searched":5,"areas_with_candidates":4,"top":[{"name":"乙町","count":4},{"name":"甲町","count":4},{"name":"丁町","count":2}]}` {
		t.Errorf("全地区 = %s", got)
	}
	// 分類を指定すると、その分類の件数で数える。地区の指定があれば、その地区だけ
	if got := jsonOf(t, rankAreas(areas, []string{"2", "3", "5"}, "existing_omission")); got != `{"areas_searched":3,"areas_with_candidates":2,"top":[{"name":"乙町","count":4},{"name":"甲町","count":1}]}` {
		t.Errorf("分類と地区 = %s", got)
	}
	// 対象が 2 地区未満か、1 件も無ければ、順位は無い
	if rankAreas(areas, []string{"2"}, "") != nil || rankAreas(areas, []string{"1", "5"}, "confirmed_new") != nil {
		t.Error("順位が無いはず")
	}
}

func TestRenderTable(t *testing.T) {
	f := newFakeData()
	list := callTool(t, f, "list_candidates", Args{Limit: intp(3)})
	if got, want := Render(list), "全地区の候補を、面積の大きい順に 3 件表示します（該当は全部で 9 件）。候補の ID を使って、その写真を見せて、と聞けます。"; got != want {
		t.Errorf("一覧 = %s", got)
	}
	empty := callTool(t, f, "list_candidates", Args{AreaIDs: []string{a3}, Cls: "uncertain"})
	if got := Render(empty); got != "仮想町には、該当する候補はありません。" {
		t.Errorf("0 件の一覧 = %s", got)
	}
	help := callTool(t, f, "show_help", Args{})
	if got := Render(help); got != "このアプリは、パリ南西の近郊の空中写真から、新築の候補を棟ごとに見つけて答えます。次のように聞けます。" {
		t.Errorf("使い方 = %s", got)
	}
}

func TestRenderCompare(t *testing.T) {
	f := newFakeData()
	if got, want := Render(callTool(t, f, "compare_areas", Args{})), "全地区の地区ごとの件数を比べました。候補の合計が最も多いのは 仮想町 で、3 件です。"; got != want {
		t.Errorf("合計 = %s", got)
	}
	if got, want := Render(callTool(t, f, "compare_areas", Args{Cls: "confirmed_new"})), "全地区の地区ごとの件数を比べました。「2014 年は未検出」が最も多いのは 試験町 で、2 件です。"; got != want {
		t.Errorf("新規出現 = %s", got)
	}
	if got := Render(CompareResult{Filter: FilterInfo{Scope: "東区"}}); got != "東区には、比べる地区がありません。" {
		t.Errorf("地区が無い = %s", got)
	}
	// パネルがある候補だけの比較を、候補の全体の比較のように言わない
	panels := callTool(t, f, "compare_areas", Args{WithPanels: true}).(CompareResult)
	if got, want := Render(panels), "全地区の地区ごとの件数を比べました。パネルがある候補の合計が最も多いのは 合成町 で、1 件です。"; got != want {
		t.Errorf("パネル = %s", got)
	}
	const found = "新しく建ったか、建て替わった可能性がある建物の候補のうち、モデルが 2024 年の写真から太陽光パネルを見つけた物"
	if got, want := renderCompareBrief(panels), found+"が最も多いのは、合成町の 1 件です。見まちがいや見落としがありえます（検出の正しさは測っていません）。"; got != want {
		t.Errorf("パネル（短い本文）= %s", got)
	}
	panels.Items = panels.Items[1:] // どの地区も 0 件
	if got, want := renderCompareBrief(panels), found+"は 0 件です。見落としがありえるので、パネルが無いとは言い切れません（検出の正しさは測っていません）。"; got != want {
		t.Errorf("パネル（短い本文・0 件）= %s", got)
	}
	// 知らない並びのキーは、キーをそのまま書く
	r := CompareResult{Items: []CompareItem{{Name: "甲", Counts: store.AreaCounts{Total: 4}}}, SortKey: "total"}
	if got := Render(r); !strings.Contains(got, "候補の合計が最も多いのは 甲 で、4 件です。") {
		t.Errorf("= %s", got)
	}
}

// 一覧の短い本文: 全部を載せた・一部だけ載せた・0 件・分類の指定（分類の名前は書かない）
func TestRenderListBrief(t *testing.T) {
	for _, c := range []struct {
		r    TableResult
		want string
	}{
		{TableResult{Total: 7, Shown: 7, Filter: &FilterInfo{Scope: "試験町"}}, "試験町で、新しく建ったか、建て替わった可能性がある建物の候補は 7 件です。"},
		{TableResult{Total: 1234, Shown: 10, Filter: &FilterInfo{Scope: "全地区"}}, "新しく建ったか、建て替わった可能性がある建物の候補は 1,234 件です。一覧は、面積の大きい順の 10 件です。"},
		{TableResult{Filter: &FilterInfo{Scope: "仮想町", Cls: "uncertain"}}, "仮想町で、判定できていない候補はありません。"},
		{TableResult{Total: 2, Shown: 2, Filter: &FilterInfo{Cls: "confirmed_new"}}, "モデルが 2014 年の写真では見つけていない候補は 2 件です。"},
		// パネルがある候補だけ
		{TableResult{Total: 2, Shown: 2, Filter: &FilterInfo{Scope: "試験町", WithPanels: true}}, "試験町で、新しく建ったか、建て替わった可能性がある建物の候補のうち、モデルが 2024 年の写真から太陽光パネルを見つけたのは 2 件です。" +
			"見まちがいや見落としがありえます（検出の正しさは測っていません）。"},
		{TableResult{Total: 12, Shown: 10, Filter: &FilterInfo{Scope: "全地区", Cls: "uncertain", WithPanels: true}}, "判定できていない候補のうち、モデルが 2024 年の写真から太陽光パネルを見つけたのは 12 件です。" +
			"一覧は、面積の大きい順の 10 件です。見まちがいや見落としがありえます（検出の正しさは測っていません）。"},
		{TableResult{Filter: &FilterInfo{Scope: "全地区", WithPanels: true}}, "新しく建ったか、建て替わった可能性がある建物の候補のうち、モデルが 2024 年の写真から太陽光パネルを見つけたのは 0 件です。" +
			"見落としがありえるので、パネルが無いとは言い切れません（検出の正しさは測っていません）。"},
	} {
		if got := renderListBrief(c.r); got != c.want {
			t.Errorf("%q（期待 %q）", got, c.want)
		}
	}
}

// 精度の短い本文: 値の有無・再現率の値（0 を含む）・合成データの印
func TestRenderAccuracyBrief(t *testing.T) {
	num := func(v float64) *pyjson.Float { f := pyjson.Float(v); return &f }
	r := AccuracyResult{Metrics: []Metric{{Key: "holdout_object_f1", Value: num(0.16)}, {Key: "new_building_recall"}}}
	r.Provenance.PhotoYears = []int{2014}
	const unmeasured = "新築の再現率（本当の新築のうち候補に出せた割合）は、まだ測っていません。"
	const head = "建物抽出の物体単位 F1 は、評価用の地区で 0.16 です（2014 年の写真で測った値）。"
	if got, want := renderAccuracyBrief(r), head+unmeasured; got != want {
		t.Errorf("%q（期待 %q）", got, want)
	}
	r.Metrics[1].Value = num(0)
	r.Provenance.RunKind = "synthetic"
	want := head + "新築の再現率（本当の新築のうち候補に出せた割合）は 0.00 です。なお、これは合成データ（テスト用）の値です。"
	if got := renderAccuracyBrief(r); got != want {
		t.Errorf("%q（期待 %q）", got, want)
	}
	if got, want := renderAccuracyBrief(AccuracyResult{}), "建物抽出の精度は、まだ測っていません。新築の再現率（本当の新築のうち候補に出せた割合）も、まだ測っていません。"; got != want {
		t.Errorf("%q（期待 %q）", got, want)
	}
}

func TestRenderDetectionImageAndMap(t *testing.T) {
	f := newFakeData()
	got := Render(callTool(t, f, "show_candidate", Args{CandidateID: "c-226249-105759-2"}))
	if want := "候補 c-226249-105759-2 の写真を、2014 年と 2024 年で並べます。合成町・面積 約 302 m²。輪郭は機械が抽出した範囲で、確定ではありません。"; got != want {
		t.Errorf("写真 = %s", got)
	}
	got = Render(callTool(t, f, "focus_map", Args{AreaIDs: []string{a1}}))
	if want := "地図を合わせます: 合成町の候補 3 件を地図で表示。"; got != want {
		t.Errorf("地図 = %s", got)
	}
}

func TestRenderAccuracy(t *testing.T) {
	f := newFakeData()
	got := Render(callTool(t, f, "get_accuracy", Args{}))
	want := "建物抽出の精度を、2014 年の写真で実測しました。評価用の地区での物体単位 F1 は 0.58 です。" +
		"建物の抽出の適合率は 0.62、建物の抽出の再現率は 0.55 です。" +
		"調整用の地区の F1 は 0.60（倍率と閾値を選ぶのに使ったので、参考値）です。" +
		"「新築の再現率」（本当の新築のうち候補に出せた割合）は、まだ測っていません。分類の閾値は未検証の初期値です。" +
		"なお、これは合成データ（テスト用）の値です。"
	if got != want {
		t.Errorf("精度\n got  %s\n want %s", got, want)
	}
	// 「再現率」を修飾なしで書かない（建物の抽出の再現率と新築の再現率を取り違えさせない）
	stripped := strings.NewReplacer("建物の抽出の再現率", "", "新築の再現率", "").Replace(got)
	if strings.Contains(stripped, "再現率") {
		t.Errorf("修飾の無い「再現率」がある: %s", stripped)
	}
	// 値が無い: 「まだ測っていません」と書き、適合率・再現率は書かない。実データ（合成でない）なら、合成データの注記は付かない
	f.metrics = []byte(`{}`)
	f.run.Kind = "real"
	got = Render(callTool(t, f, "get_accuracy", Args{}))
	if !strings.HasPrefix(got, "建物抽出の精度は、まだ測っていません。「新築の再現率」") || strings.Contains(got, "合成データ") || strings.Contains(got, "適合率") {
		t.Errorf("値が無い = %s", got)
	}
	// F1 だけがある: 適合率・再現率は、2 つそろったときだけ書く
	f.metrics = []byte(`{"holdout":{"object":{"f1":0.5,"precision":0.4}}}`)
	got = Render(callTool(t, f, "get_accuracy", Args{}))
	if !strings.Contains(got, "物体単位 F1 は 0.50 です。「新築の再現率」") || strings.Contains(got, "適合率") {
		t.Errorf("F1 だけ = %s", got)
	}
	// 写真の年が分からなければ「…年の写真で」を書かない
	r := AccuracyResult{Metrics: []Metric{{Key: "holdout_object_f1", Value: ptr(pyjson.Float(0.5))}}}
	if got := Render(r); !strings.Contains(got, "建物抽出の精度を、実測しました。") {
		t.Errorf("年が無い = %s", got)
	}
}

func TestRenderRefusalIsTheMessageAndComposeJoinsInOrder(t *testing.T) {
	if got := Render(newRefusal("out_of_scope", "答えられません。", nil)); got != "答えられません。" {
		t.Errorf("断り = %q", got)
	}
	f := newFakeData()
	reg := DefaultRegistry(0)
	var results []Result
	for _, c := range []Call{{Name: "count_candidates", Args: Args{Cls: "confirmed_new"}}, {Name: "list_candidates", Args: Args{Limit: intp(2), Cls: "confirmed_new"}}} {
		r, err := reg.Call(context.Background(), toolCtx(f), c.Name, c.Args)
		if err != nil {
			t.Fatal(err)
		}
		results = append(results, r)
	}
	want := Render(results[0]) + Render(results[1])
	if got := Compose(results); got != want || !strings.HasPrefix(got, "モデルが 2014 年の写真では見つけていない候補は 4 件です") || !strings.HasSuffix(got, "と聞けます。") {
		t.Errorf("Compose = %s", got)
	}
	if got := Compose(nil); got != "" {
		t.Errorf("結果なし = %q", got)
	}
}

// 返答文の数字は、結果の値から出る。どの種類の結果の文も、数字の検査に通る（模擬モデルが安全なテンプレートに落ちない）。
func TestEveryRenderedTextPassesTheNumberGuard(t *testing.T) {
	f := newFakeData()
	for _, c := range []Call{
		{Name: "count_candidates", Args: Args{}}, {Name: "count_candidates", Args: Args{Ward: "中央区", Cls: "uncertain"}},
		{Name: "list_candidates", Args: Args{Limit: intp(4)}}, {Name: "compare_areas", Args: Args{}}, {Name: "compare_areas", Args: Args{Cls: "existing_omission"}},
		{Name: "show_candidate", Args: Args{}}, {Name: "show_candidate", Args: Args{CandidateID: "c-226249-105760-3"}},
		{Name: "focus_map", Args: Args{}}, {Name: "focus_map", Args: Args{AreaIDs: []string{a2}, Cls: "uncertain"}}, {Name: "get_accuracy"}, {Name: "show_help"},
		{Name: "count_panels"}, {Name: "count_panels", Args: Args{Ward: "東区"}}, {Name: "refuse", Args: Args{Topic: "panel_growth"}},
		{Name: "count_candidates", Args: Args{WithPanels: true}}, {Name: "list_candidates", Args: Args{WithPanels: true}}, {Name: "focus_map", Args: Args{WithPanels: true}},
	} {
		r, err := DefaultRegistry(0).Call(context.Background(), toolCtx(f), c.Name, c.Args)
		if err != nil {
			t.Fatal(err)
		}
		text := Render(r)
		if text == "" {
			t.Errorf("%s: 文が空", c.Name)
		}
		if bad := findUnsupportedNumbers(text, genericOf([]Result{r})); len(bad) != 0 {
			t.Errorf("%s %+v: 結果から出せない数字 %v\n%s", c.Name, c.Args, bad, text)
		}
	}
}
