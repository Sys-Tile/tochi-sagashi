"""e-Stat（国勢調査）と警視庁の犯罪オープンデータ。

- 250mメッシュ人口（令和2年国勢調査 地域メッシュ統計 T001142）: 1km圏の人口と年齢構成
  出典: https://www.e-stat.go.jp/help/data-definition-information/downloaddata/T001142.pdf
  250mメッシュでは秘匿のため年齢別が「*」になることがある。その場合は年齢構成の計算から外す
- 小地域（町丁・字等）境界（令和2年国勢調査）: 町丁目の名前・夜間人口（JINKO）
- 警視庁「区市町村の町丁別、罪種別及び手口別認知件数」（年累計CSV）
  出典: https://www.keishicho.metro.tokyo.lg.jp/about_mpd/jokyo_tokei/jokyo/ninchikensu.html

この作業環境（Claude）からは e-Stat・警視庁に接続できないため、GitHub Actions 上で動かす。
"""
from __future__ import annotations

import csv
import io
import re
import time
import unicodedata
import zipfile
from pathlib import Path

import numpy as np

from . import ksj

UA = {"User-Agent": "tochi-sagashi-batch/0.1 (+https://github.com/Sys-Tile/tochi-sagashi)"}
MESH_URL = "https://www.e-stat.go.jp/gis/statmap-search/data?statsId=T001142&code={code}&downloadType=2"
AREA_URL = ("https://www.e-stat.go.jp/gis/statmap-search/data?dlserveyId=A002005212020&code={code}"
            "&coordSys=1&format=shape&downloadType=5&datum=2011")
CRIME_PAGE = "https://www.keishicho.metro.tokyo.lg.jp/about_mpd/jokyo_tokei/jokyo/ninchikensu.html"
# 住まいに関わる罪種（決定事項）: 凶悪犯・粗暴犯・侵入窃盗・非侵入窃盗。知能犯・風俗犯・その他は含めない
CRIME_GROUPS = ("凶悪犯", "粗暴犯", "侵入窃盗", "非侵入窃盗")


def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s or "")).strip()


def _get(session, url, path: Path) -> Path:
    if path.exists() and path.stat().st_size > 0:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        try:
            r = session.get(url, timeout=180, headers=UA)
            r.raise_for_status()
            path.write_bytes(r.content)
            time.sleep(1)
            return path
        except Exception:
            if i == 2:
                raise
            time.sleep(5 * (i + 1))
    return path


def _decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("cp932", errors="replace")


# ---------- 250mメッシュ人口 ----------

def mesh250_center(code: str) -> tuple[float, float]:
    """5次メッシュ（250m、10桁）の中心 (lat, lon)。4次・5次は 1=南西 2=南東 3=北西 4=北東。"""
    p, u, q, v, r, w = int(code[0:2]), int(code[2:4]), int(code[4]), int(code[5]), int(code[6]), int(code[7])
    lat = p / 1.5 + q / 12 + r / 120
    lon = 100 + u + v / 8 + w / 80
    dlat, dlon = 1 / 120, 1 / 80
    for k in (code[8], code[9]):
        dlat, dlon = dlat / 2, dlon / 2
        k = int(k)
        lat += dlat if k in (3, 4) else 0
        lon += dlon if k in (2, 4) else 0
    return lat + dlat / 2, lon + dlon / 2


def load_mesh_pop(session, mesh1: list[str], cache: Path, log=print):
    """{250mメッシュコード: (総人口, 0-14歳, 65歳以上)}。秘匿は None。"""
    out = {}
    for m in mesh1:
        z = _get(session, MESH_URL.format(code=m), cache / "estat" / f"T001142_{m}.zip")
        with zipfile.ZipFile(z) as zf:
            name = next(n for n in zf.namelist() if n.lower().endswith(".txt") or n.lower().endswith(".csv"))
            rows = list(csv.reader(io.StringIO(_decode(zf.read(name)))))
        head = rows[0]
        idx = {h: i for i, h in enumerate(head)}
        key = idx.get("KEY_CODE", 0)
        cols = {k: idx.get(c) for k, c in (("pop", "T001142001"), ("kids", "T001142004"), ("elder", "T001142019"))}
        log(f"e-Stat {m}: {len(rows) - 2:,} 行、列 {cols}")

        def num(row, i):
            if i is None or i >= len(row):
                return None
            v = row[i].strip()
            return float(v) if re.fullmatch(r"\d+(\.\d+)?", v) else None

        for row in rows[2:]:
            if not row or not row[key].strip().isdigit():
                continue
            out[row[key].strip()] = tuple(num(row, cols[k]) for k in ("pop", "kids", "elder"))
    return out


# ---------- 町丁目境界 ----------

