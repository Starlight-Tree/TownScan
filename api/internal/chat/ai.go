package chat

import (
	"bytes"
	"context"
	"encoding/json"
	"slices"
	"strings"
	"unicode/utf8"

	"townscan/api/internal/store"
)

// 実 LLM（Claude・Gemini）の共通の口。AI は、質問を読んで、使う道具と引数を 1 つ選ぶだけ。結果は DB から、返答の文はコードが作る（ADR 0022）。
// 指示文（prompt.go）と道具の定義（Registry.Definitions）は、どちらの AI でも同じものを使う。
//   - claude/claude.go: Claude API（本番と評価。鍵があれば手元でも）
//   - gemini.go・gemini_model.go: Gemini API（手元だけ。無料のキー）
//   - llm_args.go・llm_error.go: どちらの AI でも使う、引数の整え方と、失敗の種類・HTTP クライアント

// Decision は、AI が選んだ道具と引数。中身はまだ確かめていない。Tool が空なら、何も選ばなかった。
type Decision struct {
	Tool  string
	Input json.RawMessage
}

// Tokens は、AI を 1 回呼んで使ったトークンの数。
type Tokens struct {
	Model         string
	Input, Output int
}

// Question は、AI に渡すもの。
type Question struct {
	Instructions string           // 指示文
	Text         string           // いまの質問
	Previous     string           // 同じ会話のこれまでのやりとり。無ければ空
	Tools        []ToolDefinition // 選べる道具
}

// AI は、質問を読んで、道具を 1 つ選ぶ。使えないときは *LLMError（呼び出し側が取り消したときは、その ctx のエラー）。
type AI interface {
	Choose(ctx context.Context, q Question) (Decision, Tokens, error)
}

// Unspecified は、道具の引数が全部必須なので、「指定がない」を表す値（文字を自由に書く引数は空文字、配列は空の配列、limit は 0）。
const Unspecified = "none"

// maxToolNameChars は、tool_calls に残すツール名の長さの上限。
const maxToolNameChars = 64

// askAI は、AI に道具を 1 つ選ばせて、実行する。
func (s *Service) askAI(ctx context.Context, tc *ToolContext, messages []Message) (Call, Result, error) {
	text, previous := splitQuestion(messages)
	if text == "" {
		return Call{}, nil, newLLMError(kindNoMessages, 0, "")
	}
	d, used, err := s.ai.Choose(ctx, Question{
		Instructions: Instructions(tc.Areas, tc.Run), Text: text, Previous: previous, Tools: s.registry.Definitions(),
	})
	if err != nil {
		return Call{}, nil, err
	}
	s.logf("LLM の使用量: モデル=%s 入力=%d 出力=%d", used.Model, used.Input, used.Output)
	return s.runDecision(ctx, tc, d, text)
}

// splitQuestion は、会話（古い順。最後が利用者の質問）を、いまの質問と、それまでのやりとりの文に分ける。
func splitQuestion(messages []Message) (text, previous string) {
	if len(messages) == 0 || messages[len(messages)-1].Role != "user" {
		return "", ""
	}
	last := len(messages) - 1
	return strings.TrimFunc(messages[last].Content, isPySpace), PreviousText(messages[:last])
}

// runDecision は、AI が選んだ道具を実行する。question は、いまの質問の文。何も選ばなかった・知らない道具・型の違う引数は、断りの結果になる。
func (s *Service) runDecision(ctx context.Context, tc *ToolContext, d Decision, question string) (Call, Result, error) {
	refuse := func(call Call, args Args) (Call, Result, error) {
		result, err := s.registry.Call(ctx, tc, "refuse", args)
		return call, result, err
	}
	raw := s.chosenArguments(d)
	if d.Tool == "" || d.Tool == "refuse" {
		topic, _ := raw["topic"].(string)
		args, ok := topicArgs(topic)
		if !ok {
			args, _ = topicArgs(topicOther)
		}
		return refuse(Call{Name: "refuse", Args: args}, args)
	}
	args, ok := argsFromLLM(raw, tc.Areas)
	args = wholeWardArgs(args, tc.Areas, question)
	call := Call{Name: truncateRunes(d.Tool, maxToolNameChars), Args: args}
	if !ok {
		// 型の違う引数（配列の中の辞書など）。ログには、登録したツールの名前だけを残す（引数の値は出さない）
		tool, _ := s.registry.Get(d.Tool)
		s.logf("ツール %s の引数を処理できませんでした: 型が違います", tool.Name)
		return refuse(call, Args{Reason: "out_of_scope", Message: "指定が正しくありません。"})
	}
	if hasUnknownWard(args, tc.Areas) {
		// 解析した地区のどの市町村にも当たらない名前。未知の市町村の断りは、書かれた文字列をそのまま文に入れるので、AI が作った語が返答に出る。固定の文にする
		return refuse(call, Args{Reason: "no_data", Message: msgNoMatch})
	}
	result, err := s.registry.Call(ctx, tc, d.Tool, args)
	return call, result, err
}

