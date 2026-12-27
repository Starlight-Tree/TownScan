// Package handlers は、読み取りのエンドポイント（backend/app/routes.py の GET /api/health・/api/areas・/api/candidates・
// /api/candidates.geojson・/api/candidates/{candidate_id}・/api/metrics）と、太陽光パネルの形（GET /api/panels.geojson）、認証（GET /api/me。me.go）。
//
// 応答の JSON のキー・型・並び順・件数の上限・検証エラーの形と文言・ページ分け・null の扱い・Content-Type は、Python の API と同じ。
// 検証 →（run が無ければ 503）→ 問い合わせ →（無ければ 404）の順も同じ。
// パネルの項目（panels・has_panel・panel）は、パネルを調べた解析結果（Run.Panels がある）だけに出す。調べていないことと、0 棟を区別するため。
// 検出画像（GET /api/candidates/{id}/image・/api/areas/{id}/panels/image。image.go）と、チャット（POST /api/chat。chat.go。Deps.Chat が nil なら、このルートは作らない）も、ここにある。
package handlers

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"townscan/api/internal/apierr"
	"townscan/api/internal/httpx"
	"townscan/api/internal/imaging"
	"townscan/api/internal/pyjson"
	"townscan/api/internal/store"
)

// Reader は、ハンドラーが DB に求めること。*store.Store が満たす。テストは偽の実装を差し込む。
type Reader interface {
	CurrentRun(ctx context.Context) (*store.Run, error)
	RunCounts(ctx context.Context, runID string) (store.Counts, error)
	ListAreas(ctx context.Context, runID string) ([]store.Area, error)
	ListCandidates(ctx context.Context, runID string, f store.Filter, sort store.Sort, limit, offset int) (int64, []store.Summary, error)
	CandidateFeatures(ctx context.Context, runID string, f store.Filter) ([]store.Feature, error)
	GetCandidate(ctx context.Context, runID, candidateID string) (*store.Candidate, error)
	GetMetrics(ctx context.Context, runID string) (json.RawMessage, error)
	GetAreaPanels(ctx context.Context, runID, areaID string) (*store.AreaPanels, error)
	PanelFeatures(ctx context.Context, runID string) ([]store.PanelFeature, error)
}

var _ Reader = (*store.Store)(nil)

// Deps は、ハンドラーが使うもの。
type Deps struct {
	Store Reader
	// /api/me のログインの確認。nil ならログインは未設定（/api/me は 503。ほかの入口は影響を受けない）。どの入口も、ログインを要求しない
	Auth Authenticator
	// /api/health が返す LLM の名前（"claude"・"gemini"・"mock"）。LLMModel は、mock でないときだけ返す（鍵は持たない）
	LLMProvider string
	LLMModel    string
	// 検出画像の写真タイルの置き場（TILES_DIR）。空なら、どの写真も無い扱い（404 tile_not_found）
	TilesDir string
	// POST /api/chat を行うもの。nil なら、このルートは作らない（chat.go）
	Chat Chatter
	// 会話の履歴（history.go）。nil なら、履歴の 3 本は作らず、POST /api/chat は conversation_id を見ない
	History HistoryStore
	Logf    httpx.Logf
}

// 検証の形（routes.py の AREA_ID_PATTERN・CANDIDATE_ID_PATTERN・ClassKey・Query の範囲）
var (
	areaIDPattern      = httpx.NewPattern(`^z[0-9]{1,2}-[0-9]{1,7}-[0-9]{1,7}$`)
	candidateIDPattern = httpx.NewPattern(`^c-[0-9]{1,7}-[0-9]{1,7}-[0-9]{1,7}$`)
	classLiteral       = httpx.Literal(store.ClassKeys)
	sortLiteral        = httpx.Literal{string(store.SortAreaDesc), string(store.SortAreaAsc)}
	trueLiteral        = httpx.Literal{"true"} // 付けるか付けないかだけの引数（with_panels・panels）
	limitRange         = httpx.IntRange{Ge: 1, Le: 500}
	offsetRange        = httpx.IntRange{Ge: 0, Le: 1_000_000}
)

const defaultLimit = 50

