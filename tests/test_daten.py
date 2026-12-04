"""Prüft die eingecheckten Daten in data/ (ohne Netz)."""

import re

import pytest

from vnbdigitaler import daten, geo, geohash

STICHPROBEN_PLZ = {
    "91058": ["179"],
    "80331": ["7248"],
    "94469": ["135", "1068"],
    "91126": ["479", "581"],
    "92637": ["1068", "7747"],
}
STICHPROBEN_PUNKT = [((49.2, 11.6), ["1068"])]


@pytest.fixture(scope="module")
def d():
    ab = daten.Ablage.standard()
    return {
        "ablage": ab,
        "vnb": daten.lies(ab.vnb),
        "plz": daten.lies(ab.plz),
        "paare": daten.lies(ab.plz_vnb),
        "geo": daten.lies(ab.geo),
    }


def test_vnb_eindeutig_und_sortiert(d):
    ids = [r["vnb_id"] for r in d["vnb"]]
    assert ids and len(ids) == len(set(ids))
    assert ids == daten.sortiert(ids)
    assert all(re.fullmatch(r"[0-9A-Za-z]+", i) for i in ids)  # meist Ziffern, neuere IDs alphanumerisch
    assert all(r["name"].strip() for r in d["vnb"])


def test_plz_fuenfstellig_eindeutig(d):
    plz = [r["plz"] for r in d["plz"]]
    assert all(re.fullmatch(r"\d{5}", p) for p in plz)
    assert len(plz) == len(set(plz)) and plz == sorted(plz)
    for r in d["plz"]:
        box = [r[k] for k in ("bbox_w", "bbox_s", "bbox_o", "bbox_n")]
        assert all(box) or not any(box), r["plz"]
        if all(box):
            w, s, o, n = map(float, box)
            assert w <= o and s <= n


def test_paare_fremdschluessel_und_ordnung(d):
    vnb = {r["vnb_id"] for r in d["vnb"]}
    plz = {r["plz"] for r in d["plz"]}
    paare = [(r["plz"], r["vnb_id"]) for r in d["paare"]]
    assert len(paare) == len(set(paare)), "doppelte Paare"
    assert paare == sorted(paare, key=lambda x: (x[0], daten.id_schluessel(x[1])))
    assert {v for _, v in paare} <= vnb, "vnb_id fehlt in vnb.csv"
    assert {p for p, _ in paare} <= plz, "PLZ fehlt in plz.csv"


@pytest.mark.parametrize("p,erwartet", STICHPROBEN_PLZ.items())
def test_stichproben_plz(d, p, erwartet):
    assert daten.sortiert(daten.lies_paare(d["ablage"].plz_vnb).get(p, ())) == erwartet


def test_geo_gueltig(d):
    if not d["geo"]:
        pytest.skip("geo_vnb.csv noch nicht gebaut")
    vnb = {r["vnb_id"] for r in d["vnb"]}
    gesehen = set()
    for r in d["geo"]:
        g = r["geohash"]
        assert geohash.gueltig(g) and len(g) in (5, 6), g
        assert geo.in_deutschland(g), g
        assert g not in gesehen
        gesehen.add(g)
        ids = daten.liste(r["vnb_ids"])
        assert ids and ids == daten.sortiert(ids), g
        assert set(ids) <= vnb, g
        assert r["stufe"] in ("A", "B")
    # Geohash-6 nur, wo die Geohash-5-Zelle aufgeteilt ist, und dann vollständig
    fuenf = {g for g in gesehen if len(g) == 5}
    sechs = {g for g in gesehen if len(g) == 6}
    assert not {g[:5] for g in sechs} & fuenf
    for eltern in {g[:5] for g in sechs}:
        assert set(geohash.kinder(eltern)) <= sechs, eltern


def test_stufe_b_teilmenge_von_a(d):
    if not d["geo"]:
        pytest.skip("geo_vnb.csv noch nicht gebaut")
    a = geo.stufe_a(d["ablage"])
    for r in d["geo"]:
        assert set(daten.liste(r["vnb_ids"])) <= a[r["geohash"][:5]], r["geohash"]
        if r["stufe"] == "A":
            assert set(daten.liste(r["vnb_ids"])) == a[r["geohash"][:5]], r["geohash"]


@pytest.mark.parametrize("punkt,erwartet", STICHPROBEN_PUNKT)
def test_stichproben_punkt(d, punkt, erwartet):
    if not d["geo"]:
        pytest.skip("geo_vnb.csv noch nicht gebaut")
    g = daten.lies_geo(d["ablage"].geo)
    ergebnis = geo.suche(g, *punkt)
    assert set(erwartet) <= set(ergebnis)
    zelle = next(k for k in (geohash.encode(*punkt, 6), geohash.encode(*punkt, 5)) if k in g)
    if g[zelle][1] == "B":
        assert ergebnis == erwartet
