"""画面開発用のデモデータ（架空の値）を作る。

実データ（不動産情報ライブラリAPIのキー取得後）に置き換えるまでの仮データ。
メッシュの位置は実在の区市の範囲（外接矩形）を使うが、ハザード・施設・人口などの値はすべて架空。
manifest に demo=true を立て、画面には常に「デモデータ」と表示する。
"""
from __future__ import annotations

import numpy as np

from . import mesh as M
from .export import Muni

# 外接矩形（おおよそ）。実データでは行政区域ポリゴンで切り抜く
DEMO_AREAS = [
    dict(code="13112", name="世田谷区", pref="東京都", bbox=(35.594, 139.582, 35.684, 139.688),
         river=((35.600, 139.585), (35.640, 139.690)), coastal=False),
    dict(code="20202", name="松本市（中心部）", pref="長野県", bbox=(36.180, 137.890, 36.290, 138.010),
         river=((36.180, 137.930), (36.290, 137.960)), coastal=False),
]


def _grid(bbox):
    s, w, n, e = bbox
    r0, c0 = M.rc_from_latlon(s, w)
    r1, c1 = M.rc_from_latlon(n, e)
    rows, cols = np.meshgrid(np.arange(r0, r1 + 1), np.arange(c0, c1 + 1), indexing="ij")
    rows, cols = rows.ravel(), cols.ravel()
    lat = (rows + 0.5) / M.ROWS_PER_DEG
    lon = 100 + (cols + 0.5) / M.COLS_PER_DEG
    codes = np.array([M.code_from_rc(int(r), int(c)) for r, c in zip(rows, cols)], dtype=np.float64)
    return codes, lat, lon


def _meters(lat, lon, lat0, lon0):
    y = (lat - lat0) * 111_000
    x = (lon - lon0) * 111_000 * np.cos(np.radians(lat0))
    return x, y


def _line_dist(lat, lon, a, b):
    ax, ay = _meters(np.array(a[0]), np.array(a[1]), lat.mean(), lon.mean())
    bx, by = _meters(np.array(b[0]), np.array(b[1]), lat.mean(), lon.mean())
    px, py = _meters(lat, lon, lat.mean(), lon.mean())
    dx, dy = bx - ax, by - ay
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy)), (px - ax) * dy - (py - ay) * dx


def _nearest(px, py, sx, sy):
    d = np.hypot(px[:, None] - sx[None, :], py[:, None] - sy[None, :])
    return d.min(axis=1), d.argmin(axis=1), d


