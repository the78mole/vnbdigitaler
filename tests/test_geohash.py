import pytest

from vnbdigitaler import geohash


def test_bekannte_werte():
    assert geohash.encode(57.64911, 10.40744, 11) == "u4pruydqqvj"
    assert geohash.encode(48.137, 11.575, 6) == "u281z7"


def test_bits_und_groesse():
    assert geohash.bits(5) == (13, 12)
    assert geohash.bits(6) == (15, 15)
    dx, dy = geohash.zellgroesse(5)
    assert dx == pytest.approx(0.0439453125) and dy == pytest.approx(0.0439453125)


@pytest.mark.parametrize("lat,lon", [(49.2, 11.6), (54.9, 8.3), (47.3, 10.2), (-33.9, 151.2), (0.0, 0.0)])
@pytest.mark.parametrize("laenge", [4, 5, 6, 8])
def test_rundreise(lat, lon, laenge):
    gh = geohash.encode(lat, lon, laenge)
    w, s, o, n = geohash.bbox(gh)
    assert w <= lon <= o and s <= lat <= n
    assert geohash.encode(*geohash.mitte(gh), laenge) == gh
    assert geohash.aus_index(*geohash.index(lat, lon, laenge), laenge) == gh


def test_kinder_liegen_in_der_zelle():
    w, s, o, n = geohash.bbox("u0zp")
    for k in geohash.kinder("u0zp"):
        kw, ks, ko, kn = geohash.bbox(k)
        assert w <= kw < ko <= o + 1e-12 and s <= ks < kn <= n + 1e-12


def test_zellen_in_bbox_deckt_ab():
    zellen = set(geohash.zellen_in_bbox(10.97, 49.53, 11.04, 49.59, 5))
    assert geohash.encode(49.56, 11.0, 5) in zellen
    assert len(zellen) == 6  # 0,07° breit → 2–3 Spalten, 0,06° hoch → 2–3 Zeilen


def test_gueltig_und_fehler():
    assert geohash.gueltig("u281z7")
    assert not geohash.gueltig("u28a")  # a gehört nicht zum Alphabet
    assert not geohash.gueltig("")
    with pytest.raises(ValueError):
        geohash.encode(91, 0)
