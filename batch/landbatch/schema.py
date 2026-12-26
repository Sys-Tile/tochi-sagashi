"""配信ファイルの列定義（唯一の定義元）。

manifest.json にそのまま書き出し、ブラウザ側はこの定義を読んで条件ビルダーと判定を組み立てる。
列を足すときはここに1行足すだけで、画面にも条件項目として出る。

- file: "mesh"（各出典の条件で公開）か "osm"（ODbL で公開）か
- type: Arrow の型。nodata はその型で「データなし」を表す値
- kind: rank（順序付きランク）/ flag（0/1）/ enum（選択）/ number（数値範囲）
- points: ハザードスコアの換算表（ランク値→0〜3点）。ハザード項目だけが持つ
- source: 出典の識別子（manifest.sources のキー）
"""
from __future__ import annotations

NODATA = {"uint8": 255, "uint16": 65535, "uint32": 4294967295}


def rank(key, label, group, options, points, source, file="mesh"):
    return dict(key=key, label=label, group=group, file=file, type="uint8", nodata=255, kind="rank",
                options=[{"v": i, "label": o} for i, o in enumerate(options)], points=points, source=source)


def flag(key, label, group, source, points=None, file="mesh", yes="区域内", no="区域外"):
    d = dict(key=key, label=label, group=group, file=file, type="uint8", nodata=255, kind="flag",
             options=[{"v": 0, "label": no}, {"v": 1, "label": yes}], source=source)
    if points:
        d["points"] = points
    return d


def num(key, label, group, unit, source, type="uint16", file="mesh", scale=1, better="low"):
    return dict(key=key, label=label, group=group, file=file, type=type, nodata=NODATA[type], kind="number",
                unit=unit, scale=scale, better=better, source=source)


DEPTH = ["浸水なし", "0.5m未満", "0.5〜3m", "3〜5m", "5m以上"]
DEPTH_PTS = [0, 1, 2, 3, 3]

# 近所の施設（OSM のどのタグを数えるかは osm.py の SPOTS）
SPOTS = [("shrine", "神社"), ("temple", "寺"), ("cafe", "喫茶店・カフェ"), ("book", "本屋"), ("library", "図書館")]