def make_demo(seed: int = 20261220) -> list[Muni]:
    rng = np.random.default_rng(seed)
    out = []
    for a in DEMO_AREAS:
        codes, lat, lon = _grid(a["bbox"])
        n = len(codes)
        px, py = _meters(lat, lon, lat.mean(), lon.mean())
        noise = lambda s=1.0: rng.normal(0, s, n)  # noqa: E731
        river_d, side = _line_dist(lat, lon, *a["river"])
        river_d = river_d + noise(40)
        c = {"mesh": codes}
        # 水害: 川に近いほど深い
        c["flood_depth"] = np.select([river_d < 250, river_d < 700, river_d < 1300, river_d < 2000], [4, 3, 2, 1], 0)
        c["flood_duration"] = np.select([river_d < 400, river_d < 1000, river_d < 2000], [3, 2, 1], 0)
        c["collapse"] = np.select([river_d < 120, river_d < 300], [2, 1], 0)
        blobs = np.zeros(n)
        for _ in range(12):
            bx, by = rng.choice(px), rng.choice(py)
            blobs = np.maximum(blobs, np.exp(-((px - bx) ** 2 + (py - by) ** 2) / (2 * 250**2)))
        c["inland"] = np.digitize(blobs, [0.3, 0.6, 0.85, 0.97])
        c["surge"] = np.full(n, 0 if a["pref"] == "東京都" else 255)
        c["tsunami"] = np.full(n, 0 if a["pref"] == "東京都" else 255)
        # 土砂: 川から 2.2〜2.6km の崖線
        cliff = np.abs(river_d - 2400)
        c["sediment"] = np.select([cliff < 60, cliff < 160], [2, 1], 0)
        c["steep"] = (cliff < 90).astype(int)
        c["landslide"] = np.zeros(n, int)
        c["fill"] = (rng.random(n) < 0.02).astype(int)
        c["liquefaction"] = np.clip(4 - (river_d // 600).astype(int), 0, 4)
        c["disaster_zone"] = (river_d < 60).astype(int)
        # 土地利用・法規制
        landuse = np.zeros(n, int)
        landuse[river_d < 60] = 1
        landuse[rng.random(n) < 0.03] = 2
        c["landuse"] = landuse
        seeds = rng.choice(n, 40, replace=False)
        _, zi, _ = _nearest(px, py, px[seeds], py[seeds])
        zone_of_seed = rng.choice([1, 1, 1, 2, 3, 3, 5, 5, 6, 9, 10, 11, 13], 40)
        c["zoning"] = zone_of_seed[zi]
        center_d = np.hypot(px, py)
        if a["pref"] == "東京都":
            c["area_class"] = np.ones(n, int)
        else:
            c["area_class"] = np.select([center_d < 3500, center_d < 5500], [1, 3], 2)
            c["zoning"][c["area_class"] != 1] = 0
        c["fire_zone"] = np.select([c["zoning"] >= 9, center_d < 2500], [2, 1], 0)
        # 駅
        ns = 9 if a["pref"] == "東京都" else 4
        si = rng.choice(n, ns, replace=False)
        sd, sidx, _ = _nearest(px, py, px[si], py[si])
        c["station"] = sidx
        c["station_m"] = sd.round()
        users = rng.integers(3_000, 120_000, ns)
        c["station_users"] = users[sidx]
        c["walk_station"] = np.clip(np.ceil(sd * 1.3 / 80), 1, 254)
        poi = {"stations": [{"id": int(i), "name": f"デモ駅{'ABCDEFGHI'[i]}", "lat": round(float(lat[s]), 5),
                             "lon": round(float(lon[s]), 5), "users": int(users[i])} for i, s in enumerate(si)]}
        # 施設
        for key, k in [("hospital", 6), ("clinic", 60), ("elem", 25), ("junior", 12), ("nursery", 50), ("kinder", 20),
                       ("super", 30), ("conv", 90),
                       ("shrine", 40), ("temple", 50), ("cafe", 60), ("book", 12), ("library", 8)]:
            k = k if a["pref"] == "東京都" else max(2, k // 3)
            fi = rng.choice(n, k, replace=False)
            d, _, dm = _nearest(px, py, px[fi], py[fi])
            if key in ("super", "conv", "shrine", "temple", "cafe", "book", "library"):
                c[f"{key}_n1k"] = (dm <= 1000).sum(axis=1)
            else:
                c[f"{key}_m"] = d.round()
                c[f"{key}_n1k"] = (dm <= 1000).sum(axis=1)
                c[f"{key}_n3k"] = (dm <= 3000).sum(axis=1)
            c[f"walk_{key}"] = np.clip(np.ceil(d * 1.3 / 80), 1, 254)
        c["park"] = (rng.random(n) < 0.03).astype(int)
        # 町丁目
        nt = 60
        ti = rng.choice(n, nt, replace=False)
        _, town, _ = _nearest(px, py, px[ti], py[ti])
        c["town"] = town + 1
        rate = rng.gamma(2.0, 3.0, nt)
        c["crime_rate"] = np.round(rate[town] * 10)
        c["crime_1k"] = np.round(np.clip(80 - center_d / 100 + noise(8), 0, None))
        dens = 12000 if a["pref"] == "東京都" else 2500
        c["pop_1k"] = np.round(np.clip(dens * (1.3 - center_d / 8000) + noise(dens * 0.05), 0, None) * 3.14)
        c["kids_pct"] = np.round(np.clip(115 + noise(15), 50, 250))
        c["elder_pct"] = np.round(np.clip(210 + center_d / 80 + noise(20), 100, 450))
        c["mean_age"] = np.round(np.clip(450 + center_d / 200 + noise(10), 380, 600))
        base = 600_000 if a["pref"] == "東京都" else 60_000
        c["price_m2"] = np.round(base * np.exp(-sd / 3000) * (1 + noise(0.05)), -3)
        # データ整備範囲外の例: 長野側の内水は未整備
        if a["pref"] == "長野県":
            c["inland"] = np.full(n, 255)
        area = [{"id": int(i + 1), "name": f"デモ町{i + 1}丁目", "kind": "町丁・字等" if a["pref"] == "東京都" else "農業集落",
                 "crime_rate": round(float(rate[i]), 1)} for i in range(nt)]
        out.append(Muni(a["code"], a["name"], a["pref"], {k: np.asarray(v) for k, v in c.items()}, area, poi))
    return out
