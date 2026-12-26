"""FOTBCD の組のうち、FLAIR-HUB の学習・検証のパッチと地理座標で重なる組を出す CLI（仕様 §6.1・ADR 0016「test の扱い」）。

推論の前に、外す組を決めてコミットするために使う。正解の枠と推論の結果は使わない。外部へは通信しない。
パッチの一覧は、IGNF/FLAIR-HUB の GLOBAL_ALL_MTD.zip の中の GeoPackage 2 つ（分割と範囲）。中身は SQLite なので、標準の sqlite3 で読む。
val では、記録済みの 11 組（compare_fotbcd.OVERLAP_KEYS）と一致するかを確かめる。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from pathlib import Path

import numpy as np

from . import evaluate_fotbcd as ev, fotbcd
from .compare_fotbcd import OVERLAP_KEYS

ID_COLUMN = "patch_id"
SPLIT_COLUMN = "split_flairhub"
BOUND_COLUMNS = ("patch_xmin", "patch_ymin", "patch_xmax", "patch_ymax")
SPLIT_COUNTS = {"train": 152_225, "val": 38_175, "test": 50_700}  # モデルカードの、分割ごとのパッチの数
SEEN = ("train", "val")  # モデルを作るのに使われた分割
TOLERANCE_M = 0.001  # 縁が接するだけのパッチを、座標の丸めの誤差で重なりと数えないための幅（1 画素は 0.2 m）


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def read_table(path, columns: Sequence[str], *, epsg: int | None = None) -> list[tuple]:
    """GeoPackage の表のうち、columns を全部持つものの行。1 つに決まらないか、epsg と座標系が違えば止める。"""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"GeoPackage が無い: {path}")
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        have = {
            table: [row[1] for row in db.execute(f"PRAGMA table_info({_quote(table)})")]
            for (table,) in db.execute("SELECT table_name FROM gpkg_contents").fetchall()
        }
        found = [table for table, names in have.items() if set(columns) <= set(names)]
        if len(found) != 1:
            raise ValueError(f"列 {', '.join(columns)} を持つ表が 1 つに決まらない: {path.name}: {have}")
        if epsg is not None:
            crs = db.execute(
                "SELECT upper(s.organization), s.organization_coordsys_id FROM gpkg_contents c"
                " JOIN gpkg_spatial_ref_sys s ON s.srs_id = c.srs_id WHERE c.table_name = ?",
                found,
            ).fetchone()
            if crs != ("EPSG", epsg):
                raise ValueError(f"座標系が EPSG:{epsg} でない: {path.name}: {crs}")
        return db.execute(f"SELECT {', '.join(map(_quote, columns))} FROM {_quote(found[0])}").fetchall()


def split_roles(values: Sequence, split_counts: Mapping[str, int] = SPLIT_COUNTS) -> dict[str, str]:
    """分割の列の値 → train・val・test。値の名前では決めず、件数がモデルカードと一致することで決める。"""
    counts = Counter(values)
    if sorted(counts.values()) != sorted(split_counts.values()):
        raise ValueError(f"{SPLIT_COLUMN} の件数が、モデルカードの値と違う: {dict(counts)}（期待 {dict(split_counts)}）")
    role_of = {n: role for role, n in split_counts.items()}
    return {value: role_of[n] for value, n in counts.items()}


def _by_id(rows: Sequence[tuple], path) -> dict:
    found = {row[0]: row[1:] for row in rows}
    if len(found) != len(rows):
        raise ValueError(f"{ID_COLUMN} が重なっている（行 {len(rows)}・番号 {len(found)}）: {Path(path).name}")
    return found


def read_patches(split_gpkg, geom_gpkg, *, split_counts: Mapping[str, int] = SPLIT_COUNTS):
    """2 つの GeoPackage を patch_id で結ぶ。戻り値は (分割ごとの範囲の配列 (N, 4), 分割の列の値 → 分割)。"""
    splits = _by_id(read_table(split_gpkg, (ID_COLUMN, SPLIT_COLUMN)), split_gpkg)
    bounds = _by_id(read_table(geom_gpkg, (ID_COLUMN, *BOUND_COLUMNS), epsg=fotbcd.EPSG), geom_gpkg)
    roles = split_roles([value for (value,) in splits.values()], split_counts)
    if splits.keys() != bounds.keys():
        raise ValueError(
            f"2 つの GeoPackage の {ID_COLUMN} がそろわない: 分割だけ {len(splits.keys() - bounds.keys())}・範囲だけ {len(bounds.keys() - splits.keys())}"
        )
    patches = {
        role: np.array([bounds[key] for key, (value,) in splits.items() if roles[value] == role], dtype=np.float64)
        for role in split_counts
    }
    for role, b in patches.items():
        if not (np.isfinite(b).all() and (b[:, 0] < b[:, 2]).all() and (b[:, 1] < b[:, 3]).all()):
            raise ValueError(f"パッチの範囲に、数でない値か、大きさの無いものがある（{role}）")
    return patches, roles


def shared_areas(pair: fotbcd.Pair, bounds: np.ndarray) -> np.ndarray:
    """組と重なるパッチごとの、重なる面積（m²）。縁が接するだけのパッチは入らない。"""
    minx, miny, maxx, maxy = pair.bounds
    width = np.minimum(bounds[:, 2], maxx) - np.maximum(bounds[:, 0], minx)
    height = np.minimum(bounds[:, 3], maxy) - np.maximum(bounds[:, 1], miny)
    hit = (width > TOLERANCE_M) & (height > TOLERANCE_M)
    return width[hit] * height[hit]


def find_overlaps(pairs: Sequence[fotbcd.Pair], patches: Mapping[str, np.ndarray]) -> list[dict]:
    """どれかの分割のパッチと重なる組。patches は分割ごとの重なるパッチの数、largest_share は、組の面積のうち、いちばん大きく重なる 1 枚の割合。"""
    found = []
    for pair in pairs:
        areas = {role: shared_areas(pair, bounds) for role, bounds in patches.items()}
        hits = {role: a for role, a in areas.items() if len(a)}
        if hits:
            found.append(
                {
                    "pair": f"{pair.dep}:{pair.key}",
                    "patches": {role: len(a) for role, a in hits.items()},
                    "largest_share": round(float(max(a.max() for a in hits.values())) / fotbcd.PATCH_M**2, 4),
                }
            )
    return found


def overlap_report(
    tar_path,
    split_gpkg,
    geom_gpkg,
    split: str,
    *,
    split_counts: Mapping[str, int] = SPLIT_COUNTS,
    recorded: Mapping[str, Sequence[str]] = OVERLAP_KEYS,
    log: Callable[[str], None] = print,
) -> dict:
    """出力の JSON（仕様 §6.1）を作る。exclude は、evaluate_fotbcd の --exclude に渡す形。val は、記録済みの組と違えば止める。"""
    tar_path = Path(tar_path)
    if split not in ev.SPLITS:
        raise ValueError(f"split は {ev.SPLITS} のどれか: {split!r}")
    if not tar_path.name.startswith(f"{split}-"):
        raise ValueError(f"tar の名前が、分割 {split} で始まらない（分割の取り違えを防ぐ）: {tar_path.name}")
    patches, roles = read_patches(split_gpkg, geom_gpkg, split_counts=split_counts)
    pairs = fotbcd.read_pairs(tar_path)
    overlaps = find_overlaps(pairs, patches)
    exclude = [o["pair"] for o in overlaps if any(role in o["patches"] for role in SEEN)]
    log(f"{split}: {len(pairs)} 組のうち、学習・検証のパッチと重なるのは {len(exclude)} 組、test のパッチだけと重なるのは {len(overlaps) - len(exclude)} 組")
    if split == "val":
        expected = {f"{dep}:{key}" for dep, keys in recorded.items() for key in keys}
        if set(exclude) != expected:
            raise ValueError(
                f"記録済みの組（OVERLAP_KEYS）と違う: 記録だけ {sorted(expected - set(exclude))}・今回だけ {sorted(set(exclude) - expected)}"
            )
        log(f"記録済みの {len(expected)} 組と一致した")
    return {
        "dataset": {"name": "FOTBCD", "split": split, "file": tar_path.name, "sha256": ev._sha256(tar_path), "pairs": len(pairs)},
        "flairhub": {
            "files": [{"file": Path(p).name, "sha256": ev._sha256(Path(p))} for p in (split_gpkg, geom_gpkg)],
            "split_column": SPLIT_COLUMN,
            "splits": {role: {"value": value, "patches": len(patches[role])} for value, role in roles.items()},
        },
        "rule": f"学習・検証のパッチと、縦横とも {TOLERANCE_M} m を超えて重なる組を外す",
        "exclude": exclude,
        "overlaps": overlaps,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", choices=ev.SPLITS, required=True)
    ap.add_argument("--tar", required=True, help="FOTBCD の tar（例: data/fr/download/val-000000.tar）")
    ap.add_argument("--split-gpkg", required=True, help="GLOBAL_ALL_MTD_SPLIT.gpkg（パッチごとの分割）")
    ap.add_argument("--geom-gpkg", required=True, help="GLOBAL_ALL_MTD_GEOM.gpkg（パッチごとの範囲）")
    ap.add_argument("--out", default=None, help="書き出す JSON。test では必須（推論の前にコミットする）")
    a = ap.parse_args(argv)
    if a.split == "test" and not a.out:
        ap.error("test は --out が必須（外す組を、推論の前にコミットする）")
    result = overlap_report(a.tar, a.split_gpkg, a.geom_gpkg, a.split)
    for o in result["overlaps"]:
        print(f"  {o['pair']}  {o['patches']}  いちばん大きい重なり {o['largest_share']:.1%}")
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"書き出し: {out}")
    print("評価に渡す指定:", " ".join(["--exclude", *result["exclude"]]) if result["exclude"] else "なし（外す組は 0）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
