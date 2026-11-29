import pytest

from vnbdigitaler import daten


class FakeClient:
    """Ersetzt Gedrosselt: feste Antworten, zählt Abfragen, kein Netz."""

    def __init__(self, plz=None, vnb=None, punkt=None, fehler=()):
        self.plz_daten = plz or {}
        self.vnb_daten = vnb or {}
        self.punkt_fn = punkt or (lambda lat, lon: set())
        self.fehler = set(fehler)
        self.anzahl = 0
        self.abgefragt = []

    def plz(self, p):
        self.anzahl += 1
        self.abgefragt.append(p)
        if p in self.fehler:
            raise ConnectionError("weg")
        return self.plz_daten.get(p, (None, None, set()))

    def vnb(self, i):
        self.anzahl += 1
        if i in self.fehler:
            raise ConnectionError("weg")
        return self.vnb_daten.get(i)

    def punkt(self, lat, lon):
        self.anzahl += 1
        return set(self.punkt_fn(lat, lon))


@pytest.fixture
def ablage(tmp_path):
    return daten.Ablage(tmp_path / "data")


@pytest.fixture
def echte_ablage():
    return daten.Ablage.standard()
