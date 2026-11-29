"""GPS-Index in zwei Stufen.

Stufe A: Für jede Geohash-5-Zelle die Vereinigung der vnb_id aller PLZ, deren bbox die Zelle
schneidet. Weil jede PLZ-Fläche in ihrer bbox liegt, ist das eine sichere Obermenge.

Stufe B (siehe gebiete.py): Nur Zellen mit mehreren Kandidaten werden verfeinert, indem ihre
Geohash-6-Unterzellen mit den Netzgebiet-Polygonen geschnitten werden. Das Ergebnis wird nur
übernommen, wenn es eine Teilmenge von Stufe A ist. Ohne Treffer bleibt Stufe A stehen.

Abfrage eines Punktes: Geohash-6 bilden, nachsehen, sonst Geohash-5.
"""

from . import daten, geohash
from .bericht import Bericht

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


def verfeinern(ids_a: set[str], ergebnisse: list[frozenset[str]]) -> tuple[list[str], str]:
    """Regel für eine Geohash-6-Zelle: (Liste, Stufe)."""
    treffer = [e for e in ergebnisse if e]
    if not treffer:
        return daten.sortiert(ids_a), "A"
    vereinigung = set().union(*treffer)
    if vereinigung <= ids_a:
        return daten.sortiert(vereinigung), "B"
    return daten.sortiert(ids_a), "A"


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
