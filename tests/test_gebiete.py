import json

import mapbox_vector_tile
import pytest
from conftest import FakeClient
from shapely.geometry import Point, box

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
    w, s, o, n = gebiete.kachel_bbox(x, y, 10)
    lon0, lat0 = gebiete.merc_zu_wgs(w, s)
    lon1, lat1 = gebiete.merc_zu_wgs(o, n)
    assert lon0 <= 11.0 <= lon1 and lat0 <= 49.59 <= lat1
    k = gebiete.kacheln_fuer([10.9, 49.5, 11.1, 49.7])
    assert (x, y) in k and len(k) >= 2


def test_stuecke_filtert_und_rechnet_um():
    x, y = gebiete.kachel_index(49.59, 11.0, 10)
    daten_ = mvt(
        [
            quadrat("179", 0, 0, 2048, 4096),  # westliche Hälfte
            quadrat("999", 0, 0, 4096, 4096),  # anderer VNB
            quadrat("179", 2048, 0, 4096, 4096, spannung="[Mittelspannung]"),  # nur MS
        ]
    )
    teile = gebiete.stuecke(daten_, x, y, 10, "179")
    assert len(teile) == 1
    bw, bs, bo, bn = gebiete.kachel_bbox(x, y, 10)
    lon_w, lat_s = gebiete.merc_zu_wgs(bw, bs)
    lon_o, lat_n = gebiete.merc_zu_wgs(bo, bn)
    minx, miny, maxx, maxy = teile[0].bounds
    assert minx == pytest.approx(lon_w, abs=1e-3) and maxx == pytest.approx((lon_w + lon_o) / 2, abs=2e-3)
    assert miny == pytest.approx(lat_s, abs=1e-3) and maxy == pytest.approx(lat_n, abs=1e-3)


class KartenClient(FakeClient):
    def __init__(self, karten, kacheln, **kw):
        super().__init__(**kw)
        self.karten, self.kacheln = karten, kacheln

    def vnb_karte(self, i):
        self.anzahl += 1
        return self.karten.get(i)

    def vektorkachel(self, layer, b):
        self.anzahl += 1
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
        kacheln={"L179": mvt([quadrat("179", 0, 0, 4096, 4096)])},
    )
    n, hinweise = gebiete.crawl_gebiete(client, ablage)
    assert n == 2 and any("6: kein Kartenlayer" in h for h in hinweise)
    g = gebiete.lies_gebiet(ablage, "179")
    assert g.contains(Point(11.0, 49.59))
    props = json.loads(gebiete.pfad(ablage, "179").read_text())["properties"]
    assert props["vnb_id"] == "179" and props["spannungsebene"] == "Niederspannung"
    assert gebiete.lies_gebiet(ablage, "6") is None
    # zweiter Lauf: alles frisch
    assert gebiete.crawl_gebiete(client, ablage)[0] == 0


def test_stufe_b_aus_gebieten(ablage):
    w, s, o, n = geohash.bbox("u0zf4")
    mitte = (w + o) / 2
    daten.schreibe(
        ablage.plz,
        daten.PLZ_FELDER,
        [{"plz": "11111", "bbox_w": w + 0.001, "bbox_s": s + 0.001, "bbox_o": o - 0.001, "bbox_n": n - 0.001}],
    )
    daten.schreibe_paare(ablage.plz_vnb, {"11111": {"1", "2", "3"}})
    for vid, geom in (
        ("1", box(w - 1, s - 1, mitte, n + 1)),
        ("2", box(mitte, s - 1, o + 1, n + 1)),
        ("9", box(w, s, o, n)),
    ):
        gebiete.schreibe_gebiet(ablage, vid, vid, geom, "2026-11-29", 1)
    anzahl, hinweise = gebiete.stufe_b_aus_gebieten(ablage)
    assert anzahl == 1
    assert any("kein Netzgebiet für 3" in h for h in hinweise)
    assert any("nicht in Stufe A" in h for h in hinweise)
    g = geo.zusammenfuehren(ablage)
    westen = geo.suche(g, (s + n) / 2, w + 0.001)
    osten = geo.suche(g, (s + n) / 2, o - 0.001)
    assert westen == ["1", "3"] and osten == ["2", "3"]  # 3 ohne Polygon bleibt vorsichtshalber dabei


def test_ungueltige_polygone_werden_repariert(ablage):
    # Schleife (Achterform) ist ungültig
    p = gebiete.pfad(ablage, "7")
    p.parent.mkdir(parents=True)
    acht = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    p.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": acht}))
    g = gebiete.alle_gebiete(ablage)["7"]
    assert g.is_valid and g.area > 0
