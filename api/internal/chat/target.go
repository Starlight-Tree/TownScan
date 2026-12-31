package chat

import (
	"context"
	"slices"
	"sort"
	"strings"

	"townscan/api/internal/store"
)

// ツールの対象の決め方: 引数から、地区・分類・パネルの条件と、表示用の名前を作る。ツール（tool_candidates.go）が共通で使う。

// wardNames は、引数 ward（1 つ）と wards（複数）から、市町村名の一覧を作る（重複は除く）。空の市町村名は不正な引数。
func wardNames(args Args) ([]string, error) {
	var raw []string
	if args.Ward != "" {
		raw = append(raw, args.Ward)
	}
	raw = append(raw, args.Wards...)
	if slices.Contains(raw, "") {
		return nil, toolErr("out_of_scope", "市町村の指定が正しくありません。")
	}
	return dedupe(raw), nil
}

// resolveAreas は、引数（area_ids / area_id / ward / wards）から、地区の id の一覧（nil = 全地区）と、表示用の名前を作る。
// 表示用の名前は、数える範囲と同じにする: 市町村の名前を使うのは、市町村全体を対象にしたときだけ（市町村だけの指定か、一緒に指定された地区が、
// その市町村の 2 つ以上の全地区とちょうど同じとき）。1 つでも欠けるときと、市町村の地区が 1 つだけのとき（聞かれたのは地区）は、地区の名前にする。
// 指定された市町村にその地区が無ければ、断る。
func resolveAreas(tc *ToolContext, args Args) ([]string, string, error) {
	var ids []string
	switch {
	case len(args.AreaIDs) > 0:
		ids = append([]string{}, args.AreaIDs...)
	case args.AreaID != "":
		ids = []string{args.AreaID}
	}
	wards, err := wardNames(args)
	if err != nil {
		return nil, "", err
	}
	wardsOnly := ids == nil && len(wards) > 0
	if wardsOnly {
		var missing []string
		var union []string
		for _, w := range wards {
			n := 0
			for _, a := range tc.Areas {
				if a.Ward == w {
					union = append(union, a.ID)
					n++
				}
			}
			if n == 0 {
				missing = append(missing, w)
			}
		}
		if len(missing) > 0 {
			return nil, "", toolErr("no_data", "「"+strings.Join(missing, "・")+"」の地区はありません。")
		}
		ids = union // 複数の区は、地区の和集合
	}
	if ids == nil {
		return nil, "全地区", nil
	}
	for _, id := range ids {
		a := tc.areaByID(id)
		if a == nil {
			return nil, "", toolErr("no_data", "指定の地区が見つかりません。")
		}
		if len(wards) > 0 && !slices.Contains(wards, a.Ward) {
			return nil, "", toolErr("no_data", "指定の地区は、その市町村にありません。")
		}
	}
	ids = dedupe(ids) // ここの ids は、空にならない
	sort.Strings(ids)
	if len(wards) > 0 {
		inWards := 0
		for _, a := range tc.Areas {
			if slices.Contains(wards, a.Ward) {
				inWards++
			}
		}
		if wardsOnly || inWards >= 2 && len(ids) == inWards { // ids は、どれも指定の市町村にある（上で確かめた）。数が同じなら、市町村の全地区
			return ids, strings.Join(wards, "・"), nil
		}
	}
	names := make([]string, len(ids))
	for i, id := range ids {
		names[i] = tc.areaByID(id).Name // 名前が無い地区は、読み込みの時点で id が入っている
	}
	if len(names) > 3 {
		return ids, strings.Join(names[:3], "・") + "ほか", nil
	}
	return ids, strings.Join(names, "・"), nil
}

// cleanCls は、分類の引数。空なら指定なし。知らない分類は不正な引数。
func cleanCls(args Args) (string, error) {
	if args.Cls == "" {
		return "", nil
	}
	if _, ok := classLabels[args.Cls]; !ok {
		return "", toolErr("out_of_scope", "その分類はありません。")
	}
	return args.Cls, nil
}

