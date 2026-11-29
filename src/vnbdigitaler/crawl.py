"""Crawler für Stammdaten (vnb) und PLZ-Index (plz). Beide machen nach einem Abbruch weiter."""

import datetime
import io
import json
import sys
import time
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

from . import daten
from .bericht import Bericht

GEONAMES_URL = "https://download.geonames.org/export/zip/DE.zip"


def heute() -> str:
    return datetime.date.today().isoformat()


def grenze(alter_tage: int) -> str:
    return (datetime.date.today() - datetime.timedelta(days=alter_tage)).isoformat()


def geonames_plz(pfad: str | None = None) -> list[str]:
    """Alle fünfstelligen PLZ aus GeoNames DE (CC BY 4.0), sortiert."""
    if pfad:
        text = Path(pfad).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(GEONAMES_URL, timeout=120) as r:
            text = zipfile.ZipFile(io.BytesIO(r.read())).read("DE.txt").decode("utf-8")
    return parse_geonames(text)


def parse_geonames(text: str) -> list[str]:
    plz = {z.split("\t")[1] for z in text.splitlines() if z.count("\t") > 2}
    return sorted(p for p in plz if len(p) == 5 and p.isdigit())


def _fortschritt(n: int, gesamt: int, t0: float, was: str) -> None:
    rest = (time.time() - t0) / n * (gesamt - n)
    print(f"{n}/{gesamt} {was}, noch etwa {rest / 60:.0f} min", file=sys.stderr, flush=True)


# --- PLZ ------------------------------------------------------------------------------------


def crawl_plz(
    client,
    ablage: daten.Ablage,
    plz_liste: list[str],
    alter_tage: int = 90,
    zwischenstand: int = 50,
    nur: bool = False,
    nach_zwischenstand: Callable[[], None] | None = None,
) -> Bericht:
    """Fragt jede PLZ ab, deren abgerufen_am älter als alter_tage ist (bei nur=True alle).

    Gespeichert wird alle `zwischenstand` PLZ. Nach einem Abbruch sind die bereits abgefragten
    PLZ frisch und werden übersprungen.
    """
    stand = heute()
    alt = {r["plz"]: r for r in daten.lies(ablage.plz)}
    paare = daten.lies_paare(ablage.plz_vnb)
    bericht = Bericht.vorher(ablage)

    for p in plz_liste:
        alt.setdefault(p, {"plz": p})
    if not nur:
        # vollständige Liste: PLZ, die es laut GeoNames nicht mehr gibt, fallen weg
        for p in set(alt) - set(plz_liste):
            del alt[p]
            paare.pop(p, None)
    schwelle = grenze(alter_tage)
    offen = [p for p in plz_liste if nur or alt[p].get("abgerufen_am", "") < schwelle]
    print(f"{len(plz_liste)} PLZ, davon {len(offen)} abzufragen", file=sys.stderr, flush=True)

    layer = {r["vnb_id"]: r["layer"] for r in daten.lies(ablage.layer)}

    def speichern() -> None:
        daten.schreibe(ablage.plz, daten.PLZ_FELDER, (alt[p] for p in sorted(alt)))
        daten.schreibe_paare(ablage.plz_vnb, paare)
        # Nebenprodukt: Kennung des Niederspannungs-Layers je VNB (für Stufe B über Kacheln)
        if getattr(client, "layer", None):
            layer.update(client.layer)
            daten.schreibe(
                ablage.layer, ["vnb_id", "layer"], ({"vnb_id": k, "layer": layer[k]} for k in daten.sortiert(layer))
            )

    t0 = time.time()
    for n, p in enumerate(offen, 1):
        try:
            ort, box, ids = client.plz(p)
        except (ConnectionError, RuntimeError) as e:
            bericht.fehler.append(f"PLZ {p}: {e}")
            print(f"{p}: {e}", file=sys.stderr, flush=True)
            continue
        zeile = {"plz": p, "ort": ort or "", "abgerufen_am": stand}
        if box:
            zeile.update(zip(("bbox_w", "bbox_s", "bbox_o", "bbox_n"), (f"{x:.5f}" for x in box), strict=True))
        alt[p] = zeile
        if ids:
            paare[p] = ids
        else:
            paare.pop(p, None)
        if n % zwischenstand == 0:
            speichern()
            _fortschritt(n, len(offen), t0, "PLZ")
            if nach_zwischenstand:
                nach_zwischenstand()
    speichern()
    bericht.nachher(ablage)
    return bericht


