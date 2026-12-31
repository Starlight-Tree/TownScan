package chat

import (
	"context"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

// Gemini に、質問に合う道具を 1 つ選ばせる（手元だけ。ADR 0022）。指示文と道具の定義は、Claude と同じもの（prompt.go・Registry.Definitions）。
// AI が書いた引数の整え方は、どちらの AI でも使うので llm_args.go にある。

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
