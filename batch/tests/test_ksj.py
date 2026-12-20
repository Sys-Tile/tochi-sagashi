from landbatch import ksj


class R:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


class S:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url, timeout, **kw):
        return R(self.pages[url])


def test_discovery():
    s = S({
        "https://nlftp.mlit.go.jp/ksj/index.html": '<a href="gml/datalist/KsjTmplt-A31a-2023.html">a</a><a href="gml/datalist/KsjTmplt-A31a-2024.html">b</a><a href="gml/datalist/KsjTmplt-A31b.html">x</a>',
        "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-A31a-2024.html":
            """<a href="javascript:DownLd('1.2MB','A31a-24_13_10_GEOJSON.zip','../data/A31a/A31a-24/A31a-24_13_10_GEOJSON.zip',this);">"""
            """<a href="javascript:DownLd('1.2MB','A31a-24_13_10_SHP.zip','../data/A31a/A31a-24/A31a-24_13_10_SHP.zip',this);">"""
            """<a href="javascript:DownLd('1.2MB','A31a-24_14_10_SHP.zip','../data/A31a/A31a-24/A31a-24_14_10_SHP.zip',this);">""",
    })
    pages = ksj.find_pages(s, "A31a")
    assert pages[0].endswith("KsjTmplt-A31a-2024.html") and len(pages) == 2
    zips = ksj.pick(ksj.find_zips(s, pages[0]), "13")
    assert zips == ["https://nlftp.mlit.go.jp/ksj/gml/data/A31a/A31a-24/A31a-24_13_10_GEOJSON.zip"]


def test_version_of_two_digit_years():
    from landbatch.ksj import version_of, pick
    assert version_of("x/N03-951001_13_GML.zip", "N03") == 1995
    assert version_of("x/N03-190101_13_GML.zip", "N03") == 2019
    assert version_of("x/N03-20260101_13_GML.zip", "N03") == 2026
    zs = ["x/N03-951001_13_GML.zip", "x/N03-20260101_13_GML.zip", "x/N03-20250101_13_GML.zip"]
    assert pick(zs, "13", code="N03") == ["x/N03-20260101_13_GML.zip"]
