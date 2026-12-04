"""Netzgebiete als Polygone aus den Vektorkacheln von vnbdigital und GPS-Index daraus.

Die Karte von vnbdigital lädt den Layer `VNBGeoFeatures` auch als Mapbox Vector Tile
(WMS-C über GeoWebCache, EPSG:900913). Jedes Feature trägt `properties.vnbId` und
`properties.voltageTypes`.

Abruf in zwei Durchgängen, damit die volle Detailstufe bezahlbar bleibt:

1. Grob (Zoomstufe 10): je VNB alle Kacheln über seine bbox. Ergibt die Fläche, aber der
   Kachel-Server dünnt die Grenzen auf dieser Stufe aus. Zwischenstand in data/cache/grob/.
2. Fein (Zoomstufe 14, praktisch die volle Detailstufe, gemessen: Abweichung zu Zoom 17 unter
   0,5 m): nur die Kacheln, durch die eine Grenze läuft, die eigene oder die eines anderen VNB
   (sonst gingen Enklaven verloren). Innerhalb dieser Kacheln ersetzt die feine Geometrie die
   grobe; außerhalb ist die grobe Fläche exakt, weil dort keine Grenze verläuft.

Gespeichert wird ohne eigene Vereinfachung, auf 6 Nachkommastellen (etwa 0,1 m) und in einer
festen, diff-freundlichen Form (siehe schreibe_gebiet). Abrufdatum und Kennzahlen stehen in
data/gebiete.csv, damit ein erneuter Abruf ohne Änderung keinen Diff in den Polygonen erzeugt.

Daraus entsteht Stufe B des GPS-Index ohne weitere Abfragen, mit einem Sicherheitsabstand an den
Grenzen (siehe stufe_b_aus_gebieten).
"""

import json
import math
import sys
import time
from collections.abc import Callable

import mapbox_vector_tile
import shapely
from shapely import STRtree, clip_by_rect, make_valid
from shapely.geometry import Polygon, shape
from shapely.geometry import box as rechteck
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from . import daten, geohash
from .crawl import _fortschritt, grenze, heute

ZOOM = 10  # grober Durchgang
ZOOM_FEIN = 14  # feiner Durchgang entlang der Grenzen
EXTENT = 4096
R = 6378137.0
WELT = 2 * math.pi * R
NACHKOMMA = 6  # etwa 0,1 m, feiner als die Kachelauflösung auf Zoom 14 (etwa 0,4 m)
SPANNUNG = "Niederspannung"
ABSTAND_M = 25.0  # Sicherheitsabstand beim Matching: so nah an einem Netzgebiet zählt es als Kandidat
RAND_M = 30.0  # Puffer um grobe Grenzen bei der Auswahl der feinen Kacheln
GEBIETE_FELDER = ["vnb_id", "name", "abgerufen_am", "zoom", "kacheln_grob", "kacheln_fein", "punkte"]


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


