from vnbdigitaler import daten, geo, geohash


def _daten(ablage):
    # zwei PLZ, deren bbox sich in einer Geohash-5-Zelle überlappt
    daten.schreibe(
        ablage.plz,
        daten.PLZ_FELDER,
        [
            {"plz": "11111", "bbox_w": "11.00", "bbox_s": "49.00", "bbox_o": "11.05", "bbox_n": "49.04"},
            {"plz": "22222", "bbox_w": "11.04", "bbox_s": "49.00", "bbox_o": "11.10", "bbox_n": "49.04"},
            {"plz": "33333"},
        ],
    )
    daten.schreibe_paare(ablage.plz_vnb, {"11111": {"1"}, "22222": {"2"}, "33333": {"3"}})


def test_stufe_a_obermenge(ablage):
    _daten(ablage)
    a = geo.stufe_a(ablage)
    assert a[geohash.encode(49.02, 11.01, 5)] >= {"1"}
    mehrere = [g for g, ids in a.items() if len(ids) > 1]
    assert mehrere and all(a[g] == {"1", "2"} for g in mehrere)
    assert all(geo.in_deutschland(g) for g in a)
    assert not any("3" in ids for ids in a.values())  # PLZ ohne bbox trägt nichts bei


def test_verfeinern_regeln():
    assert geo.verfeinern({"1", "2"}, [frozenset(), frozenset()]) == (["1", "2"], "A")
    assert geo.verfeinern({"1", "2"}, [frozenset({"2"}), frozenset()]) == (["2"], "B")
    assert geo.verfeinern({"1", "2"}, [frozenset({"2"}), frozenset({"1"})]) == (["1", "2"], "B")
    assert geo.verfeinern({"1", "2"}, [frozenset({"9"})]) == (["1", "2"], "A")  # keine Teilmenge
