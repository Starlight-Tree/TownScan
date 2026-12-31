package chat

import (
	"context"
	"fmt"
	"math"
	"slices"
	"sort"

	"townscan/api/internal/imaging"
	"townscan/api/internal/pyjson"
	"townscan/api/internal/store"
)

// 候補のツール: 件数・一覧・地区の比較・写真・地図と、太陽光パネルを見つけた建物の数。登録は tools.go の DefaultRegistry。

func countCandidates(ctx context.Context, tc *ToolContext, args Args) (Result, error) {
	t, err := resolveTarget(tc, args)
	if err != nil {
		return nil, err
	}
	counts, err := tc.Data.CountByClass(ctx, tc.Run.RunID, t.filter())
	if err != nil {
		return nil, err
	}
	keys := store.ClassKeys
	if t.cls != "" {
		keys = []string{t.cls}
	}
	breakdown := make([]Breakdown, 0, len(keys))
	var total int64
	for _, k := range keys {
		breakdown = append(breakdown, Breakdown{Key: k, Label: classLabels[k], Value: counts.Of(k)})
		total += counts.Of(k)
	}
	var held []Breakdown
	if t.cls == "" || t.cls == store.ClassUncertain {
		held = heldBreakdown(counts)
	}
	var overall *Overall
	if t.cls != "" {
		all, err := tc.Data.CountByClass(ctx, tc.Run.RunID, store.Filter{AreaIDs: t.ids})
		if err != nil {
			return nil, err
		}
		overall = &Overall{Total: all.Sum(), Uncertain: all.Uncertain}
	}
	var before *int64
	var split *int
	if t.withPanels {
		all, err := tc.Data.CountByClass(ctx, tc.Run.RunID, store.Filter{AreaIDs: t.ids, Class: t.cls})
		if err != nil {
			return nil, err
		}
		sum := all.Sum()
		n, err := countSplit(ctx, tc, t, int(total))
		if err != nil {
			return nil, err
		}
		before, split = &sum, &n
	}
	return CountResult{
		Type: "count", Title: t.clsText("候補") + "の件数（" + t.scope + "）", Total: total, Breakdown: breakdown, Held: held, Overall: overall,
		BeforePanels: before, SplitBuildings: split,
		Filter: t.info(), Provenance: provenance(tc, t.withPanels), Ranking: rankAreas(t.areas(tc), t.ids, t.cls), TileSideM: tileSideM,
	}, nil
}

const (
	splitEdgeM   = 1.0       // 地区の境で切れた建物と見る、境からの隙間（m。pipeline/panels.py の SPLIT_GAP_M と同じ）
	metersPerDeg = 111_320.0 // 緯度 1 度の長さ（m）
)

// countSplit は、地区の境で切れて 2 件に数えた建物の数: 記録された組（params.panels.split）のうち、両側に、対象 t に合い、共有する辺に接する候補がある組の数。
// 記録には地区だけがあり、どの建物かは無い。組は作り直さず、候補どうしかだけを見る。total は、対象の候補の件数。
func countSplit(ctx context.Context, tc *ToolContext, t target, total int) (int, error) {
	var pairs [][2]*store.Area
	for _, ids := range tc.Run.Panels.Split {
		a, b := tc.areaByID(ids[0]), tc.areaByID(ids[1])
		if a != nil && b != nil && (t.ids == nil || slices.Contains(t.ids, a.ID) && slices.Contains(t.ids, b.ID)) {
			pairs = append(pairs, [2]*store.Area{a, b})
		}
	}
	if len(pairs) == 0 || total == 0 {
		return 0, nil
	}
	_, items, err := tc.Data.ListCandidates(ctx, tc.Run.RunID, t.filter(), store.SortAreaDesc, total, 0)
	if err != nil {
		return 0, err
	}
	onEdge := func(here, next *store.Area) bool {
		return slices.ContainsFunc(items, func(c store.Summary) bool {
			return c.AreaID == here.ID && touchesNeighbor(c.BBox, here.BBox, next.BBox)
		})
	}
	n := 0
	for _, p := range pairs {
		if onEdge(p[0], p[1]) && onEdge(p[1], p[0]) {
			n++
		}
	}
	return n, nil
}

// touchesNeighbor は、地区 here の中の箱 box の端が、隣の地区 next と共有する辺から splitEdgeM 以内にあるか。箱は、西・南・東・北。
func touchesNeighbor(box, here, next [4]pyjson.Float) bool {
	latM := metersPerDeg
	lonM := metersPerDeg * math.Cos(float64(here[1]+here[3])/2*math.Pi/180)
	within := func(a, b pyjson.Float, side int) bool {
		m := latM
		if side%2 == 0 { // 西・東は経度
			m = lonM
		}
		return math.Abs(float64(a-b))*m <= splitEdgeM
	}
	for side := range 4 {
		opposite, along := (side+2)%4, (side+1)%4
		if within(here[side], next[opposite], side) && within(here[along], next[along], along) {
			return within(box[side], here[side], side)
		}
	}
	return false
}

