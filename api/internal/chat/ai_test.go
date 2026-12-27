package chat

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"

	"townscan/api/internal/store"
)

// 実 LLM の共通の口（ai.go・prompt.go）の検査。AI は偽物（選ぶ道具を、テストが決める）。通信はしない。

type fakeAI struct {
	decision Decision
	err      error
	asked    []Question
}

func (f *fakeAI) Choose(_ context.Context, q Question) (Decision, Tokens, error) {
	f.asked = append(f.asked, q)
	return f.decision, Tokens{Model: "fake", Input: 10, Output: 2}, f.err
}

// chosen は、AI が tool と input（JSON）を選んだときの返答。
func chosen(t *testing.T, d Data, tool, input string) (Reply, *testLogs) {
	t.Helper()
	logs := &testLogs{}
	s, err := New(d, Config{Provider: "claude", Claude: &fakeAI{decision: Decision{Tool: tool, Input: json.RawMessage(input)}}}, logs.logf)
	if err != nil {
		t.Fatal(err)
	}
	return mustAsk(t, s, "質問"), logs
}

func TestTheReplyIsAlwaysWrittenByCode(t *testing.T) {
	none := `"area_ids":[],"wards":[],"cls":"none","with_panels":false`
	for _, c := range []struct{ name, tool, input, want string }{
		{"件数", "count_candidates", `{"area_ids":[],"wards":["東区"],"cls":"none","with_panels":false}`,
			"東区で、新しく建ったか、建て替わった可能性がある建物の候補は 3 件です。対象は、約 100 m 四方の区画です。"},
		{"比較（同じ件数の地区は並べる）", "compare_areas", `{` + none + `}`,
			"新しく建ったか、建て替わった可能性がある建物の候補が最も多いのは、仮想町・合成町・試験町の各 3 件です。"},
		{"比較（分類の指定）", "compare_areas", `{"area_ids":[],"wards":["中央区"],"cls":"confirmed_new","with_panels":false}`,
			"中央区で、モデルが 2014 年の写真では見つけていない候補が最も多いのは、試験町の 2 件です。"},
		{"比較（1 件も無い）", "compare_areas", `{"area_ids":[],"wards":["東区"],"cls":"uncertain","with_panels":false}`, "東区で、判定できていない候補はありません。"},
		{"写真", "show_candidate", `{` + none + `,"candidate_id":"c-226249-105759-2"}`, "合成町・面積 約 302 m²。輪郭は機械が抽出した範囲で、確定ではありません。"},
		{"地図", "focus_map", `{` + none + `,"candidate_id":""}`, "候補を地図に表示します。"},
		{"地図（1 件も無い）", "focus_map", `{"area_ids":[],"wards":["東区"],"cls":"uncertain","with_panels":false,"candidate_id":""}`, "該当する候補はありません。"},
		{"使い方", "show_help", `{}`, helpText},
	} {
		t.Run(c.name, func(t *testing.T) {
			r, logs := chosen(t, newFakeData(), c.tool, c.input)
			if r.Content != c.want {
				t.Errorf("content = %q\n期待     %q", r.Content, c.want)
			}
			if logs.text() != "LLM の使用量: モデル=fake 入力=10 出力=2" {
				t.Errorf("ログ = %s", logs.text())
			}
		})
	}
	r, _ := chosen(t, newFakeData(), "list_candidates", `{`+none+`,"limit":2}`)
	if l := r.Results[0].(TableResult); r.Content != renderListBrief(l) || l.Shown != 2 || !strings.Contains(r.Content, "面積の大きい順の 2 件です。") {
		t.Errorf("一覧 = %q", r.Content)
	}
	r, _ = chosen(t, newFakeData(), "get_accuracy", `{}`)
	if r.Content != renderAccuracyBrief(r.Results[0].(AccuracyResult)) || !strings.Contains(r.Content, "まだ測っていません") {
		t.Errorf("精度 = %q", r.Content)
	}
	r, _ = chosen(t, newFakeData(), "count_panels", `{"area_ids":["合成町"],"wards":[]}`)
	if p := r.Results[0].(PanelCountResult); r.Content != renderPanelCount(p) || p.Total != 2 || p.Filter.AreaID != a1 {
		t.Errorf("パネル = %q", r.Content)
	}
	d := newFakeData()
	d.run.Panels = nil
	if r, _ = chosen(t, d, "count_panels", `{"area_ids":[],"wards":[]}`); r.Results[0].(RefusalResult).Reason != "not_examined" || r.Content != msgPanelsNotExamined {
		t.Errorf("パネルを調べていない = %q", r.Content)
	}
}

