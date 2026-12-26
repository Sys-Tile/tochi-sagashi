"""都道府県内の市区町村をまとめて判定する（GitHub Actions で分割して並列に動かす）

  # 対象の市区町村コードを n 組に分けて JSON で出す（Actions の matrix 用）
  python -m landbatch.many list --pref 13 --groups 4
  # 1組ぶんを判定し、市区町村ごとに out/{code}.npz・{code}.json と reports/{code}.md を書く
  python -m landbatch.many build --pref 13 --codes 13101,13102 --osm-src raw/osm/kanto-latest.osm.pbf --out parts
  # 判定済みの結果を集めて1つの版として書き出す
  python -m landbatch.many release --parts parts --out ../web/public/data --osm-date 2026-12-01
  # 公開済みの版に、近所の施設（神社・寺・喫茶店・本屋・図書館）の列だけを計算し直して入れる
  python -m landbatch.many spots --osm 東京都=kanto.osm.pbf --osm 長野県=chubu.osm.pbf --out ../web/public/data --osm-date 2026-12-01
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import shapely

from . import ksj, schema
from . import mesh as M
from . import osm as O
from . import real as R
from .export import Muni, load_muni, write_release

# v1 では島しょ部（大島町〜小笠原村、コード 13360 以降）を対象外にする
EXCLUDE_FROM = {"13": 13360}


def municipalities(pref: str, cache: Path, log=print) -> list[dict]:
    """国土数値情報 N03（行政区域）から、対象の市区町村コード・名前・メッシュ数の目安を返す"""
    s = ksj._session()
    z = ksj.fetch("N03", pref, cache, session=s, log=log)
    g, f = ksj.read(ksj.vector_files(ksj.extract(z[0]))[0])
    codes = np.asarray(f["N03_007"])
    lim = EXCLUDE_FROM.get(pref)
    out = {}
    for c in sorted({c for c in codes if c}):
        if (lim and int(c) >= lim) or c.endswith("000"):  # 13000 などは「所属未定地」（埋立地など）
            continue
        sel = codes == c
        area = shapely.union_all(g[sel])
        lat = area.centroid.y
        km2 = shapely.area(area) * (111.32 * np.cos(np.radians(lat))) * 110.95
        out[c] = {"code": c, "name": ksj.muni_name(f, sel), "approx_meshes": int(km2 * 100),
                  "bbox": [round(v, 5) for v in area.bounds]}
    return list(out.values())


def split(munis: list[dict], groups: int) -> list[list[str]]:
    """メッシュ数がなるべく均等になるように分ける（大きい順に、いちばん軽い組へ入れる）"""
    bins = [[0, []] for _ in range(max(1, groups))]
    for m in sorted(munis, key=lambda m: -m["approx_meshes"]):
        b = min(bins, key=lambda b: b[0])
        b[0] += m["approx_meshes"]
        b[1].append(m["code"])
    return [sorted(b[1]) for b in bins if b[1]]


def extract_osm(src: Path, bbox, dst: Path):
    w, so, e, no = bbox
    b = f"{w - 0.06},{so - 0.05},{e + 0.06},{no + 0.05}"  # 周辺5km程度（駅・施設までの道）
    subprocess.run(["osmium", "extract", "-b", b, str(src), "-o", str(dst), "--overwrite"], check=True,
                   stdout=subprocess.DEVNULL)


def _plain(v):
    """json にできない numpy の値を Python の値にする"""
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, np.ndarray):
        return v.tolist()
    raise TypeError(type(v))


def save_part(out: Path, muni: Muni, stats: dict):
    """1市区町村の判定結果を書く。読むだけでコードが動く pickle は使わず、数値の配列と JSON に分ける"""
    np.savez_compressed(out / f"{muni.code}.npz", **muni.columns)
    meta = {"code": muni.code, "name": muni.name, "pref": muni.pref, "area": muni.area, "poi": muni.poi, "stats": stats}
    (out / f"{muni.code}.json").write_text(json.dumps(meta, ensure_ascii=False, default=_plain), encoding="utf-8")


def load_part(path: Path) -> tuple[Muni, dict]:
    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    code = ksj.muni_code(meta["code"])
    if code != path.stem:
        raise ValueError(f"{path.name}: 中身の市区町村コードが {code} です")
    with np.load(path, allow_pickle=False) as z:
        cols = {k: z[k] for k in z.files}
    return Muni(code, meta["name"], meta["pref"], cols, meta["area"], meta["poi"]), meta["stats"]


def cmd_list(a):
    ms = municipalities(a.pref, Path(a.cache), log=lambda *x: print(*x, file=sys.stderr))
    if a.only:
        keep = {x.strip() for x in a.only.split(",") if x.strip()}
        ms = [m for m in ms if m["code"] in keep or m["name"] in keep]
        missing = keep - {m["code"] for m in ms} - {m["name"] for m in ms}
        if missing:
            sys.exit(f"見つからない市区町村: {sorted(missing)}")
    groups = split(ms, a.groups)
    bb = [min(m["bbox"][0] for m in ms), min(m["bbox"][1] for m in ms),
          max(m["bbox"][2] for m in ms), max(m["bbox"][3] for m in ms)]
    print(json.dumps({"groups": [",".join(g) for g in groups], "count": len(ms),
                      "names": [m["name"] for m in ms], "bbox": [round(v, 3) for v in bb],
                      "approx_meshes": sum(m["approx_meshes"] for m in ms)}, ensure_ascii=False))


def cmd_build(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rep = Path(a.reports)
    rep.mkdir(parents=True, exist_ok=True)
    info = {m["code"]: m for m in municipalities(a.pref, Path(a.cache))}
    failed = []
    for code in a.codes.split(","):
        t0 = time.time()
        print(f"::group::{code} {info.get(code, {}).get('name', '')}", flush=True)
        try:
            osm = None
            if a.osm_src:
                osm = Path(a.cache).parent / "osm" / f"area-{code}.osm.pbf"
                osm.parent.mkdir(parents=True, exist_ok=True)
                extract_osm(Path(a.osm_src), info[code]["bbox"], osm)
            muni, stats = R.build(a.pref, code, Path(a.cache), lambda *x: print(*x, flush=True), osm_pbf=osm)
            stats["seconds"] = round(time.time() - t0)
            save_part(out, muni, stats)
            (rep / f"{code}.md").write_text(R.report(muni, stats), encoding="utf-8")
            if osm:
                osm.unlink(missing_ok=True)
            print(f"{code} {muni.name}: {muni.rows:,} メッシュ、{stats['seconds']} 秒", flush=True)
        except Exception:
            traceback.print_exc()
            failed.append(code)
        print("::endgroup::", flush=True)
        # 最初の2つが続けて失敗したら、共通の原因（データの形式変更など）とみなして止める。
        # 残りも同じ理由で失敗し、実行時間だけを使ってしまうため
        if len(failed) >= 2 and failed == a.codes.split(",")[:len(failed)]:
            print(f"::error::最初の {len(failed)} 市区町村が続けて失敗したので、この組の判定を止めます")
            sys.exit(1)
    if failed:
        print(f"::warning::判定に失敗した市区町村: {','.join(failed)}")
    # 1つでも成功していれば次へ進む（失敗分は前の版にも載らないので、報告で分かるようにする）
    (out / f"failed-{a.codes.split(',')[0]}.json").write_text(json.dumps(failed))


def cmd_release(a):
    parts = sorted(Path(a.parts).rglob("*.npz"))
    munis, stats = [], []
    for p in parts:
        m, st = load_part(p)
        if m.code.endswith("000"):  # 所属未定地は市区町村ではないので載せない
            continue
        munis.append(m)
        stats.append(st)
    failed = [c for f in Path(a.parts).rglob("failed-*.json") for c in json.loads(f.read_text())]
    if not munis:
        sys.exit("判定済みの市区町村がありません")
    munis_stats = sorted(zip(munis, stats), key=lambda x: x[0].code)
    # 今回作り直さなかった市区町村（別の県など）は前の版から引き継ぐ
    R.release(a.out, [m for m, _ in munis_stats], [s for _, s in munis_stats], a.osm_date, carry_over=True)
    lines = ["# 判定結果の一覧\n", f"- 市区町村: {len(munis)}（失敗: {', '.join(failed) or 'なし'}）",
             f"- メッシュ合計: {sum(m.rows for m in munis):,}\n",
             "| コード | 名前 | メッシュ | 秒 | 徒歩分（駅・中央値） | 犯罪1km データなし | 町丁目の犯罪照合 | 住める土地 |",
             "|---|---|---|---|---|---|---|---|"]
    for m, st in munis_stats:
        cr = st.get("crime", {})
        hb = st.get("habitable")
        hab = f"{hb['after']:,}/{hb['before']:,}" if hb else ""
        lines.append(f"| {m.code} | {m.name} | {m.rows:,} | {st.get('seconds', '')} | {st.get('walk_station_median', '')} "
                     f"| {cr.get('crime_1k_nodata', '')} | {cr.get('matched_in_muni', '')}/{cr.get('towns_in_muni', '')} "
                     f"| {hab} |")
    Path(a.summary).parent.mkdir(parents=True, exist_ok=True)
    Path(a.summary).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def _spots_one(job) -> tuple[Muni, dict]:
    out, base, entry, src = job
    muni = load_muni(out, base, entry)
    centers = np.array([M.cell(int(c)).center for c in muni.columns["mesh"]])
    so, w, no, e = entry["bbox"]
    with tempfile.TemporaryDirectory() as tmp:
        pbf = Path(tmp) / "area.osm.pbf"
        extract_osm(Path(src), (w, so, e, no), pbf)
        od = O.load(str(pbf), centers[:, 0].mean(), centers[:, 1].mean())
    muni.columns.update(O.spot_columns(O.Network(od), centers[:, 0], centers[:, 1]))
    print(f"{muni.code} {muni.name}: { {k: len(v) for k, v in od.spots.items()} }", flush=True)
    return muni, {k: len(v) for k, v in od.spots.items()}


def cmd_spots(a):
    man = json.loads((Path(a.out) / "manifest.json").read_text(encoding="utf-8"))
    src = dict(x.split("=", 1) for x in a.osm)
    missing = {m["pref"] for m in man["munis"]} - set(src)
    if missing:
        sys.exit(f"OSM のファイルが指定されていない都県: {sorted(missing)}")
    with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor(a.jobs) as ex:
        # 先に都県ごとの範囲へ切り出しておく（市区町村ごとに地方全体のファイルを読まないため）
        cut = {}
        for i, pref in enumerate(sorted({m["pref"] for m in man["munis"]})):
            bb = np.array([m["bbox"] for m in man["munis"] if m["pref"] == pref])
            (so, w), (no, e) = bb[:, :2].min(axis=0), bb[:, 2:].max(axis=0)
            cut[pref] = Path(tmp) / f"{i}.osm.pbf"
            extract_osm(Path(src[pref]), (w, so, e, no), cut[pref])
        # 1つでも失敗したら、何も書き出さずに止まる
        done = list(ex.map(_spots_one, [(a.out, man["base"], m, cut[m["pref"]]) for m in man["munis"]]))
    write_release(a.out, [m for m, _ in done], column_sources=R.COLUMN_SOURCES,
                  data_dates={**man["data_dates"], "osm_spots": a.osm_date})
    labels = dict(schema.SPOTS)
    lines = ["# 近所の施設の集計\n", f"- OpenStreetMap のデータ: {a.osm_date}",
             "- 施設の数は、市区町村を囲む四角形とその周辺約5kmの中の数です。徒歩10分以内は、判定したメッシュのうちの割合です\n",
             "| コード | 名前 | " + " | ".join(f"{v}の数 | {v}が徒歩10分以内" for v in labels.values()) + " |",
             "|---|---|" + "---|" * (2 * len(labels))]
    for m, n in done:
        lines.append(f"| {m.code} | {m.name} | " + " | ".join(
            f"{n[k]:,} | {np.mean(m.columns[f'walk_{k}'] <= 10):.0%}" for k in labels) + " |")
    Path(a.report).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("list")
    p.add_argument("--pref", type=ksj.pref_code, default="13")
    p.add_argument("--cache", default="raw/ksj")
    p.add_argument("--groups", type=int, default=4)
    p.add_argument("--only", default="", help="カンマ区切りで市区町村コードを絞る（試験用）")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("build")
    p.add_argument("--pref", type=ksj.pref_code, default="13")
    p.add_argument("--codes", type=ksj.muni_codes, required=True)
    p.add_argument("--cache", default="raw/ksj")
    p.add_argument("--osm-src", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--reports", default="../reports")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("release")
    p.add_argument("--parts", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--osm-date", default="")
    p.add_argument("--summary", default="../reports/summary.md")
    p.set_defaults(fn=cmd_release)
    p = sub.add_parser("spots")
    p.add_argument("--osm", action="append", required=True, help="都県名=PBF のパス（都県ごとに繰り返す）")
    p.add_argument("--out", required=True)
    p.add_argument("--osm-date", required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--report", default="../reports/spots.md")
    p.set_defaults(fn=cmd_spots)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
