"""国土数値情報（https://nlftp.mlit.go.jp/ksj/）の一括ダウンロード。

ダウンロードページのURLやファイル名は年度で変わるため、決め打ちにせず
トップページ → 各データのページ → zip のパス の順にたどって最新版を探す。
取得した zip は cache_dir に置き、同じファイルは再取得しない。

この作業環境（Claude）からは nlftp.mlit.go.jp に接続できないため、GitHub Actions 上で動かす。
"""
from __future__ import annotations

import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

BASE = "https://nlftp.mlit.go.jp/ksj/"
UA = {"User-Agent": "tochi-sagashi-batch/0.1 (+https://github.com/Sys-Tile/tochi-sagashi)"}


@dataclass(frozen=True)
class Dataset:
    code: str  # 例 A31a
    label: str
    per_pref: bool = True  # 都道府県別のファイルか
    file_hint: str = ""  # ファイル名に含まれるべき文字列（正規表現）


# フェーズ1a（世田谷区）で使うデータ
DATASETS = [
    Dataset("N03", "行政区域"),
    Dataset("A31a", "洪水浸水想定区域（河川単位）"),
    Dataset("A33", "土砂災害警戒区域"),
    Dataset("A47", "急傾斜地崩壊危険区域"),
    Dataset("A48", "災害危険区域"),
    Dataset("A29", "用途地域"),
    Dataset("L03-b-c", "都市地域土地利用細分メッシュ", per_pref=False),
    Dataset("L03-b", "土地利用細分メッシュ（100m）", per_pref=False),
    Dataset("N02", "鉄道", per_pref=False),
    Dataset("S12", "駅別乗降客数", per_pref=False),
    Dataset("P04", "医療機関"),
    Dataset("P29", "学校"),
    Dataset("P14", "福祉施設"),
]
BY_CODE = {d.code: d for d in DATASETS}


# ページから拾ったリンクのうち、取りに行ってよい相手（官公庁のドメインだけ）
ALLOWED_HOSTS = (".go.jp", ".lg.jp", ".pref.kanagawa.jp")


def safe_url(base: str, href: str) -> str | None:
    """リンク先を絶対URLにする。許可した相手でなければ None。http は https に読み替える"""
    u = urlsplit(urljoin(base, href))
    if u.scheme not in ("http", "https") or not (u.hostname or "").endswith(ALLOWED_HOSTS) or u.port or "@" in u.netloc:
        return None
    return u._replace(scheme="https").geturl()


def pref_code(s: str) -> str:
    """引数の検査: 都道府県コード（2桁）"""
    if not re.fullmatch(r"[0-9]{2}", s):
        raise ValueError(s)
    return s


def muni_code(s: str) -> str:
    """引数の検査: 市区町村コード（5桁）。ファイル名やパスに使うため、数字以外を通さない"""
    if not re.fullmatch(r"[0-9]{5}", s):
        raise ValueError(s)
    return s


def muni_codes(s: str) -> str:
    return ",".join(muni_code(c) for c in s.split(","))


def _session():
    import requests

    s = requests.Session()
    s.headers.update(UA)
    return s


def _get(session, url: str, **kw):
    for i in range(3):
        try:
            r = session.get(url, timeout=120, **kw)
            r.raise_for_status()
            return r
        except Exception:
            if i == 2:
                raise
            time.sleep(5 * (i + 1))


def find_pages(session, code: str) -> list[str]:
    """トップページから、そのデータのダウンロードページ（全年度）のURLを返す。新しい順。"""
    html = _get(session, urljoin(BASE, "index.html")).text
    links = set(re.findall(r'href="([^"]*KsjTmplt-%s(?:-v?\d[^"]*)?\.html)"' % re.escape(code), html))
    pages = sorted({u for l in links if (u := safe_url(BASE, l))}, key=_year_key, reverse=True)
    if not pages:
        # トップページに直接の案内が無いデータ（L03-b 土地利用細分メッシュなど）は、よくある名前を順に試す
        import datetime

        cand = [f"gml/datalist/KsjTmplt-{code}-{y}.html" for y in range(datetime.date.today().year, 2008, -1)]
        cand += [f"gml/datalist/KsjTmplt-{code}-v{v}.html" for v in ("3_1", "3_0", "2_6", "2_5")] + [f"gml/datalist/KsjTmplt-{code}.html"]
        for c in cand:
            u = urljoin(BASE, c)
            try:
                r = session.get(u, timeout=30)
            except Exception:
                continue
            if r.status_code == 200 and ".zip" in r.text:
                pages.append(u)
                if len(pages) >= 2:
                    break
        if not pages:
            near = sorted(set(re.findall(r'KsjTmplt-%s[^"]*\.html' % re.escape(code.split("-")[0]), html)))
            print(f"{code}: 案内ページが見つかりません。似た名前: {near[:20]}")
    return pages


