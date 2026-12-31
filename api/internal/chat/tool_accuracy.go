package chat

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strconv"

	"townscan/api/internal/pyjson"
	"townscan/api/internal/store"
)

// 精度のツール: 評価ファイルの値を、そのまま見せる。登録は tools.go の DefaultRegistry。

// pick は、JSON の値の入れ子（オブジェクトだけをたどる）から、path の先の値。たどれなければ nil。
func pick(d any, path ...string) any {
	for _, key := range path {
		m, ok := d.(map[string]any)
		if !ok {
			return nil
		}
		d = m[key]
	}
	return d
}

// asFloat は、JSON の数（整数も小数も）を float64 にする。真偽・文字列・null は ok=false（Python の isinstance(v, (int, float)) and not bool）。
func asFloat(v any) (float64, bool) {
	n, ok := v.(json.Number)
	if !ok {
		return 0, false
	}
	f, err := strconv.ParseFloat(n.String(), 64)
	if err != nil || math.IsNaN(f) || math.IsInf(f, 0) {
		return 0, false
	}
	return f, true
}

// firstPresent は、base の下の names のうち、最初に数であるものの値。
func firstPresent(d any, base []string, names ...string) *pyjson.Float {
	for _, name := range names {
		if f, ok := asFloat(pick(d, append(append([]string{}, base...), name)...)); ok {
			v := pyjson.Float(f)
			return &v
		}
	}
	return nil
}

// sizeOf は、Python の len(x or [])。配列・オブジェクト・文字列の大きさ。空や、それ以外は 0。
func sizeOf(v any) int {
	switch x := v.(type) {
	case []any:
		return len(x)
	case map[string]any:
		return len(x)
	case string:
		return len([]rune(x))
	}
	return 0
}

func getAccuracy(ctx context.Context, tc *ToolContext, _ Args) (Result, error) {
	raw, err := tc.Data.GetMetrics(ctx, tc.Run.RunID)
	if err != nil {
		return nil, err
	}
	if raw == nil {
		return nil, toolErr("no_data", "評価の結果が読み込まれていません。")
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var parsed any
	if err := dec.Decode(&parsed); err != nil {
		return nil, fmt.Errorf("評価ファイルを読めません: %w", err)
	}
	if parsed == nil { // jsonb の null（Python は body is None と同じに扱い、断りにする）
		return nil, toolErr("no_data", "評価の結果が読み込まれていません。")
	}
	body, ok := parsed.(map[string]any)
	if !ok {
		return nil, errors.New("評価ファイルが JSON のオブジェクトではありません")
	}

	holdoutN, tuneN := sizeOf(pick(body, "split", "holdout")), sizeOf(pick(body, "split", "tune"))
	held, tuned := "評価用の地区", "調整用の地区"
	if holdoutN > 0 {
		held = fmt.Sprintf("評価用 %d 地区", holdoutN)
	}
	if tuneN > 0 {
		tuned = fmt.Sprintf("調整用 %d 地区", tuneN)
	}
	const missing = "まだ測っていません"
	year := store.EvalYear(raw)
	yr := fmt.Sprintf("%d 年の写真", year)

	metric := func(key, label string, base []string, name, note string) Metric {
		v := firstPresent(body, base, name)
		if v == nil {
			note = missing
		}
		return Metric{Key: key, Label: label, Value: v, Note: note}
	}
	metrics := []Metric{
		metric("holdout_object_f1", fmt.Sprintf("物体単位 F1（評価用・%s）", yr), []string{"holdout", "object"}, "f1",
			held+"。IoU 0.5 以上の 1 対 1 対応。タイルの縁に接する物体は除く"),
		metric("holdout_object_precision", fmt.Sprintf("建物の抽出の適合率・物体単位（評価用・%s）", yr), []string{"holdout", "object"}, "precision", held),
		metric("holdout_object_recall", fmt.Sprintf("建物の抽出の再現率・物体単位（評価用・%s）", yr), []string{"holdout", "object"}, "recall", held),
		metric("holdout_pixel_iou", fmt.Sprintf("画素 IoU（評価用・%s）", yr), []string{"holdout", "pixel"}, "iou", held),
		metric("holdout_pixel_f1", fmt.Sprintf("画素 F1（評価用・%s）", yr), []string{"holdout", "pixel"}, "f1", held),
		metric("tune_object_f1", fmt.Sprintf("物体単位 F1（調整用・%s）", yr), []string{"tune", "object"}, "f1",
			tuned+"。倍率と閾値を選ぶのに使ったので、参考値"),
	}
	recallNote := "新築の正解データで測った値"
	if body["new_building_recall"] == nil {
		recallNote = "まだ測っていません。建物の抽出の再現率とは別の値"
	}
	metrics = append(metrics, Metric{Key: "new_building_recall", Label: "新築の再現率", Value: firstPresent(body, nil, "new_building_recall"), Note: recallNote})
	chosen, _ := body["chosen"].(map[string]any)
	for _, c := range []struct{ k, label string }{{"scale", "選んだ倍率"}, {"threshold", "選んだ閾値"}} {
		if f, ok := asFloat(chosen[c.k]); ok {
			v := pyjson.Float(f)
			note := "調整用の地区だけで選んだ値"
			if chosen["selected_by"] == "fixed" {
				note = "固定の値（このアプリの写真では確かめていない）"
			}
			metrics = append(metrics, Metric{Key: "chosen_" + c.k, Label: c.label, Value: &v, Note: note})
		}
	}
	title := "このアプリの精度（建物抽出の実測）"
	_, measured := body["holdout"]
	if !measured {
		title = "このアプリの精度（まだ測っていません）"
	}
	return AccuracyResult{
		Type: "accuracy", Title: title, Metrics: metrics,
		Provenance: store.AccuracyProvenanceForYear(tc.Run, year, measured),
	}, nil
}
