"""アプリの地区の写真（IGN のタイル。2024 年の z19）に、屋根の太陽光パネルの分割モデルをかける（NVIDIA の GPU か、Mac の GPU で実行する。plan の §4.2 の段 1）。

パネルが見つかるかを目で見る小さな試し。アプリと解析結果 fr2 は変えない。
モデル: gabrielkasmi/bdappv-models の deeplab_ign_best.pth（条件は ADR 0017）。
組み立てと前処理: 配布元の model.py・train/dataset.py・train/evaluate.py を読み、同じ形を torchvision で作る（コードは写していない）。
  - DeepLabV3-ResNet101。出力は 1 チャンネルで、sigmoid がパネルの確率。
  - 配布元は、名前か形が合わない重みを黙って飛ばす。ここでは、使わない補助の層のほかは、合わなければ止める。
入力: z18 の地区 1 つを覆う z19 の 4 枚（256 px。県 92 の緯度で約 0.2 m/px）を、512×512 に並べる。拡大も縮小もしない。
  建物の確率（infer_flairhub_app.py の 512×512）と、同じ升目に重なる。
出力: panel_2024_{x}_{y}.npy（パネルの確率。float16・512×512）・photo_2024_{x}_{y}.png（並べた写真）・meta.json。x・y は z18 の番号。

PART は setup・infer・pack。TILES は z18 の地区の {"x", "y"} の一覧。
実行役は colab_source(PART, TILES) の文字列を実行する。先頭に行が付くので、このファイルでは from __future__ を使わない。
取り出したあとは、手元で照合して展開し、枠を重ねた画像を作る（repo の直下で。overlay には requirements.txt の依存が要る）:
  python3 -B -m pipeline.colab.infer_panels_app unpack <取り出したフォルダ> data/townscan/pv1/colab
  python3 -B -m pipeline.colab.infer_panels_app overlay data/townscan/pv1/colab data/townscan/fr2/out/buildings_2024.geojson data/townscan/pv1/overlay
"""

import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

try:
    import infer_flairhub_app as photos  # Colab: colab_source が先に読み込む
except ModuleNotFoundError:
    from pipeline.colab import infer_flairhub_app as photos

base = photos.base

MODEL = {
    "repo": "gabrielkasmi/bdappv-models",
    "revision": "06f6e5e82b4a0b46a484e71b7131f5400864fa24",
    "file": "deeplab_ign_best.pth",
    "bytes": 244_619_441,
    "sha256": "bd31838b45f0b9cbb635c5e8cbd3546b76b8bee117f8f9dc11421de11ad8f431",
}
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
THRESHOLD = 0.5  # 配布元の評価と同じ固定の値。画像を見て変えない
YEAR = 2024
ZOOM = 19
GRID = 2 ** (ZOOM - photos.ZOOM)  # z18 の 1 枚は、z19 の 2×2 枚
PHOTO_PX = GRID * photos.TILE_PX
MODEL_PATH = "/content/panel_model.pth"
OUT_DIR = "/content/panel_probs"
PACK_DIR = "/content/panel_pack"
UNUSED_PREFIX = "aux_classifier."  # 学習のときだけ使う補助の出力
_OUTPUT_RE = re.compile(r"^(panel_2024_\d+_\d+\.npy|photo_2024_\d+_\d+\.png|meta\.json)$")
VIEW_SCALE = 2  # 重ねた画像の拡大
PANEL_COLOR = (255, 0, 0)
BUILDING_COLOR = (255, 220, 0)


def colab_source(part, tiles):
    return photos.bundle(__file__, ("infer_fotbcd", "infer_flairhub", "infer_flairhub_app"), part, tiles)


def child_tiles(x, y):
    """z18 の地区を覆う z19 のタイル [(x, y, 並べる左端の画素, 上端の画素)]。北西・北東・南西・南東の順。"""
    return [
        (GRID * x + col, GRID * y + row, col * photos.TILE_PX, row * photos.TILE_PX) for row in range(GRID) for col in range(GRID)
    ]


