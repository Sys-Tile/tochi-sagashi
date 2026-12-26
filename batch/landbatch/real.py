"""国土数値情報から1つの市区町村の配信データを作る（フェーズ1a）。

  python -m landbatch.real --pref 13 --code 13112 --cache raw/ksj --out ../web/public/data --report ../reports/13112.md

国土数値情報にない項目（内水・液状化・大規模盛土・防火地域・治安・人口・取引価格・OSM 由来の徒歩分など）は
「データなし」(255 など) のまま書き出す。不動産情報ライブラリAPI・OSM・e-Stat を足すときは、この関数に段を足す。
"""
from __future__ import annotations

import argparse
import re
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np
import shapely
from shapely import STRtree

from . import ksj, schema
from . import mesh as M
from .export import Muni, write_release
from .judge import cell_boxes
from .layers import depth_rank

PREF_NAMES = {"11": "埼玉県", "13": "東京都", "14": "神奈川県", "20": "長野県"}
# 河川単位のデータは、川を管理する側の都県のファイルに入っていることがあるため、隣の県も読む
NEIGHBORS = {"13": ["11", "14", "19"], "20": ["19"], "11": ["08", "09", "10", "12", "13"], "14": ["13", "19", "22"]}
MIN_TOWN_POP = 100     # これ未満の町丁目は人口千人あたり件数を出さない
MIN_CRIME_COVER = 0.75  # 1km円のうち都内・海（犯罪件数の分かる範囲）がこれ未満ならデータなし
LAND_NEIGHBORS = {"13": ["11", "12", "14", "19"], "20": ["10", "15", "16", "19", "21", "22", "23"],
                  "11": ["08", "09", "10", "12", "13", "19", "20"], "14": ["12", "13", "19", "22"]}
# 住める土地だけを判定する県（国土数値情報 L03-b 土地利用細分メッシュで、森林・荒地・水面などを除く）
HABITABLE_ONLY = {"11", "14", "20"}
NOT_HABITABLE = {"0500", "0600", "1100", "1400", "1500", "1600"}  # 森林 荒地 河川湖沼 海浜 海水域 ゴルフ場
# 犯罪データ: 県ごとの読み込み方と、書き込む列
CRIME_SPEC = {"13": ("load_crime", "crime_1k", "crime_rate"),
              "20": ("load_crime_nagano", "street_crime_1k", "street_crime_rate"),
              "11": ("load_street_crime", "street_crime_1k", "street_crime_rate"),
              "14": ("load_street_crime", "street_crime_1k", "street_crime_rate")}
# 1件1行のデータ（長野県警）は、発生の無かった町丁目が載らない。載っていない町丁目は 0 件とみなす
ABSENT_IS_ZERO = {"11", "14", "20"}  # 陸で接する（または川・湾をはさむ）県
# 国土数値情報 A29 用途地域コード → schema の zoning 値
A29_ZONING = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 21: 8, 8: 9, 9: 10, 10: 11, 11: 12, 12: 13}
# 国土数値情報 L03-b 土地利用種別 → schema の landuse 値（1河川湖沼 2道路 3鉄道 4海水域）
L03_LANDUSE = {"1100": 1, "0901": 2, "0902": 3, "1500": 4}


def _meters(lat, lon, lat0, lon0):
    return (np.asarray(lon) - lon0) * 111_320 * np.cos(np.radians(lat0)), (np.asarray(lat) - lat0) * 110_950