// rankAreas は、対象の地区（ids が nil なら全地区）を、件数（cls があればその分類の件数）の多い順（同数は名前順）に並べる。
// 対象が 2 地区未満か、候補が 1 件も無いときは nil。
func rankAreas(areas []store.Area, ids []string, cls string) *AreaRanking {
	searched := 0
	var items []AreaCount
	for _, a := range areas {
		if ids != nil && !slices.Contains(ids, a.ID) {
			continue
		}
		searched++
		if n := countOf(a.Counts, cls); n > 0 {
			items = append(items, AreaCount{Name: a.Name, Count: n})
		}
	}
	if searched < 2 || len(items) == 0 {
		return nil
	}
	sort.SliceStable(items, func(i, j int) bool {
		if items[i].Count != items[j].Count {
			return items[i].Count > items[j].Count
		}
		return items[i].Name < items[j].Name
	})
	end, ranks := len(items), 0
	for i := range items {
		if i == 0 || items[i].Count != items[i-1].Count {
			if ranks++; ranks > 2 {
				end = i
				break
			}
		}
	}
	return &AreaRanking{Searched: searched, WithCandidates: len(items), Top: items[:end]}
}

// listLimit は、一覧の件数の引数。無ければ 10、あれば 1〜maxListLimit に丸める。
func listLimit(args Args) int {
	if args.Limit == nil {
		return 10
	}
	return min(max(*args.Limit, 1), maxListLimit)
}

func listCandidates(ctx context.Context, tc *ToolContext, args Args) (Result, error) {
	t, err := resolveTarget(tc, args)
	if err != nil {
		return nil, err
	}
	total, items, err := tc.Data.ListCandidates(ctx, tc.Run.RunID, t.filter(), store.SortAreaDesc, listLimit(args), 0)
	if err != nil {
		return nil, err
	}
	rows := make([]CandidateRow, 0, len(items))
	for _, c := range items {
		rows = append(rows, CandidateRow{ID: c.ID, Area: areaNameOf(c), Class: candidateLabel(c.Class, c.Reason), AreaM2: c.AreaM2})
	}
	info := t.info()
	return TableResult{
		Type: "table", Title: t.clsText("候補") + "の一覧（" + t.scope + "・面積の大きい順）",
		Columns: []Column{{"id", "候補 ID"}, {"area", "地区"}, {"class", "分類"}, {"area_m2", "面積（m²）"}},
		Rows:    rows, Total: total, Shown: len(rows), Provenance: provenance(tc, t.withPanels), Filter: &info,
	}, nil
}

func compareAreas(_ context.Context, tc *ToolContext, args Args) (Result, error) {
	t, err := resolveTarget(tc, args)
	if err != nil {
		return nil, err
	}
	var areas []store.Area // 地区の並び（タイルの行・列の順）のまま、絞り込む
	for _, a := range t.areas(tc) {
		if t.ids == nil || slices.Contains(t.ids, a.ID) {
			areas = append(areas, a)
		}
	}
	key := t.cls
	if key == "" {
		key = "total"
	}
	// 多い順。同数は、地区名の昇順（SQL の照合順序に依らない）
	sort.SliceStable(areas, func(i, j int) bool {
		ci, cj := countOf(areas[i].Counts, key), countOf(areas[j].Counts, key)
		if ci != cj {
			return ci > cj
		}
		return areas[i].Name < areas[j].Name
	})
	items := make([]CompareItem, 0, len(areas))
	for _, a := range areas {
		items = append(items, CompareItem{AreaID: a.ID, Name: a.Name, Ward: a.Ward, Counts: a.Counts})
	}
	return CompareResult{
		Type: "compare", Title: "地区ごとの比較（" + t.scope + "・" + t.clsText("候補の合計") + "の多い順）", Items: items, SortKey: key,
		Provenance: provenance(tc, t.withPanels), Filter: t.info(),
	}, nil
}

// pickCandidate は、写真の対象の候補。candidate_id があればそれ。無ければ、地区・分類の条件で面積が最大のもの。
// 分類の指定が無ければ、全分類で最大（言葉どおりに選ぶ。誤検出が出ることもある。ADR 0013）。
func pickCandidate(ctx context.Context, tc *ToolContext, args Args) (*store.Candidate, error) {
	if args.CandidateID != "" {
		return candidateByID(ctx, tc, args.CandidateID)
	}
	t, err := resolveTarget(tc, args)
	if err != nil {
		return nil, err
	}
	_, items, err := tc.Data.ListCandidates(ctx, tc.Run.RunID, t.filter(), store.SortAreaDesc, 1, 0)
	if err != nil {
		return nil, err
	}
	if len(items) > 0 {
		cand, err := tc.Data.GetCandidate(ctx, tc.Run.RunID, items[0].ID)
		if err != nil {
			return nil, err
		}
		if cand != nil {
			return cand, nil
		}
	}
	return nil, toolErr("no_data", "該当する候補がありません。")
}

