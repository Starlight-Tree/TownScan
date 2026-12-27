package handlers

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strconv"

	"townscan/api/internal/apierr"
	"townscan/api/internal/httpx"
	"townscan/api/internal/imaging"
	"townscan/api/internal/store"
)

// 検出画像の引数の検証（year は imaging.Years のどれか、size は 64〜1024）
var (
	yearLiteral = photoYearLiteral()
	sizeRange   = httpx.IntRange{Ge: imaging.MinSize, Le: imaging.MaxSize}
)

func photoYearLiteral() httpx.Literal {
	out := make(httpx.Literal, len(imaging.Years))
	for i, y := range imaging.Years {
		out[i] = strconv.Itoa(y)
	}
	return out
}

// imageAPI は、GET /api/candidates/{id}/image と GET /api/areas/{id}/panels/image。写真は TILES_DIR から読む。
type imageAPI struct {
	*api
	renderer *imaging.Renderer
}

// registerImage は、写真のルート（候補の切り出しと、地区のパネル）を足す。
func (a *api) registerImage(rt *httpx.Router) {
	h := &imageAPI{api: a, renderer: imaging.NewRenderer(a.d.TilesDir)}
	rt.Handle(http.MethodGet, "/api/candidates/{candidate_id}/image", h.get)
	rt.Handle(http.MethodGet, "/api/areas/{area_id}/panels/image", h.panels)
}

// imageSize は、size の検証（無ければ既定の大きさ）。
func imageSize(q httpx.Query, errs *httpx.Errors) int {
	v, ok := q.Get("size")
	if !ok {
		return imaging.DefaultSize
	}
	n, msg := sizeRange.Check(v)
	if msg != "" {
		errs.Add("query", "size", msg)
	}
	return int(n)
}

// writePNG は、作った画像を書く。
func writePNG(w http.ResponseWriter, png []byte) {
	hd := w.Header()
	hd.Set("Content-Type", "image/png")
	hd.Set("Content-Length", strconv.Itoa(len(png)))
	hd.Set("Cache-Control", "private, max-age=60") // 利用者ごとの写真ではないが、共有のキャッシュには載せない
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(png)
}

// panels は、地区の全体の写真（パネルを見つけた建物と、パネルの枠つき。2024 年だけ）。順序は、
// 検証（422）→ run が無ければ 503 → 地区が無ければ 404 → パネルを調べていなければ 404（panels_not_examined）→ 写真を用意できなければ 404（tile_not_found）。
func (h *imageAPI) panels(w http.ResponseWriter, r *http.Request, p httpx.Params) {
	var errs httpx.Errors
	id := p["area_id"]
	if msg := areaIDPattern.Check(id); msg != "" {
		errs.Add("path", "area_id", msg)
	}
	size := imageSize(httpx.ParseQuery(r.URL.RawQuery), &errs)
	if e := errs.Err(); e != nil {
		httpx.WriteError(w, e)
		return
	}
	run := h.requireRun(w, r)
	if run == nil {
		return
	}
	area, err := h.d.Store.GetAreaPanels(r.Context(), run.RunID, id)
	switch {
	case err != nil:
		h.fail(w, err)
		return
	case area == nil:
		httpx.WriteError(w, apierr.AreaNotFound())
		return
	case run.Panels == nil:
		httpx.WriteError(w, apierr.PanelsNotExamined())
		return
	}
	png, err := h.renderer.RenderPanels(r.Context(), imaging.PanelRequest{
		TileX: int(area.TileX), TileY: int(area.TileY), Buildings: rawBytes(area.Buildings), Panels: rawBytes(area.Panels), Size: size,
	})
	if err != nil {
		h.imageFail(w, store.PanelYear, err)
		return
	}
	writePNG(w, png)
}

func rawBytes(in []json.RawMessage) [][]byte {
	out := make([][]byte, len(in))
	for i, b := range in {
		out[i] = b
	}
	return out
}

// get は、候補の写真の切り出し（輪郭つきの PNG）。順序は Python と同じ:
// 検証（422。candidate_id → year → size → panels の順に集める）→ run が無ければ 503 → 候補が無ければ 404 → 写真を用意できなければ 404（tile_not_found）。
// panels=true なら、候補に結びついたパネルの枠を重ねる。2024 年でない写真・パネルの無い候補・パネルを調べていない解析結果では、枠なしの同じ写真。
func (h *imageAPI) get(w http.ResponseWriter, r *http.Request, p httpx.Params) {
	var errs httpx.Errors
	id := p["candidate_id"]
	if msg := candidateIDPattern.Check(id); msg != "" {
		errs.Add("path", "candidate_id", msg)
	}
	q := httpx.ParseQuery(r.URL.RawQuery)
	year := 0
	if v, ok := q.Get("year"); !ok {
		errs.Add("query", "year", pdFieldRequired)
	} else if msg := yearLiteral.Check(v); msg != "" {
		errs.Add("query", "year", msg)
	} else {
		year, _ = strconv.Atoi(v) // 許可リストの文字列だけが来る
	}
	size := imageSize(q, &errs)
	panels := false
	if v, ok := q.Get("panels"); ok {
		if msg := trueLiteral.Check(v); msg != "" {
			errs.Add("query", "panels", msg)
		}
		panels = true
	}
	if e := errs.Err(); e != nil {
		httpx.WriteError(w, e)
		return
	}

	run := h.requireRun(w, r)
	if run == nil {
		return
	}
	cand := h.requireCandidate(w, r, run, id)
	if cand == nil {
		return
	}

	var panel []byte
	if panels && year == store.PanelYear && run.Panels != nil && cand.Panel != nil {
		panel = cand.Panel.Geometry
	}
	png, err := h.renderer.Render(r.Context(), imaging.Request{
		Year: year, TileX: int(cand.TileX), TileY: int(cand.TileY),
		BBox:     [4]float64{float64(cand.BBox[0]), float64(cand.BBox[1]), float64(cand.BBox[2]), float64(cand.BBox[3])},
		Geometry: cand.Geometry,
		Class:    cand.Class,
		Panel:    panel,
		Size:     size,
	})
	if err != nil {
		h.imageFail(w, year, err)
		return
	}
	writePNG(w, png)
}

// imageFail は、画像を作れなかったときの応答。写真を用意できなければ 404 tile_not_found（理由は固定の文。パスを含まない）、
// ほかは 500 / 503（fail）。
func (h *imageAPI) imageFail(w http.ResponseWriter, year int, err error) {
	var te *imaging.TileError
	switch {
	case errors.As(err, &te):
		httpx.WriteError(w, apierr.New(http.StatusNotFound, "tile_not_found", fmt.Sprintf("%d 年の写真を用意できません（%s）", year, te.Reason)))
	case errors.Is(err, imaging.ErrInvalid):
		// 候補・パネルの外接矩形や形が不正（DB の値の誤り）。値は出さず、種類だけ記録する
		h.logf("検出画像を作れません: %v", err)
		httpx.WriteError(w, apierr.Internal())
	default:
		h.fail(w, err) // 待っているあいだにクライアントが切った（context.Canceled）・想定外
	}
}