def nearest_and_counts(cx, cy, px, py, radii=(1000, 3000)):
    """各メッシュ中心から最寄り点までの直線距離（m）と、半径内の点の数。"""
    n = len(cx)
    if len(px) == 0:
        return np.full(n, np.nan), {r: np.zeros(n, int) for r in radii}
    dmin = np.full(n, np.inf)
    counts = {r: np.zeros(n, int) for r in radii}
    step = max(1, 2_000_000 // max(len(px), 1))
    for i in range(0, n, step):
        d = np.hypot(cx[i:i + step, None] - px[None, :], cy[i:i + step, None] - py[None, :])
        dmin[i:i + step] = d.min(axis=1)
        for r in radii:
            counts[r][i:i + step] = (d <= r).sum(axis=1)
    return dmin, counts


def _clip16(a):
    out = np.where(np.isfinite(a), np.minimum(np.round(a), 65534), 65535)
    return out.astype(np.uint16)


def judge_polys(cells, geoms, values, outside=0):
    vals = np.full(len(cells), outside, dtype=np.uint8)
    ok = [i for i, g in enumerate(geoms) if g is not None and values[i] is not None]
    if not ok:
        return vals
    gs = np.array(geoms, dtype=object)[ok]
    vs = np.asarray([values[i] for i in ok], dtype=np.uint8)
    tree = STRtree(gs)
    ci, gi = tree.query(cells, predicate="intersects")
    np.maximum.at(vals, ci, vs[gi])
    return vals


def habitable(codes, centers, files, bounds, log):
    """L03-b（100m の土地利用）で、森林・荒地・水面などが最も多いメッシュを外す。データの無いメッシュは残す"""
    w, so, e, no = bounds
    mesh1 = sorted({str(int(c))[:4] for c in codes})
    index = {int(c): i for i, c in enumerate(codes)}
    kind = np.full(len(codes), "", dtype=object)
    seen = Counter()
    for p in files("L03-b", mesh1=mesh1):
        gg, ff = ksj.read(p, bbox=(w, so, e, no))
        k = "土地利用種別" if "土地利用種別" in ff else next(x for x in ff if x.endswith("_002"))
        kinds = np.asarray(ff[k]).astype(str)
        cc = shapely.get_coordinates(shapely.centroid(gg))
        for (lon_, lat_), kd in zip(cc, kinds):
            i = index.get(M.code_from_latlon(lat_, lon_))
            if i is not None:
                kind[i] = kd.zfill(4)
        seen.update(kinds.tolist())
    keep = np.array([k not in NOT_HABITABLE for k in kind])
    st = {"before": len(codes), "after": int(keep.sum()), "no_landuse": int((kind == "").sum()),
          "kinds": dict(Counter(kind.tolist()).most_common(12))}
    log(f"住める土地: {len(codes):,} → {int(keep.sum()):,} メッシュ（土地利用 {st['kinds']}）")
    if keep.sum() == 0:
        raise RuntimeError("住める土地のメッシュがありません（L03-b を読めていない可能性）")
    return codes[keep], centers[keep], st


def build(pref: str, code: str, cache: Path, log, use_portal: bool = True, osm_pbf: Path | None = None,
          with_estat: bool = True) -> tuple[Muni, dict]:
    s = ksj._session()
    got = {}

    def files(c, prefs=None, **kw):
        if c not in got:
            zips = []
            for pf in prefs or [pref]:
                try:
                    zips += ksj.fetch(c, pf, cache, session=s, log=log, **kw)
                except FileNotFoundError as ex:
                    if pf == pref:
                        raise
                    log(f"{c} {pf}: {ex}")
            got[c] = [f for z in zips for f in ksj.vector_files(ksj.extract(z))]
        return got[c]

    # 1. 行政区域 → 判定対象メッシュ（中心が区域内）
    n03 = files("N03")[0]
    g, f = ksj.read(n03)
    sel = np.asarray(f["N03_007"]) == code
    area = shapely.union_all(g[sel])
    name = ksj.muni_name(f, sel)
    w, so, e, no = area.bounds
    codes = np.array(list(M.cells_in_bbox(so, w, no, e)), dtype=np.float64)
    centers = np.array([M.cell(int(c)).center for c in codes])
    inside = shapely.contains_xy(area, centers[:, 1], centers[:, 0])
    codes, centers = codes[inside], centers[inside]
    hab_stats = None
    if pref in HABITABLE_ONLY:
        codes, centers, hab_stats = habitable(codes, centers, files, (w, so, e, no), log)
    cells = np.array(cell_boxes(int(c) for c in codes), dtype=object)
    lat0, lon0 = centers[:, 0].mean(), centers[:, 1].mean()
    cx, cy = _meters(centers[:, 0], centers[:, 1], lat0, lon0)
    bbox = (w - 0.05, so - 0.05, e + 0.05, no + 0.05)  # 周辺5km程度まで（駅・施設用）
    tight = (w, so, e, no)
    log(f"{name}: 判定対象 {len(codes):,} メッシュ")
    cols: dict[str, np.ndarray] = {"mesh": codes}
    stats: dict = {"name": name, "files": {}}
    if hab_stats:
        stats["habitable"] = hab_stats
    areas_out: list[dict] = []
    data_dates: dict = {}

    # 2. 洪水（A31a）: 想定最大規模の浸水深。継続時間・家屋倒壊はファイル名と属性名から自動で探す
    depth_g, depth_v, dur_g, dur_v, col_g, col_v = [], [], [], [], [], []
    folders = Counter()
    diag: dict[str, Counter] = {}
    seen_files = set()
    for p in files("A31a", prefs=[pref] + NEIGHBORS.get(pref, [])):
        # 同じ川・同じ種類のファイルが複数の都県に入っていても1回だけ使う（ファイル名から都県コードを除いて比較）
        parts = p.name.split("\\")
        sig = (parts[0] if len(parts) > 1 else p.parent.name, re.sub(r"_\d{2}_", "_", parts[-1]))
        if sig in seen_files:
            continue
        seen_files.add(sig)
        folder = re.split(r"[\\/]", p.name)[0] if "\\" in p.name else p.parent.name
        folders[folder] += 1
        gg, ff = ksj.read(p, bbox=tight)
        keys = list(ff)
        if "A31a_205" in ff:
            depth_g += list(gg); depth_v += [depth_rank("A31a_205")({"A31a_205": v}) for v in ff["A31a_205"]]
        elif any(k.startswith("A31a_3") for k in keys):  # 浸水継続時間（ランクコード）
            k = sorted(k for k in keys if k.startswith("A31a_3"))[-1]
            # 継続時間ランク（A31a 仕様書）: 1 12h未満 2 12〜24h 3 1〜3日 4 3日〜1週 5以上 1週以上
            dmap = {1: 1, 2: 2, 3: 2, 4: 3}
            dur_g += list(gg); dur_v += [dmap.get(int(v), 4) if v not in (None, "") and int(v) > 0 else None for v in ff[k]]
        elif any(k.startswith("A31a_4") or k.startswith("A31a_5") for k in keys):  # 家屋倒壊等氾濫想定区域
            # 危険区域区分（A31a 仕様書）: 1=氾濫流 2=河岸侵食 → schema: 2=氾濫流 1=河岸侵食
            kk = "A31a_405" if "A31a_405" in ff else None
            if kk:
                kinds = [{1: 2, 2: 1}.get(int(v)) if v not in (None, "") else None for v in ff[kk]]
            else:
                kinds = [2 if "氾濫流" in unicodedata.normalize("NFC", str(p)) else 1] * len(gg)
            col_g += list(gg); col_v += kinds
            diag.setdefault(folder, Counter()).update(f"kind{v}" for v in kinds)
        diag.setdefault(folder, Counter())["features_in_area"] += len(gg)
        if len(gg):
            d_ = diag[folder]
            d_.update("type:" + t for t in shapely.get_type_id(gg).astype(str))
            d_["invalid"] += int((~shapely.is_valid(gg)).sum())
            d_["empty"] += int(shapely.is_empty(gg).sum())
            d_["cells_hit"] += len(set(STRtree(gg).query(cells, predicate="intersects")[0].tolist()))
        diag[folder]["fields:" + ",".join(keys)] += 1
        if "A31a_205" in ff:
            diag[folder].update(f"rank{v}" for v in ff["A31a_205"])
    stats["A31a_folders"] = dict(folders)
    stats["A31a_diag"] = {k: dict(v) for k, v in diag.items()}
    cols["flood_depth"] = judge_polys(cells, depth_g, depth_v)
    cols["flood_duration"] = judge_polys(cells, dur_g, dur_v) if dur_g else np.full(len(codes), 255, np.uint8)
    cols["collapse"] = judge_polys(cells, col_g, col_v) if col_g else np.full(len(codes), 255, np.uint8)

    # 2b. ハザードマップポータルの地図画像で補う（国土数値情報にない区域・より深いランク）
    #     各メッシュに 6×6 点を置いて読み、国土数値情報の値と厳しい方を採る（「少しでもかかれば該当」に合わせる）
    if use_portal:
        from . import verify_tiles as VT

        ts = VT._session()
        tl = {k: VT.Tiles(VT.LAYERS[k], cache.parent / "tiles", ts) for k in ("depth", "hanran", "kagan")}
        pd_ = np.zeros(len(codes), np.uint8)
        ph = np.zeros(len(codes), np.uint8)
        for i, c in enumerate(codes):
            cl = M.cell(int(c))
            for yy in range(6):
                for xx in range(6):
                    la = cl.south + (yy + 0.5) / 6 * M.DLAT
                    lo = cl.west + (xx + 0.5) / 6 * M.DLON
                    r = VT.classify(tl["depth"].rgba(la, lo), VT.DEPTH_COLORS)
                    if r > pd_[i]:
                        pd_[i] = r
                    if tl["hanran"].rgba(la, lo)[3] >= 128:
                        ph[i] = 2
                    elif ph[i] < 1 and tl["kagan"].rgba(la, lo)[3] >= 128:
                        ph[i] = 1
        stats["portal_raised_depth"] = int((pd_ > cols["flood_depth"]).sum())
        stats["portal_raised_collapse"] = int((ph > np.where(cols["collapse"] == 255, 0, cols["collapse"])).sum())
        cols["flood_depth"] = np.maximum(cols["flood_depth"], pd_)
        cols["collapse"] = np.maximum(np.where(cols["collapse"] == 255, 0, cols["collapse"]), ph).astype(np.uint8)

    # 3. 土砂（A33 警戒区域、A47 急傾斜地崩壊危険区域）、A48 災害危険区域
    gg, ff = ksj.read(files("A33")[0], bbox=tight)
    cols["sediment"] = judge_polys(cells, list(gg), [int(v) if int(v) in (1, 2) else None for v in ff["A33_002"]])
    for key, c in (("steep", "A47"), ("disaster_zone", "A48")):
        gs = []
        try:
            fs = files(c)
        except FileNotFoundError as ex:
            # 災害危険区域（A48）は、区域を指定していない県のファイルが無い（例: 埼玉県）。
            # その県では「区域なし」として扱い、報告に残す
            if c != "A48":
                raise
            log(f"{c}: この県のファイルが無いので、災害危険区域なしとして扱います（{ex}）")
            stats["A48_no_file"] = True
            fs = []
        for p in fs:
            gg, _ = ksj.read(p, bbox=tight)
            gs += list(gg)
        cols[key] = judge_polys(cells, gs, [1] * len(gs))

    # 4. 用途地域（A29）: 市区町村別ファイル。メッシュ中心の用途地域
    zf = [p for p in files("A29") if p.stem.endswith(code)] or files("A29")
    gg, ff = ksj.read(zf[0], bbox=tight)
    zone = np.zeros(len(codes), np.uint8)
    tree = STRtree(gg)
    pts = shapely.points(centers[:, 1], centers[:, 0])
    pi, gi = tree.query(pts, predicate="within")
    zcode = np.asarray(ff["A29_004"])
    zone[pi] = [A29_ZONING.get(int(zcode[j]), 0) for j in gi]
    cols["zoning"] = zone
    stats["A29_file"] = zf[0].name

    # 5. 土地利用（L03-b-c 都市地域）: 細かい区画の重心を100mメッシュに集計し、最も多い種別を採る
    #    （中心点1つで判定すると、道路上に中心が落ちただけで除外されてしまうため）
    mesh1 = sorted({str(int(c))[:4] for c in codes})
    try:
        index = {int(c): i for i, c in enumerate(codes)}
        tally = np.zeros((len(codes), 5), dtype=np.int32)  # 0その他 1河川 2道路 3鉄道 4海
        for p in files("L03-b-c", mesh1=mesh1):
            gg, ff = ksj.read(p, bbox=tight)
            k = "土地利用種別" if "土地利用種別" in ff else next(x for x in ff if x.endswith("_002"))
            kinds = np.asarray(ff[k]).astype(str)
            cc = shapely.get_coordinates(shapely.centroid(gg))
            for (lon_, lat_), kind in zip(cc, kinds):
                i = index.get(M.code_from_latlon(lat_, lon_))
                if i is not None:
                    tally[i, L03_LANDUSE.get(kind.zfill(4), 0)] += 1
            stats.setdefault("L03_kinds", Counter()).update(kinds.tolist())
        lu = np.where(tally.sum(axis=1) > 0, tally.argmax(axis=1), 255).astype(np.uint8)
        stats["L03_subcells_per_mesh"] = float(np.median(tally.sum(axis=1)))
        cols["landuse"] = lu
    except Exception as ex:  # 土地利用は除外判定だけに使うので、失敗しても続ける
        log(f"土地利用の読み込みに失敗: {ex!r}")

    # 6. 駅（N02 駅、S12 乗降客数）
    sf = next(p for p in files("N02") if "Station" in p.name)
    gg, ff = ksj.read(sf, bbox=bbox)
    cen = shapely.centroid(gg)
    names, groups = np.asarray(ff["N02_005"]), np.asarray(ff["N02_005g"])
    users_by_group = Counter()
    try:
        uf = next(p for p in files("S12") if "Passengers" in p.name or p.suffix in (".geojson", ".shp"))
        _, uf_f = ksj.read(uf, bbox=bbox)
        ykeys = sorted(k for k in uf_f if re.fullmatch(r"S12_\d{3}", k) and int(k[4:]) >= 9 and (int(k[4:]) - 9) % 4 == 0)
        for i, gcode in enumerate(np.asarray(uf_f["S12_001g"])):
            vals = [uf_f[k][i] for k in ykeys if uf_f[k][i] not in (None, "") and float(uf_f[k][i]) > 0]
            if vals:
                users_by_group[str(gcode)] += int(float(vals[-1]))
        stats["S12_year_columns"] = ykeys
    except Exception as ex:
        log(f"乗降客数の読み込みに失敗: {ex!r}")
    # 同じグループ（乗換駅）は1駅にまとめる
    st = {}
    for i, gcode in enumerate(groups):
        k = str(gcode)
        st.setdefault(k, {"name": names[i], "pts": []})["pts"].append((cen[i].y, cen[i].x))
    stations = []
    for k, v in st.items():
        la, lo = np.mean([p[0] for p in v["pts"]]), np.mean([p[1] for p in v["pts"]])
        stations.append({"id": len(stations), "name": str(v["name"]), "lat": round(float(la), 5), "lon": round(float(lo), 5),
                         "users": int(users_by_group.get(k, 0)) or None})
    sx, sy = _meters([x["lat"] for x in stations], [x["lon"] for x in stations], lat0, lon0)
    d = np.hypot(cx[:, None] - sx[None, :], cy[:, None] - sy[None, :])
    near = d.argmin(axis=1)
    cols["station"] = near.astype(np.uint16)
    cols["station_m"] = _clip16(d.min(axis=1))
    u = np.array([x["users"] or 0 for x in stations])
    cols["station_users"] = np.where(u[near] > 0, u[near], 4294967295).astype(np.uint32)

    # 7. 施設（P04 医療機関、P29 学校、P14 福祉施設のうち保育所）
    fac_pts: dict[str, tuple] = {}
    c_key = [""]

    def facility(c, pred):
        gg, ff = ksj.read(files(c)[0], bbox=bbox)
        keep = np.array([pred({k: ff[k][i] for k in ff}) for i in range(len(gg))], dtype=bool)
        pts_ = shapely.get_coordinates(gg[keep]) if keep.any() else np.zeros((0, 2))
        fac_pts[c_key[0]] = (pts_[:, 1], pts_[:, 0])
        return _meters(pts_[:, 1], pts_[:, 0], lat0, lon0), int(keep.sum())

    def as_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    specs = {
        "hospital": ("P04", lambda r: as_int(r.get("P04_001")) == 1),
        "clinic": ("P04", lambda r: as_int(r.get("P04_001")) == 2),
        "elem": ("P29", lambda r: str(r.get("P29_003")) == "16001"),
        "junior": ("P29", lambda r: str(r.get("P29_003")) in ("16002", "16003")),
        "kinder": ("P29", lambda r: str(r.get("P29_003")) in ("16011", "16012")),
        "nursery": ("P14", lambda r: any(w_ in str(r.get("P14_008") or "") for w_ in ("保育園", "保育所", "こども園"))),
    }
    stats["facilities"] = {}
    for key, (c, pred) in specs.items():
        try:
            c_key[0] = key
            (px, py), n = facility(c, pred)
            dmin, cnt = nearest_and_counts(cx, cy, px, py)
            cols[f"{key}_m"] = _clip16(dmin)
            cols[f"{key}_n1k"] = cnt[1000].astype(np.uint16)
            cols[f"{key}_n3k"] = cnt[3000].astype(np.uint16)
            stats["facilities"][key] = n
        except Exception as ex:
            log(f"{key} の読み込みに失敗: {ex!r}")

    # 8. OpenStreetMap（ODbL）: 徒歩分、スーパー・コンビニ、公園
    if osm_pbf:
        from . import osm as O

        od = O.load(str(osm_pbf), lat0, lon0)
        net = O.Network(od)
        log(f"OSM: ノード {len(od.node_xy):,}、辺 {len(od.edges):,}、スーパー {len(od.supermarkets)}、コンビニ {len(od.convenience)}、公園 {len(od.parks)}")
        stats["osm"] = {"nodes": len(od.node_xy), "edges": len(od.edges), "supermarkets": len(od.supermarkets),
                        "convenience": len(od.convenience), "parks": len(od.parks),
                        **{k: len(v) for k, v in od.spots.items()}}
        sources = {"station": (np.array([x["lat"] for x in stations]), np.array([x["lon"] for x in stations])), **fac_pts}
        for key, lst in (("super", od.supermarkets), ("conv", od.convenience)):
            arr = np.array(lst) if lst else np.zeros((0, 2))
            sources[key] = (arr[:, 0], arr[:, 1])
            px, py = _meters(arr[:, 0], arr[:, 1], lat0, lon0)
            _, cnt = nearest_and_counts(cx, cy, px, py)
            cols[f"{key}_n1k"] = cnt[1000].astype(np.uint16)
        for key, (la, lo) in sources.items():
            cols[f"walk_{key}"] = O.walk_minutes(net, centers[:, 0], centers[:, 1], net.distance_from(la, lo))
        cols.update(O.spot_columns(net, centers[:, 0], centers[:, 1]))
        park = np.zeros(len(codes), np.uint8)
        if od.parks:
            ptree = STRtree(np.array(od.parks, dtype=object))
            pi, _ = ptree.query(pts, predicate="within")
            park[np.unique(pi)] = 1
        cols["park"] = park
        stats["walk_station_median"] = float(np.median(cols["walk_station"][cols["walk_station"] != 255]))

    # 9. 人口（e-Stat 250mメッシュ）と町丁目・治安（e-Stat 小地域境界、警視庁）
    if with_estat:
        from . import estat as E

        try:
            pop = E.load_mesh_pop(s, mesh1, cache.parent, log)
            mc = np.array([E.mesh250_center(k) for k in pop])
            vals = np.array([[np.nan if v is None else v for v in pop[k]] for k in pop], dtype=float)
            mx, my = _meters(mc[:, 0], mc[:, 1], lat0, lon0)
            from scipy.spatial import cKDTree

            near = cKDTree(np.stack([mx, my], 1)).query_ball_point(np.stack([cx, cy], 1), r=1000)
            tot = np.array([np.nansum(vals[ix, 0]) for ix in near])
            # 年齢構成は、年齢別が秘匿されていない250mメッシュだけで割合を出す
            ok_age = ~np.isnan(vals[:, 1]) & ~np.isnan(vals[:, 2]) & ~np.isnan(vals[:, 0])
            kid = np.array([vals[[i for i in ix if ok_age[i]], 1].sum() / max(vals[[i for i in ix if ok_age[i]], 0].sum(), 1) for ix in near])
            eld = np.array([vals[[i for i in ix if ok_age[i]], 2].sum() / max(vals[[i for i in ix if ok_age[i]], 0].sum(), 1) for ix in near])
            cols["pop_1k"] = np.round(tot).astype(np.uint32)
            cols["kids_pct"] = np.round(kid * 1000).astype(np.uint16)
            cols["elder_pct"] = np.round(eld * 1000).astype(np.uint16)
            stats["estat_mesh250"] = {"meshes": len(pop), "age_ok_ratio": round(float(ok_age.mean()), 3)}
        except Exception as ex:
            log(f"人口の読み込みに失敗: {ex!r}")
        try:
            ag, anames, acity, ajinko, awater = E.load_areas(s, pref, cache.parent)
            loader, k1k, krate = CRIME_SPEC.get(pref, (None, None, None))
            crime_ok = False
            crime, cyear, ccols = {}, None, []
            if loader:
                try:
                    fn = getattr(E, loader)
                    crime, cyear, ccols = fn(s, cache.parent, pref, log) if loader == "load_street_crime" else fn(s, cache.parent, log)
                    crime_ok = True
                except Exception as ex:
                    log(f"犯罪データの読み込みに失敗: {ex!r}")
            counts = E.match_crime(anames, crime)
            if crime_ok:
                # 照合の漏れを確かめる: CSV 側のこの市区町村の件数と、町丁目に結び付いた件数
                stats["crime_csv_total_in_muni"] = sum(v for k, v in crime.items() if E.nfkc(k).startswith(name))
                stats["crime_matched_total_in_muni"] = int(sum(c for c, a in zip(counts, acity) if c and a == code))
                if pref in ABSENT_IS_ZERO:
                    counts, left = E.spread_unmatched(anames, counts, crime, ajinko)
                    stats["crime_assigned_total_in_muni"] = round(sum(c for c, a in zip(counts, acity) if a == code), 1)
                    stats["crime_unassigned_examples"] = [k for k in left if E.nfkc(k).startswith(name)][:15]
            # 水面（川・池）は犯罪 0 件の区域として扱う
            counts = [0 if w else c for c, w in zip(counts, awater)]
            matched = np.array([c is not None for c in counts])
            mine = np.array([c == code for c in acity]) & ~awater
            stats["crime"] = {"year": cyear, "columns": ccols, "towns_in_muni": int(mine.sum()),
                              "matched_in_muni": int((matched & mine).sum()),
                              "unmatched_examples": [n for n, m_, mm in zip(anames, matched, mine) if mm and not m_][:15]}
            # メッシュ中心が属する町丁目
            atree = STRtree(ag)
            pi, gi = atree.query(pts, predicate="within")
            town = np.zeros(len(codes), np.uint32)
            town[pi] = gi + 1
            cols["town"] = town
            cnt = np.array([c if c is not None else np.nan for c in counts], dtype=float)
            # 人口が少ない町丁目（公園・大学など）は千人あたりにすると値が跳ねるので出さない
            rate = np.where((ajinko >= MIN_TOWN_POP) & ~np.isnan(cnt) & ~awater, cnt / np.maximum(ajinko, 1) * 1000, np.nan)
            tr = np.full(len(codes), 65535, np.uint16)
            has = town > 0
            rv = rate[town[has] - 1]
            tr[np.where(has)[0][~np.isnan(rv)]] = np.round(np.minimum(rv[~np.isnan(rv)] * 10, 65534)).astype(np.uint16)
            if crime_ok:
                cols[krate] = tr
            # 1km圏の推計: 円にかかる町丁目の件数を面積で按分（件数が分からない町丁目があればデータなし）
            circles = shapely.buffer(shapely.points(cx, cy), 1000, quad_segs=8)
            ag_m = shapely.transform(ag, lambda xy: np.stack(_meters(xy[:, 1], xy[:, 0], lat0, lon0), 1))
            areas = shapely.area(ag_m)
            mt = STRtree(ag_m)
            ci, gj = mt.query(circles, predicate="intersects")
            inter = shapely.area(shapely.intersection(circles[ci], ag_m[gj]))
            est = np.zeros(len(codes))
            missing = np.zeros(len(codes), bool)
            for c_, g_, a_ in zip(ci, gj, inter):
                if np.isnan(cnt[g_]):
                    # 警視庁CSVに載っていない町丁目（河川敷や、件数が無い町丁目と思われる）は 0 件として数える。
                    # 載らない理由は未確認なので、報告に件数を残す
                    continue
                est[c_] += cnt[g_] * a_ / max(areas[g_], 1)
            # 都外（川崎市など）にかかる円は、都内部分の密度で円全体に引き延ばす。
            # 都内部分が 75% 未満なら推計が粗すぎるので「データなし」。
            # 円のうち隣の県（犯罪件数が分からない範囲）にかかる割合を引く。海や川は「件数0」として数えに入れる
            other = []
            for pf in LAND_NEIGHBORS.get(pref, []):
                try:
                    for z in ksj.fetch("N03", pf, cache, session=s, log=log):
                        for vf in ksj.vector_files(ksj.extract(z)):
                            gg, _ = ksj.read(vf, bbox=(w - 0.02, so - 0.02, e + 0.02, no + 0.02))
                            other += list(gg)
                except Exception as ex:
                    log(f"N03 {pf} の読み込みに失敗: {ex!r}")
            outside = np.zeros(len(codes))
            if other:
                og = shapely.transform(np.array(other, dtype=object), lambda xy: np.stack(_meters(xy[:, 1], xy[:, 0], lat0, lon0), 1))
                og = shapely.make_valid(og)
                otree = STRtree(og)
                oi, oj = otree.query(circles, predicate="intersects")
                np.add.at(outside, oi, shapely.area(shapely.intersection(circles[oi], og[oj])))
            frac = 1 - outside / (np.pi * 1000**2)
            stats["crime"]["other_pref_polys"] = len(other)
            stats["crime"]["nodata_by_cover"] = int((frac < MIN_CRIME_COVER).sum())
            used = sorted(set(gj[(inter > 0.05 * areas[gj]) & np.isnan(cnt[gj])].tolist()))
            stats["crime"]["cells_touching_unlisted_towns"] = int(len(set(ci[(inter > 0.05 * areas[gj]) & np.isnan(cnt[gj])].tolist())))
            stats["crime"]["unmatched_near"] = [anames[i] for i in used][:20]
            stats["crime"]["csv_near_examples"] = sorted(k for k in crime if any(
                k.startswith(re.sub(r"[一二三四五六七八九十]+丁目$", "", anames[i])) for i in used))[:20]
            missing |= frac < MIN_CRIME_COVER
            est = est / np.maximum(np.minimum(frac, 1.0), MIN_CRIME_COVER)
            if crime_ok:
                cols[k1k] = np.where(missing, 65535, np.minimum(np.round(est), 65534)).astype(np.uint16)
            stats["crime"]["crime_1k_nodata"] = int(missing.sum())
            stats["crime"]["crime_1k_extrapolated"] = int(((frac < 0.99) & ~missing).sum())
            stats["crime"]["low_pop_towns_in_muni"] = int((mine & (ajinko < MIN_TOWN_POP)).sum())
            area_list = [{"id": int(i + 1), "name": anames[i].removeprefix(name), "kind": "水面" if awater[i] else "町丁・字等",
                          "crime": None if np.isnan(cnt[i]) else round(float(cnt[i]), 1), "pop": int(ajinko[i]),
                          "crime_rate": None if np.isnan(rate[i]) else round(float(rate[i]), 1)}
                         for i in sorted(set((town[has] - 1).tolist()))]
            # id は町丁目の通し番号（town の値 - 1 が配列の位置）。使う町丁目だけを書き出す
            stats["areas_written"] = len(area_list)
            areas_out.extend(area_list)
            if crime_ok:
                data_dates["police" if pref == "13" else f"police_{pref}"] = f"{cyear}年"
        except Exception as ex:
            log(f"町丁目・犯罪の読み込みに失敗: {ex!r}")
            import traceback
            traceback.print_exc()

    # 国土数値情報にない列は「データなし」
    for c in schema.COLUMNS:
        if c["key"] not in cols and c.get("nodata") is not None and c["key"] not in ("town", "station"):
            cols[c["key"]] = np.full(len(codes), c["nodata"])
    cols.setdefault("town", np.zeros(len(codes), np.uint32))
    poi = {"stations": stations}
    muni = Muni(code, name, PREF_NAMES.get(pref, pref), cols, areas_out, poi)
    stats["data_dates"] = data_dates
    return muni, stats


def report(muni: Muni, stats: dict) -> str:
    lines = [f"# {muni.pref}{muni.name}（{muni.code}）の判定結果\n", f"- 判定対象: {muni.rows:,} メッシュ"]
    for k, v in stats.items():
        if k != "name":
            lines.append(f"- {k}: {dict(v) if isinstance(v, Counter) else v}")
    lines.append("\n| 列 | 値の分布 |\n|---|---|")
    for c in schema.COLUMNS:
        a = muni.columns.get(c["key"])
        if a is None or c["kind"] == "id":
            continue
        a = np.asarray(a)
        if c["kind"] in ("rank", "flag", "enum"):
            cnt = Counter(a.tolist())
            lab = {o["v"]: o["label"] for o in c.get("options", [])}
            dist = ", ".join(f"{lab.get(v, 'データなし' if v == c.get('nodata') else v)} {n:,}" for v, n in sorted(cnt.items()))
        else:
            ok = a[a != c.get("nodata")]
            dist = f"データなし {int((a == c.get('nodata')).sum()):,}" + (f" / 最小 {ok.min()} 中央 {np.median(ok):.0f} 最大 {ok.max()}" if len(ok) else "")
        lines.append(f"| {c['label']} | {dist} |")
    return "\n".join(lines) + "\n"


FACILITY_SOURCES = {f"{k}_{s}": {"hospital": "ksj_P04", "clinic": "ksj_P04", "nursery": "ksj_P14"}.get(k, "ksj_P29")
                    for k in ("hospital", "clinic", "elem", "junior", "nursery", "kinder") for s in ("m", "n1k", "n3k")}
COLUMN_SOURCES = {"flood_depth": "ksj_A31a_portal", "collapse": "ksj_A31a_portal", "sediment": "ksj_A33", "steep": "ksj_A47",
                  "disaster_zone": "ksj_A48", "zoning": "ksj_A29", "landuse": "ksj_L03",
                  "station_users": "ksj_S12", **FACILITY_SOURCES}


def release(out, munis: list[Muni], stats: list[dict], osm_date: str = "", force: bool = True, carry_over: bool = False):
    """判定済みの市区町村をまとめて1つの版として書き出す"""
    from datetime import date

    dates: dict = {}
    for st in stats:
        dates.update(st.get("data_dates", {}))
    write_release(out, munis, demo=False, force=force,
                  data_dates={"built": date.today().isoformat(), **({"osm": osm_date, "osm_spots": osm_date} if osm_date else {}),
                              **dates, "estat_mesh": "令和2年国勢調査"},
                  column_sources=COLUMN_SOURCES, carry_over=carry_over)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pref", type=ksj.pref_code, default="13")
    ap.add_argument("--code", type=ksj.muni_code, default="13112")
    ap.add_argument("--cache", default="raw/ksj")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--osm", default=None, help="切り出し済みの OSM PBF（なければ徒歩分は「データなし」）")
    ap.add_argument("--osm-date", default="")
    a = ap.parse_args(argv)
    muni, stats = build(a.pref, a.code, Path(a.cache), print, osm_pbf=Path(a.osm) if a.osm else None)
    release(a.out, [muni], [stats], a.osm_date)
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text(report(muni, stats), encoding="utf-8")
    print(report(muni, stats))


if __name__ == "__main__":
    main()