# --- Stammdaten -----------------------------------------------------------------------------


def _links(v: dict) -> tuple[str, str]:
    """(Netzanschluss-Seite, TAB) aus dem Dienst „Netzanschluss“ (type link) in vnbdigital."""
    for s in v.get("services") or []:
        if (s.get("type") or {}).get("type") == "link" and s.get("activated"):
            o = s.get("options") or {}
            return (o.get("link") or "").strip(), (o.get("linkTab") or "").strip()
    return "", ""


def _vnb_zeile(v: dict, stand: str) -> dict[str, str]:
    netzanschluss, tab = _links(v)
    pflicht = v.get("publicRequired")
    return {
        "vnb_id": str(v["_id"]),
        "name": (v.get("name") or "").strip(),
        "website": (v.get("website") or "").strip(),
        "plz_sitz": v.get("postcode") or "",
        "ort_sitz": (v.get("city") or "").strip(),
        "spannungsebenen": "|".join(sorted(v.get("types") or [])),
        "adresse": ", ".join(t.strip() for t in (v.get("address") or "").splitlines() if t.strip()),
        "telefon": " ".join((v.get("phone") or "").split()),
        "email": " ".join((v.get("contact") or "").split()),
        "netzanschluss_url": netzanschluss,
        "tab_url": tab,
        "veroeffentlichungspflichtig": "" if pflicht is None else ("ja" if pflicht else "nein"),
        "abgerufen_am": stand,
    }


def crawl_vnb_liste(
    client,
    ablage: daten.Ablage,
    alter_tage: int = 80,
    zwischenstand: int = 100,
    nach_zwischenstand: Callable[[], None] | None = None,
) -> Bericht:
    """Holt die Liste aller VNB (`vnb_vnbs`, eine Abfrage) und die Stammdaten jedes VNB.

    Abgefragt wird jede vnb_id, deren abgerufen_am älter als alter_tage ist (so geht es nach
    einem Abbruch weiter), dazu jede vnb_id aus plz_vnb.csv, die in vnb.csv fehlt. Was nicht mehr
    in der Liste steht, fällt aus vnb.csv heraus, außer es wird noch in plz_vnb.csv benutzt.
    """
    stand = heute()
    bericht = Bericht.vorher(ablage)
    zeilen = {r["vnb_id"]: r for r in daten.lies(ablage.vnb)}
    benutzt = {v for ids in daten.lies_paare(ablage.plz_vnb).values() for v in ids}
    liste = set(client.alle_vnb())
    schwelle = grenze(alter_tage)
    ids = daten.sortiert(
        {i for i in liste if zeilen.get(i, {}).get("abgerufen_am", "") < schwelle} | (benutzt - set(zeilen))
    )
    print(f"{len(liste)} VNB in vnbdigital, {len(ids)} abzufragen", file=sys.stderr, flush=True)

    def speichern() -> None:
        daten.schreibe(ablage.vnb, daten.VNB_FELDER, (zeilen[k] for k in daten.sortiert(zeilen)))

    t0 = time.time()
    for n, i in enumerate(ids, 1):
        try:
            v = client.vnb(i)
        except ConnectionError as e:
            bericht.fehler.append(f"vnb_id {i}: {e}")
            continue
        if v:
            zeilen[str(v["_id"])] = _vnb_zeile(v, stand)
        else:
            bericht.hinweise.append(f"vnb_id {i}: keine Stammdaten")
        if n % zwischenstand == 0:
            speichern()
            _fortschritt(n, len(ids), t0, "VNB")
            if nach_zwischenstand:
                nach_zwischenstand()
    if liste and not bericht.fehler:
        for k in list(zeilen):
            if k not in liste:
                if k in benutzt:
                    bericht.hinweise.append(f"vnb_id {k} nicht mehr in vnbdigital, aber in plz_vnb.csv benutzt")
                else:
                    del zeilen[k]
    speichern()
    bericht.nachher(ablage)
    return bericht