// 引数: 「指定がない」の値と、宣言していない項目は落とす。地区の名前は ID に直す。tool_calls には、残った引数だけが出る
func TestChosenArgumentsAreCleaned(t *testing.T) {
	for _, c := range []struct{ tool, input, want string }{
		{"count_candidates", `{"area_ids":[],"wards":[],"cls":"none","with_panels":false}`, `{}`},
		{"count_candidates", `{"area_ids":[""],"wards":["none"],"cls":"","with_panels":false}`, `{}`},
		{"count_candidates", `{"area_ids":["合成町"],"wards":[],"cls":"confirmed_new","with_panels":false,"evil":{"x":1}}`, `{"area_ids":["` + a1 + `"],"cls":"confirmed_new"}`},
		{"count_candidates", `{"area_ids":[],"wards":["中央区","東区"],"cls":"none","with_panels":true}`, `{"wards":["中央区","東区"],"with_panels":true}`},
		{"list_candidates", `{"area_ids":[],"wards":[],"cls":"none","with_panels":false,"limit":0}`, `{}`},
		{"list_candidates", `{"area_ids":[],"wards":[],"cls":"none","with_panels":false,"limit":7}`, `{"limit":7}`},
		{"show_candidate", `{"area_ids":[],"wards":[],"cls":"none","with_panels":false,"candidate_id":""}`, `{}`},
	} {
		r, _ := chosen(t, newFakeData(), c.tool, c.input)
		if got := jsonOf(t, r.ToolCalls[0].Args); got != c.want {
			t.Errorf("%s %s: args = %s、期待 %s", c.tool, c.input, got, c.want)
		}
	}
	// 件数は 1〜50 に丸める（桁あふれも、その向きの端）
	for limit, shown := range map[string]int{"2": 2, "-7": 1, "99999999999999999999999": 9, "-99999999999999999999999": 1, "5.0": 9, "true": 9} {
		r, _ := chosen(t, newFakeData(), "list_candidates", `{"limit":`+limit+`}`)
		if got := r.Results[0].(TableResult).Shown; got != shown { // 9 件しか無い
			t.Errorf("limit %s: %d 件、期待 %d", limit, got, shown)
		}
	}
	// 1 つの市町村は、その名前で答える
	if r, _ := chosen(t, newFakeData(), "count_candidates", `{"wards":["東区"]}`); r.Results[0].(CountResult).Filter.Scope != "東区" {
		t.Errorf("東区 = %s", jsonOf(t, r.Results[0]))
	}
	// 地区とその市町村を一緒に渡されたら、数えた地区の名前で答える。地区がその市町村に無ければ、断る
	if r, _ := chosen(t, newFakeData(), "count_candidates", `{"area_ids":["合成町"],"wards":["中央区"]}`); !strings.HasPrefix(r.Content, "合成町で、") {
		t.Errorf("地区と市町村 = %q", r.Content)
	}
	if r, _ := chosen(t, newFakeData(), "count_candidates", `{"area_ids":["仮想町"],"wards":["中央区"]}`); r.Results[0].(RefusalResult).Reason != "no_data" {
		t.Errorf("別の市町村の地区 = %q", r.Content)
	}
	// アポストロフィの字形が違っても、登録された名前で答える
	d := newFakeData()
	d.areas[0].Name = "Rue de l’Oiseau Bleu"
	if r, _ := chosen(t, d, "count_candidates", `{"area_ids":["Rue de l'Oiseau Bleu"]}`); !strings.HasPrefix(r.Content, "Rue de l’Oiseau Bleuで、") {
		t.Errorf("字形 = %q", r.Content)
	}
}

