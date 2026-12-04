import json

import mapbox_vector_tile
import pytest
from conftest import FakeClient
from shapely.geometry import MultiPolygon, Point, Polygon, box

from vnbdigitaler import daten, gebiete, geo, geohash


def mvt(features, extent=4096) -> bytes:
    return mapbox_vector_tile.encode(
        [{"name": "VNBGeoFeatures", "features": features}], default_options={"extents": extent}
    )


def quadrat(vnb_id, x0, y0, x1, y1, spannung="[Niederspannung, Mittelspannung]"):
    return {
        "geometry": f"POLYGON(({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))",
        "properties": {"properties.vnbId": vnb_id, "properties.voltageTypes": spannung},
    }


def test_kachelmathematik():
    x, y = gebiete.kachel_index(49.59, 11.0, 10)
    w, s, o, n = gebiete.kachel_wgs(x, y, 10)
    assert w <= 11.0 <= o and s <= 49.59 <= n
    k = gebiete.kacheln_fuer([10.9, 49.5, 11.1, 49.7])
    assert (x, y) in k and len(k) >= 2


def test_stuecke_filtert_und_rechnet_um():
    x, y = gebiete.kachel_index(49.59, 11.0, 10)
    daten_ = mvt(
        [
            quadrat("179", 0, 0, 2048, 4096),
            quadrat("999", 0, 0, 4096, 4096),
            quadrat("179", 2048, 0, 4096, 4096, spannung="[Mittelspannung]"),
        ]
    )
    teile = gebiete.stuecke(daten_, x, y, 10, "179")
    assert len(teile) == 1
    w, s, o, n = gebiete.kachel_wgs(x, y, 10)
    minx, miny, maxx, maxy = teile[0].bounds
    assert minx == pytest.approx(w, abs=1e-3) and maxx == pytest.approx((w + o) / 2, abs=2e-3)
    assert miny == pytest.approx(s, abs=1e-3) and maxy == pytest.approx(n, abs=1e-3)


# --- kanonische Form ----------------------------------------------------------------------------


def test_kanonisch_unabhaengig_von_start_und_richtung():
    a = Polygon([(0, 0), (2, 0), (2, 2), (0, 2)], [[(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)]])
    b = Polygon([(2, 2), (0, 2), (0, 0), (2, 0)], [[(1, 1), (1, 0.5), (0.5, 0.5), (0.5, 1)]])
    assert gebiete.kanonisch(a) == gebiete.kanonisch(b)
    k = gebiete.kanonisch(MultiPolygon([box(5, 5, 6, 6), a]))
    assert k[0][0][0] == (0.0, 0.0) and k[1][0][0] == (5.0, 5.0)  # Polygone sortiert
    aussen, loch = k[0]
    assert Polygon(aussen).exterior.is_ccw and not Polygon(loch).exterior.is_ccw
    assert gebiete.kanonisch(None) == []


def test_gebiet_text_ein_punkt_je_zeile_und_kleiner_diff(ablage):
    poly = Polygon([(11.0 + i * 0.001, 49.0) for i in range(50)] + [(11.05, 49.05), (11.0, 49.05)])
    gebiete.schreibe_gebiet(ablage, "179", "ESTW", poly)
    alt = gebiete.pfad(ablage, "179").read_text()
    d = json.loads(alt)
    assert d["geometry"]["type"] == "MultiPolygon" and d["properties"]["vnb_id"] == "179"
    assert "abgerufen_am" not in d["properties"]  # Datum steht in gebiete.csv, nicht im Polygon
    assert len(alt.splitlines()) > 50
    # gleiche Geometrie, andere Reihenfolge: identischer Text
    gebiete.schreibe_gebiet(ablage, "179", "ESTW", Polygon(list(reversed(poly.exterior.coords))))
    assert gebiete.pfad(ablage, "179").read_text() == alt
    # ein Punkt verschoben: genau eine Zeile anders
    pkt = list(poly.exterior.coords)[:-1]
    pkt[20] = (pkt[20][0], 48.9995)
    gebiete.schreibe_gebiet(ablage, "179", "ESTW", Polygon(pkt))
    neu = gebiete.pfad(ablage, "179").read_text()
    assert sum(a != b for a, b in zip(alt.splitlines(), neu.splitlines(), strict=True)) == 1
    gebiete.schreibe_gebiet(ablage, "6", "leer", None)
    assert json.loads(gebiete.pfad(ablage, "6").read_text())["geometry"] is None


