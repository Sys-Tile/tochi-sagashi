import numpy as np

from landbatch import osm

XML = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
 <node id="1" lat="35.6000" lon="139.6000"/>
 <node id="2" lat="35.6000" lon="139.6100"/>
 <node id="3" lat="35.6000" lon="139.6200"/>
 <node id="4" lat="35.6100" lon="139.6000"/>
 <node id="9" lat="35.6001" lon="139.6200"><tag k="shop" v="convenience"/></node>
 <node id="11" lat="35.6050" lon="139.6050"/><node id="12" lat="35.6050" lon="139.6080"/>
 <node id="13" lat="35.6070" lon="139.6080"/><node id="14" lat="35.6070" lon="139.6050"/>
 <way id="100"><nd ref="1"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="residential"/></way>
 <way id="101"><nd ref="1"/><nd ref="4"/><tag k="highway" v="motorway"/></way>
 <way id="102"><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="14"/><nd ref="11"/><tag k="leisure" v="park"/></way>
</osm>
"""


def test_walk(tmp_path):
    p = tmp_path / "t.osm"
    p.write_text(XML)
    d = osm.load(str(p), 35.6, 139.6)
    assert len(d.edges) == 2  # 高速道路は除外
    assert len(d.convenience) == 1 and len(d.parks) == 1
    net = osm.Network(d)
    dist = net.distance_from(np.array([35.6001]), np.array([139.62]))  # コンビニ（node3 に吸着）
    m = osm.walk_minutes(net, np.array([35.6, 35.65]), np.array([139.6, 139.6]), dist)
    # node1 → node3 は約 1.81km → 23分。遠いメッシュは吸着距離超過で 255
    assert m[0] == np.ceil(2 * 0.01 * 111320 * np.cos(np.radians(35.6)) / 80)
    assert m[1] == 255


SPOTS_XML = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
 <node id="1" lat="35.6000" lon="139.6000"/>
 <node id="2" lat="35.6000" lon="139.6100"/>
 <node id="11" lat="35.6010" lon="139.6000"/><node id="12" lat="35.6010" lon="139.6020"/>
 <node id="13" lat="35.6020" lon="139.6020"/><node id="14" lat="35.6020" lon="139.6000"/>
 <node id="21" lat="35.6015" lon="139.6010"><tag k="amenity" v="place_of_worship"/><tag k="religion" v="shinto"/></node>
 <node id="22" lat="35.6015" lon="139.6011"><tag k="amenity" v="place_of_worship"/><tag k="religion" v="buddhist"/></node>
 <node id="23" lat="35.6001" lon="139.6100"><tag k="amenity" v="cafe"/></node>
 <node id="24" lat="35.6001" lon="139.6000"><tag k="amenity" v="library"/><tag k="access" v="private"/></node>
 <node id="25" lat="35.6001" lon="139.6000"><tag k="amenity" v="place_of_worship"/><tag k="religion" v="christian"/></node>
 <way id="100"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/></way>
 <way id="101"><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="14"/><nd ref="11"/>
  <tag k="amenity" v="place_of_worship"/><tag k="religion" v="shinto"/></way>
</osm>
"""


def test_spots(tmp_path):
    p = tmp_path / "t.osm"
    p.write_text(SPOTS_XML)
    d = osm.load(str(p), 35.6, 139.6)
    # 神社は敷地と、その中の点が重ねて登録されているので1か所。寺は神社の敷地内でも別に数える
    assert {k: len(v) for k, v in d.spots.items()} == {"shrine": 1, "temple": 1, "cafe": 1, "book": 0, "library": 0}
    c = osm.spot_columns(osm.Network(d), np.array([35.6, 35.65]), np.array([139.6, 139.6]))
    assert c["walk_cafe"].tolist() == [12, 255]  # 約906m
    assert c["cafe_n1k"].tolist() == [1, 0]
    assert c["walk_book"].tolist() == [255, 255] and c["book_n1k"].tolist() == [0, 0]


def test_spots_match_schema():
    from landbatch import schema

    assert [k for k, _ in schema.SPOTS] == list(osm.SPOTS)
    assert all(f"walk_{k}" in schema.BY_KEY and f"{k}_n1k" in schema.BY_KEY for k in osm.SPOTS)


def test_many_spots(tmp_path, monkeypatch):
    """公開済みの版に施設の列だけを入れ、ほかの列はそのまま残す"""
    import json
    from concurrent.futures import ThreadPoolExecutor

    from landbatch import many
    from landbatch import mesh as M
    from landbatch.export import Muni, load_muni, write_release

    src = tmp_path / "t.osm"
    src.write_text(SPOTS_XML)
    codes = np.array([M.code_from_latlon(35.6001, 139.6001)], dtype=float)
    out = tmp_path / "data"
    write_release(out, [Muni("13112", "世田谷区", "東京都", {"mesh": codes, "station_m": np.array([321])})],
                  version="old", data_dates={"osm": "2026-12-01"})
    monkeypatch.setattr(many, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(many, "extract_osm", lambda *a: None)
    load = osm.load
    monkeypatch.setattr(many.O, "load", lambda path, *a: load(str(src), *a))
    many.main(["spots", "--osm", f"東京都={src}", "--out", str(out), "--osm-date", "2026-12-25", "--report", str(tmp_path / "r.md")])
    man = json.loads((out / "manifest.json").read_text())
    assert man["base"] != "vold" and man["data_dates"] == {"osm": "2026-12-01", "osm_spots": "2026-12-25"}
    m = load_muni(out, man["base"], man["munis"][0])
    assert m.columns["station_m"].tolist() == [321]
    assert m.columns["walk_shrine"][0] <= 10 and m.columns["shrine_n1k"].tolist() == [1]
