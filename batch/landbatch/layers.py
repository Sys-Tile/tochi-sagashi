"""区域データ → 列の値 の対応表。

属性名とコード値は各APIマニュアル・国土数値情報の製品仕様書による。
「要確認」と書いたものはフェーズ0で実データを見て確定する。
"""
from __future__ import annotations

from .sources.base import LayerSpec


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def depth_rank(prop: str):
    """国土数値情報の浸水深ランクコード → 画面のランク(1:0.5m未満 2:0.5〜3m 3:3〜5m 4:5m以上)。

    A31a のランクコードは 1:0〜0.5m 2:0.5〜3m 3:3〜5m 4:5〜10m 5:10〜20m 6:20m以上（要確認: A31a-2025 仕様書）
    """

    def f(p):
        c = _int(p.get(prop))
        if c is None or c <= 0:
            return None
        return min(c, 4)

    return f


def const(v):
    return lambda p: v


LAYERS: list[LayerSpec] = [
    LayerSpec("flood_depth", depth_rank("A31a_205"), {"reinfolib": "XKT026", "geojson_dir": "A31a_depth"}),
    LayerSpec("surge", depth_rank("A49_003"), {"reinfolib": "XKT027", "geojson_dir": "A49"}),  # 属性名 要確認
    LayerSpec("tsunami", depth_rank("A40_003"), {"reinfolib": "XKT028", "geojson_dir": "A40"}),  # 属性名 要確認
    LayerSpec("inland", depth_rank("rank"), {"reinfolib": "XKT032", "geojson_dir": "inland"}),  # 属性名 要確認
    # 土砂災害警戒区域: A33_001 現象の種類(1=急傾斜地の崩壊 2=土石流 3=地すべり)、A33_002 区域区分(1=警戒区域 2=特別警戒区域)
    LayerSpec("sediment", lambda p: {1: 1, 2: 2}.get(_int(p.get("A33_002"))), {"reinfolib": "XKT029", "geojson_dir": "A33"}),
    LayerSpec("steep", const(1), {"reinfolib": "XKT022", "geojson_dir": "A47"}),
    LayerSpec("landslide", const(1), {"reinfolib": "XKT021", "geojson_dir": "A48"}),
    LayerSpec("fill", const(1), {"reinfolib": "XKT020", "geojson_dir": "fill"}),
    LayerSpec("disaster_zone", const(1), {"reinfolib": "XKT016", "geojson_dir": "A48_disaster"}),
]

BY_KEY = {l.key: l for l in LAYERS}
