package chat

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"

	"townscan/api/internal/pyjson"
	"townscan/api/internal/store"
)

// チャットのツール: 登録表（Registry）と、組み込みのツール。backend/app/chat/tools.py と同じ。
//
// ツールは「名前・説明・引数の定義・ハンドラー」を持つ。後から衛星の道具を足すときは、Registry.Register を 1 回呼ぶだけ
// （模擬モデルの規則と、結果の文章化 Render を足す）。
// 数字・件数・座標は、ここ（DB の結果）からだけ出る。LLM に書かせない。SQL は、store のパラメーターつきの問い合わせだけを使う。

const (
	// 一覧の件数の上限（文から読んだ件数も、この上限に丸める）
	maxListLimit = 50
	// 地図に渡す候補 ID の上限（応答の大きさの保険。超えたら、件数は実数のまま「上位 N 件」と明示する）
	defaultMaxFocusIDs = 5000
)

// Data は、ツールが DB に求めること。*store.Store が満たす。テストは偽の実装を差し込む。
type Data interface {
	CurrentRun(ctx context.Context) (*store.Run, error)
	ListAreas(ctx context.Context, runID string) ([]store.Area, error)
	CountByClass(ctx context.Context, runID string, f store.Filter) (store.ClassCounts, error)
	ListCandidates(ctx context.Context, runID string, f store.Filter, sort store.Sort, limit, offset int) (int64, []store.Summary, error)
	GetCandidate(ctx context.Context, runID, candidateID string) (*store.Candidate, error)
	CandidateIDs(ctx context.Context, runID string, f store.Filter, limit int) ([]string, error)
	AreaUnionBBox(ctx context.Context, runID string, areaIDs []string) (*[4]pyjson.Float, error)
	GetMetrics(ctx context.Context, runID string) (json.RawMessage, error)
	CountPanels(ctx context.Context, runID string, areaIDs []string) ([]store.PanelCount, error)
}

var _ Data = (*store.Store)(nil)

// ToolError は、ツールが続けられないとき（引数が不正・該当が無い）。断りの結果にして返す。DB のエラーなどは、これにしない。
type ToolError struct {
	Reason      string
	Message     string
	Suggestions []string // nil なら、既定の聞き方の例
}

func (e *ToolError) Error() string { return e.Reason + ": " + e.Message }

func toolErr(reason, message string) *ToolError { return &ToolError{Reason: reason, Message: message} }

// ToolContext は、ツールが 1 回の要求の間に使うもの。
type ToolContext struct {
	Data  Data
	Run   store.Run
	Areas []store.Area // store.ListAreas の結果（この要求の間だけ使う）
}

func (tc *ToolContext) areaByID(id string) *store.Area {
	for i := range tc.Areas {
		if tc.Areas[i].ID == id {
			return &tc.Areas[i]
		}
	}
	return nil
}

// Handler は、ツールの本体。Result を返すか、ToolError（断りになる）か、そのほかのエラー（DB の不調など。応答は 5xx）を返す。
type Handler func(ctx context.Context, tc *ToolContext, args Args) (Result, error)

// Tool は、登録するツール。Arguments は、AI に渡す引数の定義（書いた順に送る。全部必須）。
type Tool struct {
	Name        string
	Description string
	Arguments   Arguments
	Handler     Handler
}

// Registry は、ツールの登録表。
type Registry struct {
	tools map[string]Tool
	order []string
}

// NewRegistry は、空の登録表。
func NewRegistry() *Registry { return &Registry{tools: map[string]Tool{}} }

// Register は、ツールを足す。同じ名前を 2 度足すとエラー。
func (r *Registry) Register(t Tool) error {
	if _, dup := r.tools[t.Name]; dup {
		return fmt.Errorf("ツール %q は既に登録されています", t.Name)
	}
	r.tools[t.Name] = t
	r.order = append(r.order, t.Name)
	return nil
}

// Names は、登録した順のツール名。
func (r *Registry) Names() []string { return append([]string(nil), r.order...) }

// Get は、名前のツール。無ければ ok=false。
func (r *Registry) Get(name string) (Tool, bool) {
	t, ok := r.tools[name]
	return t, ok
}

// Definitions は、AI に渡す道具の定義（登録した順）。Claude と Gemini で同じものを使う。
func (r *Registry) Definitions() []ToolDefinition {
	out := make([]ToolDefinition, len(r.order))
	for i, n := range r.order {
		t := r.tools[n]
		out[i] = ToolDefinition{Name: t.Name, Description: t.Description, Arguments: t.Arguments}
	}
	return out
}

// Call は、ツールを呼ぶ。知らないツール・ToolError は、断りの結果にする。そのほかのエラーは、そのまま返す。
func (r *Registry) Call(ctx context.Context, tc *ToolContext, name string, args Args) (Result, error) {
	t, ok := r.tools[name]
	if !ok {
		return newRefusal("out_of_scope", "その操作はできません。", nil), nil
	}
	res, err := t.Handler(ctx, tc, args)
	var te *ToolError
	if errors.As(err, &te) {
		return newRefusal(te.Reason, te.Message, te.Suggestions), nil
	}
	return res, err
}

