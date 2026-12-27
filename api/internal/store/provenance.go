package store

import (
	"encoding/json"
	"strconv"
	"strings"
)

// 結果の出どころ（Provenance）。仕様 §4.5: { source, photo_years, model, metric?, run_id, run_kind, note? }。backend/app/provenance.py と同じ。

// photoYears は、候補を決めるのに比べた 2 時点の写真の年。間の年は入らない（Run.PhotoYears）。
var photoYears = []int{2014, 2024}

// PanelYear は、太陽光パネルを調べた写真の年。
const PanelYear = 2024

const (
	sourceCandidates = "IGN（フランス国土地理院）の空中写真（BD ORTHO 2014・2024 年）から建物を抽出し、2 時点を比較した結果"
	sourcePanels     = "IGN（フランス国土地理院）の空中写真（BD ORTHO 2024 年）から太陽光パネルを検出した結果"
	sourceMeasured   = "%d 年の写真での建物抽出の評価"
	sourceUnmeasured = "建物抽出の評価（まだ測っていません）"

	noteSynthetic = "合成データ（テスト用）です。実データではありません。"

	notePanels = "このアプリの写真での検出の正しさは測っていない。"

	metricsMetric  = "物体単位 F1・画素 IoU"
	noteMeasured   = "数字は %d 年の写真で測った値。分類の閾値は未検証の初期値。"
	noteUnmeasured = "建物の抽出と新築の精度は、まだ測っていない。分類の閾値は未検証の初期値。"
)

// Provenance は、結果の出どころ。Metric と Note は、空なら書かない。
type Provenance struct {
	Source     string `json:"source"`
	PhotoYears []int  `json:"photo_years"`
	Model      string `json:"model"`
	RunID      string `json:"run_id"`
	RunKind    string `json:"run_kind"`
	Metric     string `json:"metric,omitempty"`
	Note       string `json:"note,omitempty"`
}

// CandidateProvenance は、候補・詳細の出どころ（写真 2014・2024 年）。
func CandidateProvenance(run Run) Provenance {
	return newProvenance(run, sourceCandidates, photoYears, "", "")
}

// CandidatePhotoProvenance は、候補 1 棟の写真（詳細・チャット）の出どころ。間の年の写真も見せるときは、候補を決めた 2 時点と分けて書く。
func CandidatePhotoProvenance(run Run, note string) Provenance {
	if len(run.MidYears) == 0 {
		return CandidateProvenanceWithNote(run, note)
	}
	mid := make([]string, len(run.MidYears))
	for i, y := range run.MidYears {
		mid[i] = strconv.Itoa(y)
	}
	source := sourceCandidates + "。最初に見つけた年は、" + strings.Join(mid, "・") + " 年の写真も使った結果"
	return newProvenance(run, source, run.PhotoYears(), "", note)
}

// EvalYear は、精度を測った写真の年（評価ファイルの year_compare.selected_on_year → protocol.year の整数）。
// 無ければ 2014（選んだ設定は 2014 年の抽出で決めている）。画面の lib/accuracy.ts の evalYearOf と同じ順。
func EvalYear(metrics json.RawMessage) int {
	var body map[string]json.RawMessage
	if json.Unmarshal(metrics, &body) == nil {
		for _, path := range [][2]string{{"year_compare", "selected_on_year"}, {"protocol", "year"}} {
			var block map[string]json.RawMessage
			if json.Unmarshal(body[path[0]], &block) != nil {
				continue
			}
			if y, err := strconv.Atoi(string(block[path[1]])); err == nil {
				return y
			}
		}
	}
	return 2014
}

func newProvenance(run Run, source string, years []int, metric, note string) Provenance {
	var notes []string
	if run.Kind == "synthetic" {
		notes = append(notes, noteSynthetic)
	}
	if note != "" {
		notes = append(notes, note)
	}
	model := run.Model
	if model == "" {
		model = "不明"
	}
	return Provenance{
		Source:     source,
		PhotoYears: append([]int(nil), years...),
		Model:      model,
		RunID:      run.RunID,
		RunKind:    run.Kind,
		Metric:     metric,
		Note:       strings.Join(notes, " "),
	}
}
