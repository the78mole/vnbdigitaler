"""Stufe B über Rasterkacheln der Netzgebiete statt über Punktabfragen.

vnbdigital liefert je Netzbetreiber einen Kartenlayer nur für die Niederspannung. Der Kachel-Cache
(GeoWebCache, EPSG:4326) hat auf Zoomstufe 12 Kacheln von 0,0439453125° × 0,0439453125°, also
genau eine Geohash-5-Zelle. In einer 256-px-Kachel ist jede der 32 Geohash-6-Unterzellen ein
Block von 64 × 32 px. Gefüllte Pixel (grau) liegen im Netzgebiet, außerhalb ist die Kachel
transparent, der Rand ist schwarz.

Für jede Geohash-5-Zelle mit mehreren Kandidaten aus Stufe A wird je Kandidat eine Kachel
geladen. Eine Unterzelle bekommt alle Kandidaten, deren Fläche mindestens MIN_PIXEL gefüllte
Pixel im Block hat. Das Ergebnis ist damit immer eine Teilmenge von Stufe A. Hat kein Kandidat
Fläche im Block, bleibt Stufe A stehen.
"""

import csv
import io
import sys
import time
from collections.abc import Callable

from PIL import Image

from . import daten, geohash
from .crawl import _fortschritt, heute

PIXEL = 256
MIN_PIXEL = 4  # gegen Kantenglättung an der Zellgrenze


def ist_flaeche(r: int, g: int, b: int, a: int) -> bool:
    """Füllfarbe des Netzgebiets: deckend genug und nicht der schwarze Rand."""
    return a >= 128 and max(r, g, b) > 60


def abdeckung(png: bytes, gh5: str, min_pixel: int = MIN_PIXEL) -> set[str]:
    """Geohash-6-Unterzellen von gh5, in denen die Kachel Netzgebiet zeigt."""
    bild = Image.open(io.BytesIO(png)).convert("RGBA")
    if bild.size != (PIXEL, PIXEL):
        bild = bild.resize((PIXEL, PIXEL), Image.Resampling.NEAREST)
    px = bild.load()
    w, s, o, n = geohash.bbox(gh5)
    sx, sy = (o - w) / PIXEL, (n - s) / PIXEL
    treffer = set()
    for kind in geohash.kinder(gh5):
        kw, ks, ko, kn = geohash.bbox(kind)
        x0, x1 = round((kw - w) / sx), round((ko - w) / sx)
        y0, y1 = round((n - kn) / sy), round((n - ks) / sy)  # Bildzeile 0 ist Norden
        zaehler = 0
        for y in range(y0, y1):
            for x in range(x0, x1):
                if ist_flaeche(*px[x, y]):
                    zaehler += 1
                    if zaehler >= min_pixel:
                        break
            if zaehler >= min_pixel:
                treffer.add(kind)
                break
    return treffer


def lies_layer(ablage: daten.Ablage) -> dict[str, str]:
    return {r["vnb_id"]: r["layer"] for r in daten.lies(ablage.layer)}


def schreibe_layer(ablage: daten.Ablage, layer: dict[str, str]) -> None:
    daten.schreibe(ablage.layer, ["vnb_id", "layer"], ({"vnb_id": k, "layer": layer[k]} for k in daten.sortiert(layer)))


def layer_holen(client, ablage: daten.Ablage, benoetigt: set[str]) -> dict[str, str]:
    """Holt fehlende Layer-Kennungen über PLZ-Abfragen (eine PLZ deckt oft mehrere VNB ab)."""
    layer = lies_layer(ablage)
    fehlend = benoetigt - set(layer)
    paare = daten.lies_paare(ablage.plz_vnb)
    print(f"{len(fehlend)} Layer fehlen", file=sys.stderr, flush=True)
    while fehlend:
        # PLZ, die die meisten fehlenden VNB enthält
        plz, ids = max(paare.items(), key=lambda kv: (len(kv[1] & fehlend), kv[0]), default=(None, set()))
        if not plz or not ids & fehlend:
            break
        client.layer.clear()
        try:
            client.plz(plz)
        except (ConnectionError, RuntimeError) as e:
            print(f"{plz}: {e}", file=sys.stderr)
        layer.update(client.layer)
        neu = fehlend & set(client.layer)
        fehlend -= ids  # auch ohne Layer nicht endlos wiederholen
        paare.pop(plz)
        if not neu:
            print(f"PLZ {plz}: kein Layer für {daten.text(ids)}", file=sys.stderr)
    schreibe_layer(ablage, layer)
    return layer