def _year_key(url: str):
    nums = re.findall(r"(\d{4}|\d{2})", url.rsplit("/", 1)[-1])
    return [int(n) if len(n) == 4 else 2000 + int(n) for n in nums] or [0]


def find_zips(session, page_url: str) -> list[str]:
    html = _get(session, page_url).text
    paths = re.findall(r"""['"]((?:https?://nlftp\.mlit\.go\.jp)?/?ksj/gml/data/[^'"]+?\.zip)['"]""", html)
    paths += re.findall(r"""['"](\.\./data/[^'"]+?\.zip)['"]""", html)
    out = []
    for p in paths:
        u = p if p.startswith("http") else urljoin(page_url, p) if p.startswith("..") else urljoin("https://nlftp.mlit.go.jp/", p.lstrip("/"))
        if u not in out:
            out.append(u)
    return out


def version_of(url: str, code: str) -> int:
    """ファイル名から版（西暦年）を読む。例 N03-20260101_13 → 2026, A31a-25_13 → 2025, N03-190101 → 2019"""
    name = url.rsplit("/", 1)[-1]
    m = re.match(re.escape(code) + r"(?:-[a-z])*-(\d+)", name)
    if not m:
        return 0
    d = m.group(1)
    if len(d) >= 8:
        return int(d[:4])
    yy = int(d[:2])
    # 2桁の年は 1950〜2049 とみなす（N03-951001 は 1995年版。2095年と読むと古い版を最新と取り違える）
    return 1900 + yy if yy >= 50 else 2000 + yy


def pick(zips: list[str], pref: str | None, hint: str = "", code: str | None = None, mesh1: list[str] | None = None) -> list[str]:
    """最新版・都道府県（または1次メッシュ）・形式で絞る。GeoJSON > SHP > その他 の優先順で重複を避ける。"""
    cand = zips
    if pref:
        cand = [z for z in cand if re.search(rf"_{pref}(?:[_.-]|$)", z.rsplit("/", 1)[-1])]
    if hint:
        cand = [z for z in cand if re.search(hint, z)]
    if mesh1:
        cand = [z for z in cand if any(re.search(rf"_{m}(?:[_.-]|$)", z.rsplit("/", 1)[-1]) for m in mesh1)]
    if code and cand:
        latest = max(version_of(z, code) for z in cand)
        cand = [z for z in cand if version_of(z, code) == latest]
    groups: dict[str, list[str]] = {}
    for z in cand:
        name = z.rsplit("/", 1)[-1]
        key = re.sub(r"[_-]?(GML|SHP|GEOJSON|GeoJSON|geojson|shp)", "", name.rsplit(".", 1)[0])
        groups.setdefault(key, []).append(z)
    out = []
    for key, zs in groups.items():
        zs.sort(key=lambda z: 0 if "GEOJSON" in z.upper() else 1 if "SHP" in z.upper() else 2)
        out.append(zs[0])
    return out


def download(session, url: str, cache_dir: Path) -> Path:
    path = cache_dir / url.rsplit("/", 1)[-1]
    if path.exists() and zipfile.is_zipfile(path):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    r = _get(session, url, stream=True)
    tmp = path.with_suffix(".part")
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    tmp.replace(path)
    time.sleep(1)  # 相手先への配慮
    return path


