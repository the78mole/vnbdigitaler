"""Netzgebiete als Polygone aus den Vektorkacheln von vnbdigital und GPS-Index daraus.

Die Karte von vnbdigital lädt den Layer `VNBGeoFeatures` auch als Mapbox Vector Tile
(WMS-C über GeoWebCache, EPSG:900913). Jedes Feature trägt `properties.vnbId` und
`properties.voltageTypes`. Je VNB werden die Kacheln über seine bbox geladen (Zoomstufe 10,
4096 Einheiten je Kachel, also etwa 6–10 m), die Stücke der Niederspannungs-Features
zusammengesetzt und als GeoJSON in data/gebiete/<vnb_id>.geojson abgelegt.

Daraus entsteht Stufe B des GPS-Index ohne weitere Abfragen: Für jede Geohash-5-Zelle mit
mehreren Kandidaten aus Stufe A werden die Geohash-6-Unterzellen mit den Polygonen geschnitten.
Die Ergebnisse landen in data/geo_b.csv; geo.zusammenfuehren wendet die Teilmengen-Regel an.
"""

import json
import math
import sys
import time
from collections.abc import Callable

import mapbox_vector_tile
from shapely import STRtree, clip_by_rect, make_valid
from shapely.geometry import box as rechteck
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from . import daten, geohash
from .crawl import _fortschritt, grenze, heute

ZOOM = 10
EXTENT = 4096
R = 6378137.0
WELT = 2 * math.pi * R
VEREINFACHUNG = 0.00005  # Grad, etwa 4–5 m
NACHKOMMA = 5  # etwa 1 m
SPANNUNG = "Niederspannung"
MIN_FLAECHE = 0.02  # Anteil einer Geohash-6-Zelle, ab dem ein Netzgebiet zählt (gegen Randrauschen)


# --- Kachelgeometrie (Web-Mercator, XYZ) -----------------------------------------------------


def kachel_index(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 2**z
    lat = max(min(lat, 85.0511), -85.0511)
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def kachel_bbox(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    """(west, süd, ost, nord) in Metern (EPSG:900913)."""
    s = WELT / 2**z
    w = -WELT / 2 + x * s
    n = WELT / 2 - y * s
    return w, n - s, w + s, n


def kacheln_fuer(bbox: list[float], z: int = ZOOM) -> list[tuple[int, int]]:
    w, s, o, n = bbox
    x0, y0 = kachel_index(n, w, z)
    x1, y1 = kachel_index(s, o, z)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def merc_zu_wgs(mx: float, my: float) -> tuple[float, float]:
    lon = mx / R * 180.0 / math.pi
    lat = math.degrees(2 * math.atan(math.exp(my / R)) - math.pi / 2)
    return lon, lat


def _umrechnen(coords, w: float, s: float, o: float, n: float, extent: int):
    if isinstance(coords[0], (int, float)):
        x, y = coords
        return merc_zu_wgs(w + x / extent * (o - w), s + y / extent * (n - s))
    return [_umrechnen(c, w, s, o, n, extent) for c in coords]


def stuecke(mvt: bytes, x: int, y: int, z: int, vnb_id: str) -> list:
    """Polygone der Niederspannungs-Features dieses VNB in einer Kachel, in WGS84."""
    w, s, o, n = kachel_bbox(x, y, z)
    ergebnis = []
    for layer in mapbox_vector_tile.decode(mvt).values():
        extent = layer.get("extent", EXTENT)
        for f in layer["features"]:
            p = f.get("properties") or {}
            if str(p.get("properties.vnbId", vnb_id)) != vnb_id:
                continue
            if SPANNUNG not in str(p.get("properties.voltageTypes", SPANNUNG)):
                continue
            g = f["geometry"]
            if g["type"] not in ("Polygon", "MultiPolygon"):
                continue
            geo = shape({"type": g["type"], "coordinates": _umrechnen(g["coordinates"], w, s, o, n, extent)})
            if not geo.is_valid:
                geo = geo.buffer(0)
            if not geo.is_empty:
                ergebnis.append(geo)
    return ergebnis


# --- Abruf -----------------------------------------------------------------------------------


def _layer_und_bbox(client, vnb_id: str) -> tuple[str, list[float]] | None:
    v = client.vnb_karte(vnb_id)
    if not v or "PROXY_PARAMS=" not in (v.get("layerUrl") or "") or not v.get("bbox"):
        return None
    return v["layerUrl"].split("PROXY_PARAMS=", 1)[1].split("&")[0], [float(b) for b in v["bbox"]]


def pfad(ablage: daten.Ablage, vnb_id: str):
    return ablage.wurzel / "gebiete" / f"{vnb_id}.geojson"


def lies_gebiet(ablage: daten.Ablage, vnb_id: str):
    p = pfad(ablage, vnb_id)
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    return shape(d["geometry"]) if d.get("geometry") else None


def _runden(coords):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], NACHKOMMA), round(coords[1], NACHKOMMA)]
    return [_runden(c) for c in coords]


