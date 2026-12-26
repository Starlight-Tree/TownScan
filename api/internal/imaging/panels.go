package imaging

import (
	"context"
	"fmt"
	"image"
	"image/color"
)

// 太陽光パネルの写真（GET /api/areas/{id}/panels/image）。地区の全体を、モデルが見たのと同じ細かさの写真（fineFolder）で出し、
// パネルを見つけた建物と、パネルの形に枠を描く。

// 枠の色は、候補の分類の色（styleFor）と重ならない組。画面の凡例（globals.css の --frame-*）と同じ値にする。
var (
	colorFrameBuilding = color.RGBA{R: 255, G: 255, B: 255, A: 255}
	colorFramePanel    = color.RGBA{R: 0, G: 229, B: 255, A: 255}
	colorFrameCasing   = color.RGBA{R: 16, G: 21, B: 28, A: 255}
)

// 枠の太さ（出力の画素。size によらず一定）。縁の上に、線を重ねる
const (
	buildingCasingWidth = 6.0
	buildingLineWidth   = 3.0
	panelCasingWidth    = 7.0
	panelLineWidth      = 4.0
	// 候補の写真（Render）に重ねる、パネルの枠
	candidatePanelCasingWidth = 5.0
	candidatePanelLineWidth   = 3.0
)

// PanelRef は、地区の枠つきの写真の URL。大きさは DefaultSize。
func PanelRef(areaID string) string {
	return fmt.Sprintf("/api/areas/%s/panels/image?size=%d", areaID, DefaultSize)
}

// PanelRequest は、地区 1 つの枠つきの写真の入力。Buildings・Panels は GeoJSON の Polygon か MultiPolygon（穴は描かない）。空なら写真だけ。
type PanelRequest struct {
	TileX, TileY      int
	Buildings, Panels [][]byte
	Size              int // 応答の画像の一辺（MinSize〜MaxSize）
}

// RenderPanels は、地区の全体（切り出さない）の PNG。エラーは Render と同じ。
func (r *Renderer) RenderPanels(ctx context.Context, q PanelRequest) ([]byte, error) {
	release, err := r.acquire(ctx, q.Size)
	if err != nil {
		return nil, err
	}
	defer release()

	tile, err := r.loadFrom(fineFolder, q.TileX, q.TileY)
	if err != nil {
		return nil, err
	}
	tilePx := tile.Bounds().Dx()
	box := image.Rect(0, 0, tilePx, tilePx)
	out := scaled(tile, box, q.Size)
	view := frameView{q.TileX, q.TileY, tilePx, box}
	for _, layer := range []struct {
		shapes       [][]byte
		casing, line float64
		color        color.RGBA
	}{
		{q.Buildings, buildingCasingWidth, buildingLineWidth, colorFrameBuilding},
		{q.Panels, panelCasingWidth, panelLineWidth, colorFramePanel},
	} {
		if err := r.drawFrames(out, layer.shapes, view, layer.casing, layer.line, layer.color); err != nil {
			return nil, err
		}
	}
	return encode(out)
}

// frameView は、出力の画像が、どのタイルのどの範囲か。box は、写真（一辺 tilePx）の中の切り出しの範囲。
type frameView struct {
	tileX, tileY, tilePx int
	box                  image.Rectangle
}

// drawFrames は、形（GeoJSON の Polygon か MultiPolygon）の外周に、縁（幅 casing）と線（幅 line）を描く。
func (r *Renderer) drawFrames(dst *image.RGBA, shapes [][]byte, v frameView, casing, line float64, col color.RGBA) error {
	var rings [][]point
	for _, shape := range shapes {
		outer, err := outerRings(shape, r.maxVertices)
		if err != nil {
			return err
		}
		for _, ring := range outer {
			pts, err := ringPoints(ring, v.tileX, v.tileY, v.tilePx, v.box, dst.Rect.Dx())
			if err != nil {
				return err
			}
			rings = append(rings, pts)
		}
	}
	// 縁を全部描いてから、線を描く（隣の形の縁が、線を隠さないように）
	for _, pts := range rings {
		strokePolyline(dst, pts, casing/2, colorFrameCasing, true)
	}
	for _, pts := range rings {
		strokePolyline(dst, pts, line/2, col, true)
	}
	return nil
}