def fetch_photo(x, y, *, fetch, sleep):
    """z18 の地区の 512×512 の写真と、取得の記録。取れないか、大きさの違うタイルがあれば、そこで止める。"""
    from PIL import Image

    photo = Image.new("RGB", (PHOTO_PX, PHOTO_PX))
    records = []
    for tx, ty, left, top in child_tiles(x, y):
        try:
            data = fetch(photos.tile_url(YEAR, tx, ty, ZOOM))
        finally:
            sleep(photos.INTERVAL_S)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if img.size != (photos.TILE_PX, photos.TILE_PX):
            raise ValueError(f"タイルの大きさが違う: {img.size}（z{ZOOM} x={tx} y={ty}）")
        photo.paste(img, (left, top))
        records.append(
            {"year": YEAR, "z": ZOOM, "x": tx, "y": ty, "bytes": len(data), "source_sha256": hashlib.sha256(data).hexdigest()}
        )
    return photo, records


def model_input(photo):
    """写真 → (512, 512, 3) の float32（正規化済み）。"""
    import numpy as np

    return (np.asarray(photo, dtype=np.float32) / 255 - np.array(MEAN, np.float32)) / np.array(STD, np.float32)


def run_infer(areas, out_dir, predict, *, fetch=photos.fetch_tile, sleep=time.sleep):
    """地区の順に、4 枚を取得して並べ、推論して保存する。取得の記録を返す。"""
    import numpy as np

    if not areas:
        raise ValueError("TILES が空")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for area in areas:
        x, y = area["x"], area["y"]
        photo, fetched = fetch_photo(x, y, fetch=fetch, sleep=sleep)
        probs = np.asarray(predict(model_input(photo)[None]))
        if probs.shape != (1, PHOTO_PX, PHOTO_PX):
            raise ValueError(f"推論の出力の形が違う: {probs.shape}")
        if not (np.isfinite(probs).all() and probs.min() >= 0 and probs.max() <= 1):
            raise ValueError("推論の出力が 0〜1 の外か、NaN がある")
        photo.save(out / f"photo_{YEAR}_{x}_{y}.png")
        base._save(out / f"panel_{YEAR}_{x}_{y}.npy", probs[0].astype(np.float16))
        records += fetched
    return records