def schreibe_gebiet(ablage: daten.Ablage, vnb_id: str, name: str, geo, stand: str, kacheln: int) -> None:
    p = pfad(ablage, vnb_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    geometrie = None
    if geo is not None and not geo.is_empty:
        einfach = geo.simplify(VEREINFACHUNG, preserve_topology=True)
        m = mapping(einfach)
        geometrie = {"type": m["type"], "coordinates": _runden(json.loads(json.dumps(m["coordinates"])))}
    feature = {
        "type": "Feature",
        "properties": {
            "vnb_id": vnb_id,
            "name": name,
            "spannungsebene": SPANNUNG,
            "quelle": "vnbdigital.de (Vektorkacheln)",
            "abgerufen_am": stand,
            "kacheln": kacheln,
        },
        "geometry": geometrie,
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(feature, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def crawl_gebiete(
    client,
    ablage: daten.Ablage,
    alter_tage: int = 80,
    nur: list[str] | None = None,
    nach_vnb: Callable[[], None] | None = None,
) -> tuple[int, list[str]]:
    """Lädt die Niederspannungsgebiete aller VNB aus vnb.csv (oder `nur`). Macht nach Abbruch weiter."""
    vnb = {r["vnb_id"]: r for r in daten.lies(ablage.vnb)}
    ids = nur or [i for i, r in vnb.items() if SPANNUNG in r.get("spannungsebenen", "")]
    schwelle = grenze(alter_tage)
    offen = []
    for i in daten.sortiert(ids):
        p = pfad(ablage, i)
        if nur or not p.exists():
            offen.append(i)
            continue
        stand_alt = json.loads(p.read_text(encoding="utf-8"))["properties"].get("abgerufen_am", "")
        if stand_alt < schwelle:
            offen.append(i)
    print(f"{len(ids)} VNB mit Niederspannung, {len(offen)} abzurufen", file=sys.stderr, flush=True)
    hinweise: list[str] = []
    stand = heute()
    t0 = time.time()
    for n, vid in enumerate(offen, 1):
        try:
            lb = _layer_und_bbox(client, vid)
            if lb is None:
                hinweise.append(f"{vid}: kein Kartenlayer")
                schreibe_gebiet(ablage, vid, vnb.get(vid, {}).get("name", ""), None, stand, 0)
                continue
            layer, bbox = lb
            teile = []
            kacheln = kacheln_fuer(bbox)
            for x, y in kacheln:
                teile += stuecke(client.vektorkachel(layer, kachel_bbox(x, y, ZOOM)), x, y, ZOOM, vid)
            geo = unary_union(teile) if teile else None
            if geo is None:
                hinweise.append(f"{vid}: keine Niederspannungsfläche in {len(kacheln)} Kacheln")
            schreibe_gebiet(ablage, vid, vnb.get(vid, {}).get("name", ""), geo, stand, len(kacheln))
        except (ConnectionError, RuntimeError, ValueError) as e:
            hinweise.append(f"{vid}: {e}")
            continue
        if n % 10 == 0:
            _fortschritt(n, len(offen), t0, "VNB (Netzgebiete)")
        if nach_vnb and n % 25 == 0:
            nach_vnb()
    return len(offen), hinweise


# --- GPS-Index aus den Polygonen ------------------------------------------------------------


def alle_gebiete(ablage: daten.Ablage) -> dict[str, object]:
    d = ablage.wurzel / "gebiete"
    gebiete = {}
    if d.exists():
        for p in sorted(d.glob("*.geojson")):
            g = json.loads(p.read_text(encoding="utf-8")).get("geometry")
            if g:
                geo = shape(g)
                if not geo.is_valid:  # Vereinfachen und Runden können Polygone ungültig machen
                    geo = make_valid(geo)
                gebiete[p.stem] = geo
    return gebiete


def stufe_b_aus_gebieten(ablage: daten.Ablage) -> tuple[int, list[str]]:
    """Schreibt data/geo_b.csv für alle Geohash-5-Zellen mit mehreren Kandidaten."""
    from .geo import stufe_a  # Importzyklus vermeiden

    a = stufe_a(ablage)
    gebiete = alle_gebiete(ablage)
    ids = list(gebiete)
    baum = STRtree([gebiete[i] for i in ids])
    hinweise: list[str] = []
    fertig: dict[str, dict] = {}
    stand = heute()
    mehrere = sorted(g for g, k in a.items() if len(k) > 1)
    ohne = daten.sortiert({v for g in mehrere for v in a[g]} - set(gebiete))
    if ohne:
        hinweise.append(f"kein Netzgebiet für {', '.join(ohne)}: bleiben in Stufe A Kandidat")
    fremd = 0
    # hierarchisch zuschneiden: große Polygone nur einmal je Geohash-4-Kachel schneiden
    je_kachel: dict[str, list[str]] = {}
    for gh5 in mehrere:
        je_kachel.setdefault(gh5[:4], []).append(gh5)
    for gh4, zellen in sorted(je_kachel.items()):
        b4 = geohash.bbox(gh4)
        stuecke4 = {}
        for j in baum.query(rechteck(*b4)):
            vid = ids[int(j)]
            st = clip_by_rect(gebiete[vid], *b4)
            if not st.is_empty:
                stuecke4[vid] = st
        for gh5 in zellen:
            kandidaten = a[gh5]
            b5 = geohash.bbox(gh5)
            stuecke5 = {v: st for v, g in stuecke4.items() if not (st := clip_by_rect(g, *b5)).is_empty}
            for kind in geohash.kinder(gh5):
                b6 = geohash.bbox(kind)
                flaeche = (b6[2] - b6[0]) * (b6[3] - b6[1])
                treffer = {v for v, g in stuecke5.items() if clip_by_rect(g, *b6).area >= MIN_FLAECHE * flaeche}
                if treffer - kandidaten:
                    fremd += 1
                treffer &= kandidaten
                if treffer and kandidaten - set(gebiete):
                    treffer |= kandidaten - set(gebiete)  # ohne Polygon: vorsichtshalber dabei
                fertig[kind] = {
                    "geohash": kind,
                    "vnb_ids": daten.text(treffer),
                    "punkte": 0,
                    "treffer": len(treffer),
                    "abgerufen_am": stand,
                    "a_ids": daten.text(kandidaten),
                }
    if fremd:
        hinweise.append(
            f"{fremd} Geohash-6-Zellen schneiden Netzgebiete, die nicht in Stufe A stehen (Lücke im PLZ-Index?)"
        )
    daten.schreibe(ablage.geo_b, [*daten.GEO_B_FELDER, "a_ids"], (fertig[k] for k in sorted(fertig)))
    return len(mehrere), hinweise
