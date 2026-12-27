package chat

import (
	"context"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
	"unicode/utf8"

	"townscan/api/internal/store"
)

// Gemini に、質問に合う道具を 1 つ選ばせる（手元だけ。ADR 0022）。指示文と道具の定義は、Claude と同じもの（prompt.go・Registry.Definitions）。
// 下の「AI が書いた引数の整え方」は、どちらの AI でも使う（ai.go）。

const geminiMaxOutputTokens = 2048 // 考える分も含む

// Choose は、質問に合う道具を 1 つ選ばせる。会話のこれまでのやりとりは、質問のあとの別の文で渡す。呼び出しが複数返ったら、最初の 1 つだけ使う。
func (c *geminiClient) Choose(ctx context.Context, q Question) (Decision, Tokens, error) {
	message := []any{map[string]any{"text": q.Text}}
	if q.Previous != "" {
		message = append(message, map[string]any{"text": q.Previous})
	}
	resp, err := c.generate(ctx, map[string]any{
		"systemInstruction": map[string]any{"parts": []any{map[string]any{"text": q.Instructions}}},
		"contents":          []any{map[string]any{"role": "user", "parts": message}},
		"tools":             []any{map[string]any{"functionDeclarations": functionDeclarations(q.Tools)}},
		"toolConfig":        map[string]any{"functionCallingConfig": map[string]any{"mode": "ANY"}}, // 必ず呼ばせる（範囲外も refuse）
		"generationConfig":  map[string]any{"maxOutputTokens": geminiMaxOutputTokens},
	}, c.newBudget(ctx))
	if err != nil {
		return Decision{}, Tokens{}, err
	}
	tokens := c.tokens(resp)
	parts, err := modelParts(resp)
	if err != nil {
		return Decision{}, tokens, err
	}
	for _, p := range parts {
		call, ok := p.(map[string]any)["functionCall"].(map[string]any)
		if !ok {
			continue
		}
		name, _ := call["name"].(string)
		input, err := json.Marshal(call["args"])
		if name == "" || err != nil {
			return Decision{}, tokens, newLLMError(kindBadFunction, 0, "")
		}
		return Decision{Tool: name, Input: input}, tokens, nil
	}
	return Decision{}, tokens, nil
}

// tokens は、使った量。考えた分は、出力に数える。
func (c *geminiClient) tokens(resp map[string]any) Tokens {
	usage, _ := resp["usageMetadata"].(map[string]any)
	count := func(key string) int {
		n, _ := usage[key].(json.Number)
		i, _ := n.Int64()
		return int(i)
	}
	return Tokens{Model: c.model, Input: count("promptTokenCount"), Output: count("candidatesTokenCount") + count("thoughtsTokenCount")}
}

// ---- 送るもの ----

// toGeminiSchema は、JSON Schema（登録表の定義）から、Gemini の Schema へ。型は大文字、知らない項目は落とす。
func toGeminiSchema(schema map[string]any) map[string]any {
	typ := "object"
	if t, ok := schema["type"]; ok {
		typ = fmt.Sprint(t)
	}
	out := map[string]any{"type": strings.ToUpper(typ)}
	for _, k := range []string{"description", "enum", "required", "minimum", "maximum"} {
		if v, ok := schema[k]; ok {
			out[k] = v
		}
	}
	if props, ok := schema["properties"].(map[string]any); ok {
		converted := map[string]any{}
		for name, p := range props {
			pm, _ := p.(map[string]any)
			converted[name] = toGeminiSchema(pm)
		}
		out["properties"] = converted
	}
	if items, ok := schema["items"].(map[string]any); ok {
		out["items"] = toGeminiSchema(items)
	}
	return out
}

// functionDeclarations は、道具の定義を、Gemini の functionDeclarations にする。引数の無い道具には、parameters を付けない（Gemini は空の properties を 400 にする）。
func functionDeclarations(tools []ToolDefinition) []any {
	decls := make([]any, len(tools))
	for i, one := range tools {
		decl := map[string]any{"name": one.Name, "description": one.Description}
		if len(one.Arguments) > 0 {
			props := map[string]any{}
			for _, a := range one.Arguments {
				props[a.Name] = a.Schema
			}
			decl["parameters"] = toGeminiSchema(map[string]any{"properties": props, "required": one.Required()})
		}
		decls[i] = decl
	}
	return decls
}

// ---- AI が書いた引数の整え方 ----

// argsFromLLM は、LLM が書いた引数（宣言した名前だけに絞ったもの）を、Args にする。地区の名前は、ID に直す。
// 型が合わない値（文字列のところに数・配列など）があれば、ok=false（呼び出し側は、断りの結果にする）。
// limit だけは、整数でなければ、指定なしとして扱う（Python と同じ）。
func argsFromLLM(raw map[string]any, areas []store.Area) (Args, bool) {
	var a Args
	ok := true
	str := func(key string, dst *string) {
		switch v := raw[key].(type) {
		case nil:
		case string:
			*dst = v
		default:
			ok = false
		}
	}
	str("candidate_id", &a.CandidateID)
	str("ward", &a.Ward)
	str("cls", &a.Cls)
	if v, present := raw["with_panels"]; present && v != nil {
		b, isBool := v.(bool)
		a.WithPanels, ok = b, ok && isBool
	}
	switch v := raw["wards"].(type) {
	case nil:
	case string:
		if v != "" {
			a.Wards = []string{v}
		}
	case []any:
		for _, item := range v {
			s, isStr := item.(string)
			if !isStr {
				ok = false
				break
			}
			a.Wards = append(a.Wards, s)
		}
	default:
		ok = false
	}
	if n, isNum := raw["limit"].(json.Number); isNum {
		if l, isInt := intLimit(n.String()); isInt {
			a.Limit = &l
		}
	}
	if v, present := raw["area_ids"]; present {
		a.AreaIDs = resolveAreaNames(v, areas)
	}
	return a, ok
}

