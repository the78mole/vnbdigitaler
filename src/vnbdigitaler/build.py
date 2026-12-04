"""Baut die Pseudo-Datenbank (Format v1) und vnbdigitaler.sqlite aus data/.

Format v1 (fest, siehe README):
  v1/plz/<plz>.json        {"plz": "94469", "vnb_ids": ["135", "1068"], "stand": "2026-11-29"}
  v1/geo/<geohash4>.json   {"<geohash5|6>": ["1068"], ...}
  v1/vnb/<vnb_id>.json     Stammdaten eines Netzbetreibers
  v1/vnb.json              [{"vnb_id": "179", "name": "..."}, ...]
  v1/gebiete.json          [{"vnb_id", "name", "bbox": [w,s,o,n], "geojson": "gebiet/<vnb_id>.geojson"}, ...]
  v1/gebiet/<vnb_id>.geojson  Netzgebiet (Niederspannung) als GeoJSON-Feature
  v1/meta.json             Version, Stand, Quellen, Lizenz
Ein inkompatibles neues Format bekommt den Pfad v2.
"""

import datetime
import json
import shutil
import sqlite3
from pathlib import Path

from . import __version__, daten

FORMAT = "v1"
LIZENZ = "CC BY 4.0"
NAMENSNENNUNG = "vnbdigitaler (the78mole), CC BY 4.0"
QUELLEN = [
    {"name": "VNBdigital", "url": "https://www.vnbdigital.de/", "inhalt": "Netzbetreiber, Zuordnung PLZ und Punkt"},
    {
        "name": "GeoNames Postal Codes DE",
        "url": "https://download.geonames.org/export/zip/",
        "lizenz": "CC BY 4.0",
        "inhalt": "Liste der Postleitzahlen",
    },
]


def _json(pfad: Path, obj) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _vnb_obj(r: dict[str, str]) -> dict:
    return {
        "vnb_id": r["vnb_id"],
        "name": r["name"],
        "website": r["website"] or None,
        "plz_sitz": r["plz_sitz"] or None,
        "ort_sitz": r["ort_sitz"] or None,
        "spannungsebenen": daten.liste(r["spannungsebenen"]),
        "adresse": r.get("adresse") or None,
        "telefon": r.get("telefon") or None,
        "email": r.get("email") or None,
        "netzanschluss_url": r.get("netzanschluss_url") or None,
        "tab_url": r.get("tab_url") or None,
        "veroeffentlichungspflichtig": {"ja": True, "nein": False}.get(r.get("veroeffentlichungspflichtig", "")),
        "vnbdigital_url": f"https://www.vnbdigital.de/vnb/{r['vnb_id']}",
        "abgerufen_am": r["abgerufen_am"] or None,
    }


def lies_gebiete(ablage: daten.Ablage):
    """(vnb_id, GeoJSON-Feature) aus data/gebiete/, sortiert."""
    d = ablage.wurzel / "gebiete"
    if not d.exists():
        return []
    return [(p.stem, json.loads(p.read_text(encoding="utf-8"))) for p in sorted(d.glob("*.geojson"))]