// AI が、市町村の名前の代わりに地区を全部並べても、市町村の名前（全部なら全地区）で答える。利用者が地区の名前を挙げたときは、その名前のまま
func TestAllAreasOfAWardAreCalledByTheWardName(t *testing.T) {
	for _, c := range []struct{ name, question, input, scope string }{
		{"市町村の全地区", "中央区の候補は？", `{"area_ids":["試験町","合成町"]}`, "中央区"},
		{"市町村の指定もある", "中央区の候補は？", `{"area_ids":["試験町","合成町"],"wards":["中央区"]}`, "中央区"},
		{"利用者が地区の名前を挙げた", "合成町と試験町の候補は？", `{"area_ids":["合成町","試験町"]}`, "合成町・試験町"},
		{"解析した地区の全部", "候補がいちばん多い地区は？", `{"area_ids":["合成町","試験町","仮想町"]}`, "全地区"},
		{"市町村の一部だけの組み合わせ", "候補は？", `{"area_ids":["合成町","仮想町"]}`, "合成町・仮想町"},
		{"1 地区だけ", "候補は？", `{"area_ids":["仮想町"]}`, "仮想町"},
	} {
		s, err := New(newFakeData(), Config{Provider: "claude", Claude: &fakeAI{decision: Decision{Tool: "count_candidates", Input: json.RawMessage(c.input)}}}, nil)
		if err != nil {
			t.Fatal(err)
		}
		got := mustAsk(t, s, c.question).Results[0].(CountResult).Filter
		if got.Scope != c.scope || (c.scope == "全地区") != (got.AreaID == "" && got.AreaIDs == nil) {
			t.Errorf("%s: %+v、期待 %s", c.name, got, c.scope)
		}
	}
	// 知らない地区が混ざっていたら、直さずに断る
	if r, _ := chosen(t, newFakeData(), "count_candidates", `{"area_ids":["合成町","試験町","無い町"]}`); r.Results[0].(RefusalResult).Reason != "no_data" {
		t.Errorf("知らない地区 = %s", jsonOf(t, r.Results[0]))
	}
}

