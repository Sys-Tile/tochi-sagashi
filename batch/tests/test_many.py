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