def test_zusammensetzen_ersetzt_nur_feine_kacheln():
    x, y = gebiete.kachel_index(49.59, 11.0, 14)
    w, s, o, n = gebiete.kachel_wgs(x, y, 14)
    grob = box(w - 0.01, s - 0.01, o + 0.01, n + 0.01)
    fein = [box(w, s, (w + o) / 2, n)]  # in der feinen Kachel nur die westliche Hälfte
    g = gebiete.zusammensetzen(grob, fein, [(x, y)])
    assert g.contains(Point((w + o) / 4 + w / 2, (s + n) / 2))
    assert not g.contains(Point(o - 1e-5, (s + n) / 2))
    assert g.contains(Point(o + 0.005, (s + n) / 2))
    assert gebiete.zusammensetzen(grob, [], []) is grob


class KartenClient(FakeClient):
    def __init__(self, karten, kacheln, **kw):
        super().__init__(**kw)
        self.karten, self.kacheln = karten, kacheln
        self.boxen = []

    def vnb_karte(self, i):
        self.anzahl += 1
        return self.karten.get(i)

    def vektorkachel(self, layer, b):
        self.anzahl += 1
        self.boxen.append(b)
        return self.kacheln.get(layer, mvt([]))


def test_crawl_gebiete(ablage):
    daten.schreibe(
        ablage.vnb,
        daten.VNB_FELDER,
        [
            {"vnb_id": "179", "name": "ESTW", "spannungsebenen": "Mittelspannung|Niederspannung"},
            {"vnb_id": "5", "name": "nur MS", "spannungsebenen": "Mittelspannung"},
            {"vnb_id": "6", "name": "ohne Karte", "spannungsebenen": "Niederspannung"},
        ],
    )
    client = KartenClient(
        karten={"179": {"layerUrl": "https://x?LAYERS=a&PROXY_PARAMS=L179", "bbox": [10.99, 49.58, 11.01, 49.60]}},
        kacheln={"L179": mvt([quadrat("179", 1000, 1000, 3000, 3000)])},
    )
    n, hinweise = gebiete.crawl_gebiete(client, ablage)
    assert n == 2 and any("6: kein Kartenlayer" in h for h in hinweise)
    assert gebiete.lies_gebiet(ablage, "179") is not None
    v = gebiete.lies_verzeichnis(ablage)
    assert v["179"]["zoom"] == "14" and int(v["179"]["kacheln_fein"]) > 0 and int(v["179"]["punkte"]) > 4
    assert gebiete.lies_gebiet(ablage, "6") is None
    # zweiter Lauf: alles frisch, keine Abfragen
    vorher = client.anzahl
    assert gebiete.crawl_gebiete(client, ablage)[0] == 0
    assert client.anzahl == vorher
    # Zeitbudget 0: bricht sauber ab
    assert gebiete.crawl_gebiete(client, ablage, nur=["179"], max_minuten=-1)[0] == 0


def test_stufe_b_mit_sicherheitsabstand(ablage):
    w, s, o, n = geohash.bbox("u0zf4")
    mitte = (w + o) / 2
    daten.schreibe(
        ablage.plz,
        daten.PLZ_FELDER,
        [{"plz": "11111", "bbox_w": w + 0.001, "bbox_s": s + 0.001, "bbox_o": o - 0.001, "bbox_n": n - 0.001}],
    )
    daten.schreibe_paare(ablage.plz_vnb, {"11111": {"1", "2", "3"}})
    for vid, g in (
        ("1", box(w - 1, s - 1, mitte, n + 1)),
        ("2", box(mitte, s - 1, o + 1, n + 1)),
        ("9", box(w, s, o, n)),
    ):
        gebiete.schreibe_gebiet(ablage, vid, vid, g)
    anzahl, hinweise = gebiete.stufe_b_aus_gebieten(ablage)
    assert anzahl == 1
    assert any("kein Netzgebiet für 3" in h for h in hinweise)
    assert any("nicht in Stufe A" in h for h in hinweise)
    g = geo.zusammenfuehren(ablage)
    assert geo.suche(g, (s + n) / 2, w + 0.001) == ["1", "3"]
    assert geo.suche(g, (s + n) / 2, o - 0.001) == ["2", "3"]
    # die Zelle an der Grenze bekommt wegen des Sicherheitsabstands beide
    kind = geohash.encode((s + n) / 2, mitte - 1e-6, 6)
    assert set(g[kind][0]) >= {"1", "2"}


def test_ungueltige_polygone_werden_repariert(ablage):
    p = gebiete.pfad(ablage, "7")
    p.parent.mkdir(parents=True)
    acht = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    p.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": acht}))
    g = gebiete.alle_gebiete(ablage)["7"]
    assert g.is_valid and g.area > 0
