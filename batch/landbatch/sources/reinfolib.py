"""国土交通省 不動産情報ライブラリ API の取得元。

注意: API利用約款の確認（加工値を静的ファイルで公開してよいか）が未了。
約款上の問題が見つかった場合は、この取得元を使わず geojson_dir（国土数値情報の一括DL）に
config で切り替える。判定処理側は変更不要。

- 認証: ヘッダー Ocp-Apim-Subscription-Key（環境変数 REINFOLIB_API_KEY）
- XYZタイル（z=14〜15）で GeoJSON を取得する。データがないタイルは 200 と空配列
- 短時間の大量リクエストは制限対象になり得るため、既定で1秒1件の間隔を空ける
- 取得した生の GeoJSON は cache_dir に保存し、再実行時は再取得しない
出典: https://www.reinfolib.mlit.go.jp/help/apiManual/
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

from .base import BBox, Feature, LayerSpec

BASE_URL = "https://www.reinfolib.mlit.go.jp/ex-api/external/{api}"


def tile_xy(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 2**z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def tiles_for_bbox(bbox: BBox, z: int):
    s, w, n, e = bbox
    x0, y0 = tile_xy(n, w, z)
    x1, y1 = tile_xy(s, e, z)
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            yield x, y


class ReinfolibSource:
    name = "reinfolib"

    def __init__(self, cache_dir: str | Path, api_key: str | None = None, interval: float = 1.0, zoom: int = 14,
                 session=None):
        self.cache = Path(cache_dir)
        self.api_key = api_key or os.environ.get("REINFOLIB_API_KEY")
        self.interval = interval
        self.zoom = zoom
        self._last = 0.0
        self._session = session

    def _get(self, api: str, x: int, y: int) -> dict:
        path = self.cache / api / f"{self.zoom}_{x}_{y}.geojson"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if not self.api_key:
            raise RuntimeError("REINFOLIB_API_KEY が設定されていません（不動産情報ライブラリAPIの申請が必要です）")
        if self._session is None:
            import requests

            self._session = requests.Session()
        wait = self.interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self._session.get(BASE_URL.format(api=api),
                              params={"response_format": "geojson", "z": self.zoom, "x": x, "y": y},
                              headers={"Ocp-Apim-Subscription-Key": self.api_key}, timeout=60)
        self._last = time.monotonic()
        r.raise_for_status()
        data = r.json() if r.content else {}
        if isinstance(data, list):  # データなしは空配列
            data = {"type": "FeatureCollection", "features": []}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def features(self, layer: LayerSpec, bbox: BBox):
        api = layer.endpoints.get(self.name)
        if not api:
            return []
        out = []
        for x, y in tiles_for_bbox(bbox, self.zoom):
            for f in self._get(api, x, y).get("features", []):
                if f.get("geometry"):
                    out.append(Feature(f["geometry"], f.get("properties") or {}))
        return out