COLUMNS: list[dict] = [
    # 識別
    dict(key="mesh", label="メッシュコード", group="id", file="mesh", type="float64", kind="id"),
    dict(key="town", label="町丁目・集落ID", group="id", file="mesh", type="uint32", kind="id"),
    dict(key="station", label="最寄駅ID", group="id", file="mesh", type="uint16", kind="id"),
    # 交通
    num("station_m", "最寄駅までの直線距離", "交通", "m", "ksj_rail"),
    num("station_users", "最寄駅の1日乗降客数", "交通", "人", "reinfo_XKT015", type="uint32", better="high"),
    # 水害
    rank("flood_depth", "洪水浸水深（想定最大規模）", "水害", DEPTH, DEPTH_PTS, "reinfo_XKT026"),
    rank("flood_duration", "浸水継続時間", "水害", ["浸水なし", "12時間未満", "3日未満", "1週間未満", "1週間以上"], [0, 1, 2, 3, 3], "ksj_A31a"),
    rank("collapse", "家屋倒壊等氾濫想定区域", "水害", ["区域外", "河岸侵食", "氾濫流"], [0, 3, 3], "ksj_A31a"),
    rank("inland", "内水（雨水出水）浸水深", "水害", DEPTH, DEPTH_PTS, "reinfo_XKT032"),
    rank("surge", "高潮浸水深", "水害", DEPTH, DEPTH_PTS, "reinfo_XKT027"),
    rank("tsunami", "津波浸水深", "水害", DEPTH, DEPTH_PTS, "reinfo_XKT028"),
    # 土砂
    rank("sediment", "土砂災害警戒区域", "土砂", ["区域外", "警戒区域", "特別警戒区域"], [0, 2, 3], "reinfo_XKT029"),
    flag("steep", "急傾斜地崩壊危険区域", "土砂", "reinfo_XKT022", points=[0, 3]),
    flag("landslide", "地すべり防止地区", "土砂", "reinfo_XKT021", points=[0, 3]),
    # 地盤
    flag("fill", "大規模盛土造成地", "地盤", "reinfo_XKT020", points=[0, 1], yes="該当", no="該当なし"),
    rank("liquefaction", "液状化の発生傾向", "地盤", ["かなり低い", "低い", "やや高い", "高い", "かなり高い"], [0, 0, 1, 2, 3], "reinfo_XKT025"),
    # 法規制
    flag("disaster_zone", "災害危険区域", "法規制", "reinfo_XKT016", points=[0, 3]),
    dict(key="zoning", label="用途地域", group="法規制", file="mesh", type="uint8", nodata=255, kind="enum", source="reinfo_XKT002",
         options=[{"v": i, "label": l} for i, l in enumerate([
             "指定なし", "第一種低層住居専用地域", "第二種低層住居専用地域", "第一種中高層住居専用地域", "第二種中高層住居専用地域",
             "第一種住居地域", "第二種住居地域", "準住居地域", "田園住居地域", "近隣商業地域", "商業地域", "準工業地域", "工業地域", "工業専用地域"])]),
    dict(key="area_class", label="区域区分", group="法規制", file="mesh", type="uint8", nodata=255, kind="enum", source="reinfo_XKT001",
         options=[{"v": i, "label": l} for i, l in enumerate(["都市計画区域外", "市街化区域", "市街化調整区域", "非線引き区域"])]),
    dict(key="fire_zone", label="防火地域", group="法規制", file="mesh", type="uint8", nodata=255, kind="enum", source="reinfo_XKT014",
         options=[{"v": i, "label": l} for i, l in enumerate(["指定なし", "準防火地域", "防火地域"])]),
    dict(key="landuse", label="土地利用（除外判定）", group="除外", file="mesh", type="uint8", nodata=255, kind="enum", source="ksj_L03b",
         options=[{"v": i, "label": l} for i, l in enumerate(["その他", "河川地及び湖沼", "道路", "鉄道", "海水域"])]),
    # 周辺施設（OSM以外。直線距離と件数）
    *[x for k, l in [("hospital", "病院"), ("clinic", "診療所"), ("elem", "小学校"), ("junior", "中学校"),
                     ("nursery", "保育園"), ("kinder", "幼稚園")]
      for x in (num(f"{k}_m", f"最寄りの{l}までの直線距離", "周辺施設", "m", "reinfo_facilities"),
                num(f"{k}_n1k", f"半径1km以内の{l}の数", "周辺施設", "件", "reinfo_facilities", better="high"),
                num(f"{k}_n3k", f"半径3km以内の{l}の数", "周辺施設", "件", "reinfo_facilities", better="high"))],
    # 治安
    num("crime_1k", "1km圏の犯罪認知件数（凶悪犯・粗暴犯・窃盗、推計・年間）", "治安", "件", "police"),
    num("crime_rate", "町丁目の人口千人あたり犯罪認知件数（凶悪犯・粗暴犯・窃盗）", "治安", "件", "police", scale=10),
    # 長野県は街頭犯罪7種（ひったくり・車上ねらい・部品ねらい・自販機ねらい・自動車盗・オートバイ盗・自転車盗）だけが公開されている。
    # 東京の項目とは中身が違うので別の列にする
    num("street_crime_1k", "1km圏の街頭犯罪認知件数（ひったくり・自転車盗など7種、推計・年間）", "治安", "件", "police_nagano"),
    num("street_crime_rate", "町丁目の人口千人あたり街頭犯罪認知件数（7種）", "治安", "件", "police_nagano", scale=10),
    # 人口
    num("pop_1k", "1km圏の人口", "人口", "人", "estat_mesh", type="uint32", better="high"),
    num("kids_pct", "1km圏の0〜14歳の割合", "人口", "%", "estat_mesh", scale=10, better="high"),
    num("elder_pct", "1km圏の65歳以上の割合", "人口", "%", "estat_mesh", scale=10),
    num("mean_age", "1km圏の平均年齢", "人口", "歳", "estat_mesh", scale=10),
    # 価格
    num("price_m2", "周辺の取引価格水準（土地・㎡単価）", "価格", "円/㎡", "reinfo_XIT001", type="uint32"),
    # ---- OSM 由来（ODbL 別ファイル） ----
    *[num(f"walk_{k}", f"{l}まで徒歩", "徒歩", "分", "osm", type="uint8", file="osm")
      for k, l in [("station", "最寄駅"), ("hospital", "病院"), ("clinic", "診療所"), ("elem", "小学校"),
                   ("junior", "中学校"), ("nursery", "保育園"), ("kinder", "幼稚園"), ("super", "スーパー"), ("conv", "コンビニ")]],
    *[num(f"walk_{k}", f"{l}まで徒歩", "徒歩", "分", "osm_spots", type="uint8", file="osm") for k, l in SPOTS],
    num("super_n1k", "半径1km以内のスーパーの数", "周辺施設", "件", "osm", file="osm", better="high"),
    num("conv_n1k", "半径1km以内のコンビニの数", "周辺施設", "件", "osm", file="osm", better="high"),
    *[num(f"{k}_n1k", f"半径1km以内の{l}の数", "周辺施設", "件", "osm_spots", file="osm", better="high") for k, l in SPOTS],
    flag("park", "公園", "除外", "osm", file="osm", yes="公園", no="公園以外"),
]

