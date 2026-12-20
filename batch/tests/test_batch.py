import json

import numpy as np
import pytest

from landbatch import mesh as M
from landbatch.export import CheckError, Muni, check, load_muni, write_release
from landbatch.judge import judge_layer
from landbatch.layers import BY_KEY
from landbatch.sources.base import Feature
from landbatch.sources.geojson_dir import GeoJSONDirSource
from landbatch.sources.reinfolib import ReinfolibSource, tile_xy


def test_tokyo_station_third_mesh():
    # 東京駅は3次メッシュ 53394611
    assert str(M.code_from_latlon(35.681236, 139.767125)).startswith("53394611")


def test_roundtrip():
    for lat, lon in [(35.6, 139.6), (36.2, 137.9), (35.0001, 139.9999)]:
        code = M.code_from_latlon(lat, lon)
        c = M.cell(code)
        assert c.south <= lat < c.north and c.west <= lon < c.east


def square(s, w, n, e):
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def test_judge_takes_max_and_touching():
    codes = list(M.cells_in_bbox(35.6, 139.6, 35.6 + 2 * M.DLAT, 139.6 + 2 * M.DLON))
    c0 = M.cell(codes[0])
    feats = [
        Feature(square(c0.south + 1e-6, c0.west + 1e-6, c0.south + 2e-6, c0.west + 2e-6), {"A31a_205": 1}),  # 少しだけかかる
        Feature(square(c0.south, c0.west, c0.north, c0.east), {"A31a_205": 5}),  # 5m以上 → 4
    ]
    v = judge_layer(codes, BY_KEY["flood_depth"], feats)
    assert v[0] == 4
    assert v.dtype == np.uint8


def test_judge_coverage_nodata():
    from shapely import box

    codes = list(M.cells_in_bbox(35.6, 139.6, 35.6, 139.6 + 3 * M.DLON))
    cov = box(139.6, 35.59, 139.6 + M.DLON * 0.5, 35.61)
    v = judge_layer(codes, BY_KEY["flood_depth"], [], coverage=cov)
    assert v[0] == 0 and v[-1] == 255


def test_reinfolib_uses_cache_and_header(tmp_path):
    calls = []

    class Resp:
        content = b"[]"

        def raise_for_status(self):
            pass

        def json(self):
            return []

    class Sess:
        def get(self, url, params, headers, timeout):
            calls.append((url, params, headers))
            return Resp()

    src = ReinfolibSource(tmp_path, api_key="k", interval=0, session=Sess())
    bbox = (35.60, 139.60, 35.601, 139.601)
    assert src.features(BY_KEY["flood_depth"], bbox) == []
    assert calls[0][0].endswith("/XKT026") and calls[0][2]["Ocp-Apim-Subscription-Key"] == "k"
    n = len(calls)
    src.features(BY_KEY["flood_depth"], bbox)
    assert len(calls) == n  # 2回目はキャッシュ


def test_tile_xy_matches_manual_example():
    # APIマニュアルの例 z=14 x=14432 y=6392 のタイル中心を逆算して往復させる
    import math

    n = 2**14
    lon = (14432.5) / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * 6392.5 / n))))
    assert tile_xy(lat, lon, 14) == (14432, 6392)


def test_geojson_dir(tmp_path):
    (tmp_path / "A33.geojson").write_text(json.dumps({"features": [{"geometry": square(0, 0, 1, 1), "properties": {"A33_002": 2}}]}))
    f = GeoJSONDirSource(tmp_path).features(BY_KEY["sediment"], (0, 0, 1, 1))
    assert BY_KEY["sediment"].value(f[0].properties) == 2


def _muni(rows):
    return Muni("1", "テスト", "東京都", {"mesh": np.arange(rows, dtype=float) + 5339000000})


def test_check_blocks_large_change():
    with pytest.raises(CheckError):
        check([_muni(80)], {"munis": [{"code": "1", "rows": 100}]})
    check([_muni(95)], {"munis": [{"code": "1", "rows": 100}]})


def test_write_release(tmp_path):
    codes = np.array(list(M.cells_in_bbox(35.6, 139.6, 35.601, 139.601)), dtype=float)
    m = Muni("13112", "世田谷区", "東京都", {"mesh": codes, "flood_depth": np.zeros(len(codes))})
    man = write_release(tmp_path, [m], version="t")
    assert (tmp_path / "vt/mesh/13112.arrow.gz").exists() and (tmp_path / "vt/osm/13112.arrow.gz").exists()
    assert man["munis"][0]["rows"] == len(codes)


def test_write_release_carries_over_other_munis(tmp_path):
    codes = np.array(list(M.cells_in_bbox(35.6, 139.6, 35.601, 139.601)), dtype=float)
    tokyo = Muni("13112", "世田谷区", "東京都", {"mesh": codes, "flood_depth": np.full(len(codes), 2)},
                 [{"id": 1, "name": "成城"}], {"stations": []})
    write_release(tmp_path, [tokyo], version="a", data_dates={"police": "2025年"})
    nagano = Muni("20206", "諏訪市", "長野県", {"mesh": codes + 1})
    man = write_release(tmp_path, [nagano], version="b", force=True, carry_over=True, data_dates={"police_20": "2025年"})
    assert [m["code"] for m in man["munis"]] == ["13112", "20206"]
    assert man["data_dates"] == {"police": "2025年", "police_20": "2025年"}
    back = load_muni(tmp_path, "vb", man["munis"][0])
    assert back.rows == len(codes) and int(back.columns["flood_depth"][0]) == 2
    assert back.area == [{"id": 1, "name": "成城"}]
    # 前の版（va）は1つ前として残り、その前は消える
    assert (tmp_path / "va").exists()
