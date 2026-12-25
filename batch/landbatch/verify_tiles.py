"""判定結果をハザードマップポータルのタイル画像と突き合わせる（フェーズ1a の照合）。

各メッシュの中に 3×3 の点を置き、タイル画像のその位置の色を読む。
- 中心点の色 → 公式地図での浸水深ランク
- 9点のどれかに色があるか → 「少しでもかかれば該当」の比較用
本アプリの判定（区画に少しでもかかれば該当・最も厳しいランク）と比べ、食い違いを集計する。

  python -m landbatch.verify_tiles --data ../web/public/data --code 13112 --report ../reports/flood-check-13112.md

出典: https://disaportal.gsi.go.jp/hazardmapportal/hazardmap/copyright/opendata.html
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import math
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa

from . import ksj
from . import mesh as M

BASE = "https://disaportaldata.gsi.go.jp/raster/"
LAYERS = {
    "depth": "01_flood_l2_shinsuishin_data",
    "hanran": "01_flood_l2_kaokutoukai_hanran_data",
    "kagan": "01_flood_l2_kaokutoukai_kagan_data",
    "keizoku": "01_flood_l2_keizoku_data",
}
LEGENDS = {
    "depth": "https://disaportal.gsi.go.jp/hazardmapportal/hazardmap/copyright/img/shinsui_legend3.png",
}
# 想定最大規模の浸水深の凡例色（重ねるハザードマップの新凡例）。実際の色は凡例画像とタイルから集計して確認する
DEPTH_COLORS = {
    (247, 245, 169): 1,  # 0.5m未満
    (255, 216, 192): 2,  # 0.5〜3m
    (255, 183, 183): 3,  # 3〜5m
    (255, 145, 145): 4,  # 5〜10m
    (242, 133, 201): 4,  # 10〜20m
    (220, 122, 220): 4,  # 20m以上
}
Z = 16


def _session():
    import requests

    s = requests.Session()
    s.headers["User-Agent"] = "tochi-sagashi-batch/0.1 (+https://github.com/Sys-Tile/tochi-sagashi)"
    return s


def pixel(lat, lon, z=Z):
    n = 2**z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int(x), int(y), int((x % 1) * 256), int((y % 1) * 256)


class Tiles:
    def __init__(self, layer, cache: Path, session):
        self.layer, self.cache, self.s, self.mem, self.status = layer, cache / layer, session, {}, Counter()

    def rgba(self, lat, lon):
        from PIL import Image

        tx, ty, px, py = pixel(lat, lon)
        key = (tx, ty)
        if key not in self.mem:
            path = self.cache / f"{Z}_{tx}_{ty}.png"
            img = None
            if path.exists():
                img = Image.open(path).convert("RGBA") if path.stat().st_size else None
            else:
                r = self.s.get(f"{BASE}{self.layer}/{Z}/{tx}/{ty}.png", timeout=60)
                self.status[r.status_code] += 1
                path.parent.mkdir(parents=True, exist_ok=True)
                if r.status_code == 200 and r.content[:4] == b"\x89PNG":
                    path.write_bytes(r.content)
                    img = Image.open(io.BytesIO(r.content)).convert("RGBA")
                elif r.status_code == 404:
                    path.write_bytes(b"")  # 404 は「タイルなし＝色なし」
                else:
                    # 一時的なエラーは保存せず、少し待って1回だけ取り直す（だめなら今回は色なし扱い）
                    time.sleep(3)
                    r = self.s.get(f"{BASE}{self.layer}/{Z}/{tx}/{ty}.png", timeout=60)
                    self.status[f"retry_{r.status_code}"] += 1
                    if r.status_code == 200 and r.content[:4] == b"\x89PNG":
                        path.write_bytes(r.content)
                        img = Image.open(io.BytesIO(r.content)).convert("RGBA")
                    elif r.status_code == 404:
                        path.write_bytes(b"")
                time.sleep(0.2)
            self.mem[key] = np.asarray(img) if img is not None else None
        a = self.mem[key]
        if a is None:
            return (0, 0, 0, 0)
        return tuple(int(v) for v in a[py, px])


def classify(c, palette, tol=12):
    if c[3] < 128:
        return 0
    best = min(palette, key=lambda p: sum((a - b) ** 2 for a, b in zip(p, c[:3])))
    if sum((a - b) ** 2 for a, b in zip(best, c[:3])) <= tol**2 * 3:
        return palette[best]
    return -1  # 凡例にない色


def load(data: Path, code: str):
    man = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    raw = gzip.decompress((data / man["base"] / "mesh" / f"{code}.arrow.gz").read_bytes())
    t = pa.ipc.open_file(pa.BufferReader(raw)).read_all()
    return {n: t.column(n).to_numpy() for n in t.column_names}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--code", type=ksj.muni_code, default="13112")
    ap.add_argument("--cache", default="raw/tiles")
    ap.add_argument("--report", required=True)
    a = ap.parse_args(argv)
    cols = load(Path(a.data), a.code)
    s = _session()
    tiles = {k: Tiles(v, Path(a.cache), s) for k, v in LAYERS.items()}
    offs = [(-0.33, -0.33), (-0.33, 0), (-0.33, 0.33), (0, -0.33), (0, 0), (0, 0.33), (0.33, -0.33), (0.33, 0), (0.33, 0.33)]
    raw_colors = Counter()
    rows = []
    for i, code in enumerate(cols["mesh"]):
        c = M.cell(int(code))
        lat0, lon0 = c.center
        pts = [(lat0 + dy * M.DLAT, lon0 + dx * M.DLON) for dy, dx in offs]
        depth_pts = []
        for la, lo in pts:
            rgba = tiles["depth"].rgba(la, lo)
            if rgba[3] >= 128:
                raw_colors[rgba[:3]] += 1
            depth_pts.append(classify(rgba, DEPTH_COLORS))
        hanran = any(tiles["hanran"].rgba(la, lo)[3] >= 128 for la, lo in pts)
        kagan = any(tiles["kagan"].rgba(la, lo)[3] >= 128 for la, lo in pts)
        rows.append(dict(mesh=int(code), lat=lat0, lon=lon0, ours=int(cols["flood_depth"][i]), center=depth_pts[4],
                         anymax=max(depth_pts), anycolor=any(d != 0 for d in depth_pts),
                         ours_collapse=int(cols["collapse"][i]), hanran=hanran, kagan=kagan))
    n = len(rows)
    L = [f"# 洪水判定の照合（{a.code}、{n:,} メッシュ）\n",
         "ハザードマップポータル（想定最大規模・浸水深）のタイル画像 z=16 を、各メッシュ内の 3×3 点で読み取って比較。\n",
         f"- タイル取得の HTTP 状態: " + ", ".join(f"{k}: {dict(t.status)}" for k, t in tiles.items())]
    ours_wet = sum(r["ours"] not in (0, 255) for r in rows)
    center_wet = sum(r["center"] != 0 for r in rows)
    any_wet = sum(r["anycolor"] for r in rows)
    L += [f"- 本アプリで浸水あり: {ours_wet:,}（{ours_wet / n:.0%}）",
          f"- 公式地図でメッシュ中心に色あり: {center_wet:,}（{center_wet / n:.0%}）",
          f"- 公式地図で9点のどれかに色あり: {any_wet:,}（{any_wet / n:.0%}）"]
    cm = Counter((r["ours"], r["anymax"]) for r in rows)
    L += ["\n## 本アプリのランク × 公式地図の9点の最大ランク（-1 は凡例にない色）\n", "| 本アプリ＼公式 | " + " | ".join(str(k) for k in (-1, 0, 1, 2, 3, 4)) + " |",
          "|---" * 7 + "|"]
    for o in (0, 1, 2, 3, 4, 255):
        L.append(f"| {o} | " + " | ".join(f"{cm.get((o, k), 0):,}" for k in (-1, 0, 1, 2, 3, 4)) + " |")
    over = [r for r in rows if r["ours"] not in (0, 255) and not r["anycolor"]]
    # 9点で色がなかったメッシュを 12×12 点で読み直し、区画の端だけにかかっているのかを確かめる
    fine = Counter()
    for r in over:
        c = M.cell(r["mesh"])
        hit = 0
        for yy in range(12):
            for xx in range(12):
                la = c.south + (yy + 0.5) / 12 * M.DLAT
                lo = c.west + (xx + 0.5) / 12 * M.DLON
                hit += classify(tiles["depth"].rgba(la, lo), DEPTH_COLORS) > 0
        fine["色なし" if hit == 0 else "1〜5点" if hit <= 5 else "6点以上"] += 1
    under = [r for r in rows if r["ours"] == 0 and r["anycolor"]]
    L += [f"\n- 本アプリだけ浸水あり（公式は9点とも色なし）: {len(over):,}",
          f"- 公式だけ浸水あり（本アプリは浸水なし）: {len(under):,}",
          f"- 本アプリだけ浸水ありのメッシュを 12×12 点で読み直した結果（144点中、色があった点の数）: {dict(fine)}"]
    L += ["\n## 家屋倒壊等氾濫想定区域\n",
          f"- 公式（氾濫流）に色があるメッシュ: {sum(r['hanran'] for r in rows):,}",
          f"- 公式（河岸侵食）に色があるメッシュ: {sum(r['kagan'] for r in rows):,}",
          f"- 本アプリ 氾濫流: {sum(r['ours_collapse'] == 2 for r in rows):,} / 河岸侵食: {sum(r['ours_collapse'] == 1 for r in rows):,}"]
    L += ["\n## タイルに現れた色（上位20）\n"] + [f"- RGB{k}: {v:,} 点 → {classify(k + (255,), DEPTH_COLORS)}" for k, v in raw_colors.most_common(20)]

    def link(r):
        return f"https://disaportal.gsi.go.jp/maps/?ll={r['lat']:.5f},{r['lon']:.5f}&z=17&base=pale&vs=c1j0l0u0t0h0z0"

    for title, rs in (("本アプリだけ浸水あり（例）", over), ("公式だけ浸水あり（例）", under)):
        L.append(f"\n## {title}\n")
        rng = np.random.default_rng(0)
        for j in rng.choice(len(rs), min(10, len(rs)), replace=False) if rs else []:
            r = rs[int(j)]
            L.append(f"- メッシュ {r['mesh']}（北緯{r['lat']:.5f} 東経{r['lon']:.5f}）本アプリ={r['ours']} 公式中心={r['center']} [地図]({link(r)})")
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