// intLimit は、JSON の整数を、一覧の件数に使える範囲の int にする（丸めるのは、ツールの側。大きすぎる値は、その向きの端に）。
// 整数でない（小数・指数）は ok=false。Python は、int でない値（5.0 を含む）を、指定なしとして扱う。
func intLimit(s string) (int, bool) {
	if body := strings.TrimPrefix(s, "-"); body == "" || strings.Trim(body, "0123456789") != "" {
		return 0, false
	}
	i, err := strconv.ParseInt(s, 10, 64)
	if err != nil { // int64 に収まらない桁数
		if strings.HasPrefix(s, "-") {
			return -1 << 30, true
		}
		return 1 << 30, true
	}
	return int(max(min(i, 1<<30), -1<<30)), true
}

// anyToString は、地区の指定に書かれた値を、文字列にする（文字列でない値は、どの地区にも当たらないので、断りになる）。
func anyToString(v any) string {
	switch x := v.(type) {
	case string:
		return x
	case json.Number:
		return x.String()
	case nil:
		return "None"
	case bool:
		if x {
			return "True"
		}
		return "False"
	}
	b, err := json.Marshal(v)
	if err != nil {
		return ""
	}
	return string(b)
}

// resolveAreaNames は、area_ids に地区の名前が書かれていたら、ID に直す（LLM は、長い ID より名前のほうを間違えにくい）。
// 書いたとおりの名前が無いときだけ、アポストロフィの字形とアクセントの違いを除いて比べる（looseKey。2 つ以上の名前に当たるなら、当てない）。
// 名前と ID のどちらでもない値は、そのまま渡す（Registry が「見つかりません」の結果にする）。値は、配列でも文字列 1 つでもよい。
func resolveAreaNames(value any, areas []store.Area) []string {
	type group struct {
		name string
		ids  []string
	}
	var index []group // 正規化した名前ごとの ID（名前が最初に出た順）
	byName := map[string]int{}
	known := map[string]bool{}
	for _, a := range areas {
		known[a.ID] = true
		name := normalize(a.Name)
		if name == "" {
			continue
		}
		if i, ok := byName[name]; ok {
			index[i].ids = append(index[i].ids, a.ID)
		} else {
			byName[name] = len(index)
			index = append(index, group{name: name, ids: []string{a.ID}})
		}
	}
	var items []any
	switch v := value.(type) {
	case nil:
	case []any:
		items = v
	default:
		items = []any{v}
	}
	var ids []string
	for _, item := range items {
		token := anyToString(item)
		var found []string
		if known[token] {
			found = []string{token}
		} else {
			norm := normalize(token)
			core := nameSuffixRE.ReplaceAllString(norm, "")
			if i, ok := byName[norm]; ok {
				found = index[i].ids
			} else if utf8.RuneCountInString(core) >= 2 {
				for _, g := range index {
					if nameSuffixRE.ReplaceAllString(g.name, "") == core {
						found = append(found, g.ids...)
					}
				}
			}
			if len(found) == 0 {
				var near []group
				for _, g := range index {
					if looseKey(g.name) == looseKey(norm) {
						near = append(near, g)
					}
				}
				if len(near) == 1 {
					found = near[0].ids
				}
			}
		}
		if len(found) == 0 {
			found = []string{token}
		}
		ids = append(ids, found...)
	}
	return dedupe(ids)
}

// dedupe は、重複を除いた写し（最初に出た順）。空なら nil。
func dedupe(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, s := range in {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

// ---- 応答の読み方 ----

// pyTruthy は、Python の真偽（bool(x)）。thought・blockReason の判定に使う。
func pyTruthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case json.Number:
		f, err := strconv.ParseFloat(x.String(), 64)
		return err != nil || f != 0
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}

// modelParts は、応答から、最初の候補の parts を取り出す。取れないとき（拒否・形が違う）は *LLMError。
func modelParts(data map[string]any) ([]any, error) {
	var first map[string]any
	if cands, ok := data["candidates"].([]any); ok && len(cands) > 0 {
		first, _ = cands[0].(map[string]any)
	}
	if first == nil {
		var block any
		if pf, ok := data["promptFeedback"].(map[string]any); ok {
			block = pf["blockReason"]
		}
		reason, _ := block.(string)
		if pyTruthy(block) {
			return nil, newLLMError(kindBlocked, 0, reason)
		}
		return nil, newLLMError(kindNoCandidates, 0, reason)
	}
	content, _ := first["content"].(map[string]any)
	parts, _ := content["parts"].([]any)
	valid := len(parts) > 0
	for _, p := range parts {
		if _, ok := p.(map[string]any); !ok {
			valid = false
		}
	}
	if !valid {
		reason, _ := first["finishReason"].(string)
		return nil, newLLMError(kindEmptyContent, 0, reason)
	}
	return parts, nil
}
