import io

from conftest import FakeClient
from PIL import Image

from vnbdigitaler import daten, geo, geohash, raster

GRAU, RAND, LEER = (170, 170, 170, 255), (0, 0, 0, 255), (255, 255, 255, 0)


def png(fn) -> bytes:
    """Kachel 256×256, fn(x, y) → Farbe."""
    bild = Image.new("RGBA", (256, 256), LEER)
    px = bild.load()
    for y in range(256):
        for x in range(256):
            px[x, y] = fn(x, y)
    buf = io.BytesIO()
    bild.save(buf, "PNG")
    return buf.getvalue()


def test_ist_flaeche():
    assert raster.ist_flaeche(*GRAU)
    assert not raster.ist_flaeche(*RAND)
    assert not raster.ist_flaeche(*LEER)


def test_abdeckung_west_ost():
    gh5 = "u0zf4"
    # westliche Hälfte gefüllt, Rand bei x=128 schwarz
    kachel = png(lambda x, y: GRAU if x < 128 else (RAND if x == 128 else LEER))
    west = raster.abdeckung(kachel, gh5)
    assert len(west) == 16
    for k in west:
        _, _, ko, _ = geohash.bbox(k)
        assert ko <= geohash.bbox(gh5)[0] + (geohash.bbox(gh5)[2] - geohash.bbox(gh5)[0]) / 2 + 1e-12
    assert raster.abdeckung(png(lambda x, y: LEER), gh5) == set()
    assert len(raster.abdeckung(png(lambda x, y: GRAU), gh5)) == 32
    # nur der schwarze Rand zählt nicht
    assert raster.abdeckung(png(lambda x, y: RAND), gh5) == set()


def test_abdeckung_nord_ist_bildzeile_0():
    gh5 = "u0zf4"
    nord = raster.abdeckung(png(lambda x, y: GRAU if y < 32 else LEER), gh5)
    _, _, _, n = geohash.bbox(gh5)
    assert len(nord) == 4 and all(geohash.bbox(k)[3] == n for k in nord)


def test_abdeckung_kleine_flaeche_und_schwelle():
    gh5 = "u0zf4"
    drei = png(lambda x, y: GRAU if (x, y) in {(1, 1), (2, 1), (3, 1)} else LEER)
    assert raster.abdeckung(drei, gh5) == set()  # unter MIN_PIXEL
    assert len(raster.abdeckung(drei, gh5, min_pixel=1)) == 1


class KachelClient(FakeClient):
    def __init__(self, kacheln, layer_je_plz, **kw):
        super().__init__(**kw)
        self.kacheln = kacheln
        self.layer_je_plz = layer_je_plz
        self.layer = {}

    def plz(self, p):
        self.layer.update(self.layer_je_plz.get(p, {}))
        return super().plz(p)

    def kachel(self, layer, box):
        self.anzahl += 1
        return self.kacheln[layer]


def _daten(ablage):
    w, s, o, n = geohash.bbox("u0zf4")
    daten.schreibe(
        ablage.plz,
        daten.PLZ_FELDER,
        [
            {"plz": "11111", "bbox_w": w, "bbox_s": s, "bbox_o": o, "bbox_n": n},
            {"plz": "22222", "bbox_w": w + 0.01, "bbox_s": s + 0.01, "bbox_o": o - 0.01, "bbox_n": n - 0.01},
        ],
    )
    daten.schreibe_paare(ablage.plz_vnb, {"11111": {"1"}, "22222": {"2", "3"}})


def test_crawl_raster(ablage):
    _daten(ablage)
    client = KachelClient(
        kacheln={"L1": png(lambda x, y: GRAU if x < 128 else LEER), "L2": png(lambda x, y: GRAU if x >= 128 else LEER)},
        layer_je_plz={"22222": {"2": "L2"}, "11111": {"1": "L1"}},
    )
    n, hinweise = raster.crawl_raster(client, ablage, zwischenstand=1)
    assert n == 1
    assert any("kein Niederspannungs-Layer" in h and "3" in h for h in hinweise)
    assert raster.lies_layer(ablage) == {"1": "L1", "2": "L2"}
    b = {r["geohash"]: r for r in daten.lies(ablage.geo_b)}
    assert len(b) == 32
    werte = {r["vnb_ids"] for r in b.values()}
    # Netz 3 hat keinen Layer: wo ein anderer Kandidat Fläche hat, bleibt 3 vorsichtshalber dabei
    assert werte == {"1|3", "2|3"}
    anzahl = client.anzahl
    # zweiter Lauf: nichts offen, Kacheln aus dem Cache
    assert raster.crawl_raster(client, ablage)[0] == 0
    assert client.anzahl == anzahl
    g = geo.zusammenfuehren(ablage)
    assert "u0zf4" not in g and all(k in g for k in geohash.kinder("u0zf4"))
    lat, lon = geohash.mitte("u0zf4")
    assert geo.suche(g, lat, lon - 0.01) == ["1", "3"]


def test_kachelcache(ablage):
    c = raster.Kachelcache(ablage)
    client = KachelClient(kacheln={"L": png(lambda x, y: GRAU)}, layer_je_plz={})
    assert len(c.hole(client, "u0zf4", "9", "L")) == 32
    c.close()
    c2 = raster.Kachelcache(ablage)
    assert len(c2.hole(client, "u0zf4", "9", "L")) == 32
    c2.close()
    assert client.anzahl == 1