// New は、読み取りのルートを持つルーターを返す。
func New(d Deps) *httpx.Router {
	a := &api{d}
	rt := &httpx.Router{}
	rt.Handle(http.MethodGet, "/api/health", a.health)
	rt.Handle(http.MethodGet, "/api/areas", a.areas)
	rt.Handle(http.MethodGet, "/api/candidates", a.candidates)
	rt.Handle(http.MethodGet, "/api/candidates.geojson", a.candidatesGeoJSON)
	rt.Handle(http.MethodGet, "/api/panels.geojson", a.panelsGeoJSON)
	rt.Handle(http.MethodGet, "/api/candidates/{candidate_id}", a.candidateDetail)
	rt.Handle(http.MethodGet, "/api/metrics", a.metrics)
	rt.Handle(http.MethodGet, "/api/me", a.me)
	a.registerImage(rt)    // GET /api/candidates/{candidate_id}/image・/api/areas/{area_id}/panels/image（image.go）
	a.addChatRoute(rt)     // POST /api/chat（chat.go。Deps.Chat が nil なら作らない）
	a.addHistoryRoutes(rt) // GET・DELETE /api/conversations…（history.go。Deps.History が nil なら作らない）
	return rt
}

type api struct{ d Deps }

func (a *api) logf(format string, args ...any) {
	if a.d.Logf != nil {
		a.d.Logf(format, args...)
	}
}

// fail は、DB・書き出しのエラーを応答にする。DB に届かなければ 503（db_unavailable）、それ以外は 500。
// ログに出すのは型（と SQLSTATE）だけ。エラーの文には、値・接続先が入りうる。
func (a *api) fail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, context.Canceled):
		return // クライアントが切った。書く相手がいない
	case errors.Is(err, store.ErrUnavailable):
		a.logf("DB に接続できません: %s", store.Kind(err))
		httpx.WriteError(w, apierr.DBUnavailable())
	default:
		a.logf("想定外のエラー: %s", store.Kind(err))
		httpx.WriteError(w, apierr.Internal())
	}
}

// requireRun は、現在の run。無ければ 503（no_data）を書いて nil。エラーのときも書いて nil。
func (a *api) requireRun(w http.ResponseWriter, r *http.Request) *store.Run {
	run, err := a.d.Store.CurrentRun(r.Context())
	if err != nil {
		a.fail(w, err)
		return nil
	}
	if run == nil {
		httpx.WriteError(w, apierr.NoData())
		return nil
	}
	return run
}

// requireCandidate は、run の候補 1 件。無ければ 404（candidate_not_found）を書いて nil。エラーのときも書いて nil。
func (a *api) requireCandidate(w http.ResponseWriter, r *http.Request, run *store.Run, id string) *store.Candidate {
	cand, err := a.d.Store.GetCandidate(r.Context(), run.RunID, id)
	if err != nil {
		a.fail(w, err)
		return nil
	}
	if cand == nil {
		httpx.WriteError(w, apierr.CandidateNotFound())
		return nil
	}
	return cand
}

// writeJSON は、JSON を書く。本文を作れなかったら 500。
func (a *api) writeJSON(w http.ResponseWriter, contentType string, v any) {
	if err := httpx.WriteJSON(w, http.StatusOK, contentType, v); err != nil {
		a.fail(w, err)
	}
}

// ---- GET /api/health ----

type runInfo struct {
	RunID     string `json:"run_id"`
	Kind      string `json:"kind"`
	CreatedAt string `json:"created_at"`
}

type healthBody struct {
	Status   string       `json:"status"`
	DB       string       `json:"db"`
	LLM      string       `json:"llm"`
	Run      *runInfo     `json:"run"`
	Counts   store.Counts `json:"counts"`
	LLMModel *string      `json:"llm_model,omitempty"`
}

func (a *api) health(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	body := healthBody{Status: "ok", DB: "ok", LLM: a.d.LLMProvider}
	if a.d.LLMProvider != "mock" {
		m := a.d.LLMModel // モデル名は出してよい（鍵は出さない）
		body.LLMModel = &m
	}
	// ヘルスチェックは、原因を問わず「DB が使えない」と返す
	run, err := a.d.Store.CurrentRun(r.Context())
	if err == nil && run != nil {
		body.Run = &runInfo{RunID: run.RunID, Kind: run.Kind, CreatedAt: run.CreatedAtISO()}
		body.Counts, err = a.d.Store.RunCounts(r.Context(), run.RunID)
	}
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return
		}
		a.logf("health: DB に届きません: %s", store.Kind(err))
		body.Status, body.DB = "error", "error"
		if werr := httpx.WriteJSON(w, http.StatusServiceUnavailable, httpx.ContentTypeJSON, body); werr != nil {
			a.fail(w, werr)
		}
		return
	}
	a.writeJSON(w, httpx.ContentTypeJSON, body)
}

