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