def write_meta(out_dir, environment, areas, records):
    meta = {
        "target": "solar_panel",
        "model": MODEL["repo"],
        "model_revision": MODEL["revision"],
        "model_file": MODEL["file"],
        "model_sha256": MODEL["sha256"],
        "architecture": "torchvision deeplabv3_resnet101 (1 output)",
        "probability": "sigmoid",
        "normalization": {"input": "RGB 0-1", "mean": list(MEAN), "std": list(STD)},
        "resize": "none",
        "source": f"{photos.IGN_WMTS} (WMTS z{ZOOM}, image/jpeg)",
        "layers": {str(YEAR): photos.LAYERS[YEAR][0]},
        "photo": f"z{ZOOM} の {GRID}×{GRID} 枚を並べた {PHOTO_PX} px（z{photos.ZOOM} のタイル 1 枚の範囲）",
        "areas": [{"x": a["x"], "y": a["y"]} for a in areas],
        "tiles": records,
        **environment,
    }
    Path(out_dir, "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pack(out_dir, pack_dir):
    """出力を tar にする。地区 1 つにつき、写真と確率の 2 つがそろっていなければ止める。"""
    meta_path = Path(out_dir, "meta.json")
    if not meta_path.is_file():
        raise ValueError("meta.json が無い。推論（PART=infer）が終わっていない")
    areas = json.loads(meta_path.read_text(encoding="utf-8"))["areas"]
    return base.pack(out_dir, pack_dir, output_re=_OUTPUT_RE, expected=len(areas) * 2 + 1)


def unpack(pack_dir, dest_dir):
    return base.unpack(pack_dir, dest_dir, output_re=_OUTPUT_RE)


def used_weights(state):
    """推論に使う重みだけを残す。ほかの名前や形の違いは、strict=True の読み込みが止める。"""
    return {name: value for name, value in state.items() if not name.startswith(UNUSED_PREFIX)}


def _load_predict():
    """GPU にモデルを読み込んで、predict と、記録する実行環境を返す。"""
    import numpy as np
    import torch
    import torchvision
    from torchvision.models.segmentation import deeplabv3_resnet101

    device, device_name = photos.flair.pick_device(torch)
    if not base._matches(MODEL_PATH, MODEL["bytes"], MODEL["sha256"]):
        raise RuntimeError("モデルの重みが無いか、違う。先に PART=setup を実行する")
    # weights_backbone=None: 省くと、使わない ImageNet の重みを取りに行く
    model = deeplabv3_resnet101(weights=None, weights_backbone=None, num_classes=1, aux_loss=False)
    state = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)  # ファイルに入ったコードを動かさない
    model.load_state_dict(used_weights(state), strict=True)
    model.to(device).eval()

    def predict(batch):
        t = torch.from_numpy(np.ascontiguousarray(batch.transpose(0, 3, 1, 2))).to(device)
        with torch.no_grad():
            return torch.sigmoid(model(t)["out"])[:, 0].cpu().numpy()

    environment = {
        "torch": torch.__version__,
        "torchvision": torchvision.__version__,
        "device": device_name,
    }
    return predict, environment


# ---- 手元: 枠を重ねた画像（pipeline/panels.py も使う） ----

def load_prob(colab_dir, x, y):
    """地区 1 つのパネルの確率（512×512）。大きさか値が違えば、壊れた推論として止める。"""
    import numpy as np

    prob = np.load(Path(colab_dir, f"panel_{YEAR}_{x}_{y}.npy"), allow_pickle=False)
    if prob.shape != (PHOTO_PX, PHOTO_PX):
        raise ValueError(f"パネルの確率の大きさが違う: {prob.shape}（x={x} y={y}）")
    if not (np.isfinite(prob).all() and prob.min() >= 0 and prob.max() <= 1):
        raise ValueError(f"パネルの確率が 0〜1 の外か、NaN がある（x={x} y={y}）")
    return prob


def photo_twice(colab_dir, x, y):
    """拡大した写真を左右に並べた画像。枠は右に描く。"""
    from PIL import Image

    with Image.open(Path(colab_dir, f"photo_{YEAR}_{x}_{y}.png")) as img:
        photo = img.convert("RGB")
    if photo.size != (PHOTO_PX, PHOTO_PX):
        raise ValueError(f"写真の大きさが違う: {photo.size}（x={x} y={y}）")
    side = PHOTO_PX * VIEW_SCALE
    large = photo.resize((side, side), Image.BICUBIC)
    view = Image.new("RGB", (side * 2, side))
    view.paste(large, (0, 0))
    view.paste(large, (side, 0))
    return view


def _outline(draw, polygon, color, width):
    """画素座標（512 px）のポリゴンの輪郭を、右の写真に描く。"""
    left = PHOTO_PX * VIEW_SCALE
    for ring in (polygon.exterior, *polygon.interiors):
        draw.line([(left + c * VIEW_SCALE, r * VIEW_SCALE) for c, r in ring.coords], fill=color, width=width)


def outline_lonlat(draw, geometry, x, y, color, width):
    """GeoJSON の形（経度・緯度）の輪郭を、右の写真に描く。"""
    import shapely
    from shapely.geometry import shape

    from pipeline import geo, tilemath

    to_pixel = ~tilemath.tile_transform(photos.ZOOM, x, y, PHOTO_PX)
    for part in shapely.get_parts(geo.affine_geom(geo.lonlat_to_merc_geom(shape(geometry)), to_pixel)):
        _outline(draw, part, color, width)


