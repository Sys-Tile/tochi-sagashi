"""配信ファイルの書き出しと公開前の検査。

出力（技術設計書「API設計」）:
  data/manifest.json
  data/v{版}/mesh/{市区町村コード}.arrow.gz   OSM由来以外の列
  data/v{版}/osm/{市区町村コード}.arrow.gz    OSM由来の列（ODbL）
  data/v{版}/area/{市区町村コード}.json       町丁目・集落の名称など
  data/v{版}/poi/{市区町村コード}.json        駅・施設の名称と座標

Arrow IPC は gzip で圧縮して置き、ブラウザ側で DecompressionStream で展開する
（配信側の自動圧縮が Arrow の Content-Type に効かない場合があるため）。
"""
from __future__ import annotations

import gzip
import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path

import numpy as np
import pyarrow as pa

from . import schema

JST = timezone(timedelta(hours=9))
ARROW_TYPES = {"uint8": pa.uint8(), "uint16": pa.uint16(), "uint32": pa.uint32(), "float64": pa.float64()}
NP_TYPES = {"uint8": np.uint8, "uint16": np.uint16, "uint32": np.uint32, "float64": np.float64}


@dataclass
class Muni:
    code: str
    name: str
    pref: str
    columns: dict[str, np.ndarray]
    area: list[dict] = field(default_factory=list)
    poi: dict = field(default_factory=dict)

    @property
    def rows(self) -> int:
        return len(self.columns["mesh"])


def _table(muni: Muni, file: str) -> pa.Table:
    cols, names = [], []
    for c in schema.COLUMNS:
        if c["file"] != file and c["key"] != "mesh":
            continue
        arr = muni.columns.get(c["key"])
        if arr is None:
            arr = np.full(muni.rows, c.get("nodata", 0), dtype=NP_TYPES[c["type"]])
        cols.append(pa.array(np.asarray(arr, dtype=NP_TYPES[c["type"]]), type=ARROW_TYPES[c["type"]]))
        names.append(c["key"])
    return pa.Table.from_arrays(cols, names=names)


def _write_arrow(table: pa.Table, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_file(sink, table.schema) as w:
        w.write_table(table)
    data = gzip.compress(sink.getvalue().to_pybytes(), compresslevel=9, mtime=0)
    path.write_bytes(data)
    return len(data)


def load_muni(out_dir: str | Path, base: str, entry: dict) -> Muni:
    """公開済みの版から市区町村を読み戻す（別の県だけを作り直すときに、残りをそのまま引き継ぐため）。
    新しく増えた列は、書き出し時に「データなし」で埋まる"""
    vdir = Path(out_dir) / base
    cols: dict[str, np.ndarray] = {}
    for kind in ("mesh", "osm"):
        p = vdir / kind / f"{entry['code']}.arrow.gz"
        if p.exists():
            t = pa.ipc.open_file(pa.BufferReader(gzip.decompress(p.read_bytes()))).read_all()
            for name in t.column_names:
                cols.setdefault(name, t[name].to_numpy())
    area = json.loads((vdir / "area" / f"{entry['code']}.json").read_text(encoding="utf-8"))
    poi = json.loads((vdir / "poi" / f"{entry['code']}.json").read_text(encoding="utf-8"))
    return Muni(entry["code"], entry["name"], entry["pref"], cols, area, poi)


def bbox_of(codes: np.ndarray) -> list[float]:
    from . import mesh as M

    rc = np.array([M.rc_from_code(int(c)) for c in codes])
    return [rc[:, 0].min() / M.ROWS_PER_DEG, 100 + rc[:, 1].min() / M.COLS_PER_DEG,
            (rc[:, 0].max() + 1) / M.ROWS_PER_DEG, 100 + (rc[:, 1].max() + 1) / M.COLS_PER_DEG]


def nodata_ratio(muni: Muni) -> dict[str, float]:
    out = {}
    for c in schema.COLUMNS:
        if "nodata" in c and c["key"] in muni.columns:
            out[c["key"]] = round(float(np.mean(muni.columns[c["key"]] == c["nodata"])), 4)
    return out


class CheckError(RuntimeError):
    pass


def check(munis: list[Muni], previous: dict | None, max_row_change=0.1, max_nodata_increase=0.2):
    """前回の manifest と比べ、差が閾値を超えたら公開を止める。"""
    problems = []
    for m in munis:
        if m.rows == 0:
            problems.append(f"{m.name}: 行数0")
        if m.rows > 50000:
            problems.append(f"{m.name}: 5万メッシュ超（{m.rows}）")
    if previous:
        prev = {p["code"]: p for p in previous.get("munis", [])}
        for m in munis:
            p = prev.get(m.code)
            if not p:
                continue
            if abs(m.rows - p["rows"]) > p["rows"] * max_row_change:
                problems.append(f"{m.name}: 行数 {p['rows']} → {m.rows}")
            now = nodata_ratio(m)
            for k, r in (p.get("nodata") or {}).items():
                if now.get(k, 0) - r > max_nodata_increase:
                    problems.append(f"{m.name}: {k} のデータなし割合 {r:.0%} → {now[k]:.0%}")
    if problems:
        raise CheckError("公開を止めました:\n" + "\n".join(problems))


def write_release(out_dir: str | Path, munis: list[Muni], *, version: str | None = None, demo: bool = False,
                  data_dates: dict | None = None, force: bool = False,
                  column_sources: dict | None = None, carry_over: bool = False) -> dict:
    """column_sources: 列ごとの出典の差し替え（API の代わりに国土数値情報を使った場合など）"""
    out = Path(out_dir)
    man_path = out / "manifest.json"
    previous = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else None
    if previous and previous.get("demo") != demo:
        previous = None
    if not force:
        check(munis, previous)
    carried = []
    if carry_over and previous:
        # 今回作り直さなかった市区町村は、前の版から引き継ぐ（出典の日付も前の版のものを残す）
        rebuilt = {m.code for m in munis}
        carried = [load_muni(out, previous["base"], e) for e in previous["munis"] if e["code"] not in rebuilt]
        data_dates = {**previous.get("data_dates", {}), **(data_dates or {})}
        munis = sorted([*munis, *carried], key=lambda m: m.code)
    now = datetime.now(JST)
    version = version or now.strftime("%Y%m%d%H%M")
    vdir = out / f"v{version}"
    entries = []
    for m in munis:
        size = _write_arrow(_table(m, "mesh"), vdir / "mesh" / f"{m.code}.arrow.gz")
        size += _write_arrow(_table(m, "osm"), vdir / "osm" / f"{m.code}.arrow.gz")
        for kind, payload in (("area", m.area), ("poi", m.poi)):
            p = vdir / kind / f"{m.code}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        entries.append(dict(code=m.code, name=m.name, pref=m.pref, rows=m.rows, bbox=bbox_of(m.columns["mesh"]),
                            bytes=size, nodata=nodata_ratio(m)))
    manifest = dict(
        version=version,
        created=now.isoformat(timespec="minutes"),
        demo=demo,
        base=f"v{version}",
        columns=[{**c, "source": (column_sources or {}).get(c["key"], c.get("source"))} for c in schema.COLUMNS],
        default_excludes=schema.DEFAULT_EXCLUDES,
        sources=schema.SOURCES,
        data_dates=data_dates or {},
        munis=entries,
    )
    # manifest は最後に差し替える（切り替えを一瞬で行うため）
    tmp = out / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(man_path)
    # 古い版は直前の1つだけ残す（manifest を戻せば前の版に戻せるように）
    keep = {f"v{version}", previous.get("base") if previous else None}
    for d in sorted(out.glob("v*")):
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d)
    return manifest
