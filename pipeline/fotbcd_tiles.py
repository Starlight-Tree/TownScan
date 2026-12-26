"""アプリの写真（IGN の配信タイル）の建物の確率を、FOTBCD の組の升目に並べ直す CLI（仕様 §6.1）。外部へは通信しない。

入力はタイルごとの推論の出力（colabio の形・倍率 2.0）、出力は evaluate_fotbcd の --probs に渡せるフォルダ。
組の画素（Lambert-93・0.2 m）の中心があるタイルの画素の値を、そのまま使う（まわりの値と混ぜない）。
推論の前に、要るタイルの一覧（年・x・y）だけを書くこともできる（--list）。
写真そのものを同じ升目に並べ直し、組の画像の tar にすることもできる（--photos。変化を直接見つけるモデル infer_hybridcd の入力）。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import tarfile
from collections import Counter
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer

from . import colabio, evaluate_fotbcd as ev, fotbcd, tilemath

Z = tilemath.DEFAULT_Z
SCALE = 2.0  # アプリの推論の倍率（256 px のタイルに対する比）
TILE_PX = int(tilemath.TILE_SIZE_PX * SCALE)  # 512。地上で約 0.2 m/px

CONDITION = "ign_tiles"
REGRID = f"z{Z} タイル（{TILE_PX} px）→ 組の {fotbcd.SIZE_PX} px。画素の中心があるタイルの画素の値"

LoadTile = Callable[[int, int], np.ndarray]  # タイルの (x, y) → 配列（TILE_PX 四方。確率か、写真の 3 チャンネル）


@lru_cache(maxsize=1)
def _to_merc() -> Transformer:
    return Transformer.from_crs(f"EPSG:{fotbcd.EPSG}", "EPSG:3857", always_xy=True)


def world_pixels(pair: fotbcd.Pair) -> tuple[np.ndarray, np.ndarray]:
    """組の画素ごとの、中心があるタイルの画素 (col, row)。z18 の全体で通した番号（タイルの番号 × TILE_PX ＋ タイルの中の位置）。"""
    minx, _, _, maxy = pair.bounds
    centers = (np.arange(fotbcd.SIZE_PX) + 0.5) * fotbcd.GSD_M
    mx, my = _to_merc().transform(*np.meshgrid(minx + centers, maxy - centers))
    res = tilemath.tile_size_m(Z) / TILE_PX
    cols = np.floor((mx + tilemath.ORIGIN_M) / res).astype(np.int64)
    rows = np.floor((tilemath.ORIGIN_M - my) / res).astype(np.int64)
    return cols, rows


def pair_tiles(pair: fotbcd.Pair) -> list[tuple[int, int]]:
    """組の画素の中心が 1 つでもあるタイル (x, y)。"""
    cols, rows = world_pixels(pair)
    return sorted(set(zip((cols // TILE_PX).ravel().tolist(), (rows // TILE_PX).ravel().tolist())))


def resample(pair: fotbcd.Pair, load_tile: LoadTile) -> np.ndarray:
    """タイルの配列を、組の升目（512×512。左上が北西）に並べ直す。"""
    cols, rows = world_pixels(pair)
    out = None
    for x, y in pair_tiles(pair):
        here = (cols // TILE_PX == x) & (rows // TILE_PX == y)
        tile = load_tile(x, y)
        if out is None:
            out = np.empty(cols.shape + tile.shape[2:], dtype=tile.dtype)
        out[here] = tile[rows[here] % TILE_PX, cols[here] % TILE_PX]
    return out


def photo_path(colab_dir, year: int, x: int, y: int) -> Path:
    return Path(colab_dir) / f"tile_{year}_{x}_{y}.png"


def load_photo(colab_dir, year: int, x: int, y: int) -> np.ndarray:
    """タイルの写真 → (TILE_PX, TILE_PX, 3) の uint8。拡大の仕方は、アプリの推論（infer_flairhub_app）と同じ。"""
    path = photo_path(colab_dir, year, x, y)
    with Image.open(path) as img:
        if img.size != (tilemath.TILE_SIZE_PX, tilemath.TILE_SIZE_PX):
            raise ValueError(f"写真の大きさが違う: {img.size}: {path.name}")
        return np.asarray(img.convert("RGB").resize((TILE_PX, TILE_PX), Image.BICUBIC))


def _years(pair: fotbcd.Pair) -> dict[str, int]:
    return {"before": int(pair.before_year), "after": int(pair.after_year)}


def needed_tiles(pairs: Iterable[fotbcd.Pair]) -> list[tuple[int, int, int]]:
    """組の全部を覆うタイル (年, x, y)。同じタイルは 1 回だけ。場所・年の順。"""
    found = {(year, x, y) for p in pairs for x, y in pair_tiles(p) for year in _years(p).values()}
    return sorted(found, key=lambda t: (t[1], t[2], t[0]))


def list_tiles(tar_path, *, dep: str | None = None, exclude: Iterable[tuple[str, str]] = ()) -> dict:
    """選んだ組を覆うタイルの一覧。正解の枠は使わない。"""
    tar_path, exclude = Path(tar_path), list(exclude)
    pairs = fotbcd.select_pairs(fotbcd.read_pairs(tar_path), dep=dep, exclude=exclude)
    tiles = needed_tiles(pairs)
    return {
        "dataset": {"file": tar_path.name, "sha256": ev._sha256(tar_path)},
        "dep": dep,
        "excluded_keys": sorted(key for _, key in exclude),
        "pairs": len(pairs),
        "z": Z,
        "places": len({(x, y) for _, x, y in tiles}),
        "tiles": [{"year": year, "x": x, "y": y} for year, x, y in tiles],
    }


def _inputs(tar_path, colab_dir, path_of, what: str, *, dep, exclude) -> tuple[dict, list[fotbcd.Pair], list]:
    """(タイルの推論の記録, 選んだ組, 要るタイル)。タイルが 1 枚でも足りなければ止める。"""
    inference = colabio.colab_summary(colabio.read_meta(colab_dir))
    if not inference:
        raise FileNotFoundError(f"推論の記録（meta.json）が無い: {colab_dir}")
    pairs = fotbcd.select_pairs(fotbcd.read_pairs(tar_path), dep=dep, exclude=exclude)
    needed = needed_tiles(pairs)
    missing = [path.name for year, x, y in needed if not (path := path_of(year, x, y)).is_file()]
    if missing:
        raise FileNotFoundError(f"{what}が {len(missing)} 個足りない（例: {', '.join(missing[:3])}）: {colab_dir}")
    return inference, pairs, needed


def convert(
    tar_path,
    colab_dir,
    out_dir,
    *,
    dep: str | None = None,
    exclude: Iterable[tuple[str, str]] = (),
    log: Callable[[str], None] = print,
) -> dict:
    """選んだ組の全部を並べ直して書き、書いた meta を返す。入力が足りなければ、書く前に止める。"""
    tar_path, out = Path(tar_path), Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"出力のフォルダが空でない（別の推論の結果と混ざるのを防ぐ）: {out}")
    inference, pairs, needed = _inputs(
        tar_path,
        colab_dir,
        lambda year, x, y: colabio.prob_path(colab_dir, year, x, y, SCALE),
        "タイルの推論の出力",
        dep=dep,
        exclude=exclude,
    )
    log(f"{len(pairs)} 組・タイル {len({(x, y) for _, x, y in needed})} か所")

    @lru_cache(maxsize=64)
    def load(year: int, x: int, y: int) -> np.ndarray:
        return colabio.load_prob(colab_dir, year, x, y, SCALE)

    out.mkdir(parents=True, exist_ok=True)
    for pair in pairs:
        for side, year in _years(pair).items():
            prob = resample(pair, lambda x, y: load(year, x, y))
            np.save(ev.prob_path(out, pair.key, side, fotbcd.SIZE_PX), prob.astype(np.float16))
    meta = {
        **inference,
        "condition": CONDITION,
        "regrid": REGRID,
        "sizes": [fotbcd.SIZE_PX],
        "dataset": {"file": tar_path.name, "sha256": ev._sha256(tar_path)},
        "arrays": len(pairs) * len(fotbcd.SIDES),
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def convert_photos(
    tar_path,
    colab_dir,
    out_tar,
    *,
    dep: str | None = None,
    exclude: Iterable[tuple[str, str]] = (),
    log: Callable[[str], None] = print,
) -> dict:
    """タイルの写真を組の升目に並べ直し、FOTBCD の tar と同じ名前の画像（{番号}.{before|after}.png）で 1 つの tar にする。

    記録（tar の大きさ・SHA-256・写真の出どころ）を <tar>.json に書いて返す。推論（infer_hybridcd）は、この記録と照合してから使う。
    """
    tar_path, out, exclude = Path(tar_path), Path(out_tar), list(exclude)
    if out.exists():
        raise FileExistsError(f"出力の tar がもうある（上書きしない）: {out}")
    inference, pairs, needed = _inputs(
        tar_path,
        colab_dir,
        lambda year, x, y: photo_path(colab_dir, year, x, y),
        "タイルの写真",
        dep=dep,
        exclude=exclude,
    )
    log(f"{len(pairs)} 組・タイル {len({(x, y) for _, x, y in needed})} か所")

    @lru_cache(maxsize=64)
    def load(year: int, x: int, y: int) -> np.ndarray:
        return load_photo(colab_dir, year, x, y)

    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    with tarfile.open(part, "w") as tf:
        for pair in pairs:
            for side, year in _years(pair).items():
                buffer = io.BytesIO()
                Image.fromarray(resample(pair, lambda x, y: load(year, x, y))).save(buffer, "PNG")
                info = tarfile.TarInfo(f"{pair.key}.{side}.png")  # 日時は 0 のまま。同じ入力なら、同じ SHA-256 になる
                info.size = buffer.tell()
                buffer.seek(0)
                tf.addfile(info, buffer)
    os.replace(part, out)
    record = {
        "file": out.name,
        "bytes": out.stat().st_size,
        "sha256": ev._sha256(out),
        "pairs": len(pairs),
        "dep": dep,
        "excluded_keys": sorted(key for _, key in exclude),
        "condition": CONDITION,
        **{k: inference[k] for k in ("source", "layers", "resize") if k in inference},
        "regrid": REGRID,
        "dataset": {"file": tar_path.name, "sha256": ev._sha256(tar_path)},
    }
    Path(f"{out}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tar", required=True, help="FOTBCD の tar")
    ap.add_argument("--colab", help="タイルごとの推論の出力のフォルダ（例: data/townscan/fr2/colab）")
    ap.add_argument("--out", help="書き出すフォルダ（空か、まだ無いもの）")
    ap.add_argument("--photos", metavar="TAR", help="確率でなく写真を並べ直して、この tar に書く（--out の代わり）")
    ap.add_argument("--list", metavar="JSON", help="並べ直さずに、要るタイルの一覧（年・x・y）だけをこのファイルに書く")
    ev.add_pair_options(ap)
    a = ap.parse_args(argv)
    if sum(map(bool, (a.out, a.photos, a.list))) != 1 or bool(a.list) == bool(a.colab):
        ap.error("--colab と --out（か --photos）の両方か、--list だけを渡す")
    if a.list:
        listed = list_tiles(a.tar, dep=a.dep, exclude=a.exclude)
        Path(a.list).write_text(json.dumps(listed, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        years = Counter(t["year"] for t in listed["tiles"])
        per_year = "・".join(f"{year} 年 {n}" for year, n in sorted(years.items()))
        print(f"{listed['pairs']} 組・{listed['places']} か所・{len(listed['tiles'])} 枚（{per_year}）→ {a.list}")
        return 0
    if a.photos:
        record = convert_photos(a.tar, a.colab, a.photos, dep=a.dep, exclude=a.exclude)
        print(f"書き出し: {a.photos}（{record['pairs']} 組・{record['bytes'] / 1e6:.0f} MB）")
        return 0
    meta = convert(a.tar, a.colab, a.out, dep=a.dep, exclude=a.exclude)
    print(f"書き出し: {a.out}（{meta['arrays']} 個）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