def load_areas(session, pref: str, cache: Path):
    """町丁・字等の境界。(geoms, names[市区町村名+町丁名], city_codes, jinko, water)
    water は水面調査区（HCODE 8154、川や池）。人も犯罪もない区域として扱う。"""
    z = _get(session, AREA_URL.format(code=pref), cache / "estat" / f"A002005212020_{pref}.zip")
    d = ksj.extract(z)
    shp = next(iter(sorted(d.rglob("*.shp"))))
    g, f = ksj.read(shp)
    water = np.array([str(h) == "8154" for h in f.get("HCODE", ["8101"] * len(g))])
    names = [nfkc(c) + nfkc(s) for c, s in zip(f["CITY_NAME"], f["S_NAME"])]
    city = [f"{pref}{str(c).zfill(3)}" for c in f["CITY"]]
    jinko = [float(x) if x not in (None, "") else 0.0 for x in f["JINKO"]]
    return g, names, city, np.array(jinko), water


# ---------- 犯罪 ----------

def pick_crime_csv(links: list[str], this_year: int) -> tuple[str, int]:
    """警視庁の CSV から、1年分が確定した最新の年のものを選ぶ。(URL, 年)
    年のファイル（R8.csv）は年の途中から載り、12月分が入るのは翌年になってから。1月初めの「前年」はまだ途中の件数なので、
    次の年のファイルが載った年か、おととし以前だけを確定とみなす。月ごとの途中経過（R8.10.csv）は使わない"""
    years, latest = {}, 0
    for u in links:
        m = re.match(r"([RH])(\d+)(.*)", u.rsplit("/", 1)[-1])
        if not m:
            continue
        y = (2018 if m.group(1) == "R" else 1988) + int(m.group(2))
        latest = max(latest, y)
        if m.group(3) == ".csv":
            years.setdefault(y, u)
    done = [y for y in years if y < latest or y <= this_year - 2]
    if not done:
        raise FileNotFoundError("警視庁のページに、1年分が確定した CSV が見つかりません")
    return years[max(done)], max(done)


def load_crime(session, cache: Path, log=print):
    """{市区町村名+町丁名: 件数（住まいに関わる罪種の合計）}, 年, 使った列"""
    html = session.get(CRIME_PAGE, timeout=60, headers=UA).text
    links = [u for h in re.findall(r'href="([^"]+\.csv)"', html) if (u := ksj.safe_url(CRIME_PAGE, h))]
    if not links:
        raise FileNotFoundError("警視庁のページに CSV が見つかりません")

    import datetime

    url, year = pick_crime_csv(links, datetime.date.today().year)
    p = _get(session, url, cache / "crime" / url.rsplit("/", 1)[-1])
    rows = list(csv.reader(io.StringIO(_decode(p.read_bytes()))))
    head = [nfkc(h) for h in rows[0]]
    use = [i for i, h in enumerate(head) if any(h.startswith(g) and h.endswith("計") for g in CRIME_GROUPS)]
    # 「非侵入窃盗計」は「侵入窃盗」でも始まらないので個別に判定済み
    log(f"犯罪CSV {url.rsplit('/', 1)[-1]}: {len(rows) - 1:,} 行、使う列 {[head[i] for i in use]}、先頭列 {head[:3]}")
    lead = next((i for i, h in enumerate(head) if "計" in h), 1)  # 町丁目名の列は最初の「計」列より前
    out = {}
    for row in rows[1:]:
        if not row:
            continue
        name = "".join(nfkc(row[i]) for i in range(min(lead, len(row))) if not nfkc(row[i]).replace(",", "").isdigit())
        n = 0
        for i in use:
            v = nfkc(row[i]).replace(",", "") if i < len(row) else ""
            n += int(v) if v.isdigit() else 0
        out[name] = out.get(name, 0) + n
    samples = [k for k in out if "世田谷" in k][:5] or list(out)[:5]
    log(f"犯罪CSVの町丁目名の例: {samples}")
    return out, year, [head[i] for i in use]


# 県警の犯罪オープンデータ（警察庁の様式。街頭犯罪7種、1件1行）
# 出典: 警察庁 犯罪オープンデータ リンク集 https://www.npa.go.jp/toukei/seianki/hanzaiopendatalink.html
STREET_CRIME = {
    "20": ("長野県警", "nagano", "https://www.pref.nagano.lg.jp/police/toukei/hanzai/opendata.html"),
    "11": ("埼玉県警", "saitama", "https://www.police.pref.saitama.lg.jp/c0011/kurashi/0pendata2019/opendate-2019.html"),
    "14": ("神奈川県警", "kanagawa", "https://www.police.pref.kanagawa.jp/tokei/hanzai_tokei/mesd0145.html"),
}
NAGANO_CRIME_PAGE = STREET_CRIME["20"][2]