class Kachelcache:
    """Ergebnis je (Geohash-5, vnb_id) in data/cache/kacheln.csv, damit ein Abbruch nichts kostet."""

    def __init__(self, ablage: daten.Ablage) -> None:
        self.pfad = ablage.cache / "kacheln.csv"
        self.werte: dict[tuple[str, str], frozenset[str]] = {}
        if self.pfad.exists():
            with self.pfad.open(encoding="utf-8") as f:
                for gh5, vid, kinder in csv.reader(f):
                    self.werte[(gh5, vid)] = frozenset(gh5 + c for c in kinder)
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        self._datei = self.pfad.open("a", encoding="utf-8", newline="")
        self._w = csv.writer(self._datei, lineterminator="\n")

    def hole(self, client, gh5: str, vid: str, layer: str) -> frozenset[str]:
        k = (gh5, vid)
        if k not in self.werte:
            self.werte[k] = frozenset(abdeckung(client.kachel(layer, geohash.bbox(gh5)), gh5))
            self._w.writerow([gh5, vid, "".join(sorted(c[-1] for c in self.werte[k]))])
        return self.werte[k]

    def flush(self) -> None:
        self._datei.flush()

    def close(self) -> None:
        self._datei.close()


def crawl_raster(
    client,
    ablage: daten.Ablage,
    max_zellen: int | None = None,
    zwischenstand: int = 50,
    nach_zwischenstand: Callable[[], None] | None = None,
) -> tuple[int, list[str]]:
    """Stufe B über Kacheln. Schreibt dieselbe data/geo_b.csv wie die Punktmethode."""
    from .geo import stufe_a  # vermeidet Importzyklus

    a = stufe_a(ablage)
    fertig = {r["geohash"]: r for r in daten.lies(ablage.geo_b)}
    hinweise: list[str] = []

    def aktuell(gh5: str) -> bool:
        return all((k := fertig.get(kind)) and k.get("a_ids") == daten.text(a[gh5]) for kind in geohash.kinder(gh5))

    offen = sorted(g for g, ids in a.items() if len(ids) > 1 and not aktuell(g))
    if max_zellen is not None:
        offen = offen[:max_zellen]
    benoetigt = {v for g in offen for v in a[g]}
    layer = layer_holen(client, ablage, benoetigt)
    ohne = daten.sortiert(benoetigt - set(layer))
    if ohne:
        hinweise.append(f"kein Niederspannungs-Layer für {', '.join(ohne)}; diese bleiben in Stufe A Kandidat")
    print(f"{len(offen)} Zellen offen, etwa {sum(len(a[g]) for g in offen)} Kacheln", file=sys.stderr, flush=True)

    felder = [*daten.GEO_B_FELDER, "a_ids"]

    def speichern() -> None:
        daten.schreibe(ablage.geo_b, felder, (fertig[k] for k in sorted(fertig)))

    stand = heute()
    cache = Kachelcache(ablage)
    t0 = time.time()
    try:
        for n, gh5 in enumerate(offen, 1):
            flaechen: dict[str, frozenset[str]] = {}
            unvollstaendig = False
            for vid in daten.sortiert(a[gh5]):
                if vid not in layer:
                    unvollstaendig = True
                    continue
                try:
                    flaechen[vid] = cache.hole(client, gh5, vid, layer[vid])
                except (ConnectionError, RuntimeError, OSError) as e:
                    hinweise.append(f"{gh5}/{vid}: {e}")
                    unvollstaendig = True
            for kind in geohash.kinder(gh5):
                ids = {vid for vid, kinder in flaechen.items() if kind in kinder}
                if unvollstaendig and ids:
                    # ein Kandidat ohne Kachel könnte hier auch liegen: konservativ hinzunehmen
                    ids |= set(a[gh5]) - set(flaechen)
                fertig[kind] = {
                    "geohash": kind,
                    "vnb_ids": daten.text(ids),
                    "punkte": len(flaechen),
                    "treffer": len(ids),
                    "abgerufen_am": stand,
                    "a_ids": daten.text(a[gh5]),
                }
            if n % zwischenstand == 0:
                cache.flush()
                speichern()
                _fortschritt(n, len(offen), t0, "Zellen (Stufe B, Kacheln)")
                if nach_zwischenstand:
                    nach_zwischenstand()
    finally:
        cache.close()
        speichern()
    return len(offen), hinweise
