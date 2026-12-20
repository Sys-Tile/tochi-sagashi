"""メッシュと区域の空間判定。

規則（要件定義書5章）:
- 区画（100mメッシュの正方形）に少しでもかかれば該当（厳しい側に倒す）
- 複数ランクがかかれば最も厳しい（大きい）値
- データ未整備の範囲は 255（データなし）。整備範囲は coverage で渡す
"""
from __future__ import annotations

from typing import Iterable

import numpy as np
from shapely import STRtree, box
from shapely.geometry import shape

from . import mesh as M
from .sources.base import Feature, LayerSpec

NODATA = 255


def cell_boxes(codes: Iterable[int]):
    out = []
    for c in codes:
        cl = M.cell(c)
        out.append(box(cl.west, cl.south, cl.east, cl.north))
    return out


def judge_layer(codes: list[int], layer: LayerSpec, features: Iterable[Feature], coverage=None) -> np.ndarray:
    """codes の各メッシュについて layer の値を返す（uint8）。

    coverage: データ整備範囲のジオメトリ（shapely）。None なら全域整備済みとみなす。
    """
    cells = cell_boxes(codes)
    vals = np.full(len(cells), layer.outside, dtype=np.uint8)
    geoms, values = [], []
    for f in features:
        v = layer.value(f.properties)
        if v is None:
            continue
        geoms.append(shape(f.geometry))
        values.append(v)
    if geoms:
        tree = STRtree(geoms)
        cell_idx, geom_idx = tree.query(cells, predicate="intersects")
        values_arr = np.asarray(values, dtype=np.uint8)
        np.maximum.at(vals, cell_idx, values_arr[geom_idx])
    if coverage is not None:
        from shapely import intersects

        inside = intersects(np.array(cells, dtype=object), coverage)
        vals[~inside] = NODATA
    return vals
