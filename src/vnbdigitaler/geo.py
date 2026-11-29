"""GPS-Index in zwei Stufen.

Stufe A: Für jede Geohash-5-Zelle die Vereinigung der vnb_id aller PLZ, deren bbox die Zelle
schneidet. Weil jede PLZ-Fläche in ihrer bbox liegt, ist das eine sichere Obermenge.

Stufe B: Nur Zellen mit mehreren Kandidaten werden verfeinert. Für jede Geohash-6-Unterzelle
werden Mitte und Ecken abgefragt. Das Ergebnis (Vereinigung der Punkte mit Treffer) wird nur
übernommen, wenn es eine Teilmenge von Stufe A ist. Ohne Treffer bleibt Stufe A stehen.

Abfrage eines Punktes: Geohash-6 bilden, nachsehen, sonst Geohash-5.
"""

import csv
import sys
import time
from collections.abc import Callable

from . import daten, geohash
from .bericht import Bericht
from .crawl import _fortschritt, heute

# Deutschland mit etwas Rand (Zellen an der Grenze ragen hinaus)
DE_BBOX = (5.7, 47.1, 15.2, 55.2)


def in_deutschland(gh: str) -> bool:
    lat, lon = geohash.mitte(gh)
    w, s, o, n = DE_BBOX
    return w <= lon <= o and s <= lat <= n


def stufe_a(ablage: daten.Ablage) -> dict[str, set[str]]:
    """Geohash-5 → Vereinigung der vnb_id aller PLZ, deren bbox die Zelle schneidet."""
    paare = daten.lies_paare(ablage.plz_vnb)
    zellen: dict[str, set[str]] = {}
    for r in daten.lies(ablage.plz):
        ids = paare.get(r["plz"])
        if not ids or not r.get("bbox_w"):
            continue
        w, s, o, n = (float(r[k]) for k in ("bbox_w", "bbox_s", "bbox_o", "bbox_n"))
        for gh in geohash.zellen_in_bbox(w, s, o, n, 5):
            zellen.setdefault(gh, set()).update(ids)
    return zellen


def punkte(gh6: str) -> list[tuple[float, float]]:
    """Mitte und vier Ecken einer Zelle, gerundet (gemeinsame Ecken werden so nur einmal abgefragt)."""
    w, s, o, n = geohash.bbox(gh6)
    roh = [((s + n) / 2, (w + o) / 2), (s, w), (s, o), (n, w), (n, o)]
    return [(round(lat, 6), round(lon, 6)) for lat, lon in roh]


class Punktcache:
    """Ergebnisse von Punktabfragen in data/cache/punkte.csv (nicht eingecheckt)."""

    def __init__(self, ablage: daten.Ablage) -> None:
        self.pfad = ablage.cache / "punkte.csv"
        self.werte: dict[tuple[float, float], frozenset[str]] = {}
        if self.pfad.exists():
            with self.pfad.open(encoding="utf-8") as f:
                for lat, lon, ids in csv.reader(f):
                    self.werte[(float(lat), float(lon))] = frozenset(daten.liste(ids))
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        self._datei = self.pfad.open("a", encoding="utf-8", newline="")
        self._w = csv.writer(self._datei, lineterminator="\n")

    def hole(self, client, lat: float, lon: float) -> frozenset[str]:
        k = (lat, lon)
        if k not in self.werte:
            self.werte[k] = frozenset(client.punkt(lat, lon))
            self._w.writerow([f"{lat:.6f}", f"{lon:.6f}", daten.text(self.werte[k])])
        return self.werte[k]

    def flush(self) -> None:
        self._datei.flush()

    def close(self) -> None:
        self._datei.close()


def verfeinern(ids_a: set[str], ergebnisse: list[frozenset[str]]) -> tuple[list[str], str]:
    """Regel für eine Geohash-6-Zelle: (Liste, Stufe)."""
    treffer = [e for e in ergebnisse if e]
    if not treffer:
        return daten.sortiert(ids_a), "A"
    vereinigung = set().union(*treffer)
    if vereinigung <= ids_a:
        return daten.sortiert(vereinigung), "B"
    return daten.sortiert(ids_a), "A"