// ---- GET /api/areas ----

func (a *api) areas(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	items, err := a.d.Store.ListAreas(r.Context(), run.RunID)
	if err != nil {
		a.fail(w, err)
		return
	}
	if items == nil {
		items = []store.Area{}
	}
	if run.Panels == nil {
		for i := range items {
			items[i].Panels = nil
		}
	}
	a.writeJSON(w, httpx.ContentTypeJSON, items)
}

// ---- GET /api/candidates ----

// filterParams は、area_id・cls（候補の絞り込み）の検証。宣言の順（area_id, cls）に検証し、エラーは errs に足す。
func filterParams(q httpx.Query, errs *httpx.Errors) store.Filter {
	var f store.Filter
	if v, ok := q.Get("area_id"); ok {
		if msg := areaIDPattern.Check(v); msg != "" {
			errs.Add("query", "area_id", msg)
		} else {
			f.AreaIDs = []string{v}
		}
	}
	if v, ok := q.Get("cls"); ok {
		if msg := classLiteral.Check(v); msg != "" {
			errs.Add("query", "cls", msg)
		} else {
			f.Class = v
		}
	}
	return f
}

func (a *api) candidates(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	q := httpx.ParseQuery(r.URL.RawQuery)
	var errs httpx.Errors
	f := filterParams(q, &errs)
	if v, ok := q.Get("with_panels"); ok {
		if msg := trueLiteral.Check(v); msg != "" {
			errs.Add("query", "with_panels", msg)
		}
		f.WithPanels = true
	}
	sort := store.SortAreaDesc
	if v, ok := q.Get("sort"); ok {
		if msg := sortLiteral.Check(v); msg != "" {
			errs.Add("query", "sort", msg)
		} else {
			sort = store.Sort(v)
		}
	}
	limit, offset := defaultLimit, 0
	if v, ok := q.Get("limit"); ok {
		n, msg := limitRange.Check(v)
		if msg != "" {
			errs.Add("query", "limit", msg)
		}
		limit = int(n)
	}
	if v, ok := q.Get("offset"); ok {
		n, msg := offsetRange.Check(v)
		if msg != "" {
			errs.Add("query", "offset", msg)
		}
		offset = int(n)
	}
	if e := errs.Err(); e != nil {
		httpx.WriteError(w, e)
		return
	}
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	if f.WithPanels && run.Panels == nil {
		httpx.WriteError(w, apierr.PanelsNotExamined())
		return
	}
	total, items, err := a.d.Store.ListCandidates(r.Context(), run.RunID, f, sort, limit, offset)
	if err != nil {
		a.fail(w, err)
		return
	}
	if items == nil {
		items = []store.Summary{}
	}
	a.writeJSON(w, httpx.ContentTypeJSON, struct {
		Total int64           `json:"total"`
		Items []store.Summary `json:"items"`
	}{total, items})
}

// ---- GET /api/candidates.geojson ----

func (a *api) candidatesGeoJSON(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	var errs httpx.Errors
	f := filterParams(httpx.ParseQuery(r.URL.RawQuery), &errs)
	if e := errs.Err(); e != nil {
		httpx.WriteError(w, e)
		return
	}
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	features, err := a.d.Store.CandidateFeatures(r.Context(), run.RunID, f)
	if err != nil {
		a.fail(w, err)
		return
	}
	if features == nil {
		features = []store.Feature{}
	}
	if run.Panels == nil {
		for i := range features {
			features[i].Properties.HasPanel = nil
		}
	}
	a.writeJSON(w, httpx.ContentTypeGeoJSON, struct {
		Type     string          `json:"type"`
		Features []store.Feature `json:"features"`
	}{"FeatureCollection", features})
}

// ---- GET /api/panels.geojson ----