def kachel_wgs(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    """(west, süd, ost, nord) einer XYZ-Kachel in Grad (ein Rechteck auch in WGS84)."""
    w, s, o, n = kachel_bbox(x, y, z)
    lw, ls = merc_zu_wgs(w, s)
    lo, ln = merc_zu_wgs(o, n)
    return lw, ls, lo, ln


def pfad(ablage: daten.Ablage, vnb_id: str):
    return ablage.wurzel / "gebiete" / f"{vnb_id}.geojson"


def pfad_grob(ablage: daten.Ablage, vnb_id: str):
    return ablage.cache / "grob" / f"{vnb_id}.json"


def lies_gebiet(ablage: daten.Ablage, vnb_id: str):
    p = pfad(ablage, vnb_id)
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    return shape(d["geometry"]) if d.get("geometry") else None


# --- Kanonische, diff-freundliche Form ------------------------------------------------------


def _ring(coords) -> list[tuple[float, float]]:
    """Gerundet, ohne doppelte Punkte, beginnend am kleinsten Punkt, geschlossen."""
    pkt: list[tuple[float, float]] = []
    for x, y in coords:
        q = (round(x, NACHKOMMA), round(y, NACHKOMMA))
        if not pkt or pkt[-1] != q:
            pkt.append(q)
    if len(pkt) > 1 and pkt[0] == pkt[-1]:
        pkt.pop()
    if len(pkt) < 3:
        return []
    i = pkt.index(min(pkt))
    pkt = pkt[i:] + pkt[:i]
    return [*pkt, pkt[0]]


def kanonisch(geo) -> list:
    """MultiPolygon-Koordinaten in fester Form: Außenringe gegen, Löcher im Uhrzeigersinn,
    jeder Ring beginnt am kleinsten Punkt, Löcher und Polygone sortiert."""
    if geo is None or geo.is_empty:
        return []
    if not geo.is_valid:
        geo = make_valid(geo)
    teile = [g for g in getattr(geo, "geoms", [geo]) if isinstance(g, Polygon) and not g.is_empty]
    polygone = []
    for p in teile:
        p = orient(p, 1.0)
        aussen = _ring(p.exterior.coords)
        if not aussen:
            continue
        loecher = sorted(r for r in (_ring(i.coords) for i in p.interiors) if r)
        polygone.append([aussen, *loecher])
    polygone.sort(key=lambda p: p[0][0])
    return polygone


def _ring_text(ring) -> str:
    return "[\n" + ",\n".join(f"[{x:.{NACHKOMMA}f},{y:.{NACHKOMMA}f}]" for x, y in ring) + "\n]"


def gebiet_text(vnb_id: str, name: str, polygone: list) -> str:
    """GeoJSON-Feature mit einem Punkt je Zeile; gleiche Geometrie ergibt denselben Text."""
    props = json.dumps(
        {"vnb_id": vnb_id, "name": name, "spannungsebene": SPANNUNG, "quelle": "vnbdigital.de (Vektorkacheln)"},
        ensure_ascii=False,
    )
    if not polygone:
        return f'{{"type":"Feature","properties":{props},"geometry":null}}\n'
    teile = ["[\n" + ",\n".join(_ring_text(r) for r in poly) + "\n]" for poly in polygone]
    koord = "[\n" + ",\n".join(teile) + "\n]"
    return (
        f'{{"type":"Feature","properties":{props},\n"geometry":{{"type":"MultiPolygon","coordinates":\n{koord}\n}}}}\n'
    )


def schreibe_gebiet(ablage: daten.Ablage, vnb_id: str, name: str, geo) -> int:
    """Schreibt data/gebiete/<vnb_id>.geojson, gibt die Zahl der Punkte zurück."""
    p = pfad(ablage, vnb_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    polygone = kanonisch(geo)
    text = gebiet_text(vnb_id, name, polygone)
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)
    return sum(len(r) for poly in polygone for r in poly)


def lies_verzeichnis(ablage: daten.Ablage) -> dict[str, dict[str, str]]:
    return {r["vnb_id"]: r for r in daten.lies(ablage.wurzel / "gebiete.csv")}


def schreibe_verzeichnis(ablage: daten.Ablage, verzeichnis: dict[str, dict]) -> None:
    daten.schreibe(ablage.wurzel / "gebiete.csv", GEBIETE_FELDER, (verzeichnis[k] for k in daten.sortiert(verzeichnis)))


# --- Abruf -----------------------------------------------------------------------------------


def _lade(client, layer: str, kacheln, z: int, vid: str) -> list:
    teile = []
    for x, y in kacheln:
        box_ = kachel_wgs(x, y, z)
        for g in stuecke(client.vektorkachel(layer, kachel_bbox(x, y, z)), x, y, z, vid):
            g = clip_by_rect(g, *box_)  # Kachelpuffer abschneiden, damit die Stücke sauber aneinanderstoßen
            if not g.is_empty:
                teile.append(g)
    return teile


def grob_holen(client, ablage: daten.Ablage, vid: str) -> dict | None:
    """Durchgang 1 für einen VNB: Layer, bbox und Fläche auf Zoomstufe 10 (gecacht)."""
    p = pfad_grob(ablage, vid)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    lb = _layer_und_bbox(client, vid)
    if lb is None:
        d = {"vnb_id": vid, "layer": None, "bbox": None, "kacheln": 0, "geometry": None}
    else:
        layer, bbox = lb
        kacheln = kacheln_fuer(bbox, ZOOM)
        geo = unary_union(_lade(client, layer, kacheln, ZOOM, vid)) if kacheln else None
        d = {
            "vnb_id": vid,
            "layer": layer,
            "bbox": bbox,
            "kacheln": len(kacheln),
            "geometry": shapely.geometry.mapping(geo) if geo is not None and not geo.is_empty else None,
        }
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d), encoding="utf-8")
    return d