def fetch(code: str, pref: str | None, cache_dir: Path, session=None, log=print, mesh1: list[str] | None = None) -> list[Path]:
    session = session or _session()
    d = BY_CODE.get(code, Dataset(code, code))
    for page in find_pages(session, code):
        zips = pick(find_zips(session, page), pref if d.per_pref else None, d.file_hint, code=code, mesh1=mesh1)
        if zips:
            log(f"{code}: {page} → {len(zips)} 件")
            return [download(session, z, cache_dir / code) for z in zips]
        log(f"{code}: {page} に該当ファイルなし（ページ内の例: {[z.rsplit('/', 1)[-1] for z in find_zips(session, page)[:5]]}）")
    raise FileNotFoundError(f"{code}: ダウンロードできるファイルが見つかりません")


MIN_FREE = 1_000_000_000  # 展開後も残しておく空き容量（バイト）


def extract(zip_path: Path) -> Path:
    out = zip_path.with_suffix("")
    if not out.exists():
        with zipfile.ZipFile(zip_path) as z:
            # 展開後の大きさを先に確かめ、ディスクを使い切る zip は開かない
            size, free = sum(i.file_size for i in z.infolist()), shutil.disk_usage(zip_path.parent).free
            if size > free - MIN_FREE:
                raise RuntimeError(f"{zip_path.name}: 展開すると {size / 1e9:.1f}GB になり、空き {free / 1e9:.1f}GB に収まりません")
            # 途中で失敗しても中途半端なフォルダを残さないよう、別名に展開してから置き換える
            tmp = Path(tempfile.mkdtemp(prefix=".extract-", dir=zip_path.parent))
            try:
                z.extractall(tmp)
                tmp.chmod(0o755)
                tmp.rename(out)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
    return out


def vector_files(directory: Path) -> list[Path]:
    fs = sorted(directory.rglob("*.geojson")) + sorted(directory.rglob("*.shp"))
    # 同名の geojson と shp があれば geojson を使う
    seen, out = set(), []
    for f in fs:
        if f.stem in seen:
            continue
        seen.add(f.stem)
        out.append(f)
    return out


def inspect_file(path: Path, sample: int = 3) -> dict:
    import pyogrio

    info = pyogrio.read_info(path, encoding=_encoding(path))
    _, _, _, fields = pyogrio.raw.read(path, read_geometry=False, max_features=sample, encoding=_encoding(path))
    rows = [{n: (v[i].item() if hasattr(v[i], "item") else v[i]) for n, v in zip(info["fields"], fields)} for i in range(len(fields[0]) if fields else 0)]
    return dict(file=str(path), features=int(info["features"]), geometry=info["geometry_type"], crs=info["crs"],
                fields=list(info["fields"]), sample=rows)


def _encoding(path: Path):
    """国土数値情報は Shift_JIS（cp932）のファイルが混ざる。先頭を読んで判断する。"""
    if path.suffix == ".shp":
        return None if path.with_suffix(".cpg").exists() else "cp932"
    head = path.open("rb").read(1 << 16)
    try:
        head.decode("utf-8")
        return None
    except UnicodeDecodeError as e:
        return None if e.start > len(head) - 4 else "cp932"


def read(path: Path, bbox=None, columns=None, where=None):
    """(shapely ジオメトリ配列, {列名: 配列}) を返す。bbox は (west, south, east, north)。"""
    import pyogrio
    import shapely

    # 国土数値情報の GeoJSON には、1つの地物が既定の上限（200MB）を超えるものがある（例: A31a の大河川の浸水域）
    pyogrio.set_gdal_config_options({"OGR_GEOJSON_MAX_OBJ_SIZE": 0})
    meta, _, geom, fields = pyogrio.raw.read(path, bbox=bbox, columns=columns, where=where, encoding=_encoding(path))
    return shapely.from_wkb(geom), dict(zip(meta["fields"], fields))


def muni_name(f, sel) -> str:
    """N03 の市区町村名。政令市の区は「横浜市中区」のように市の名前を付ける（中区・南区などが重なるため）。
    新しい N03 は N03_004=横浜市・N03_005=中区、古い N03 は N03_003=横浜市・N03_004=中区"""
    import numpy as np

    def first(key):
        if key not in f:
            return ""
        return next((v for v in np.asarray(f[key], dtype=object)[sel] if v), "") or ""

    n3, n4, n5 = first("N03_003"), first("N03_004"), first("N03_005")
    if n5 and n4.endswith("市"):
        return n4 + n5
    return n3 + n4 if n3.endswith("市") and n4.endswith("区") else n4