def _street_crime_links(session, page: str, prefix: str):
    """[(CSVのURL, 年)]。CSV が年ごとの別ページにある県（埼玉）は、確定した最新年のページまでたどる"""
    import datetime

    html = session.get(page, timeout=60, headers=UA).text
    pat = rf'href="([^"]*{prefix}_(\d{{4}})[a-z]+\.csv)"'
    links = [(u, int(y)) for h, y in re.findall(pat, html) if (u := ksj.safe_url(page, h))]
    if links:
        return links
    subs = sorted({(u, int(y)) for h, y in re.findall(r'href="([^"]*open\w*?-?(\d{4})\.html)"', html)
                   if int(y) < datetime.date.today().year and (u := ksj.safe_url(page, h))}, key=lambda t: t[1])
    for sub, _ in reversed(subs):
        h = session.get(sub, timeout=60, headers=UA).text
        got = [(u, int(y)) for href, y in re.findall(pat, h) if (u := ksj.safe_url(sub, href))]
        if got:
            return got
    return []


def load_street_crime(session, cache: Path, pref: str, log=print):
    """県警 犯罪オープンデータ（街頭犯罪7種、1件1行）を {市区町村名+町丁目: 件数} に集計する"""
    import datetime

    label, prefix, page = STREET_CRIME[pref]
    links = _street_crime_links(session, page, prefix)
    if not links:
        raise FileNotFoundError(f"{label}のページに CSV が見つかりません")
    # 今年のファイルは年の途中までなので、確定した前年までの最新を使う
    years = sorted({y for _, y in links if y < datetime.date.today().year})
    year = years[-1]
    urls = [u for u, y in links if y == year]
    out: dict[str, int] = {}
    kinds = []
    for url in urls:
        p = _get(session, url, cache / f"crime-{prefix}" / url.rsplit("/", 1)[-1])
        rows = list(csv.reader(io.StringIO(_decode(p.read_bytes()))))
        head = [nfkc(h) for h in rows[0]]
        ci = next(i for i, h in enumerate(head) if h.startswith("市区町村") and "コード" not in h)
        ti = next(i for i, h in enumerate(head) if h.startswith("町丁目"))
        n = 0
        for row in rows[1:]:
            if len(row) <= max(ci, ti):
                continue
            key = nfkc(row[ci]) + nfkc(row[ti])
            out[key] = out.get(key, 0) + 1
            n += 1
        kinds.append(f"{url.rsplit('/', 1)[-1]} {n}件")
        log(f"{label} {url.rsplit('/', 1)[-1]}: {n:,} 件、列 {head[ci]} / {head[ti]}")
    log(f"{label}の町丁目名の例: {list(out)[:8]}")
    return out, year, kinds


def load_crime_nagano(session, cache: Path, log=print):
    return load_street_crime(session, cache, "20", log)


def kanji_num(k: str) -> int:
    d = dict(zip("一二三四五六七八九", range(1, 10)))
    if "十" not in k:
        return d.get(k, 0)
    a, _, b = k.partition("十")
    return d.get(a, 1) * 10 + d.get(b, 0)


def _norm_town(s):
    s = nfkc(s).replace("ヶ", "ケ").replace("ケ", "ケ").replace("之", "の")
    s = re.sub(r"\s", "", s)
    s = re.sub(r"(?<=[市町村区])大?字", "", s)  # 「大字」「字」の有無をそろえる
    return re.sub(r"([一二三四五六七八九十]+)丁目", lambda m: f"{kanji_num(m.group(1))}丁目", s)


def match_crime(names: list[str], crime: dict[str, int]):
    """町丁目名 → 件数。表記ゆれ（丁目の有無など）を正規化して照合。見つからなければ None。"""
    table = {_norm_town(k): v for k, v in crime.items()}
    return [table.get(_norm_town(n)) for n in names]


def spread_unmatched(names: list[str], counts: list, crime: dict[str, int], weights) -> tuple[list, list[str]]:
    """完全一致しなかった犯罪データの地名を、名前の前方一致で町丁目に割り振る（人口で按分）。
    例: データ側「伊那市西箕輪」→ 境界側「伊那市西箕輪大泉新田」「伊那市西箕輪羽広」…。
    データ側の方が細かい場合（「茅野市ちの横内」→ 境界側「茅野市ちの」）も拾う。
    戻り値: (件数, 割り振れなかった地名)"""
    nn = [_norm_town(n) for n in names]
    known = set(nn)
    out = [0.0 if c is None else float(c) for c in counts]
    left = []
    for k, v in crime.items():
        kk = _norm_town(k)
        if kk in known:
            continue
        cand = [i for i, n in enumerate(nn) if n.startswith(kk) and n != kk]
        if not cand:
            # データ側の方が細かい: いちばん長く一致する町丁目へ
            best = max((i for i, n in enumerate(nn) if kk.startswith(n) and len(n) >= 4), key=lambda i: len(nn[i]), default=None)
            cand = [best] if best is not None else []
        if not cand:
            left.append(k)
            continue
        w = np.array([max(float(weights[i]), 1.0) for i in cand])
        for i, share in zip(cand, w / w.sum()):
            out[i] += v * share
    return out, left
