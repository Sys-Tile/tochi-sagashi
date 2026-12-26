import pytest
from landbatch import estat


class R:
    def __init__(self, text=None, content=None):
        self.text, self.content = text, content

    def raise_for_status(self):
        pass


class S:
    def get(self, url, timeout, headers=None):
        if url.endswith(".html"):
            return R(text='<a href="ninchikensu.files/R4.csv">R4</a><a href="ninchikensu.files/R5.csv">R5</a>')
        assert url.endswith("R5.csv")
        csv = "市区町丁,総合計,凶悪犯計,強盗,粗暴犯計,侵入窃盗計,非侵入窃盗計,知能犯計\n" \
              "世田谷区池尻１丁目,30,1,1,2,3,10,9\n世田谷区池尻２丁目,5,0,0,0,1,2,2\n"
        return R(content=csv.encode("cp932"))


def test_load_crime(tmp_path):
    out, year, cols = estat.load_crime(S(), tmp_path, log=lambda *_: None)
    assert year == 2023
    assert cols == ["凶悪犯計", "粗暴犯計", "侵入窃盗計", "非侵入窃盗計"]
    assert out["世田谷区池尻1丁目"] == 16  # 知能犯は含めない


def test_match_crime_kanji_chome():
    from landbatch.estat import match_crime
    crime = {"世田谷区池尻3丁目": 5, "世田谷区成城": 2, "世田谷区上北沢1丁目": 1}
    assert match_crime(["世田谷区池尻三丁目", "世田谷区成城", "世田谷区上北沢一丁目", "世田谷区喜多見十丁目"], crime) == [5, 2, 1, None]


def test_match_crime_oaza():
    from landbatch.estat import match_crime
    assert match_crime(["茅野市大字豊平", "諏訪市上諏訪"], {"茅野市豊平": 3, "諏訪市大字上諏訪": 1}) == [3, 1]


def test_spread_unmatched_prefix():
    from landbatch.estat import match_crime, spread_unmatched
    names = ["伊那市西箕輪大泉新田", "伊那市西箕輪羽広", "茅野市ちの", "伊那市高遠町"]
    crime = {"伊那市西箕輪": 4, "茅野市ちの横内": 2, "伊那市高遠町": 1, "松本市中央": 9}
    counts, left = spread_unmatched(names, match_crime(names, crime), crime, [300, 100, 50, 10])
    assert counts == [3.0, 1.0, 2.0, 1.0]
    assert left == ["松本市中央"]


def test_pick_crime_csv_uses_finished_year():
    base = "https://www.keishicho.metro.tokyo.lg.jp/x/"
    old = [base + f for f in ("R7.csv", "R6.csv", "H31.csv", "H30.csv")]
    y2026 = [base + f for f in ("R8.10.csv", "R8.csv", "R8.1.csv")]
    # 2026年の途中も、2027年1月に入って2027年のファイルがまだ無い間も、2025年分を使う
    assert estat.pick_crime_csv(y2026 + old, 2026) == (base + "R7.csv", 2025)
    assert estat.pick_crime_csv(y2026 + old, 2027) == (base + "R7.csv", 2025)
    # 2027年のファイルが載ったら2026年分に切り替わる（月ごとのファイルは選ばない）
    assert estat.pick_crime_csv([base + "R9.1.csv"] + y2026 + old, 2027) == (base + "R8.csv", 2026)
    # H31（2019年）と R2（2020年）の並び
    assert estat.pick_crime_csv([base + "R2.csv", base + "H31.csv"], 2020) == (base + "H31.csv", 2019)
    with pytest.raises(FileNotFoundError):
        estat.pick_crime_csv([base + "R8.csv"], 2027)