// panelsGeoJSON は、パネルの形（建物に結びついた物だけ）。順序は、run が無ければ 503 → パネルを調べていなければ 404 → 問い合わせ。
func (a *api) panelsGeoJSON(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	if run.Panels == nil {
		httpx.WriteError(w, apierr.PanelsNotExamined())
		return
	}
	features, err := a.d.Store.PanelFeatures(r.Context(), run.RunID)
	if err != nil {
		a.fail(w, err)
		return
	}
	if features == nil {
		features = []store.PanelFeature{}
	}
	a.writeJSON(w, httpx.ContentTypeGeoJSON, struct {
		Type     string               `json:"type"`
		Features []store.PanelFeature `json:"features"`
	}{"FeatureCollection", features})
}

// ---- GET /api/candidates/{candidate_id} ----

// candidateDetail は、詳細。Summary の項目のあとに、根拠・形・説明・画像の URL・出どころ（Python の dict の並びと同じ）。
// 写真の切り出しに要る地区のタイル番号（tile_x・tile_y）は、応答に含めない。
type candidateDetail struct {
	store.Summary
	Evidence       json.RawMessage        `json:"evidence"`
	Geometry       json.RawMessage        `json:"geometry"`
	ExplanationKey string                 `json:"explanation_key"`
	Explanation    string                 `json:"explanation"`
	Panel          **store.CandidatePanel `json:"panel,omitempty"` // nil なら項目を出さない（調べていない）。中身が nil なら null（見つけていない）
	Images         []imaging.Ref          `json:"images"`
	Provenance     store.Provenance       `json:"provenance"`
}

func (a *api) candidateDetail(w http.ResponseWriter, r *http.Request, p httpx.Params) {
	var errs httpx.Errors
	id := p["candidate_id"]
	if msg := candidateIDPattern.Check(id); msg != "" {
		errs.Add("path", "candidate_id", msg)
	}
	if e := errs.Err(); e != nil {
		httpx.WriteError(w, e)
		return
	}
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	cand := a.requireCandidate(w, r, run, id)
	if cand == nil {
		return
	}
	detail := candidateDetail{
		Summary:        cand.Summary,
		Evidence:       cand.Evidence,
		Geometry:       cand.Geometry,
		ExplanationKey: cand.Reason,
		Explanation:    store.Explanation(cand.Reason),
		Images:         imaging.Refs(cand.ID, run.PhotoYears()),
		Provenance:     store.CandidatePhotoProvenance(*run, ""),
	}
	if run.Panels != nil {
		detail.Panel = &cand.Panel
	}
	a.writeJSON(w, httpx.ContentTypeJSON, detail)
}

// ---- GET /api/metrics ----

func (a *api) metrics(w http.ResponseWriter, r *http.Request, _ httpx.Params) {
	run := a.requireRun(w, r)
	if run == nil {
		return
	}
	raw, err := a.d.Store.GetMetrics(r.Context(), run.RunID)
	if err != nil {
		a.fail(w, err)
		return
	}
	if raw == nil {
		httpx.WriteError(w, apierr.MetricsNotFound())
		return
	}
	// {**body, "provenance": prov}: body のキーの並びを保ち、provenance は（body に同名があればその位置で）置き換えるか末尾に足す
	obj, err := pyjson.ParseObject(raw)
	if err != nil {
		a.fail(w, err)
		return
	}
	prov, err := pyjson.Marshal(store.AccuracyProvenanceForYear(*run, store.EvalYear(raw), obj.Has("holdout")))
	if err != nil {
		a.fail(w, err)
		return
	}
	obj.Set("provenance", prov)
	if p := run.Panels; p != nil {
		panels, err := pyjson.Marshal(struct {
			Model         string        `json:"model,omitempty"`
			ModelRevision string        `json:"model_revision,omitempty"`
			CoreThreshold *pyjson.Float `json:"core_threshold,omitempty"`
			MinCoreM2     *pyjson.Float `json:"min_core_m2,omitempty"`
		}{p.Model, p.ModelRevision, p.CoreThreshold, p.MinCoreM2})
		if err != nil {
			a.fail(w, err)
			return
		}
		obj.Set("panels", panels)
	}
	a.writeJSON(w, httpx.ContentTypeJSON, obj)
}