// chosenArguments は、AI が書いた引数のうち、宣言した名前で、「指定がない」でないものだけを返す。
func (s *Service) chosenArguments(d Decision) map[string]any {
	written, _ := decodeObject(d.Input)
	tool, _ := s.registry.Get(d.Tool)
	out := map[string]any{}
	for _, a := range tool.Arguments {
		v, ok := written[a.Name]
		if !ok {
			continue
		}
		switch x := v.(type) {
		case nil:
			continue
		case string:
			if t := strings.TrimFunc(x, isPySpace); t == "" || t == Unspecified {
				continue
			}
		case []any:
			x = slices.DeleteFunc(slices.Clone(x), func(item any) bool { return item == "" || item == Unspecified })
			if len(x) == 0 {
				continue
			}
			v = x
		case json.Number:
			if x.String() == "0" {
				continue
			}
		}
		out[a.Name] = v
	}
	return out
}

// wholeWardArgs は、AI が市町村の名前の代わりに、その地区を全部並べたとき、市町村の指定に直す（解析した地区の全部なら、指定なし）。
// 数える地区は同じで、返答の範囲の名前だけが変わる。利用者が地区の名前を挙げて聞いたときは、直さない。
func wholeWardArgs(args Args, areas []store.Area, question string) Args {
	if len(args.AreaIDs) < 2 || args.Ward != "" || len(args.Wards) > 0 {
		return args
	}
	asked := looseKey(normalize(question))
	total, picked := map[string]int{}, map[string]int{}
	var wards []string // 並んだ地区のある市町村（地区の順）
	matched := 0
	for _, a := range areas {
		total[a.Ward]++
		if !slices.Contains(args.AreaIDs, a.ID) {
			continue
		}
		if strings.Contains(asked, looseKey(normalize(a.Name))) {
			return args
		}
		matched++
		if picked[a.Ward]++; picked[a.Ward] == 1 {
			wards = append(wards, a.Ward)
		}
	}
	if matched != len(args.AreaIDs) { // 知らない地区がある
		return args
	}
	if matched == len(areas) {
		args.AreaIDs = nil
		return args
	}
	for _, w := range wards {
		if w == "" || total[w] < 2 || picked[w] != total[w] {
			return args
		}
	}
	args.AreaIDs, args.Wards = nil, wards
	return args
}

// hasUnknownWard は、引数の ward・wards に、解析した地区のどの市町村にも当たらない名前があるか。
func hasUnknownWard(args Args, areas []store.Area) bool {
	known := map[string]bool{"": true}
	for _, a := range areas {
		known[a.Ward] = true
	}
	return slices.ContainsFunc(append([]string{args.Ward}, args.Wards...), func(w string) bool { return !known[w] })
}

func truncateRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

// ---- 道具の定義 ----

// Argument は、道具の引数 1 つの名前と定義（JSON Schema）。
type Argument struct {
	Name   string
	Schema map[string]any
}

// Arguments は、道具の引数の定義。書いた順のまま送る（map にすると、名前の順に並び替わる）。
type Arguments []Argument

// MarshalJSON は、引数を、並んでいる順のオブジェクトにする。
func (a Arguments) MarshalJSON() ([]byte, error) {
	var out bytes.Buffer
	out.WriteByte('{')
	for i, one := range a {
		name, err := json.Marshal(one.Name)
		if err != nil {
			return nil, err
		}
		schema, err := json.Marshal(one.Schema)
		if err != nil {
			return nil, err
		}
		if i > 0 {
			out.WriteByte(',')
		}
		out.Write(name)
		out.WriteByte(':')
		out.Write(schema)
	}
	out.WriteByte('}')
	return out.Bytes(), nil
}

// ToolDefinition は、AI に渡す道具 1 つ。
type ToolDefinition struct {
	Name, Description string
	Arguments         Arguments
}

// Required は、引数の名前を並んでいる順に返す。引数は全部必須にする: 形を固定する指定（strict）の AI は、任意の引数を定義の順にしか書けず、
// 後ろの引数を先に書くと、前の引数が抜ける（StoreChat で確かめた）。
func (t ToolDefinition) Required() []string {
	required := make([]string, len(t.Arguments))
	for i, one := range t.Arguments {
		required[i] = one.Name
	}
	return required
}
