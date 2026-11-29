import json
import sqlite3

from vnbdigitaler import build, daten

MAX_KACHEL = 64 * 1024


def _fixture(ablage):
    daten.schreibe(
        ablage.vnb,
        daten.VNB_FELDER,
        [
            {"vnb_id": "135", "name": "Stadtwerke Deggendorf", "spannungsebenen": "Niederspannung"},
            {
                "vnb_id": "179",
                "name": "ESTW",
                "website": "https://www.estw.de",
                "tab_url": "https://netze.estw.de/tab",
                "veroeffentlichungspflichtig": "nein",
                "abgerufen_am": "2026-11-29",
            },
            {"vnb_id": "1068", "name": "Bayernwerk Netz GmbH"},
        ],
    )
    daten.schreibe(
        ablage.plz,
        daten.PLZ_FELDER,
        [
            {"plz": "01001", "abgerufen_am": "2026-11-28"},
            {
                "plz": "91058",
                "ort": "Erlangen",
                "bbox_w": "10.97",
                "bbox_s": "49.53",
                "bbox_o": "11.04",
                "bbox_n": "49.59",
                "abgerufen_am": "2026-11-29",
            },
            {
                "plz": "94469",
                "ort": "Deggendorf",
                "bbox_w": "12.87",
                "bbox_s": "48.79",
                "bbox_o": "13.07",
                "bbox_n": "48.91",
                "abgerufen_am": "2026-11-29",
            },
        ],
    )
    daten.schreibe_paare(ablage.plz_vnb, {"91058": {"179"}, "94469": {"1068", "135"}})
    from shapely.geometry import box

    from vnbdigitaler import gebiete

    gebiete.schreibe_gebiet(ablage, "179", "ESTW", box(10.9, 49.5, 11.1, 49.7), "2026-11-29", 4)
    gebiete.schreibe_gebiet(ablage, "135", "SW", None, "2026-11-29", 0)
    daten.schreibe_geo(
        ablage.geo, {"u0zpr": (["179"], "A"), "u2770": (["135", "1068"], "A"), "u2771a": (["1068"], "B")}
    )


def test_build_v1(ablage, tmp_path):
    _fixture(ablage)
    ziel = tmp_path / "out"
    k = build.baue(ablage, ziel)
    v1 = ziel / "v1"
    assert json.loads((v1 / "plz" / "94469.json").read_text()) == {
        "plz": "94469",
        "vnb_ids": ["135", "1068"],
        "stand": "2026-11-29",
    }
    assert json.loads((v1 / "plz" / "01001.json").read_text())["vnb_ids"] == []
    assert json.loads((v1 / "geo" / "u277.json").read_text()) == {"u2770": ["135", "1068"], "u2771a": ["1068"]}
    estw = json.loads((v1 / "vnb" / "179.json").read_text())
    assert estw["website"] == "https://www.estw.de" and estw["tab_url"] == "https://netze.estw.de/tab"
    assert estw["veroeffentlichungspflichtig"] is False and estw["netzanschluss_url"] is None
    assert estw["vnbdigital_url"] == "https://www.vnbdigital.de/vnb/179"
    assert json.loads((v1 / "vnb" / "135.json").read_text())["spannungsebenen"] == ["Niederspannung"]
    assert [v["vnb_id"] for v in json.loads((v1 / "vnb.json").read_text())] == ["135", "179", "1068"]
    meta = json.loads((v1 / "meta.json").read_text())
    assert meta["format"] == "v1" and meta["stand"] == "2026-11-29" and meta["lizenz"] == "CC BY 4.0"
    assert k["plz_mehrdeutig"] == 1 and k["geo_stufe_b"] == 1
    assert k["gebiete"] == 1
    assert json.loads((v1 / "gebiete.json").read_text()) == [
        {"vnb_id": "179", "name": "ESTW", "bbox": [10.9, 49.5, 11.1, 49.7], "geojson": "gebiet/179.geojson"}
    ]
    assert json.loads((v1 / "gebiet" / "179.geojson").read_text())["geometry"]["type"] == "Polygon"
    assert not (v1 / "gebiet" / "135.geojson").exists()

    con = sqlite3.connect(ziel / "vnbdigitaler.sqlite")
    assert con.execute("SELECT vnb_id FROM plz_vnb WHERE plz='94469' ORDER BY CAST(vnb_id AS INT)").fetchall() == [
        ("135",),
        ("1068",),
    ]
    assert con.execute("SELECT count(*) FROM geo_vnb").fetchone() == (4,)
    assert con.execute("SELECT name FROM plz_netzbetreiber WHERE plz='91058'").fetchone() == ("ESTW",)
    assert con.execute("SELECT tab_url FROM vnb WHERE vnb_id='179'").fetchone() == ("https://netze.estw.de/tab",)
    assert con.execute("SELECT wert FROM meta WHERE schluessel='format'").fetchone() == ("v1",)
    assert con.execute(
        "SELECT vnb_id FROM gebiet WHERE 11.0 BETWEEN bbox_w AND bbox_o AND 49.6 BETWEEN bbox_s AND bbox_n"
    ).fetchall() == [("179",)]
    con.close()

    # erneuter Build räumt alte Dateien weg
    (v1 / "plz" / "99999.json").write_text("{}")
    build.baue(ablage, ziel)
    assert not (v1 / "plz" / "99999.json").exists()


def test_build_echte_daten(tmp_path):
    ziel = tmp_path / "echt"
    k = build.baue(daten.Ablage.standard(), ziel)
    assert k["plz"] > 0 and k["vnb"] > 0
    assert k["groesste_kachel_bytes"] <= MAX_KACHEL
    for p in ("91058", "80331"):
        assert json.loads((ziel / "v1" / "plz" / f"{p}.json").read_text())["vnb_ids"]