def crawl_vnb(
    client,
    ablage: daten.Ablage,
    bis: int = 9000,
    alter_tage: int = 90,
    zwischenstand: int = 200,
    nur_fehlende: bool = False,
    nach_zwischenstand: Callable[[], None] | None = None,
) -> Bericht:
    """Probiert die IDs 1..bis durch und aktualisiert vnb.csv (Ersatz, falls `vnb_vnbs` ausfällt).

    Zusätzlich werden alle vnb_id aus plz_vnb.csv abgefragt, die in vnb.csv fehlen.
    Der Scan-Stand liegt in data/cache/vnb_scan.json; nach einem Abbruch geht es dort weiter.
    IDs, die vnbdigital nicht mehr kennt, fallen aus vnb.csv heraus, außer sie werden noch in
    plz_vnb.csv benutzt (dann bleibt die Zeile, der Bericht meldet es).
    """
    stand = heute()
    bericht = Bericht.vorher(ablage)
    zeilen = {r["vnb_id"]: r for r in daten.lies(ablage.vnb)}
    benutzt = {v for ids in daten.lies_paare(ablage.plz_vnb).values() for v in ids}
    zustand_pfad = ablage.cache / "vnb_scan.json"
    zustand = json.loads(zustand_pfad.read_text()) if zustand_pfad.exists() else {}
    if zustand.get("datum", "") < grenze(alter_tage) or zustand.get("bis_max") != bis:
        zustand = {"datum": stand, "bis_max": bis, "geprueft": 0, "gefunden": []}

    def speichern() -> None:
        daten.schreibe(ablage.vnb, daten.VNB_FELDER, (zeilen[k] for k in daten.sortiert(zeilen)))
        zustand_pfad.parent.mkdir(parents=True, exist_ok=True)
        zustand_pfad.write_text(json.dumps(zustand))

    fehlend = daten.sortiert(benutzt - set(zeilen))
    ids = fehlend if nur_fehlende else [str(i) for i in range(zustand["geprueft"] + 1, bis + 1)] + fehlend
    print(f"{len(ids)} IDs abzufragen", file=sys.stderr, flush=True)
    gefunden = set(zustand["gefunden"])
    t0 = time.time()
    for n, i in enumerate(ids, 1):
        try:
            v = client.vnb(i)
        except ConnectionError as e:
            bericht.fehler.append(f"vnb_id {i}: {e}")
            continue
        if v:
            zeilen[str(v["_id"])] = _vnb_zeile(v, stand)
            gefunden.add(str(v["_id"]))
        if i.isdigit() and int(i) > zustand["geprueft"] and i not in fehlend:
            zustand["geprueft"] = int(i)
        if n % zwischenstand == 0:
            zustand["gefunden"] = daten.sortiert(gefunden)
            speichern()
            _fortschritt(n, len(ids), t0, "IDs")
            if nach_zwischenstand:
                nach_zwischenstand()

    zustand["gefunden"] = daten.sortiert(gefunden)
    if not nur_fehlende and zustand["geprueft"] >= bis and not bericht.fehler:
        # vollständiger Scan: was vnbdigital nicht mehr kennt, fällt weg (außer noch benutzt)
        for k in list(zeilen):
            if k not in gefunden and (k.isdigit() and int(k) <= bis):
                if k in benutzt:
                    bericht.hinweise.append(f"vnb_id {k} nicht mehr in vnbdigital, aber in plz_vnb.csv benutzt")
                else:
                    del zeilen[k]
    speichern()
    bericht.nachher(ablage)
    return bericht