// target は、ツールの対象（地区・分類・パネルの条件）。
type target struct {
	ids        []string // 地区の id。nil なら全地区
	scope      string   // 地区の表示用の名前
	cls        string   // 分類。"" なら指定なし
	withPanels bool     // パネルがある候補だけ
}

// resolveTarget は、引数から対象を決める。地区 → 分類 → パネルを調べたか、の順に確かめる。
func resolveTarget(tc *ToolContext, args Args) (target, error) {
	ids, scope, err := resolveAreas(tc, args)
	if err != nil {
		return target{}, err
	}
	cls, err := cleanCls(args)
	if err != nil {
		return target{}, err
	}
	if args.WithPanels && tc.Run.Panels == nil {
		return target{}, toolErr(reasonNotExamined, msgPanelsNotExamined)
	}
	return target{ids: ids, scope: scope, cls: cls, withPanels: args.WithPanels}, nil
}

func (t target) filter() store.Filter {
	return store.Filter{AreaIDs: t.ids, Class: t.cls, WithPanels: t.withPanels}
}

// areas は、run の全地区。パネルがある候補だけにするときは、候補の件数を、その数に替えた写し。
func (t target) areas(tc *ToolContext) []store.Area {
	if !t.withPanels {
		return tc.Areas
	}
	out := slices.Clone(tc.Areas)
	for i := range out {
		out[i].Counts = out[i].Panels.Candidates
	}
	return out
}

func (t target) info() FilterInfo {
	info := FilterInfo{Cls: t.cls, WithPanels: t.withPanels, Scope: t.scope} // scope は、表示用の名前（仕様の filter に足した項目）
	switch {
	case len(t.ids) == 1:
		info.AreaID = t.ids[0]
	case len(t.ids) > 1:
		info.AreaIDs = t.ids
	}
	return info
}

// clsText は、題に出す対象の呼び名（分類は「…」つき）。分類の指定が無ければ all（「候補」で始まる語）。
func (t target) clsText(all string) string {
	switch {
	case t.cls == "" && t.withPanels:
		return "パネルがある" + all
	case t.cls == "":
		return all
	case t.withPanels:
		return "「" + classLabels[t.cls] + "」でパネルがある候補"
	}
	return "「" + classLabels[t.cls] + "」"
}

// areaNameOf は、候補の地区の名前。無ければ地区の id。
func areaNameOf(c store.Summary) string {
	if c.AreaName != nil && *c.AreaName != "" {
		return *c.AreaName
	}
	return c.AreaID
}

// candidateByID は、id の候補。無ければ断り。
func candidateByID(ctx context.Context, tc *ToolContext, id string) (*store.Candidate, error) {
	cand, err := tc.Data.GetCandidate(ctx, tc.Run.RunID, id)
	if err != nil {
		return nil, err
	}
	if cand == nil {
		return nil, toolErr("no_data", "その候補は見つかりません。")
	}
	return cand, nil
}

// notePanelCandidates は、パネルがある候補だけにしたときの、出どころの注記。
const notePanelCandidates = "パネルの検出の正しさは測っていない。"

// provenance は、候補の結果の出どころ。withPanels（パネルがある候補だけにしたとき）なら、パネルの注記を足す。
func provenance(tc *ToolContext, withPanels bool) store.Provenance {
	if withPanels {
		return store.CandidateProvenanceWithNote(tc.Run, notePanelCandidates)
	}
	return store.CandidateProvenance(tc.Run)
}

func countOf(c store.AreaCounts, key string) int64 {
	switch key {
	case store.ClassConfirmedNew:
		return c.ConfirmedNew
	case store.ClassExistingOmission:
		return c.ExistingOmission
	case store.ClassUncertain:
		return c.Uncertain
	}
	return c.Total
}
