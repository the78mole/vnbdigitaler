"""Zugriff auf vnbdigital.de: gedrosselt, nacheinander, mit eigenem User-Agent."""

import sys
import time
from typing import Any

import requests
from vnbdigital_client import VNBDigitalClient

from . import __version__

USER_AGENT = f"vnbdigitaler/{__version__} (+https://github.com/the78mole/vnbdigitaler)"
SPANNUNG = ["Niederspannung"]

VNB_QUERY = """query ($id: ID!) { vnb_vnb(id: $id) { ... on vnb_VNB {
  _id name types website postcode city address phone contact publicRequired
  services { type { type } activated options } } } }"""


class Gedrosselt(VNBDigitalClient):
    """VNBDigitalClient mit Mindestabstand zwischen Abfragen, Wiederholung und User-Agent.

    `abstand` ist die Zeit zwischen zwei Abfragen in Sekunden (Vorgabe 0,6 s, also höchstens
    etwa 1,7 Abfragen/s). Es wird nie parallel abgefragt.
    """

    def __init__(self, abstand: float = 0.6, versuche: int = 5, timeout: int = 30) -> None:
        super().__init__(timeout=timeout)
        if abstand < 0.5:
            raise ValueError("abstand unter 0,5 s ist zu schnell (höchstens 2 Abfragen/s)")
        self.abstand = abstand
        self.versuche = versuche
        self.anzahl = 0
        self._letzte = 0.0
        self._sitzung = requests.Session()
        self._sitzung.headers.update({"User-Agent": USER_AGENT, "Content-Type": "application/json"})

    def _warten(self) -> None:
        rest = self._letzte + self.abstand - time.monotonic()
        if rest > 0:
            time.sleep(rest)
        self._letzte = time.monotonic()

    def _execute(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"query": query, "variables": variables or {}}
        for versuch in range(self.versuche):
            self._warten()
            self.anzahl += 1
            try:
                r = self._sitzung.post(self.api_url, json=payload, timeout=self.timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                r.raise_for_status()
                ergebnis = r.json()
            except (requests.RequestException, ValueError) as e:
                if versuch == self.versuche - 1:
                    raise ConnectionError(f"vnbdigital nicht erreichbar: {e}") from e
                pause = 10 * 2**versuch
                print(f"  Fehler ({e}), neuer Versuch in {pause} s", file=sys.stderr)
                time.sleep(pause)
                continue
            if "errors" in ergebnis:
                meldung = "; ".join(f.get("message", str(f)) for f in ergebnis["errors"])
                raise RuntimeError(f"GraphQL: {meldung}")
            return ergebnis.get("data") or {}
        raise AssertionError("unerreichbar")  # pragma: no cover

    # --- schmale Helfer, auf die die Crawler aufbauen -------------------------------------

    def vnb(self, vnb_id: str) -> dict[str, Any] | None:
        try:
            return self._execute(VNB_QUERY, {"id": str(vnb_id)}).get("vnb_vnb")
        except RuntimeError:
            return None  # unbekannte ID: vnbdigital meldet einen GraphQL-Fehler

    def plz(self, plz: str) -> tuple[str | None, list[float] | None, set[str]]:
        """(ort, bbox [w,s,o,n], {vnb_id}) laut vnbdigital; ort None, wenn die PLZ unbekannt ist."""
        treffer = [t for t in self.search(plz) if t.type == "POSTCODE" and t.title == plz]
        ort, box, ids = None, None, set()
        for t in treffer:
            d = self.search_by_postcode(t.id, voltage_types=SPANNUNG) or {}
            ids |= {str(v["_id"]) for v in d.get("vnbs") or []}
            ort = ort or t.subtitle or d.get("name") or ""
            b = d.get("bbox")
            if b and len(b) == 4:
                b = [float(x) for x in b]
                box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        return ort, box, ids

    def punkt(self, lat: float, lon: float) -> set[str]:
        d = self.search_by_coordinates(f"{lat:.6f},{lon:.6f}", voltage_types=SPANNUNG) or {}
        return {str(v["_id"]) for v in d.get("vnbs") or []}
