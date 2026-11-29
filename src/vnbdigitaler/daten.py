"""CSV-Dateien in data/, die Quelle der Wahrheit."""

import csv
import os
from dataclasses import dataclass
from pathlib import Path

VNB_FELDER = [
    "vnb_id",
    "name",
    "website",
    "plz_sitz",
    "ort_sitz",
    "spannungsebenen",
    "adresse",
    "telefon",
    "email",
    "netzanschluss_url",
    "tab_url",
    "veroeffentlichungspflichtig",
    "abgerufen_am",
]
PLZ_FELDER = ["plz", "ort", "bbox_w", "bbox_s", "bbox_o", "bbox_n", "abgerufen_am"]
PLZ_VNB_FELDER = ["plz", "vnb_id"]
GEO_FELDER = ["geohash", "vnb_ids", "stufe"]
GEO_B_FELDER = ["geohash", "vnb_ids", "punkte", "treffer", "abgerufen_am"]


def id_schluessel(vnb_id: str) -> tuple[int, str]:
    """Sortierschlüssel für vnb_id: numerisch, wenn möglich."""
    return (int(vnb_id), "") if vnb_id.isdigit() else (1 << 62, vnb_id)


def sortiert(ids) -> list[str]:
    return sorted(set(ids), key=id_schluessel)


def liste(text: str) -> list[str]:
    return [t for t in text.split("|") if t]


def text(ids) -> str:
    return "|".join(sortiert(ids))


@dataclass(frozen=True)
class Ablage:
    """Pfade aller Datendateien, standardmäßig data/ im Repo (oder $VNBDIGITALER_DATA)."""

    wurzel: Path

    @classmethod
    def standard(cls) -> "Ablage":
        env = os.environ.get("VNBDIGITALER_DATA")
        if env:
            return cls(Path(env))
        return cls(Path(__file__).resolve().parents[2] / "data")

    @property
    def vnb(self) -> Path:
        return self.wurzel / "vnb.csv"

    @property
    def plz(self) -> Path:
        return self.wurzel / "plz.csv"

    @property
    def plz_vnb(self) -> Path:
        return self.wurzel / "plz_vnb.csv"

    @property
    def geo(self) -> Path:
        return self.wurzel / "geo_vnb.csv"

    @property
    def geo_b(self) -> Path:
        """Ergebnisse der Stufe B je Geohash-6-Zelle (Zwischenstand, macht nach Abbruch weiter)."""
        return self.wurzel / "geo_b.csv"

    @property
    def layer(self) -> Path:
        """vnb_id → Kennung des Niederspannungs-Layers in vnbdigital (für die Rasterkacheln)."""
        return self.wurzel / "vnb_layer.csv"

    @property
    def cache(self) -> Path:
        """Nicht eingecheckt: Punktabfragen und Scan-Stand."""
        return self.wurzel / "cache"


def lies(pfad: Path) -> list[dict[str, str]]:
    if not pfad.exists():
        return []
    with pfad.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def schreibe(pfad: Path, felder: list[str], zeilen) -> None:
    """Schreibt atomar (erst .tmp, dann umbenennen), damit ein Abbruch nichts zerstört."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_suffix(pfad.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, felder, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(zeilen)
    tmp.replace(pfad)


def lies_paare(pfad: Path) -> dict[str, set[str]]:
    paare: dict[str, set[str]] = {}
    for r in lies(pfad):
        paare.setdefault(r["plz"], set()).add(r["vnb_id"])
    return paare


def schreibe_paare(pfad: Path, paare: dict[str, set[str]]) -> None:
    schreibe(
        pfad,
        PLZ_VNB_FELDER,
        ({"plz": p, "vnb_id": v} for p in sorted(paare) for v in sortiert(paare[p])),
    )


def lies_geo(pfad: Path) -> dict[str, tuple[list[str], str]]:
    return {r["geohash"]: (liste(r["vnb_ids"]), r["stufe"]) for r in lies(pfad)}


def schreibe_geo(pfad: Path, geo: dict[str, tuple[list[str], str]]) -> None:
    schreibe(
        pfad,
        GEO_FELDER,
        ({"geohash": g, "vnb_ids": text(ids), "stufe": st} for g, (ids, st) in sorted(geo.items())),
    )
