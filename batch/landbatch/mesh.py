"""100mメッシュ（3次メッシュの10分の1細分、10桁コード）の計算。

コードの構成: 1次(緯度2桁+経度2桁) 2次(1桁+1桁) 3次(1桁+1桁) 100m(1桁+1桁)
1つの100mメッシュは緯度3秒×経度4.5秒。
行番号 row = floor(lat * 1200)、列番号 col = floor((lon - 100) * 800) で一意に決まる。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

ROWS_PER_DEG = 1200  # 緯度3秒刻み
COLS_PER_DEG = 800  # 経度4.5秒刻み
DLAT = 1 / ROWS_PER_DEG
DLON = 1 / COLS_PER_DEG


def rc_from_latlon(lat: float, lon: float) -> tuple[int, int]:
    return math.floor(lat * ROWS_PER_DEG + 1e-9), math.floor((lon - 100) * COLS_PER_DEG + 1e-9)


def code_from_rc(row: int, col: int) -> int:
    # 1次: 緯度40分=800行, 経度1度=800列
    p, rr = divmod(row, 800)
    u, cc = divmod(col, 800)
    # 2次: 緯度5分=100行, 経度7.5分=100列
    q, rr = divmod(rr, 100)
    v, cc = divmod(cc, 100)
    # 3次: 緯度30秒=10行, 経度45秒=10列
    r, s = divmod(rr, 10)
    w, x = divmod(cc, 10)
    return int(f"{p:02d}{u:02d}{q}{v}{r}{w}{s}{x}")


def rc_from_code(code: int) -> tuple[int, int]:
    t = f"{int(code):010d}"
    p, u, q, v, r, w, s, x = int(t[0:2]), int(t[2:4]), int(t[4]), int(t[5]), int(t[6]), int(t[7]), int(t[8]), int(t[9])
    return p * 800 + q * 100 + r * 10 + s, u * 800 + v * 100 + w * 10 + x


def code_from_latlon(lat: float, lon: float) -> int:
    return code_from_rc(*rc_from_latlon(lat, lon))


@dataclass(frozen=True)
class Cell:
    code: int
    south: float
    west: float

    @property
    def north(self) -> float:
        return self.south + DLAT

    @property
    def east(self) -> float:
        return self.west + DLON

    @property
    def center(self) -> tuple[float, float]:
        """(lat, lon)"""
        return self.south + DLAT / 2, self.west + DLON / 2


def cell(code: int) -> Cell:
    row, col = rc_from_code(code)
    return Cell(code, row / ROWS_PER_DEG, 100 + col / COLS_PER_DEG)


def cells_in_bbox(south: float, west: float, north: float, east: float):
    r0, c0 = rc_from_latlon(south, west)
    r1, c1 = rc_from_latlon(north, east)
    for row in range(r0, r1 + 1):
        for col in range(c0, c1 + 1):
            yield code_from_rc(row, col)