def crawl_b(
    client,
    ablage: daten.Ablage,
    max_zellen: int | None = None,
    zwischenstand: int = 20,
    nach_zwischenstand: Callable[[], None] | None = None,
) -> tuple[int, list[str]]:
    """Stufe B für alle Geohash-5-Zellen mit mehreren Kandidaten, die noch nicht verfeinert sind.

    Fertige Geohash-6-Zellen stehen in data/geo_b.csv. Eine Zelle wird neu verfeinert, wenn sich
    ihre Kandidaten aus Stufe A geändert haben. Gibt (verfeinerte Zellen, Hinweise) zurück.
    """
    a = stufe_a(ablage)
    fertig = {r["geohash"]: r for r in daten.lies(ablage.geo_b)}
    stand = heute()
    hinweise: list[str] = []

    def aktuell(gh5: str) -> bool:
        kinder = [fertig.get(k) for k in geohash.kinder(gh5)]
        return all(k and k.get("a_ids", daten.text(a[gh5])) == daten.text(a[gh5]) for k in kinder)

    offen = sorted(g for g, ids in a.items() if len(ids) > 1 and not aktuell(g))
    if max_zellen is not None:
        offen = offen[:max_zellen]
    print(
        f"{sum(len(v) > 1 for v in a.values())} Zellen mit mehreren Kandidaten, {len(offen)} offen",
        file=sys.stderr,
        flush=True,
    )

    felder = [*daten.GEO_B_FELDER, "a_ids"]

    def speichern() -> None:
        daten.schreibe(ablage.geo_b, felder, (fertig[k] for k in sorted(fertig)))

    cache = Punktcache(ablage)
    t0 = time.time()
    try:
        for n, gh5 in enumerate(offen, 1):
            for gh6 in geohash.kinder(gh5):
                try:
                    erg = [cache.hole(client, lat, lon) for lat, lon in punkte(gh6)]
                except (ConnectionError, RuntimeError) as e:
                    hinweise.append(f"{gh6}: {e}")
                    continue
                treffer = [e for e in erg if e]
                vereinigung = set().union(*treffer) if treffer else set()
                if vereinigung and not vereinigung <= a[gh5]:
                    hinweise.append(
                        f"{gh6}: Punktabfrage {daten.text(vereinigung)} nicht in Stufe A "
                        f"{daten.text(a[gh5])}, Stufe A bleibt"
                    )
                fertig[gh6] = {
                    "geohash": gh6,
                    "vnb_ids": daten.text(vereinigung),
                    "punkte": len(erg),
                    "treffer": len(treffer),
                    "abgerufen_am": stand,
                    "a_ids": daten.text(a[gh5]),
                }
            if n % zwischenstand == 0:
                cache.flush()
                speichern()
                _fortschritt(n, len(offen), t0, "Zellen (Stufe B)")
                if nach_zwischenstand:
                    nach_zwischenstand()
    finally:
        cache.close()
        speichern()
    return len(offen), hinweise


def zusammenfuehren(ablage: daten.Ablage) -> dict[str, tuple[list[str], str]]:
    """geo_vnb.csv aus Stufe A und den Ergebnissen der Stufe B.

    Eine Geohash-5-Zelle wird nur dann in Geohash-6 aufgeteilt, wenn alle 32 Unterzellen aus
    Stufe B vorliegen und nicht alle dasselbe Ergebnis haben. Sonst bleibt eine Zeile für die
    Geohash-5-Zelle stehen.
    """
    a = stufe_a(ablage)
    b = {r["geohash"]: r for r in daten.lies(ablage.geo_b)}
    geo: dict[str, tuple[list[str], str]] = {}
    for gh5, ids_a in a.items():
        kinder = geohash.kinder(gh5)
        if len(ids_a) == 1 or not all(k in b and b[k].get("a_ids") == daten.text(ids_a) for k in kinder):
            geo[gh5] = (daten.sortiert(ids_a), "A")
            continue
        werte = {}
        for k in kinder:
            erg = frozenset(daten.liste(b[k]["vnb_ids"]))
            werte[k] = verfeinern(ids_a, [erg])
        if len({tuple(v[0]) for v in werte.values()}) == 1:
            ids, _ = next(iter(werte.values()))
            stufe = "B" if any(st == "B" for _, st in werte.values()) else "A"
            geo[gh5] = (ids, stufe)
        else:
            geo.update(werte)
    return geo


def baue_geo(ablage: daten.Ablage) -> Bericht:
    bericht = Bericht.vorher(ablage)
    daten.schreibe_geo(ablage.geo, zusammenfuehren(ablage))
    bericht.nachher(ablage)
    return bericht


def suche(geo: dict[str, tuple[list[str], str]], lat: float, lon: float) -> list[str]:
    g6 = geohash.encode(lat, lon, 6)
    for k in (g6, g6[:5]):
        if k in geo:
            return geo[k][0]
    return []
