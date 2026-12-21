from landbatch.many import split


def test_split_balances_by_meshes():
    ms = [{"code": c, "approx_meshes": n} for c, n in
          [("a", 22000), ("b", 18000), ("c", 6000), ("d", 5500), ("e", 5000), ("f", 1500)]]
    g = split(ms, 2)
    assert sorted(sum(g, [])) == list("abcdef")
    sizes = [sum(m["approx_meshes"] for m in ms if m["code"] in grp) for grp in g]
    assert max(sizes) - min(sizes) <= 6000


def test_split_more_groups_than_items():
    assert split([{"code": "a", "approx_meshes": 1}], 4) == [["a"]]


def test_muni_name_designated_city_ward():
    import numpy as np
    from landbatch import ksj
    f = {"N03_003": np.array(["横浜市", "横浜市", "", None], dtype=object),
         "N03_004": np.array(["中区", "中区", "世田谷区", "原村"], dtype=object)}
    assert ksj.muni_name(f, np.array([True, True, False, False])) == "横浜市中区"
    assert ksj.muni_name(f, np.array([False, False, True, False])) == "世田谷区"
    assert ksj.muni_name(f, np.array([False, False, False, True])) == "原村"
    g = {"N03_003": np.array(["", "南秦野郡"], dtype=object), "N03_004": np.array(["横浜市", "原村"], dtype=object),
         "N03_005": np.array(["中区", ""], dtype=object)}
    assert ksj.muni_name(g, np.array([True, False])) == "横浜市中区"
    assert ksj.muni_name(g, np.array([False, True])) == "原村"


def test_street_crime_links_follow_year_page():
    from landbatch import estat as E

    class R:
        def __init__(self, t):
            self.text = t

    index = E.STREET_CRIME["11"][2]
    pages = {
        index: '<a href="/c0011/kurashi/0pendata2019/opendata2025.html">R7</a><a href="/c0011/kurashi/0pendata2019/opendate-2023.html">R5</a>',
        "https://www.police.pref.saitama.lg.jp/c0011/kurashi/0pendata2019/opendata2025.html":
            '<a href="/documents/39168/saitama_2025hittakuri.csv">x</a><a href="/documents/39168/saitama_2025zitensyatou.csv">y</a>',
    }

    class S:
        def get(self, u, **k):
            return R(pages.get(u, ""))

    got = E._street_crime_links(S(), index, "saitama")
    assert [y for _, y in got] == [2025, 2025]
    assert got[0][0].endswith("/documents/39168/saitama_2025hittakuri.csv")
