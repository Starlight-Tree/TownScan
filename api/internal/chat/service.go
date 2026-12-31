// Package chat は、チャット 1 往復: messages → ツール呼び出し → 結果 → 返答文 → 数字の検査 → 返答（backend/app/chat/ に相当）。
//
// 構成（役割ごとに分けてある）:
//   - router.go・rules.go・years.go・normalize.go・pycompat.go: 模擬モデル（質問の文から、呼ぶツールを決める規則）
//   - tools.go（登録表）・target.go（対象の決め方）・tool_candidates.go・tool_accuracy.go・results.go: ツール（DB の結果を、仕様 §4.5 の結果の型にする）
//   - text.go: 結果から返答文を作る文面
//   - guard.go: 返答文の数字の検査（数字は結果の値だけから出る）
//   - ai.go・prompt.go: 実 LLM の共通の口（道具を 1 つ選ばせて実行する）と、指示文
//   - llm_args.go・llm_error.go: どちらの AI でも使う、引数の整え方と、失敗の種類・HTTP クライアント
//   - claude/: Claude API の窓口。gemini.go・gemini_model.go: Gemini API の窓口（手元だけ）
//   - service.go（このファイル）: 1 往復
//
// 実 LLM は、使う道具を 1 つ選ぶだけ。結果は Registry が DB から作り、返答の文はコードが作る。LLM が書いた文は返さない（ADR 0022）。
// 範囲外の質問は断る。鍵が無いのに実 LLM が選ばれたら、模擬に黙って落とさず、起動時に明確なエラーにする。
package chat

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync/atomic"
	"time"

	"townscan/api/internal/store"
)

// ContextMessages は、文脈に使う messages の数（末尾から）。会話の全履歴を送ってくる client でも受け付ける（上限は handlers 側の 500 件）。
const ContextMessages = 20

// Reply は、応答の message（role は常に assistant）。
type Reply struct {
	Role      string   `json:"role"`
	Content   string   `json:"content"`
	Results   []Result `json:"results"`
	ToolCalls []Call   `json:"tool_calls"`
	// RunCreatedAt は、この回答を作ったときに読んだ run の created_at（run が無かったら nil）。応答には出さない（json:"-"）。
	// 会話の履歴が、回答と一緒に保存する（開き直したとき、いまの解析結果に基づくかを見分ける。仕様 §2.3.2）。
	RunCreatedAt *time.Time `json:"-"`
}

// Service は、チャットの 1 往復を行う。
type Service struct {
	data     Data
	registry *Registry
	ai       AI                    // nil なら、模擬モデル
	compose  func([]Result) string // 結果から返答文を作る（既定は Compose。テストが、数字の検査に落ちる文を差し込むために持つ）
	logf     func(format string, args ...any)
	replaced atomic.Int64 // 返答文を、安全なテンプレートに差し替えた回数（このプロセスの通算。回数だけ数える。本文は残さない）
}

// Config は、チャットの設定。
type Config struct {
	// Provider は、使う LLM。"mock"（模擬モデル）・"claude"・"gemini"。
	Provider string
	// Claude は、Provider が "claude" のときだけ使う（claude.New で作る）。
	Claude AI
	// Gemini は、Provider が "gemini" のときだけ使う（キーなどは、mock のときは読まれもしない）。
	Gemini GeminiConfig
}

// New は、チャットのサービス。未対応の provider と、キーの無い gemini は、エラー（黙って模擬モデルには落とさない）。エラーの文に、キーは入れない。
func New(data Data, cfg Config, logf func(format string, args ...any)) (*Service, error) {
	if logf == nil {
		logf = func(string, ...any) {}
	}
	s := &Service{data: data, registry: DefaultRegistry(0), compose: Compose, logf: logf}
	switch cfg.Provider {
	case "mock":
	case "gemini":
		c, err := newGeminiClient(cfg.Gemini, logf)
		if err != nil {
			return nil, err
		}
		s.ai = c
	case "claude":
		if cfg.Claude == nil {
			return nil, errors.New("LLM_PROVIDER=claude には、Claude の窓口が要ります（黙って模擬モデルには切り替えません）")
		}
		s.ai = cfg.Claude
	default:
		return nil, fmt.Errorf("LLM_PROVIDER=%s は未対応です。使えるのは claude・gemini・mock です", cfg.Provider)
	}
	return s, nil
}

// Answer は、会話（最後が利用者の質問）に答える。DB に届かないなどは、エラー（handlers が 503・500 にする）。
// 実 LLM が使えないときは *LLMError（handlers が 502 にする。模擬には切り替えない）。
func (s *Service) Answer(ctx context.Context, messages []Message) (Reply, error) {
	if len(messages) > ContextMessages {
		messages = messages[len(messages)-ContextMessages:]
	}
	run, err := s.data.CurrentRun(ctx)
	if err != nil {
		return Reply{}, err
	}
	var calls []Call
	var results []Result
	var content string
	var areas []store.Area
	if run == nil {
		results = []Result{newRefusal("no_data", noDataMessage, []string{})}
		calls = []Call{{Name: "refuse", Args: Args{Reason: "no_data"}}}
		content = noDataMessage
	} else {
		var err error
		areas, err = s.data.ListAreas(ctx, run.RunID)
		if err != nil {
			return Reply{}, err
		}
		tc := &ToolContext{Data: s.data, Run: *run, Areas: areas}
		if s.ai != nil {
			call, result, err := s.askAI(ctx, tc, messages)
			if err != nil {
				return Reply{}, err
			}
			calls, results = []Call{call}, []Result{result}
			content = composeBrief(results)
		} else {
			calls = NewMockModel(areas, run.MidYears...).Plan(messages)
			for _, c := range calls {
				r, err := s.registry.Call(ctx, tc, c.Name, c.Args)
				if err != nil {
					return Reply{}, err
				}
				results = append(results, r)
			}
			content = s.compose(results)
		}
	}
	// 件数だけ・パネルの数だけの回答の本文は、模擬モデルでも、実 LLM のときと同じ文にする（毎回同じ形）。ほかの模擬の文は替えない
	// （模擬の振り分けは、前の本文に書かれた候補の ID で対象を引き継ぐ。契約の検査と凍結した期待値の対象でもある）
	if s.ai == nil && len(results) == 1 {
		switch r := results[0].(type) {
		case CountResult, PanelCountResult:
			content = Render(r)
		}
	}
	// 返答文の数字は、結果の値だけから出ていること。満たさなければ返さず、安全なテンプレートにする。文はどれもコードが作るので、書き間違いへの備え
	// （模擬モデルの文は、Python と同じ範囲の検査。地区名の漢数字は、数として見ない）
	var guarded string
	var replaced bool
	if s.ai != nil {
		guarded, replaced = GuardNumbers(content, results, placeNames(areas)...)
	} else {
		guarded, replaced = guardTemplateNumbers(content, results)
	}
	if replaced {
		names := make([]string, len(calls))
		for i, c := range calls {
			names[i] = c.Name
		}
		// 差し替えた回数と、どのツールの質問だったか（ツール名だけ。数字・本文はログに出さない）
		s.logf("返答文を安全なテンプレートに差し替えました（通算 %d 回。ツール: %s）", s.replaced.Add(1), strings.Join(names, ","))
	}
	reply := Reply{Role: "assistant", Content: guarded, Results: results, ToolCalls: calls}
	if run != nil {
		created := run.CreatedAt
		reply.RunCreatedAt = &created
	}
	return reply, nil
}
