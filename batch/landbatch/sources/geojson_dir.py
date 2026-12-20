"""ローカルの GeoJSON ファイルから読む取得元。

国土数値情報の一括DL（GML/Shapefile）を ogr2ogr 等で GeoJSON に変換したもの、
またはテスト用のファイルを `{dir}/{endpoint}.geojson` に置いて使う。
"""
from __future__ import annotations

import json
from pathlib import Path

from .base import BBox, Feature, LayerSpec


class GeoJSONDirSource:
    name = "geojson_dir"

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def features(self, layer: LayerSpec, bbox: BBox):
        ep = layer.endpoints.get(self.name, layer.key)
        path = self.dir / f"{ep}.geojson"
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Feature(f["geometry"], f.get("properties") or {}) for f in data.get("features", []) if f.get("geometry")]
