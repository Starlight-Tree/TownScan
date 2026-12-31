package chat

import (
	"encoding/json"
	"strconv"
	"strings"
	"unicode/utf8"

	"townscan/api/internal/store"
)

// AI が書いた引数の整え方。どちらの AI（Claude・Gemini）でも使う（ai.go の runDecision）。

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