def _bbox(geom: dict) -> list[float]:
    xs, ys = [], []

    def lauf(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for t in c:
                lauf(t)

    lauf(geom["coordinates"])
    return [min(xs), min(ys), max(xs), max(ys)]


def stand_von(ablage: daten.Ablage) -> str:
    daten_ = [r["abgerufen_am"] for r in daten.lies(ablage.plz) if r.get("abgerufen_am")]
    return max(daten_) if daten_ else datetime.date.today().isoformat()


def baue(ablage: daten.Ablage, ziel: Path) -> dict:
    """Schreibt ziel/v1/... und ziel/vnbdigitaler.sqlite. Gibt Kennzahlen zurück."""
    v1 = ziel / FORMAT
    if v1.exists():
        shutil.rmtree(v1)
    vnb = daten.lies(ablage.vnb)
    plz = daten.lies(ablage.plz)
    paare = daten.lies_paare(ablage.plz_vnb)
    geo = daten.lies_geo(ablage.geo)
    stand = stand_von(ablage)

    stand_je_plz = {r["plz"]: r.get("abgerufen_am") or stand for r in plz}
    for r in plz:
        p = r["plz"]
        obj = {"plz": p, "vnb_ids": daten.sortiert(paare.get(p, ())), "stand": stand_je_plz[p]}
        _json(v1 / "plz" / f"{p}.json", obj)

    kacheln: dict[str, dict[str, list[str]]] = {}
    for g, (ids, _) in geo.items():
        kacheln.setdefault(g[:4], {})[g] = ids
    groesste = 0
    for k, inhalt in kacheln.items():
        pfad = v1 / "geo" / f"{k}.json"
        _json(pfad, dict(sorted(inhalt.items())))
        groesste = max(groesste, pfad.stat().st_size)

    for r in vnb:
        _json(v1 / "vnb" / f"{r['vnb_id']}.json", _vnb_obj(r))
    _json(v1 / "vnb.json", [{"vnb_id": r["vnb_id"], "name": r["name"]} for r in vnb])

    # Netzgebiete: je VNB eine GeoJSON-Datei und ein Verzeichnis mit bbox zum schnellen Vorfiltern
    gebiete_liste = []
    namen = {r["vnb_id"]: r["name"] for r in vnb}
    for vid, feature in lies_gebiete(ablage):
        geom = feature.get("geometry")
        if not geom:
            continue
        _json(v1 / "gebiet" / f"{vid}.geojson", feature)
        gebiete_liste.append(
            {
                "vnb_id": vid,
                "name": namen.get(vid, feature["properties"].get("name", "")),
                "bbox": _bbox(geom),
                "geojson": f"gebiet/{vid}.geojson",
            }
        )
    gebiete_liste.sort(key=lambda g: daten.id_schluessel(g["vnb_id"]))
    _json(v1 / "gebiete.json", gebiete_liste)

    kennzahlen = {
        "vnb": len(vnb),
        "plz": len(plz),
        "plz_mit_vnb": len(paare),
        "plz_mehrdeutig": sum(len(v) > 1 for v in paare.values()),
        "geo_zellen": len(geo),
        "geo_kacheln": len(kacheln),
        "geo_stufe_b": sum(st == "B" for _, st in geo.values()),
        "groesste_kachel_bytes": groesste,
        "gebiete": len(gebiete_liste),
    }
    meta = {
        "format": FORMAT,
        "version": __version__,
        "stand": stand,
        "erzeugt": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
        "spannungsebene": "Niederspannung",
        "lizenz": LIZENZ,
        "lizenz_url": "https://creativecommons.org/licenses/by/4.0/deed.de",
        "namensnennung": NAMENSNENNUNG,
        "quellen": QUELLEN,
        "kennzahlen": kennzahlen,
        "sqlite": "../vnbdigitaler.sqlite",
    }
    _json(v1 / "meta.json", meta)
    baue_sqlite(ablage, ziel / "vnbdigitaler.sqlite", meta)
    return kennzahlen


SCHEMA = """
CREATE TABLE meta (schluessel TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE vnb (
  vnb_id TEXT PRIMARY KEY, name TEXT NOT NULL, website TEXT, plz_sitz TEXT, ort_sitz TEXT,
  spannungsebenen TEXT, adresse TEXT, telefon TEXT, email TEXT, netzanschluss_url TEXT, tab_url TEXT,
  veroeffentlichungspflichtig TEXT, abgerufen_am TEXT);
CREATE TABLE plz (
  plz TEXT PRIMARY KEY, ort TEXT, bbox_w REAL, bbox_s REAL, bbox_o REAL, bbox_n REAL, abgerufen_am TEXT);
CREATE TABLE plz_vnb (
  plz TEXT NOT NULL REFERENCES plz(plz), vnb_id TEXT NOT NULL REFERENCES vnb(vnb_id),
  PRIMARY KEY (plz, vnb_id)) WITHOUT ROWID;
CREATE TABLE geo_vnb (
  geohash TEXT NOT NULL, vnb_id TEXT NOT NULL REFERENCES vnb(vnb_id), stufe TEXT NOT NULL CHECK (stufe IN ('A','B')),
  PRIMARY KEY (geohash, vnb_id)) WITHOUT ROWID;
CREATE INDEX plz_vnb_vnb ON plz_vnb(vnb_id);
CREATE TABLE gebiet (
  vnb_id TEXT PRIMARY KEY REFERENCES vnb(vnb_id), bbox_w REAL NOT NULL, bbox_s REAL NOT NULL,
  bbox_o REAL NOT NULL, bbox_n REAL NOT NULL, geojson TEXT NOT NULL, abgerufen_am TEXT);
CREATE INDEX geo_vnb_vnb ON geo_vnb(vnb_id);
CREATE INDEX gebiet_bbox ON gebiet(bbox_w, bbox_o, bbox_s, bbox_n);
CREATE VIEW plz_netzbetreiber AS
  SELECT pv.plz, p.ort AS plz_ort, v.vnb_id, v.name, v.website
  FROM plz_vnb pv JOIN vnb v ON v.vnb_id = pv.vnb_id JOIN plz p ON p.plz = pv.plz;
"""


def _zahl(x: str):
    return float(x) if x else None


def baue_sqlite(ablage: daten.Ablage, pfad: Path, meta: dict) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    stand_gebiete = {r["vnb_id"]: r for r in daten.lies(ablage.wurzel / "gebiete.csv")}
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in meta.items()],
        )
        con.executemany(
            f"INSERT INTO vnb VALUES ({','.join('?' * len(daten.VNB_FELDER))})",  # noqa: S608  nur Platzhalter
            [tuple(r.get(k) or None for k in daten.VNB_FELDER) for r in daten.lies(ablage.vnb)],
        )
        con.executemany(
            "INSERT INTO plz VALUES (?,?,?,?,?,?,?)",
            [
                (
                    r["plz"],
                    r["ort"] or None,
                    *(_zahl(r[k]) for k in ("bbox_w", "bbox_s", "bbox_o", "bbox_n")),
                    r["abgerufen_am"] or None,
                )
                for r in daten.lies(ablage.plz)
            ],
        )
        paare = [(r["plz"], r["vnb_id"]) for r in daten.lies(ablage.plz_vnb)]
        con.executemany("INSERT INTO plz_vnb VALUES (?,?)", paare)
        con.executemany(
            "INSERT INTO geo_vnb VALUES (?,?,?)",
            [(g, v, st) for g, (ids, st) in daten.lies_geo(ablage.geo).items() for v in ids],
        )
        con.executemany(
            "INSERT INTO gebiet VALUES (?,?,?,?,?,?,?)",
            [
                (
                    vid,
                    *_bbox(f["geometry"]),
                    json.dumps(f["geometry"], separators=(",", ":")),
                    stand_gebiete.get(vid, {}).get("abgerufen_am") or None,
                )
                for vid, f in lies_gebiete(ablage)
                if f.get("geometry")
            ],
        )
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()
    tmp.replace(pfad)