func showCandidate(ctx context.Context, tc *ToolContext, args Args) (Result, error) {
	cand, err := pickCandidate(ctx, tc, args)
	if err != nil {
		return nil, err
	}
	caption := fmt.Sprintf("%s・面積 約 %s m²。", areaNameOf(cand.Summary), pyFixed(float64(cand.AreaM2), 0))
	if y := cand.FirstYear(); y > 0 {
		caption += fmt.Sprintf("モデルが最初に見つけたのは %d 年の写真です（建った年ではありません）。", y)
	}
	caption += "輪郭は機械が抽出した範囲で、確定ではありません。"
	note := ""
	if args.WithPanels && args.CandidateID == "" {
		note = notePanelCandidates
	}
	years := tc.Run.PhotoYears()
	return DetectionImageResult{
		Type: "detection_image", Title: "候補 " + cand.ID + " の写真（" + yearsText(years) + "）", CandidateID: cand.ID, Class: cand.Class,
		Images:  imaging.Refs(cand.ID, years),
		Caption: caption, Provenance: store.CandidatePhotoProvenance(tc.Run, note),
	}, nil
}

// focusMap の maxIDs は、地図に渡す候補 ID の上限。
func focusMap(maxIDs int) Handler {
	return func(ctx context.Context, tc *ToolContext, args Args) (Result, error) {
		if args.CandidateID != "" {
			cand, err := candidateByID(ctx, tc, args.CandidateID)
			if err != nil {
				return nil, err
			}
			return MapFocusResult{
				Type: "map_focus", Title: "候補 " + cand.ID + " を地図で表示", BBox: cand.BBox,
				CandidateIDs: []string{cand.ID}, Provenance: provenance(tc, false),
			}, nil
		}
		t, err := resolveTarget(tc, args)
		if err != nil {
			return nil, err
		}
		f := t.filter()
		candIDs, err := tc.Data.CandidateIDs(ctx, tc.Run.RunID, f, maxIDs)
		if err != nil {
			return nil, err
		}
		bbox, err := tc.Data.AreaUnionBBox(ctx, tc.Run.RunID, t.ids)
		if err != nil {
			return nil, err
		}
		if bbox == nil {
			return nil, toolErr("no_data", "地図に出せる地区がありません。")
		}
		// 件数は、地図に渡す ID の数ではなく、DB の実数（仕様 E6: DB の件数 = UI の件数）。ID を上限で切ったときは、そう書く
		counts, err := tc.Data.CountByClass(ctx, tc.Run.RunID, f)
		if err != nil {
			return nil, err
		}
		total := counts.Sum()
		if t.cls != "" {
			total = counts.Of(t.cls)
		}
		what := t.clsText("候補")
		title := fmt.Sprintf("%sの%s %d 件を地図で表示", t.scope, what, total)
		if int64(len(candIDs)) < total {
			title = fmt.Sprintf("%sの%s %d 件のうち、面積の大きい上位 %d 件を地図で表示", t.scope, what, total, len(candIDs))
		}
		return MapFocusResult{Type: "map_focus", Title: title, BBox: *bbox, CandidateIDs: candIDs, Provenance: provenance(tc, t.withPanels)}, nil
	}
}

// countPanels は、2024 年の写真でパネルを見つけた建物の数。地区ごとの数は、写真と一緒に photos に入れる。
func countPanels(ctx context.Context, tc *ToolContext, args Args) (Result, error) {
	ids, scope, err := resolveAreas(tc, args)
	if err != nil {
		return nil, err
	}
	if tc.Run.Panels == nil {
		return nil, toolErr(reasonNotExamined, msgPanelsNotExamined)
	}
	counts, err := tc.Data.CountPanels(ctx, tc.Run.RunID, ids)
	if err != nil {
		return nil, err
	}
	found := map[string]store.PanelCount{}
	for _, c := range counts {
		found[c.AreaID] = c
	}
	r := PanelCountResult{
		Type: "panel_count", Title: "太陽光パネルを見つけた建物（" + scope + "）", PhotoYear: store.PanelYear, TileSideM: tileSideM,
		Photos: []PanelPhoto{}, Filter: target{ids: ids, scope: scope}.info(), Provenance: store.PanelProvenance(tc.Run),
	}
	inScope := func(id string) bool { return ids == nil || slices.Contains(ids, id) }
	var areaM2 float64
	for _, a := range tc.Areas {
		if !inScope(a.ID) {
			continue
		}
		c := found[a.ID]
		r.AreasSearched++
		r.Total += c.Buildings
		areaM2 += c.AreaM2
		if c.Buildings > 0 {
			r.AreasWith++
		}
		if c.Buildings > 0 || len(ids) == 1 {
			r.Photos = append(r.Photos, PanelPhoto{AreaID: a.ID, Name: a.Name, Buildings: c.Buildings, URL: imaging.PanelRef(a.ID)})
		}
	}
	r.PanelAreaM2 = int64(math.Round(areaM2))
	for _, pair := range tc.Run.Panels.Split {
		if inScope(pair[0]) && inScope(pair[1]) {
			r.SplitBuildings++
		}
	}
	sort.SliceStable(r.Photos, func(i, j int) bool {
		if r.Photos[i].Buildings != r.Photos[j].Buildings {
			return r.Photos[i].Buildings > r.Photos[j].Buildings
		}
		return r.Photos[i].Name < r.Photos[j].Name
	})
	return r, nil
}
