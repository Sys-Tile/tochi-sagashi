import json
import zipfile
from collections import Counter

import numpy as np
import pytest
from landbatch import ksj, many
from landbatch.export import Muni


@pytest.mark.parametrize("href,want", [
    ("/a/b.csv", "https://www.police.pref.kanagawa.jp/a/b.csv"),
    ("http://nlftp.mlit.go.jp/x.zip", "https://nlftp.mlit.go.jp/x.zip"),
    ("https://evil.example/x.csv", None),
    ("https://evilgo.jp/x.csv", None),
    ("https://a.go.jp@evil.example/x.csv", None),
    ("http://169.254.169.254/x.csv", None),
    ("file:///etc/x.csv", None),
])
def test_safe_url(href, want):
    assert ksj.safe_url("https://www.police.pref.kanagawa.jp/tokei/p.html", href) == want


def test_every_source_page_is_allowed():
    from landbatch import estat as E

    for u in [ksj.BASE, E.CRIME_PAGE, *(v[2] for v in E.STREET_CRIME.values())]:
        assert ksj.safe_url(u, u) == u


def test_codes_reject_paths():
    assert ksj.muni_codes("13101,13102") == "13101,13102"
    for bad in ("../x", "13101,../x", "1310", "13101\n", ""):
        with pytest.raises(ValueError):
            ksj.muni_codes(bad)


def test_extract_stays_inside_and_checks_size(tmp_path, monkeypatch):
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../../out.txt", "x")
        f.writestr("d/in.geojson", "{}")
    monkeypatch.setattr(ksj, "MIN_FREE", 1 << 62)
    with pytest.raises(RuntimeError):
        ksj.extract(z)
    assert [p.name for p in tmp_path.iterdir()] == ["a.zip"]
    monkeypatch.setattr(ksj, "MIN_FREE", 0)
    out = ksj.extract(z)
    assert (out / "d/in.geojson").exists()
    assert not (tmp_path.parent / "out.txt").exists() and not (tmp_path / "out.txt").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "a.zip"]


def test_part_round_trip(tmp_path):
    cols = {"mesh": np.array([5339461173.0]), "flood_depth": np.array([3], np.uint8)}
    m = Muni("13101", "千代田区", "東京都", cols, [{"id": 1, "name": "丸の内"}], {"stations": []})
    many.save_part(tmp_path, m, {"n": np.int64(3), "f": Counter(a=1), "crime": {"nodata": None}})
    got, st = many.load_part(tmp_path / "13101.npz")
    assert (got.code, got.name, got.area, got.poi) == (m.code, m.name, m.area, m.poi)
    assert all(np.array_equal(got.columns[k], v) and got.columns[k].dtype == v.dtype for k, v in cols.items())
    assert st == {"n": 3, "f": {"a": 1}, "crime": {"nodata": None}}


def test_part_rejects_objects_and_wrong_code(tmp_path):
    meta = {"code": "13101", "name": "", "pref": "", "area": [], "poi": {}, "stats": {}}
    np.savez(tmp_path / "13101.npz", x=np.array([{}], dtype=object))
    (tmp_path / "13101.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        many.load_part(tmp_path / "13101.npz")
    np.savez(tmp_path / "13102.npz", x=np.zeros(1))
    (tmp_path / "13102.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        many.load_part(tmp_path / "13102.npz")