def _meter_in_grad(m: float, lat: float) -> float:
    return m / (111320.0 * max(math.cos(math.radians(lat)), 0.1))


def feine_kacheln(eigen, grenzen_baum, grenzen, z: int = ZOOM_FEIN) -> list[tuple[int, int]]:
    """Kacheln auf Zoom z innerhalb der eigenen Fläche (gepuffert), durch die eine Grenze läuft."""
    if eigen is None or eigen.is_empty:
        return []
    w, s, o, n = eigen.bounds
    puffer = _meter_in_grad(RAND_M, (s + n) / 2)
    bereich = eigen.buffer(puffer)
    shapely.prepare(bereich)
    linien = [grenzen[int(j)] for j in grenzen_baum.query(bereich)]
    rand = unary_union(linien).buffer(puffer) if linien else None
    if rand is None or rand.is_empty:
        return []
    rand = rand.intersection(bereich)
    shapely.prepare(rand)
    w, s, o, n = rand.bounds
    ergebnis = []
    for x, y in kacheln_fuer([w, s, o, n], z):
        if rand.intersects(rechteck(*kachel_wgs(x, y, z))):
            ergebnis.append((x, y))
    return ergebnis


def zusammensetzen(grob, fein: list, kacheln: list[tuple[int, int]], z: int = ZOOM_FEIN):
    """Grobe Fläche außerhalb der feinen Kacheln, feine Stücke innerhalb."""
    if not kacheln:
        return grob
    boxen = unary_union([rechteck(*kachel_wgs(x, y, z)) for x, y in kacheln])
    aussen = grob.difference(boxen) if grob is not None and not grob.is_empty else None
    teile = [*fein, *([aussen] if aussen is not None and not aussen.is_empty else [])]
    return unary_union(teile) if teile else None


