from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol

BBox = tuple[float, float, float, float]  # south, west, north, east


@dataclass(frozen=True)
class Feature:
    geometry: dict  # GeoJSON geometry
    properties: dict


@dataclass(frozen=True)
class LayerSpec:
    """1つの列（key）を作るための区域データの定義。

    value: 区域の属性 → 列の値（ランク）。None を返した区域は無視する。
    endpoints: 取得元ごとの識別子（API名、ファイル名など）
    """

    key: str
    value: Callable[[dict], int | None]
    endpoints: dict[str, str] = field(default_factory=dict)
    # 区域外（どの区域にもかからない）メッシュの値。データ整備範囲外は別途 255
    outside: int = 0


class FeatureSource(Protocol):
    name: str

    def features(self, layer: LayerSpec, bbox: BBox) -> Iterable[Feature]: ...
