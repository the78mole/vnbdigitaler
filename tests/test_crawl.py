import json

from conftest import FakeClient

from vnbdigitaler import crawl, daten


def test_parse_geonames():
    text = (
        "DE\t91058\tErlangen\tBayern\nDE\t01001\tDresden\tSachsen\nDE\t1234\tkurz\tx\nDE\t91058\tTennenlohe\tBayern\n"
    )
    assert crawl.parse_geonames(text) == ["01001", "91058"]


def test_plz_crawl_und_wiederaufnahme(ablage):
    client = FakeClient(
        plz={
            "91058": ("Erlangen", [10.97, 49.53, 11.04, 49.59], {"179"}),
            "94469": ("Deggendorf", [12.87, 48.79, 13.07, 48.91], {"1068", "135"}),
        },
        fehler={"80331"},
    )
    b = crawl.crawl_plz(client, ablage, ["91058", "94469", "80331", "01001"], zwischenstand=1)
    assert daten.lies_paare(ablage.plz_vnb) == {"91058": {"179"}, "94469": {"135", "1068"}}
    zeilen = {r["plz"]: r for r in daten.lies(ablage.plz)}
    assert zeilen["91058"]["bbox_w"] == "10.97000" and zeilen["01001"]["bbox_w"] == ""
    assert zeilen["80331"].get("abgerufen_am", "") == ""  # Fehler: bleibt offen
    assert b.fehler and "80331" in b.fehler[0]
    neu, weg, geaendert = b.unterschiede("plz")
    assert neu == ["91058", "94469"] and not weg and not geaendert
    # Paare sortiert numerisch
    assert [r["vnb_id"] for r in daten.lies(ablage.plz_vnb) if r["plz"] == "94469"] == ["135", "1068"]

    # zweiter Lauf: nur die fehlgeschlagene PLZ wird neu abgefragt
    client2 = FakeClient(plz={"80331": ("München", [11.56, 48.13, 11.58, 48.14], {"7248"})})
    b2 = crawl.crawl_plz(client2, ablage, ["91058", "94469", "80331", "01001"])
    assert client2.abgefragt == ["80331"]
    assert b2.unterschiede("plz") == (["80331"], [], [])
    assert "80331" in b2.markdown()


def test_plz_wegfall_wird_gemeldet(ablage):
    crawl.crawl_plz(FakeClient(plz={"91058": ("Erlangen", None, {"179"})}), ablage, ["91058"])
    b = crawl.crawl_plz(FakeClient(), ablage, ["91058"], nur=True)
    assert b.unterschiede("plz") == ([], ["91058"], [])


def _v(i, name):
    return {
        "_id": i,
        "name": name,
        "types": ["Niederspannung", "Mittelspannung"],
        "website": "https://x",
        "postcode": "1",
    }


def test_vnb_scan(ablage):
    daten.schreibe_paare(ablage.plz_vnb, {"91058": {"179", "99999"}})
    client = FakeClient(vnb={"2": _v("2", "A"), "3": _v("3", "B"), "99999": _v("99999", "Z"), "179": _v("179", "ESTW")})
    b = crawl.crawl_vnb(client, ablage, bis=5, zwischenstand=2)
    ids = [r["vnb_id"] for r in daten.lies(ablage.vnb)]
    assert ids == ["2", "3", "179", "99999"]  # 179 und 99999 kommen über plz_vnb.csv dazu
    assert daten.lies(ablage.vnb)[0]["spannungsebenen"] == "Mittelspannung|Niederspannung"
    assert json.loads((ablage.cache / "vnb_scan.json").read_text())["geprueft"] == 5
    assert b.unterschiede("vnb")[0] == ["2", "3", "179", "99999"]
    # 179 fehlt: --fehlende holt nur diese
    daten.schreibe(ablage.vnb, daten.VNB_FELDER, [r for r in daten.lies(ablage.vnb) if r["vnb_id"] != "179"])
    client.anzahl = 0
    b2 = crawl.crawl_vnb(client, ablage, bis=5, nur_fehlende=True)
    assert client.anzahl == 1
    assert "179" in {r["vnb_id"] for r in daten.lies(ablage.vnb)}
    assert b2.unterschiede("vnb")[0] == ["179"]


def test_vnb_wegfall(ablage):
    daten.schreibe(ablage.vnb, daten.VNB_FELDER, [{"vnb_id": "2", "name": "alt"}, {"vnb_id": "4", "name": "benutzt"}])
    daten.schreibe_paare(ablage.plz_vnb, {"91058": {"4"}})
    b = crawl.crawl_vnb(FakeClient(), ablage, bis=5, alter_tage=0)
    assert [r["vnb_id"] for r in daten.lies(ablage.vnb)] == ["4"]
    assert b.unterschiede("vnb")[1] == ["2"]
    assert any("4" in h for h in b.hinweise)


def test_plz_nicht_mehr_in_geonames_faellt_weg(ablage):
    crawl.crawl_plz(
        FakeClient(plz={"11111": ("A", None, {"1"}), "22222": ("B", None, {"2"})}), ablage, ["11111", "22222"]
    )
    b = crawl.crawl_plz(FakeClient(), ablage, ["22222"])
    assert [r["plz"] for r in daten.lies(ablage.plz)] == ["22222"]
    assert b.unterschiede("plz")[1] == ["11111"]


def test_vnb_links_und_kontakt():
    v = {
        "_id": "7248",
        "name": " SWM ",
        "types": ["Niederspannung"],
        "address": "Emmy-Noether-Straße 2",
        "phone": "0800",
        "contact": "a@b.de",
        "publicRequired": True,
        "services": [
            {"type": {"type": "nap"}, "activated": True, "options": {}},
            {"type": {"type": "link"}, "activated": True, "options": {"link": "https://n", "linkTab": "https://tab "}},
        ],
    }
    z = crawl._vnb_zeile(v, "2026-11-29")
    assert z["name"] == "SWM" and z["netzanschluss_url"] == "https://n" and z["tab_url"] == "https://tab"
    assert z["veroeffentlichungspflichtig"] == "ja" and z["email"] == "a@b.de"
    z2 = crawl._vnb_zeile(
        {"_id": 1, "services": [{"type": {"type": "link"}, "activated": False, "options": {"link": "x"}}]}, ""
    )
    assert z2["netzanschluss_url"] == "" and z2["veroeffentlichungspflichtig"] == ""


class ListenClient(FakeClient):
    def __init__(self, liste, **kw):
        super().__init__(**kw)
        self.liste = liste

    def alle_vnb(self):
        self.anzahl += 1
        return self.liste


def test_vnb_liste(ablage):
    daten.schreibe(ablage.vnb, daten.VNB_FELDER, [{"vnb_id": "4", "name": "weg"}, {"vnb_id": "5", "name": "benutzt"}])
    daten.schreibe_paare(ablage.plz_vnb, {"91058": {"5", "abcDEF"}})
    vnb = {"179": _v("179", "ESTW"), "abcDEF": _v("abcDEF", "Neu")}
    b = crawl.crawl_vnb_liste(ListenClient(["179", "abcDEF"], vnb=vnb), ablage, zwischenstand=1)
    assert [r["vnb_id"] for r in daten.lies(ablage.vnb)] == ["5", "179", "abcDEF"]
    assert any("5" in h for h in b.hinweise)
    # zweiter Lauf: alles frisch, nur die Liste wird abgefragt
    c = ListenClient(["179", "abcDEF"], vnb=vnb)
    crawl.crawl_vnb_liste(c, ablage)
    assert c.anzahl == 1  # nur die Liste