def crawl_gebiete(
    client,
    ablage: daten.Ablage,
    alter_tage: int = 80,
    nur: list[str] | None = None,
    max_minuten: float | None = None,
    nach_vnb: Callable[[], None] | None = None,
) -> tuple[int, list[str]]:
    """Lädt die Niederspannungsgebiete aller VNB (oder `nur`) in voller Detailstufe.

    Macht nach Abbruch weiter: Durchgang 1 liegt in data/cache/grob/, fertige VNB stehen mit
    Datum in data/gebiete.csv. `max_minuten` beendet den Lauf sauber nach dieser Zeit.
    """
    vnb = {r["vnb_id"]: r for r in daten.lies(ablage.vnb)}
    alle = [i for i, r in vnb.items() if SPANNUNG in r.get("spannungsebenen", "")]
    ids = daten.sortiert(nur or alle)
    verzeichnis = lies_verzeichnis(ablage)
    schwelle = grenze(alter_tage)

    def frisch(i: str) -> bool:
        r = verzeichnis.get(i, {})
        return r.get("zoom") == str(ZOOM_FEIN) and r.get("abgerufen_am", "") >= schwelle and pfad(ablage, i).exists()

    offen = [i for i in ids if nur or not frisch(i)]
    if alter_tage == 0 or nur:
        for i in offen:  # neu abrufen heißt auch: Durchgang 1 neu
            pfad_grob(ablage, i).unlink(missing_ok=True)
    print(f"{len(ids)} VNB, {len(offen)} abzurufen", file=sys.stderr, flush=True)
    hinweise: list[str] = []
    stand = heute()
    t0 = time.time()

    def zeit_um() -> bool:
        return max_minuten is not None and (time.time() - t0) / 60 > max_minuten

    # Durchgang 1: grobe Flächen aller VNB (auch die nicht offenen, für die Grenzen der Nachbarn)
    grob: dict[str, dict] = {}
    rundum = daten.sortiert(set(alle) | set(ids))
    for n, vid in enumerate(rundum, 1):
        if zeit_um():
            hinweise.append("Zeitbudget erreicht in Durchgang 1, beim nächsten Lauf geht es weiter")
            return 0, hinweise
        if vid not in offen and not pfad_grob(ablage, vid).exists() and pfad(ablage, vid).exists():
            # fertiger VNB ohne Grob-Cache: seine feine Fläche taugt genauso für die Nachbargrenzen
            g = lies_gebiet(ablage, vid)
            grob[vid] = {"geometry": shapely.geometry.mapping(g) if g is not None else None, "kacheln": 0}
            continue
        try:
            grob[vid] = grob_holen(client, ablage, vid)
        except (ConnectionError, RuntimeError, ValueError) as e:
            hinweise.append(f"{vid} (grob): {e}")
        if n % 50 == 0:
            _fortschritt(n, len(rundum), t0, "VNB grob")

    flaechen = {v: shape(d["geometry"]) for v, d in grob.items() if d and d.get("geometry")}
    grenz_ids = list(flaechen)
    grenzen = [flaechen[v].boundary for v in grenz_ids]
    baum = STRtree(grenzen)

    # Durchgang 2: feine Kacheln entlang der Grenzen
    fertig = 0
    t1 = time.time()
    for n, vid in enumerate(offen, 1):
        if zeit_um():
            hinweise.append(f"Zeitbudget erreicht, {len(offen) - n + 1} VNB offen; beim nächsten Lauf geht es weiter")
            break
        d = grob.get(vid)
        name = vnb.get(vid, {}).get("name", "")
        if d is None:
            continue
        try:
            eigen = flaechen.get(vid)
            if not d.get("layer"):
                hinweise.append(f"{vid}: kein Kartenlayer")
                geo, kacheln = None, []
            elif eigen is None:
                hinweise.append(f"{vid}: keine Niederspannungsfläche in {d.get('kacheln', 0)} Kacheln")
                geo, kacheln = None, []
            else:
                kacheln = feine_kacheln(eigen, baum, grenzen)
                fein = _lade(client, d["layer"], kacheln, ZOOM_FEIN, vid)
                geo = zusammensetzen(eigen, fein, kacheln)
            punkte = schreibe_gebiet(ablage, vid, name, geo)
        except (ConnectionError, RuntimeError, ValueError) as e:
            hinweise.append(f"{vid}: {e}")
            continue
        verzeichnis[vid] = {
            "vnb_id": vid,
            "name": name,
            "abgerufen_am": stand,
            "zoom": ZOOM_FEIN,
            "kacheln_grob": d.get("kacheln", 0),
            "kacheln_fein": len(kacheln),
            "punkte": punkte,
        }
        schreibe_verzeichnis(ablage, verzeichnis)
        fertig += 1
        if n % 5 == 0:
            _fortschritt(n, len(offen), t1, "VNB fein")
        if nach_vnb and n % 10 == 0:
            nach_vnb()
    return fertig, hinweise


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
    """Schreibt die Zwischendatei geo_b.csv für alle Geohash-5-Zellen mit mehreren Kandidaten.

    Ein VNB zählt für eine Geohash-6-Zelle, wenn sein Netzgebiet die Zelle berührt oder näher als
    ABSTAND_M (25 m) an ihr liegt. An Grenzen bleiben so alle beteiligten VNB Kandidaten.
    """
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
        w4, s4, o4, n4 = geohash.bbox(gh4)
        dx, dy = _meter_in_grad(ABSTAND_M, (s4 + n4) / 2), ABSTAND_M / 111320.0
        b4 = (w4 - dx, s4 - dy, o4 + dx, n4 + dy)
        stuecke4 = {}
        for j in baum.query(rechteck(*b4)):
            vid = ids[int(j)]
            st = clip_by_rect(gebiete[vid], *b4)
            if not st.is_empty:
                stuecke4[vid] = st
        for gh5 in zellen:
            kandidaten = a[gh5]
            w5, s5, o5, n5 = geohash.bbox(gh5)
            dx, dy = _meter_in_grad(ABSTAND_M, (s5 + n5) / 2), ABSTAND_M / 111320.0
            b5 = (w5 - dx, s5 - dy, o5 + dx, n5 + dy)
            stuecke5 = {v: st for v, g in stuecke4.items() if not (st := clip_by_rect(g, *b5)).is_empty}
            for kind in geohash.kinder(gh5):
                w6, s6, o6, n6 = geohash.bbox(kind)
                dx, dy = _meter_in_grad(ABSTAND_M, (s6 + n6) / 2), ABSTAND_M / 111320.0
                zelle = rechteck(w6 - dx, s6 - dy, o6 + dx, n6 + dy)  # Zelle plus Sicherheitsabstand
                treffer = {v for v, g in stuecke5.items() if g.intersects(zelle)}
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