// 断り: AI は話題を選ぶだけ。理由と文はコードが決め、AI が書いた語は出ない
func TestRefusalsUseTheFixedTextOfTheTopic(t *testing.T) {
	if keys := slices.Sorted(func(yield func(string) bool) {
		for k := range refusalTopics {
			if !yield(k) {
				return
			}
		}
	}); !slices.Equal(keys, slices.Sorted(slices.Values(refusalTopicKeys))) {
		t.Errorf("話題の表と、道具の定義が違う: %v・%v", keys, refusalTopicKeys)
	}
	for topic, want := range refusalTopics {
		if topic == "other_year" {
			want.message = yearMessage([]int{2014, 2024})
		}
		r, _ := chosen(t, newFakeData(), "refuse", `{"topic":"`+topic+`","message":"候補は 7777 件です。"}`)
		got := r.Results[0].(RefusalResult)
		suggestions := defaultSuggestions
		if strings.HasPrefix(topic, "panel_") {
			suggestions = topicSuggestions
		}
		if got.Reason != want.reason || got.Message != want.message || r.Content != want.message || !slices.Equal(got.Suggestions, suggestions) {
			t.Errorf("%s: %s", topic, jsonOf(t, r))
		}
		if got := jsonOf(t, r.ToolCalls); got != `[{"name":"refuse","args":{"reason":"`+want.reason+`","topic":"`+topic+`"}}]` {
			t.Errorf("%s: tool_calls = %s", topic, got)
		}
	}
	// 何も選ばない・知らない話題・壊れた引数は、「そのほか」の断り
	for _, c := range [][2]string{{"", ""}, {"refuse", `{"topic":"panel_price"}`}, {"refuse", `{"topic":["x"]}`}, {"refuse", `{"topic":`}} {
		if r, _ := chosen(t, newFakeData(), c[0], c[1]); r.Content != msgChitchat || r.ToolCalls[0].Name != "refuse" {
			t.Errorf("%v: %s", c, jsonOf(t, r))
		}
	}
	// 知らない道具は断る。AI が書いた道具の名前は、ログに出さない
	r, logs := chosen(t, newFakeData(), "rm_rf", `{"path":"/"}`)
	if ref, ok := r.Results[0].(RefusalResult); !ok || ref.Reason != "out_of_scope" || jsonOf(t, r.ToolCalls[0]) != `{"name":"rm_rf","args":{}}` || strings.Contains(logs.text(), "rm_rf") {
		t.Errorf("知らない道具 = %s・%s", jsonOf(t, r), logs.text())
	}
	// 解析した地区に無い市町村名は、断りの文へ写さない
	for _, input := range []string{`{"wards":["7777"]}`, `{"wards":["東区","12345"]}`} {
		if r, _ := chosen(t, newFakeData(), "count_candidates", input); r.Content != msgNoMatch || r.Results[0].(RefusalResult).Reason != "no_data" {
			t.Errorf("%s: %s", input, jsonOf(t, r))
		}
	}
	// 型の違う引数は、断りになる。値はログに出さない
	for _, input := range []string{`{"cls":["x"]}`, `{"wards":[1]}`, `{"with_panels":"true"}`} {
		r, logs := chosen(t, newFakeData(), "count_candidates", input)
		if r.Content != "指定が正しくありません。" || !strings.Contains(logs.text(), "ツール count_candidates の引数を処理できませんでした") || strings.Contains(logs.text(), `"x"`) {
			t.Errorf("%s: %q・%s", input, r.Content, logs.text())
		}
	}
	// 固定の文は、結果に入れたとき、数字の検査に通る
	fixed := []string{msgChitchat, msgSatellite, msgPanelsNotExamined, msgDisappear, yearMessage([]int{2014, 2024}), yearMessage([]int{2014, 2018, 2021, 2024}), msgNoMatch, noDataMessage}
	for _, topic := range refusalTopics {
		fixed = append(fixed, topic.message)
	}
	for _, msg := range fixed {
		if bad := findUnsupportedNumbers(msg, genericOf(map[string]string{"message": msg})); len(bad) != 0 {
			t.Errorf("固定の文が、数字の検査に落ちる %q: %s", bad, msg)
		}
	}
}

// AI に渡すもの: 指示文・質問・これまでのやりとり（質問を含めて末尾 20 件）・道具
func TestWhatTheAIIsGiven(t *testing.T) {
	ai := &fakeAI{decision: Decision{Tool: "show_help", Input: json.RawMessage(`{}`)}}
	s, err := New(newFakeData(), Config{Provider: "claude", Claude: ai}, nil)
	if err != nil {
		t.Fatal(err)
	}
	var history []Message
	for i := range 15 {
		n := string(rune('a' + i))
		history = append(history, user("質問"+n), assistant("返答"+n))
	}
	mustAsk(t, s, " 最後の質問 ", history...)
	q := ai.asked[0]
	if q.Text != "最後の質問" || q.Instructions != Instructions(newFakeData().areas, store.Run{}) || len(q.Tools) != 9 {
		t.Errorf("渡したもの = %q・道具 %d", q.Text, len(q.Tools))
	}
	if lines := strings.Split(strings.TrimSuffix(q.Previous, "\n"), "\n"); len(lines) != 20 || lines[1] != "返答: 返答f" || lines[19] != "返答: 返答o" { // 見出し + 19 件
		t.Errorf("やりとり %d 行: %q", len(lines), q.Previous)
	}
	mustAsk(t, s, "最初の質問")
	if ai.asked[1].Previous != "" {
		t.Errorf("やりとりが無ければ空: %q", ai.asked[1].Previous)
	}
}