def overlay(colab_dir, buildings_path, out_dir, log=print):
    """地区ごとに、左に写真、右に同じ写真と枠（赤がパネル、黄が 2024 年の建物）を並べた画像を書く。

    パネルの小さな塊は消さない（間違いも見るため）。塊の数と面積は目安で、精度ではない。
    """
    from PIL import ImageDraw

    from pipeline import tilemath, vectorize

    src, out = Path(colab_dir), Path(out_dir)
    areas = json.loads((src / "meta.json").read_text(encoding="utf-8"))["areas"]
    buildings = json.loads(Path(buildings_path).read_text(encoding="utf-8"))["features"]
    out.mkdir(parents=True, exist_ok=True)
    for area in areas:
        x, y = area["x"], area["y"]
        prob = load_prob(src, x, y)
        view = photo_twice(src, x, y)
        draw = ImageDraw.Draw(view)
        area_id = tilemath.area_id(photos.ZOOM, x, y)
        for feature in buildings:
            if feature["properties"]["area_id"] == area_id:
                outline_lonlat(draw, feature["geometry"], x, y, BUILDING_COLOR, 1)
        mask, panels = vectorize.extract(prob, photos.ZOOM, x, y, threshold=THRESHOLD, min_blob_m2=0)
        for panel in panels:
            _outline(draw, panel.polygon, PANEL_COLOR, 2)
        view.save(out / f"overlay_{x}_{y}.png")
        _, lat = tilemath.tile_center_lonlat(photos.ZOOM, x, y)
        m2 = int(mask.sum()) * tilemath.ground_resolution_m(photos.ZOOM, lat, PHOTO_PX) ** 2
        log(f"{area_id}: パネルの塊 {len(panels)} 個・約 {m2:.0f} m²（閾値 {THRESHOLD}）")
    return len(areas)


def run_part(part, tiles):
    if part == "setup":
        base.download(base.hf_url(MODEL), MODEL_PATH, nbytes=MODEL["bytes"], sha256=MODEL["sha256"])
        _, environment = _load_predict()
        print("SETUP", json.dumps(environment, ensure_ascii=False))
    elif part == "infer":
        predict, environment = _load_predict()
        Path(OUT_DIR, "meta.json").unlink(missing_ok=True)  # 途中で止まったときに、前の meta.json で詰めない
        started = time.time()
        records = run_infer(tiles, OUT_DIR, predict)
        write_meta(OUT_DIR, environment, tiles, records)
        progress = {"done": len(tiles), "remaining": 0, "seconds": round(time.time() - started, 1)}  # 区切らず、1 回で全部流す
        print("INFER", json.dumps({**progress, "tiles": len(records), "bytes": sum(r["bytes"] for r in records)}))
    elif part == "pack":
        print("PACK", json.dumps(pack(OUT_DIR, PACK_DIR)))
    else:
        raise ValueError(f"PART は setup・infer・pack のどれか: {part!r}")


def cli(argv):
    if len(argv) == 3 and argv[0] == "unpack":
        print(f"展開した: {unpack(argv[1], argv[2])} ファイル → {argv[2]}")
        return 0
    if len(argv) == 4 and argv[0] == "overlay":
        print(f"重ねた画像: {overlay(argv[1], argv[2], argv[3])} 枚 → {argv[3]}")
        return 0
    print(
        "使い方: python3 -B -m pipeline.colab.infer_panels_app unpack <取り出したフォルダ> <展開先>\n"
        "        python3 -B -m pipeline.colab.infer_panels_app overlay <展開先> <建物の GeoJSON> <画像の保存先>",
        file=sys.stderr,
    )
    return 2


if "PART" in globals():  # Colab: colab_source が置く
    run_part(globals()["PART"], globals()["TILES"])
elif __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:]))
