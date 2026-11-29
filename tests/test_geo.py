from conftest import FakeClient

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


def test_punkte_einer_zelle():
    p = geo.punkte("u0zpr0")
    assert len(p) == 5
    w, s, o, n = geohash.bbox("u0zpr0")
    assert all(s - 1e-6 <= lat <= n + 1e-6 and w - 1e-6 <= lon <= o + 1e-6 for lat, lon in p)


def test_stufe_b_und_zusammenfuehren(ablage):
    _daten(ablage)

    # Grenze bei Länge 11.045: westlich Netz 1, östlich Netz 2, ganz im Norden einmal ein fremdes Netz
    def punkt(lat, lon):
        if lat > 49.039:
            return {"9"}
        return {"1"} if lon < 11.045 else {"2"}

    client = FakeClient(punkt=punkt)
    n, hinweise = geo.crawl_b(client, ablage, zwischenstand=1)
    assert n >= 1
    assert any("nicht in Stufe A" in h for h in hinweise)
    anzahl = client.anzahl
    # zweiter Lauf: nichts mehr offen, keine Abfragen
    n2, _ = geo.crawl_b(FakeClient(punkt=punkt), ablage)
    assert n2 == 0

    bericht = geo.baue_geo(ablage)
    g = daten.lies_geo(ablage.geo)
    a = geo.stufe_a(ablage)
    for k, (ids, _st) in g.items():
        assert set(ids) <= a[k[:5]]
        assert ids == daten.sortiert(ids)
    assert any(st == "B" for _, st in g.values())
    assert geo.suche(g, 49.01, 11.001) == ["1"]
    assert geo.suche(g, 10.0, 10.0) == []
    assert bericht.unterschiede("geo")[0]
    assert anzahl > 0


def test_punktcache(ablage):
    c = geo.Punktcache(ablage)
    fc = FakeClient(punkt=lambda lat, lon: {"5"})
    assert c.hole(fc, 1.0, 2.0) == {"5"}
    assert c.hole(fc, 1.0, 2.0) == {"5"}
    c.close()
    assert fc.anzahl == 1
    c2 = geo.Punktcache(ablage)
    assert c2.hole(FakeClient(), 1.0, 2.0) == {"5"}
    c2.close()