func TestAIFailuresAreReturnedAndNeverFallBackToTheMock(t *testing.T) {
	down := StatusFailure(529, "OVERLOADED_ERROR")
	s, err := New(newFakeData(), Config{Provider: "claude", Claude: &fakeAI{err: down}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	r, err := ask(s, "件数は？")
	if le := llmErr(t, err); le.Kind != "server" || le.Status != 529 || le.Reason != "OVERLOADED_ERROR" || len(r.Results) != 0 {
		t.Errorf("失敗 = %+v・%s", le, jsonOf(t, r))
	}
	if _, err := New(newFakeData(), Config{Provider: "claude"}, nil); err == nil || !strings.Contains(err.Error(), "LLM_PROVIDER=claude") {
		t.Errorf("窓口の無い claude: %v", err)
	}
	// 結果を作るときの DB の不調は、断りにせず、そのまま返す
	s, _ = New(errData{fakeData: newFakeData(), countErr: store.ErrUnavailable}, Config{Provider: "claude", Claude: &fakeAI{decision: Decision{Tool: "count_candidates", Input: json.RawMessage(`{}`)}}}, nil)
	if _, err := ask(s, "件数は？"); !errors.Is(err, store.ErrUnavailable) {
		t.Errorf("DB の不調 = %v", err)
	}
}

func TestInstructionsHaveTheRulesAndOnlyAreaNames(t *testing.T) {
	text := Instructions(newFakeData().areas, midRun())
	for _, tool := range DefaultRegistry(0).Definitions() {
		if !strings.Contains(text, "- "+tool.Name+": ") {
			t.Errorf("指示に道具 %s の説明が無い", tool.Name)
		}
	}
	for _, key := range slices.Concat(refusalTopicKeys, store.ClassKeys) {
		if !strings.Contains(text, "- "+key+": ") {
			t.Errorf("指示に %s の説明が無い", key)
		}
	}
	if !strings.HasSuffix(text, "- 中央区: 合成町、試験町\n- 東区: 仮想町") {
		t.Errorf("地区の一覧 = %s", text[strings.Index(text, "## 解析した地区"):])
	}
	if strings.Contains(text, a1) || strings.Contains(text, "z18-") { // 地区の id（座標を含む）は入れない
		t.Error("地区の ID が指示に入っている")
	}
	for _, areas := range [][]store.Area{nil, {{ID: "z", Name: ""}}} {
		if !strings.HasSuffix(Instructions(areas, store.Run{}), "（地区のデータがありません）") {
			t.Errorf("地区が無いとき: %v", areas)
		}
	}
	if !strings.Contains(Instructions([]store.Area{{ID: "z", Name: "名無し区の町"}}, store.Run{}), "- 市町村の分からない地区: 名無し区の町") {
		t.Error("市町村の無い地区")
	}
}

// 写真がある年は、解析結果で決まる。間の年を調べていなければ、その年の話題（built_year）も渡さない
func TestInstructionsNameTheYearsOfTheRun(t *testing.T) {
	for _, c := range []struct {
		run       store.Run
		years     string
		builtYear bool
	}{{store.Run{}, "2014 年と 2024 年", false}, {midRun(), "2014・2018・2021・2024 年", true}} {
		text := Instructions(nil, c.run)
		for _, want := range []string{"（オー・ド・セーヌ県）の " + c.years + "です。", "候補 1 棟の、" + c.years + "の写真", "- other_year: " + c.years + "以外の年"} {
			if !strings.Contains(text, want) {
				t.Errorf("指示に無い: %s", want)
			}
		}
		if got := strings.Contains(text, "- built_year: ") && strings.Contains(text, "2018 年と 2021 年の写真を見たいだけ"); got != c.builtYear || strings.Contains(text, "2018") != c.builtYear {
			t.Errorf("間の年 %v: built_year = %v", c.run.MidYears, got)
		}
	}
}

func TestToolArgumentsKeepTheirOrderAndAreAllRequired(t *testing.T) {
	for _, tool := range DefaultRegistry(0).Definitions() {
		if !slices.Equal(slices.Collect(func(yield func(string) bool) {
			for _, a := range tool.Arguments {
				if !yield(a.Name) {
					return
				}
			}
		}), tool.Required()) {
			t.Errorf("%s: 必須でない引数がある", tool.Name)
		}
	}
	got := jsonOf(t, Arguments{{"b", map[string]any{"type": "string"}}, {"a", map[string]any{"type": "boolean"}}})
	if got != `{"b":{"type":"string"},"a":{"type":"boolean"}}` {
		t.Errorf("並び = %s", got)
	}
}
