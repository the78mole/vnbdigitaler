"""Kommandozeile: vnbdigitaler {vnb,plz,geo,build}."""

import argparse
import subprocess
import sys
from pathlib import Path

from . import build, crawl, daten, gebiete, geo, raster
from .api import Gedrosselt


def _git_commit(nachricht: str):
    """Hook für --commit: Zwischenstand von data/ committen (Signed-off-by)."""

    def commit() -> None:
        subprocess.run(["git", "add", "data/"], check=False)  # noqa: S607  feste git-Befehle
        r = subprocess.run(["git", "diff", "--cached", "--quiet", "--", "data/"], check=False)  # noqa: S607  feste git-Befehle
        if r.returncode:
            subprocess.run(["git", "commit", "-q", "-s", "-m", nachricht, "--", "data/"], check=False)  # noqa: S603, S607  feste git-Befehle

    return commit


def _ausgabe(bericht, pfad: str | None) -> None:
    md = bericht.markdown()
    print(md)
    if pfad:
        Path(pfad).write_text(md + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vnbdigitaler", description=__doc__)
    ap.add_argument("--data", help="Datenverzeichnis (Vorgabe: data/ im Repo)")
    ap.add_argument("--abstand", type=float, default=0.6, help="Sekunden zwischen Abfragen (min. 0,5)")
    ap.add_argument("--bericht", help="Bericht zusätzlich als Markdown hierhin schreiben")
    ap.add_argument(
        "--commit", type=int, default=0, metavar="N", help="alle N Zwischenstände data/ mit git committen (0 = nie)"
    )
    sub = ap.add_subparsers(dest="befehl", required=True)

    p = sub.add_parser("vnb", help="Stammdaten aller VNB (Liste aus vnb_vnbs)")
    p.add_argument("--alter", type=int, default=80, help="VNB neu abfragen, wenn älter als so viele Tage")
    p.add_argument("--scan", action="store_true", help="statt der Liste die IDs 1..--bis durchprobieren")
    p.add_argument("--bis", type=int, default=9000)
    p.add_argument("--fehlende", action="store_true", help="nur vnb_id aus plz_vnb.csv, die in vnb.csv fehlen")

    p = sub.add_parser("plz", help="PLZ-Index")
    p.add_argument("--alter", type=int, default=90, help="PLZ neu abfragen, wenn älter als so viele Tage")
    p.add_argument("--nur", help="nur diese PLZ, durch Komma getrennt")
    p.add_argument("--geonames", help="lokale DE.txt statt Download")

    p = sub.add_parser("gebiete", help="Netzgebiete (Niederspannung) als Polygone aus den Vektorkacheln")
    p.add_argument("--alter", type=int, default=80, help="neu laden, wenn älter als so viele Tage")
    p.add_argument("--nur", help="nur diese vnb_id, durch Komma getrennt")

    p = sub.add_parser("geo", help="GPS-Index (Stufe A immer, Stufe B mit --stufe-b)")
    p.add_argument("--stufe-b", action="store_true", help="Zellen mit mehreren Kandidaten verfeinern")
    p.add_argument("--max-zellen", type=int, help="höchstens so viele Geohash-5-Zellen verfeinern")
    p.add_argument(
        "--methode",
        choices=["gebiete", "kacheln", "punkte"],
        default="gebiete",
        help="Stufe B aus den Netzgebiet-Polygonen (Vorgabe, ohne Abfragen), Rasterkacheln oder Punkten",
    )

    p = sub.add_parser("build", help="Pseudo-Datenbank v1 und SQLite bauen")
    p.add_argument("--ziel", default="web/public/daten", help="Zielverzeichnis (Vorgabe web/public/daten)")

    a = ap.parse_args(argv)
    ablage = daten.Ablage(Path(a.data)) if a.data else daten.Ablage.standard()

    hook = None
    if a.commit:
        zaehler = {"n": 0}
        commit = _git_commit(f"data: Zwischenstand {a.befehl}")

        def hook() -> None:
            zaehler["n"] += 1
            if zaehler["n"] % a.commit == 0:
                commit()

    if a.befehl == "build":
        kennzahlen = build.baue(ablage, Path(a.ziel))
        for k, v in kennzahlen.items():
            print(f"{k}: {v}")
        return 0

    if a.befehl == "geo" and not a.stufe_b:
        _ausgabe(geo.baue_geo(ablage), a.bericht)
        return 0

    if a.befehl == "geo" and a.methode == "gebiete":
        n, hinweise = gebiete.stufe_b_aus_gebieten(ablage)
        bericht = geo.baue_geo(ablage)
        bericht.hinweise += hinweise
        print(f"{n} Zellen aus den Netzgebieten verfeinert", file=sys.stderr)
        _ausgabe(bericht, a.bericht)
        return 0

    client = Gedrosselt(abstand=a.abstand)
    if a.befehl == "gebiete":
        nur = a.nur.split(",") if a.nur else None
        n, hinweise = gebiete.crawl_gebiete(client, ablage, alter_tage=a.alter, nur=nur, nach_vnb=hook)
        print(f"{n} Netzgebiete geladen, {client.anzahl} Abfragen", file=sys.stderr)
        text = "\n".join(f"- {h}" for h in hinweise)
        print(text)
        if a.bericht:
            Path(a.bericht).write_text(text + "\n", encoding="utf-8")
        return 0
    if a.befehl == "vnb" and not a.scan and not a.fehlende:
        bericht = crawl.crawl_vnb_liste(client, ablage, alter_tage=a.alter, nach_zwischenstand=hook)
    elif a.befehl == "vnb":
        bericht = crawl.crawl_vnb(
            client, ablage, bis=a.bis, alter_tage=a.alter, nur_fehlende=a.fehlende, nach_zwischenstand=hook
        )
    elif a.befehl == "plz":
        liste = a.nur.split(",") if a.nur else crawl.geonames_plz(a.geonames)
        bericht = crawl.crawl_plz(client, ablage, liste, alter_tage=a.alter, nur=bool(a.nur), nach_zwischenstand=hook)
    else:
        verfeinern = raster.crawl_raster if a.methode == "kacheln" else geo.crawl_b
        n, hinweise = verfeinern(client, ablage, max_zellen=a.max_zellen, nach_zwischenstand=hook)
        bericht = geo.baue_geo(ablage)
        bericht.hinweise += hinweise
        print(f"{n} Zellen verfeinert", file=sys.stderr)
    print(f"{client.anzahl} Abfragen an vnbdigital", file=sys.stderr)
    _ausgabe(bericht, a.bericht)
    return 1 if bericht.fehler else 0


if __name__ == "__main__":
    sys.exit(main())
