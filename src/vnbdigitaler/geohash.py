"""Geohash ohne Abhängigkeiten, rechnet mit ganzzahligen Gitterindizes.

Ein Geohash der Länge n hat 5·n Bits, abwechselnd Länge und Breite, beginnend mit der Länge.
Länge 5: 13 Bits Länge, 12 Bits Breite, Zelle 0,0439° × 0,0439° (etwa 3,2 × 4,9 km).
Länge 6: 15 Bits Länge, 15 Bits Breite, Zelle 0,0110° × 0,0055° (etwa 0,8 × 0,6 km).
"""

from collections.abc import Iterator

ALPHABET = "0123456789bcdefghjkmnpqrstuvwxyz"
_INDEX = {c: i for i, c in enumerate(ALPHABET)}


def bits(laenge: int) -> tuple[int, int]:
    """(Bits für die Länge, Bits für die Breite) bei dieser Geohash-Länge."""
    n = 5 * laenge
    return (n + 1) // 2, n // 2


def zellgroesse(laenge: int) -> tuple[float, float]:
    """(Breite in Grad Länge, Höhe in Grad Breite) einer Zelle."""
    bx, by = bits(laenge)
    return 360.0 / (1 << bx), 180.0 / (1 << by)


def _verschraenken(ix: int, iy: int, laenge: int) -> str:
    bx, by = bits(laenge)
    wert = 0
    for i in range(5 * laenge):
        # Bit i (von oben): gerade = Länge, ungerade = Breite
        if i % 2 == 0:
            b = (ix >> (bx - 1 - i // 2)) & 1
        else:
            b = (iy >> (by - 1 - i // 2)) & 1
        wert = (wert << 1) | b
    return "".join(ALPHABET[(wert >> (5 * (laenge - 1 - k))) & 31] for k in range(laenge))


def _entschraenken(gh: str) -> tuple[int, int]:
    laenge = len(gh)
    bx, by = bits(laenge)
    wert = 0
    for c in gh:
        wert = (wert << 5) | _INDEX[c]
    ix = iy = 0
    for i in range(5 * laenge):
        b = (wert >> (5 * laenge - 1 - i)) & 1
        if i % 2 == 0:
            ix = (ix << 1) | b
        else:
            iy = (iy << 1) | b
    assert ix < (1 << bx) and iy < (1 << by)  # noqa: S101  interne Invariante
    return ix, iy


def gueltig(gh: str) -> bool:
    return 1 <= len(gh) <= 12 and all(c in _INDEX for c in gh)


def index(lat: float, lon: float, laenge: int) -> tuple[int, int]:
    """Gitterindex (ix, iy) der Zelle, in der der Punkt liegt."""
    bx, by = bits(laenge)
    dx, dy = zellgroesse(laenge)
    ix = min(int((lon + 180.0) // dx), (1 << bx) - 1)
    iy = min(int((lat + 90.0) // dy), (1 << by) - 1)
    return ix, iy


def encode(lat: float, lon: float, laenge: int = 6) -> str:
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"Koordinate außerhalb des gültigen Bereichs: {lat}, {lon}")
    return _verschraenken(*index(lat, lon, laenge), laenge)


def aus_index(ix: int, iy: int, laenge: int) -> str:
    return _verschraenken(ix, iy, laenge)


def bbox(gh: str) -> tuple[float, float, float, float]:
    """(west, süd, ost, nord) der Zelle."""
    ix, iy = _entschraenken(gh)
    dx, dy = zellgroesse(len(gh))
    w, s = -180.0 + ix * dx, -90.0 + iy * dy
    return w, s, w + dx, s + dy


def mitte(gh: str) -> tuple[float, float]:
    """(lat, lon) der Zellmitte."""
    w, s, o, n = bbox(gh)
    return (s + n) / 2, (w + o) / 2


def kinder(gh: str) -> list[str]:
    return [gh + c for c in ALPHABET]


def zellen_in_bbox(w: float, s: float, o: float, n: float, laenge: int) -> Iterator[str]:
    """Alle Zellen, die das Rechteck schneiden oder berühren."""
    ix0, iy0 = index(s, w, laenge)
    ix1, iy1 = index(n, o, laenge)
    for ix in range(ix0, ix1 + 1):
        for iy in range(iy0, iy1 + 1):
            yield _verschraenken(ix, iy, laenge)
