"""Bericht über neue, weggefallene und geänderte Zuordnungen zwischen zwei Ständen von data/."""

from dataclasses import dataclass, field

from . import daten


def _stand(ablage: daten.Ablage) -> dict:
    return {
        "vnb": {r["vnb_id"]: (r["name"], r["website"], r["spannungsebenen"]) for r in daten.lies(ablage.vnb)},
        "plz": {p: frozenset(v) for p, v in daten.lies_paare(ablage.plz_vnb).items()},
        "geo": {g: frozenset(ids) for g, (ids, _) in daten.lies_geo(ablage.geo).items()},
    }


@dataclass
class Bericht:
    alt: dict
    neu: dict = field(default_factory=dict)
    fehler: list[str] = field(default_factory=list)
    hinweise: list[str] = field(default_factory=list)

    @classmethod
    def vorher(cls, ablage: daten.Ablage) -> "Bericht":
        return cls(alt=_stand(ablage))

    def nachher(self, ablage: daten.Ablage) -> None:
        self.neu = _stand(ablage)

    def unterschiede(self, art: str) -> tuple[list[str], list[str], list[str]]:
        a, n = self.alt.get(art, {}), self.neu.get(art, {})
        neu = sorted(set(n) - set(a), key=daten.id_schluessel)
        weg = sorted(set(a) - set(n), key=daten.id_schluessel)
        geaendert = sorted((k for k in set(a) & set(n) if a[k] != n[k]), key=daten.id_schluessel)
        return neu, weg, geaendert

    def markdown(self, beispiele: int = 30) -> str:
        zeilen = ["## Bericht vnbdigitaler", ""]
        namen = {k: v[0] for k, v in {**self.alt.get("vnb", {}), **self.neu.get("vnb", {})}.items()}

        def ids(s) -> str:
            return ", ".join(f"{i} ({namen.get(i, '?')})" for i in daten.sortiert(s)) or "–"

        for art, titel in (("vnb", "Netzbetreiber"), ("plz", "PLZ → vnb_id"), ("geo", "Geohash → vnb_id")):
            neu, weg, geaendert = self.unterschiede(art)
            zeilen.append(f"### {titel}: {len(neu)} neu, {len(weg)} weggefallen, {len(geaendert)} geändert")
            a, n = self.alt.get(art, {}), self.neu.get(art, {})
            for marke, liste in (("neu", neu), ("weg", weg), ("geändert", geaendert)):
                for k in liste[:beispiele]:
                    if art == "vnb":
                        zeilen.append(f"- {marke}: {k} {(n.get(k) or a.get(k))[0]}")
                    elif marke == "geändert":
                        zeilen.append(f"- {marke}: {k}: {ids(a[k])} → {ids(n[k])}")
                    else:
                        zeilen.append(f"- {marke}: {k}: {ids(n.get(k) or a.get(k))}")
                if len(liste) > beispiele:
                    zeilen.append(f"- … und {len(liste) - beispiele} weitere ({marke})")
            zeilen.append("")
        unbekannt = {v for s in self.neu.get("plz", {}).values() for v in s} - set(self.neu.get("vnb", {}))
        if unbekannt:
            liste = ", ".join(daten.sortiert(unbekannt))
            zeilen += [f"### vnb_id ohne Stammdaten (`vnbdigitaler vnb --fehlende`): {liste}", ""]
        if self.hinweise:
            zeilen += ["### Hinweise", *(f"- {h}" for h in self.hinweise[:100]), ""]
        if self.fehler:
            zeilen.append(f"### {len(self.fehler)} Fehler (beim nächsten Lauf erneut)")
            zeilen += [*(f"- {f}" for f in self.fehler[:50]), ""]
        return "\n".join(zeilen)
