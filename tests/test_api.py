import pytest
import requests

from vnbdigitaler import api


class Antwort:
    def __init__(self, status=200, daten=None):
        self.status_code = status
        self._daten = daten

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._daten


class Sitzung:
    def __init__(self, antworten):
        self.antworten = list(antworten)
        self.payloads = []
        self.headers = {}

    def post(self, url, json, timeout):
        self.payloads.append(json)
        a = self.antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda s: None)
    c = api.Gedrosselt(abstand=0.5, versuche=3)
    return c


def test_user_agent_und_abstand():
    c = api.Gedrosselt()
    assert c._sitzung.headers["User-Agent"].startswith("vnbdigitaler/")
    assert "github.com/the78mole/vnbdigitaler" in api.USER_AGENT
    with pytest.raises(ValueError):
        api.Gedrosselt(abstand=0.1)


def test_wiederholung_und_fehler(client):
    client._sitzung = Sitzung([Antwort(503), requests.ConnectionError("x"), Antwort(200, {"data": {"a": 1}})])
    assert client._execute("q") == {"a": 1}
    assert client.anzahl == 3
    client._sitzung = Sitzung([Antwort(429)] * 3)
    with pytest.raises(ConnectionError):
        client._execute("q")
    client._sitzung = Sitzung([Antwort(200, {"errors": [{"message": "kaputt"}]})])
    with pytest.raises(RuntimeError, match="kaputt"):
        client._execute("q")


def test_helfer(client):
    client._sitzung = Sitzung(
        [
            Antwort(
                200,
                {
                    "data": {
                        "vnb_search": [
                            {"_id": "p1", "title": "94469", "subtitle": "Deggendorf", "type": "POSTCODE"},
                            {"_id": "p2", "title": "94469", "subtitle": "Deggendorf", "type": "POSTCODE"},
                            {"_id": "l1", "title": "94469 Deggendorf", "type": "LOCATION"},
                        ]
                    }
                },
            ),
            Antwort(200, {"data": {"vnb_postcode": {"bbox": [12.9, 48.8, 13.0, 48.9], "vnbs": [{"_id": "1068"}]}}}),
            Antwort(200, {"data": {"vnb_postcode": {"bbox": [12.8, 48.85, 13.1, 48.95], "vnbs": [{"_id": 135}]}}}),
            Antwort(200, {"data": {"vnb_coordinates": {"vnbs": [{"_id": "1068"}]}}}),
            Antwort(200, {"errors": [{"message": "not found"}]}),
            Antwort(200, {"data": {"vnb_vnb": {"_id": "179", "name": "ESTW"}}}),
        ]
    )
    ort, box, ids = client.plz("94469")
    assert ort == "Deggendorf" and ids == {"1068", "135"}
    assert box == [12.8, 48.8, 13.1, 48.95]
    assert client.punkt(49.2, 11.6) == {"1068"}
    assert client._sitzung.payloads[3]["variables"]["coordinates"] == "49.200000,11.600000"
    assert client._sitzung.payloads[3]["variables"]["filter"]["voltageTypes"] == ["Niederspannung"]
    assert client.vnb("2") is None
    assert client.vnb("179")["name"] == "ESTW"


class BinAntwort(Antwort):
    def __init__(self, status=200, inhalt=b"", typ="application/vnd.mapbox-vector-tile"):
        super().__init__(status)
        self.content = inhalt
        self.headers = {"Content-Type": typ}


class GetSitzung(Sitzung):
    def get(self, url, params, timeout):
        self.payloads.append(params)
        a = self.antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_vektorkachel_und_karte(client):
    client._sitzung = GetSitzung(
        [
            BinAntwort(503),
            BinAntwort(200, b"MVT"),
            BinAntwort(200, b"<html>", typ="text/html"),
        ]
    )
    assert client.vektorkachel("PP", (1.0, 2.0, 3.0, 4.0)) == b"MVT"
    p = client._sitzung.payloads[-1]
    assert p["SRS"] == "EPSG:900913" and p["PROXY_PARAMS"] == "PP" and p["BBOX"] == "1.0,2.0,3.0,4.0"
    with pytest.raises(RuntimeError):
        client.vektorkachel("PP", (1.0, 2.0, 3.0, 4.0))
    client._sitzung = GetSitzung([requests.ConnectionError("x")] * 3)
    with pytest.raises(ConnectionError):
        client.kachel("PP", (0, 0, 1, 1))
    client._sitzung = Sitzung(
        [
            Antwort(200, {"data": {"vnb_vnb": {"_id": "179", "layerUrl": "u?PROXY_PARAMS=x", "bbox": [1, 2, 3, 4]}}}),
            Antwort(200, {"errors": [{"message": "nein"}]}),
            Antwort(200, {"data": {"vnb_vnbs": [{"_id": "1"}, {"_id": "abc"}]}}),
        ]
    )
    assert client.vnb_karte("179")["bbox"] == [1, 2, 3, 4]
    assert client.vnb_karte("0") is None
    assert client.alle_vnb() == ["1", "abc"]
