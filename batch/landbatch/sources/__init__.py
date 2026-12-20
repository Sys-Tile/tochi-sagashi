"""区域データの取得元。

判定処理（judge）は FeatureSource の `features(layer, bbox)` だけに依存する。
取得元を差し替えるときは、このインターフェースを満たすクラスを1つ足し、
config の `source` を切り替えるだけでよい（不動産情報ライブラリ API → 国土数値情報の一括DL など）。
"""
from .base import Feature, FeatureSource, LayerSpec  # noqa: F401