func showHelp(_ context.Context, tc *ToolContext, _ Args) (Result, error) {
	examples := []HelpRow{
		{"候補は何件ありますか？", "件数と候補の写真"},
		{"地区ごとに候補数を比べてください", "地区の比較"},
		{"面積の大きい候補を一覧で見せてください", "候補の一覧（表）"},
		{"いちばん大きい候補の写真を見せてください", yearsText(tc.Run.PhotoYears()) + "の写真の見比べ"},
		{"その地図での位置は？", "地図で場所を示す"},
		{"太陽光パネルのある建物は何棟？", "モデルがパネルを見つけた建物の数と写真"},
		{"候補のうち太陽光パネルがある物は何件？", "パネルがある候補の件数と写真"},
		{"このアプリの精度は？", "実測した精度の数字"},
	}
	return TableResult{
		Type: "table", Title: "このアプリでできること（聞き方の例）",
		Columns: []Column{{"example", "聞き方の例"}, {"result", "返ってくるもの"}},
		Rows:    examples, Total: int64(len(examples)), Shown: len(examples),
		Provenance: store.CandidateProvenanceWithNote(tc.Run, "結果はすべて、写真から機械が見つけた候補です。"),
	}, nil
}

// refuseTool は、範囲外の質問を断る。topic があれば、理由・文・聞き方の例はコードが決める。reason が表に無ければ out_of_scope にする。
func refuseTool(_ context.Context, tc *ToolContext, args Args) (Result, error) {
	if t, ok := refusalTopics[args.Topic]; ok {
		var suggestions []string // nil なら、既定の聞き方の例
		if strings.HasPrefix(args.Topic, "panel_") {
			suggestions = topicSuggestions
		}
		message := t.message
		if args.Topic == "other_year" {
			message = yearMessage(tc.Run.PhotoYears())
		}
		return newRefusal(t.reason, message, suggestions), nil
	}
	reason := args.Reason
	if !slices.Contains(refusalReasons, reason) {
		reason = "out_of_scope"
	}
	message := args.Message
	if message == "" {
		message = "その質問には答えられません。"
	}
	return newRefusal(reason, message, args.Suggestions), nil
}

// ---- 登録 ----

// 引数の定義。全部必須で、「指定がない」は決まった値で書かせる（Unspecified の説明）。
func argument(name, kind, description string) Argument {
	return Argument{Name: name, Schema: map[string]any{"type": kind, "description": description}}
}

func namesArgument(name, description string) Argument {
	a := argument(name, "array", description)
	a.Schema["items"] = map[string]any{"type": "string"}
	return a
}

func enumArgument(name, description string, values ...string) Argument {
	a := argument(name, "string", description)
	a.Schema["enum"] = values
	return a
}

// DefaultRegistry は、組み込みのツールを登録した表。maxFocusIDs は、地図に渡す候補 ID の上限（0 以下なら既定の 5000）。
func DefaultRegistry(maxFocusIDs int) *Registry {
	if maxFocusIDs <= 0 {
		maxFocusIDs = defaultMaxFocusIDs
	}
	r := NewRegistry()
	must := func(t Tool) {
		if err := r.Register(t); err != nil {
			panic(err) // 組み込みの名前の重複は、書き間違い
		}
	}
	area := Arguments{
		namesArgument("area_ids", "地区の名前（指示の一覧にある名前）。指定がなければ空の配列"),
		namesArgument("wards", "市町村の名前（指示の一覧にある名前）。指定がなければ空の配列"),
	}
	candidates := append(slices.Clone(area),
		enumArgument("cls", "分類。指定がなければ none", append(slices.Clone(store.ClassKeys), Unspecified)...),
		argument("with_panels", "boolean", "モデルが太陽光パネルを見つけた候補だけにするなら true。パネルを聞かれていなければ false"))
	with := func(extra ...Argument) Arguments { return append(slices.Clone(candidates), extra...) }
	id := argument("candidate_id", "string", "候補の ID。利用者が書いたときと、続きの質問が前の返答の 1 棟を指すときだけ。なければ空文字")
	must(Tool{"count_candidates", "候補の件数を返す", with(), countCandidates})
	must(Tool{"list_candidates", "候補を面積の大きい順に表で返す",
		with(argument("limit", "integer", fmt.Sprintf("件数（1〜%d）。言われていなければ 0", maxListLimit))), listCandidates})
	must(Tool{"compare_areas", "地区ごとの候補数を比べる", with(), compareAreas})
	must(Tool{"show_candidate", "候補 1 棟の、年ごとの写真（輪郭つき）を返す。candidate_id が空文字なら、条件に合う最大の候補", with(id), showCandidate})
	must(Tool{"get_accuracy", "実測した建物抽出の精度を返す", nil, getAccuracy})
	must(Tool{"focus_map", "地図を地区・候補に合わせる", with(id), focusMap(maxFocusIDs)})
	must(Tool{"count_panels", "2024 年の写真でモデルが太陽光パネルを見つけた建物の数と、その区画の写真を返す（候補でない建物も数える）", slices.Clone(area), countPanels})
	must(Tool{"show_help", "このアプリでできることと、聞き方の例を返す", nil, showHelp})
	must(Tool{"refuse", "答えられない質問を断る", Arguments{enumArgument("topic", "断る理由の種類", refusalTopicKeys...)}, refuseTool})
	return r
}