BY_KEY = {c["key"]: c for c in COLUMNS}

# 既定の除外条件（C-02、画面で解除可）
DEFAULT_EXCLUDES = [
    {"key": "area_class", "values": [2], "label": "市街化調整区域"},
    {"key": "zoning", "values": [13], "label": "工業専用地域"},
    {"key": "landuse", "values": [1, 2, 3, 4], "label": "河川・道路・鉄道・海"},
    {"key": "park", "values": [1], "label": "公園"},
    {"key": "disaster_zone", "values": [1], "label": "災害危険区域"},
]

SOURCES = {
    "reinfo_XKT026": "国土交通省 不動産情報ライブラリ（洪水浸水想定区域）",
    "reinfo_XKT027": "国土交通省 不動産情報ライブラリ（高潮浸水想定区域）",
    "reinfo_XKT028": "国土交通省 不動産情報ライブラリ（津波浸水想定）",
    "reinfo_XKT032": "国土交通省 不動産情報ライブラリ（内水浸水想定区域）",
    "reinfo_XKT029": "国土交通省 不動産情報ライブラリ（土砂災害警戒区域）",
    "reinfo_XKT022": "国土交通省 不動産情報ライブラリ（急傾斜地崩壊危険区域）",
    "reinfo_XKT021": "国土交通省 不動産情報ライブラリ（地すべり防止地区）",
    "reinfo_XKT020": "国土交通省 不動産情報ライブラリ（大規模盛土造成地マップ）",
    "reinfo_XKT025": "国土交通省 不動産情報ライブラリ（液状化の発生傾向図）",
    "reinfo_XKT016": "国土交通省 不動産情報ライブラリ（災害危険区域）",
    "reinfo_XKT001": "国土交通省 不動産情報ライブラリ（都市計画区域・区域区分）",
    "reinfo_XKT002": "国土交通省 不動産情報ライブラリ（用途地域）",
    "reinfo_XKT014": "国土交通省 不動産情報ライブラリ（防火・準防火地域）",
    "reinfo_XKT015": "国土交通省 不動産情報ライブラリ（駅別乗降客数）",
    "reinfo_XIT001": "国土交通省 不動産情報ライブラリ（不動産取引価格情報）",
    "reinfo_facilities": "国土交通省 不動産情報ライブラリ（医療機関・学校・保育園等）",
    "ksj_A31a": "国土数値情報（洪水浸水想定区域データ A31a）",
    "ksj_A31a_portal": "国土数値情報（洪水浸水想定区域データ A31a）、「ハザードマップポータルサイト」を加工して作成",
    "ksj_A33": "国土数値情報（土砂災害警戒区域データ A33）",
    "ksj_A47": "国土数値情報（急傾斜地崩壊危険区域データ A47）",
    "ksj_A48": "国土数値情報（災害危険区域データ A48）",
    "ksj_A29": "国土数値情報（用途地域データ A29）",
    "ksj_L03": "国土数値情報（土地利用細分メッシュデータ L03-b）",
    "ksj_N03": "国土数値情報（行政区域データ N03）",
    "ksj_S12": "国土数値情報（駅別乗降客数データ S12）",
    "ksj_P04": "国土数値情報（医療機関データ P04）",
    "ksj_P29": "国土数値情報（学校データ P29）",
    "ksj_P14": "国土数値情報（福祉施設データ P14）",
    "ksj_L03b": "国土数値情報（土地利用細分メッシュ L03-b）",
    "ksj_rail": "国土数値情報（鉄道データ N02）",
    "police": "警視庁 区市町村の町丁別、罪種別及び手口別認知件数",
    "police_nagano": "長野県警察・埼玉県警察・神奈川県警察 犯罪オープンデータ（街頭犯罪7種）",
    "estat_mesh": "総務省統計局 国勢調査 地域メッシュ統計（e-Stat）",
    "osm": "© OpenStreetMap contributors（ODbL 1.0）",
    "osm_spots": "© OpenStreetMap contributors（ODbL 1.0。神社・寺・喫茶店・本屋・図書館）",
}
