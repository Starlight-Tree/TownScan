package imaging

import (
	"context"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"path/filepath"
	"testing"
)

// 太陽光パネルの写真（panels.go）。写真は 512 px で、箱の座標は、ほかの検査と同じ「タイルを 256 画素とした位置」（出力の 512 px では 2 倍）。

func panelRenderer(t *testing.T) (*Renderer, string) {
	t.Helper()
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "2024_z19", "226249_105759.png"), encodePNG(t, gradientTile(512, blue2024)))
	return NewRenderer(dir), dir
}

func multiPolygon(t *testing.T, boxes ...rect) []byte {
	t.Helper()
	var parts []json.RawMessage
	for _, b := range boxes {
		var g struct {
			Coordinates json.RawMessage `json:"coordinates"`
		}
		if err := json.Unmarshal(b.geometry(tileX0, tileY0), &g); err != nil {
			t.Fatal(err)
		}
		parts = append(parts, g.Coordinates)
	}
	out, err := json.Marshal(map[string]any{"type": "MultiPolygon", "coordinates": parts})
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func renderPanels(t *testing.T, r *Renderer, q PanelRequest) *image.RGBA {
	t.Helper()
	q.TileX, q.TileY = tileX0, tileY0
	if q.Size == 0 {
		q.Size = 512
	}
	data, err := r.RenderPanels(context.Background(), q)
	if err != nil {
		t.Fatalf("RenderPanels: %v", err)
	}
	return decodePNG(t, data)
}

func TestRenderPanelsShowsTheWholeTileWithoutFramesWhenNothingWasFound(t *testing.T) {
	r, _ := panelRenderer(t)
	img := renderPanels(t, r, PanelRequest{})
	for _, p := range [][2]int{{0, 0}, {511, 0}, {0, 511}, {511, 511}, {256, 100}} { // 傾斜の写真: R=列・G=行（どちらも 512 画素で 0〜255）
		want := color.RGBA{R: uint8(p[0] / 2), G: uint8(p[1] / 2), B: blue2024, A: 255}
		if got := pixel(img, p[0], p[1]); got != want {
			t.Errorf("%v = %v, 期待 %v（切り出さず、同じ大きさなら画素も変えない）", p, got, want)
		}
	}
	for _, size := range []int{MinSize, MaxSize} {
		if b := renderPanels(t, r, PanelRequest{Size: size}).Bounds(); b.Dx() != size || b.Dy() != size {
			t.Errorf("size=%d: %v", size, b)
		}
	}
}

// 縦の辺を横に切った 1 行で、縁・線・縁の幅を確かめる
func TestRenderPanelsDrawsTheFramesInOrder(t *testing.T) {
	r, _ := panelRenderer(t)
	building := rect{50, 50, 150, 150}
	left, right := rect{70, 70, 90, 90}, rect{110, 70, 130, 90}
	img := renderPanels(t, r, PanelRequest{Buildings: [][]byte{building.geometry(tileX0, tileY0)}, Panels: [][]byte{multiPolygon(t, left, right)}})
	width := func(center, y int) (casing, line int) {
		for x := center - 8; x < center+8; x++ {
			switch pixel(img, x, y) {
			case colorFrameCasing:
				casing++
			case colorFrameBuilding, colorFramePanel:
				line++
			}
		}
		return casing, line
	}
	if c, l := width(100, 250); c != 3 || l != 3 || pixel(img, 100, 250) != colorFrameBuilding { // 縁 6 px のうち、中の 3 px が白
		t.Errorf("建物の枠: 縁 %d px・線 %d px・色 %v", c, l, pixel(img, 100, 250))
	}
	// MultiPolygon は、全部の部分の外周を描く
	for _, x := range []int{140, 180, 220, 260} {
		if c, l := width(x, 160); c != 3 || l != 4 || pixel(img, x, 160) != colorFramePanel { // 縁 7 px のうち、中の 4 px が水色
			t.Errorf("パネルの枠 x=%d: 縁 %d px・線 %d px・色 %v", x, c, l, pixel(img, x, 160))
		}
	}
	// パネルの枠は、建物の枠の上に描く。隣のパネルの縁は、線を隠さない
	img = renderPanels(t, r, PanelRequest{
		Buildings: [][]byte{building.geometry(tileX0, tileY0)},
		Panels:    [][]byte{rect{50, 70, 90, 90}.geometry(tileX0, tileY0), rect{90, 70, 110, 90}.geometry(tileX0, tileY0)},
	})
	if got := pixel(img, 100, 160); got != colorFramePanel {
		t.Errorf("建物の辺に重なるパネル = %v", got)
	}
	if got := pixel(img, 170, 140); got != colorFramePanel {
		t.Errorf("隣り合うパネルの線 = %v", got)
	}
}

func TestRenderPanelsErrors(t *testing.T) {
	r, dir := panelRenderer(t)
	ctx := context.Background()
	q := PanelRequest{TileX: tileX0, TileY: tileY0, Size: 512}
	reason := func(r *Renderer, q PanelRequest) string {
		_, err := r.RenderPanels(ctx, q)
		got, ok := tileErrReason(err)
		if !ok {
			t.Errorf("*TileError のはず: %v", err)
		}
		return got
	}
	// z18 の写真（2024/）があっても、細かい写真が無ければ「無い」
	writeTiles(t, dir, tileX0+1, tileY0)
	other := q
	other.TileX++
	if got := reason(r, other); got != reasonMissing {
		t.Errorf("細かい写真が無い: %s", got)
	}
	if got := reason(NewRenderer(""), q); got != reasonMissing {
		t.Errorf("置き場が無い: %s", got)
	}
	for name, bad := range map[string]PanelRequest{
		"size":  {TileX: tileX0, TileY: tileY0, Size: MaxSize + 1},
		"建物の形":  {TileX: tileX0, TileY: tileY0, Size: 512, Buildings: [][]byte{[]byte(`{"type":"Point","coordinates":[1,2]}`)}},
		"パネルの形": {TileX: tileX0, TileY: tileY0, Size: 512, Panels: [][]byte{[]byte(`{"type":"MultiPolygon","coordinates":[[[1]]]}`)}},
		"遠すぎる":  {TileX: tileX0, TileY: tileY0, Size: 512, Panels: [][]byte{rect{0, 0, 1e6, 1e6}.geometry(tileX0, tileY0)}},
	} {
		if _, err := r.RenderPanels(ctx, bad); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	canceled, cancel := context.WithCancel(ctx)
	cancel()
	r.sem = make(chan struct{}) // 順番待ちのまま
	if _, err := r.RenderPanels(canceled, q); !errors.Is(err, context.Canceled) {
		t.Errorf("取り消し: %v", err)
	}
}
