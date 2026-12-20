"""OpenStreetMap（ODbL）から、歩行ネットワークの徒歩分、スーパー・コンビニ、公園を作る。

- 歩ける道（highway=*、高速道路や歩行禁止を除く）をグラフにし、施設をすべて起点にした
  多始点ダイクストラ法で、各道路ノードまでの最短距離を求める（技術設計書「徒歩分の計算」）
- メッシュ中心は最寄りの道路ノードに吸着し、吸着距離を足す。徒歩分 = 道路距離 ÷ 80m の切り上げ
- 施設も最寄りの道路ノードに吸着する（施設側の吸着距離は足さない＝入口までの誤差を許容）

入力は Geofabrik の PBF を osmium extract で切り出したもの。出力はすべて ODbL 側のファイルに入れる。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

WALKABLE = {
    "footway", "path", "pedestrian", "steps", "residential", "living_street", "service", "unclassified",
    "tertiary", "tertiary_link", "secondary", "secondary_link", "primary", "primary_link", "trunk", "trunk_link",
    "track", "cycleway", "road", "corridor", "crossing",
}
NO_FOOT = {"no", "private"}
MAX_SNAP_M = 300  # これ以上道路から離れたメッシュ・施設は「データなし」


@dataclass
class OsmData:
    lat0: float
    lon0: float
    node_xy: np.ndarray  # (n, 2) メートル
    edges: np.ndarray  # (m, 2) ノード番号
    length: np.ndarray  # (m,) メートル
    supermarkets: list = field(default_factory=list)  # (lat, lon)
    convenience: list = field(default_factory=list)
    parks: list = field(default_factory=list)  # shapely Polygon/MultiPolygon（経緯度）


def to_xy(lat, lon, lat0, lon0):
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    return np.stack([(lon - lon0) * 111_320 * math.cos(math.radians(lat0)), (lat - lat0) * 110_950], axis=-1)


def walkable(tags) -> bool:
    hw = tags.get("highway")
    if hw not in WALKABLE:
        return False
    if tags.get("foot") in NO_FOOT:
        return False
    if tags.get("access") in NO_FOOT and tags.get("foot") not in ("yes", "designated", "permissive"):
        return False
    return True


def load(path: str, lat0: float, lon0: float) -> OsmData:
    import osmium
    import shapely.wkb

    ids: dict[int, int] = {}
    lats: list[float] = []
    lons: list[float] = []
    ea: list[int] = []
    eb: list[int] = []
    sup: list = []
    conv: list = []
    parks: list = []
    wkb = osmium.geom.WKBFactory()

    def nid(n):
        i = ids.get(n.ref)
        if i is None:
            i = ids[n.ref] = len(lats)
            lats.append(n.lat)
            lons.append(n.lon)
        return i

    def shop(tags, lat, lon):
        s = tags.get("shop")
        if s == "supermarket":
            sup.append((lat, lon))
        elif s == "convenience":
            conv.append((lat, lon))

    class H(osmium.SimpleHandler):
        def node(self, n):
            if "shop" in n.tags and n.location.valid():
                shop(n.tags, n.location.lat, n.location.lon)

        def way(self, w):
            if not walkable(w.tags):
                return
            prev = None
            for n in w.nodes:
                if not n.location.valid():
                    prev = None
                    continue
                cur = nid(n)
                if prev is not None and prev != cur:
                    ea.append(prev)
                    eb.append(cur)
                prev = cur

        def area(self, a):
            tags = a.tags
            if tags.get("shop") in ("supermarket", "convenience") or tags.get("leisure") == "park":
                try:
                    g = shapely.wkb.loads(wkb.create_multipolygon(a), hex=True)
                except Exception:
                    return
                if tags.get("leisure") == "park":
                    parks.append(g)
                else:
                    c = g.representative_point()
                    shop(tags, c.y, c.x)

    H().apply_file(path, locations=True)
    xy = to_xy(lats, lons, lat0, lon0) if lats else np.zeros((0, 2))
    edges = np.array([ea, eb], dtype=np.int64).T if ea else np.zeros((0, 2), np.int64)
    length = np.hypot(*(xy[edges[:, 0]] - xy[edges[:, 1]]).T) if len(edges) else np.zeros(0)
    return OsmData(lat0, lon0, xy, edges, length, sup, conv, parks)


class Network:
    def __init__(self, d: OsmData):
        from scipy.sparse import coo_matrix
        from scipy.spatial import cKDTree

        n = len(d.node_xy)
        self.d = d
        self.graph = coo_matrix((np.maximum(d.length, 0.01), (d.edges[:, 0], d.edges[:, 1])), shape=(n, n)).tocsr()
        self.tree = cKDTree(d.node_xy)

    def snap(self, lat, lon):
        xy = to_xy(lat, lon, self.d.lat0, self.d.lon0)
        dist, idx = self.tree.query(xy)
        return dist, idx

    def distance_from(self, lat, lon) -> np.ndarray:
        """施設（複数）から各ノードまでの最短道路距離。"""
        from scipy.sparse.csgraph import dijkstra

        if len(lat) == 0:
            return np.full(self.graph.shape[0], np.inf)
        sd, si = self.snap(lat, lon)
        src = np.unique(si[sd <= MAX_SNAP_M])
        if len(src) == 0:
            return np.full(self.graph.shape[0], np.inf)
        return dijkstra(self.graph, directed=False, indices=src, min_only=True)


def walk_minutes(net: Network, cell_lat, cell_lon, node_dist: np.ndarray) -> np.ndarray:
    sd, si = net.snap(cell_lat, cell_lon)
    total = node_dist[si] + sd
    m = np.ceil(total / 80)
    ok = np.isfinite(total) & (sd <= MAX_SNAP_M)
    return np.where(ok, np.clip(m, 1, 254), 255).astype(np.uint8)
