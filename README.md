# vnbdigitaler

[![Release und Pages](https://github.com/the78mole/vnbdigitaler/actions/workflows/release.yml/badge.svg)](https://github.com/the78mole/vnbdigitaler/actions/workflows/release.yml)
[![Tests](https://github.com/the78mole/vnbdigitaler/actions/workflows/test.yml/badge.svg)](https://github.com/the78mole/vnbdigitaler/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/code-MIT-blue)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-lightgrey)](DATA_LICENSE)
[![Renovate](https://img.shields.io/badge/renovate-enabled-brightgreen.svg)](https://renovatebot.com)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

Welcher Verteilnetzbetreiber ist für einen Netzanschluss zuständig? vnbdigitaler beantwortet das
aus der **PLZ** oder einer **GPS-Position** für ganz Deutschland, nur für die **Niederspannung**.
Ergebnis ist immer eine sortierte Liste von `vnb_id` ohne Doppelte:

- ein Eintrag: eindeutig,
- mehrere: Kandidaten, der Nutzer wählt aus (der Name steht auf der Stromrechnung),
- leer: unbekannt.

`vnb_id` ist die ID von [VNBdigital](https://www.vnbdigital.de/), z. B. `179` = ESTW Erlangen,
`1068` = Bayernwerk Netz. Mit ihr findet man die §14a-Netzentgelte in der
[Par14a-Database](https://the78mole.github.io/Par14a-Database/).

Es gibt keinen Server: Die Daten liegen als kleine JSON-Dateien („Pseudo-Datenbank“) auf GitHub
Pages und als SQLite-Datei zum Herunterladen. Gedacht für die Par14a-Database,
Wallbox-Oberflächen (Tinkerforge WARP4), Home Assistant, evcc und Menschen.

## Nutzung im Browser

**<https://the78mole.github.io/vnbdigitaler/>**

- PLZ eingeben, oder
- „Meinen Standort verwenden“ (Geolocation des Browsers), oder
- auf die Karte klicken.

Angezeigt werden Name und Website des Netzbetreibers, die Seiten zum Netzanschluss und zu den
Technischen Anschlussbedingungen (TAB) laut vnbdigital und, wenn die Par14a-Database den
Netzbetreiber kennt, das Preisblatt und die §14a-Netzentgelte. Direktlinks: `#plz=91058` oder `#punkt=49.2,11.6`.

## Für Geräte: am besten über die PLZ

Für Wallbox-Oberflächen (z. B. WARP4), evcc und ähnliche Geräte ist die **PLZ des
Netzanschlusses der empfohlene Weg**: keine Standortfreigabe, keine Geometrie, eine kleine Datei.

1. Nutzer gibt die PLZ ein, das Gerät lädt `daten/v1/plz/<plz>.json`.
2. Ein Eintrag in `vnb_ids` (bei 91 % der PLZ): fertig.
3. Mehrere Einträge (2, höchstens 3): Namen aus `vnb.json` (oder `vnb/<id>.json`) anzeigen, der
   Nutzer wählt seinen Netzbetreiber (er steht auf der Stromrechnung). Die gewählte `vnb_id`
   speichern.
4. Leere Liste oder HTTP 404: unbekannt, Netzbetreiber über die Namenssuche in `vnb.json` wählen
   lassen.

Die GPS-Position ist eine **optionale Ergänzung** für Geräte, die ihren Standort ohnehin kennen
(Home Assistant, Apps): über den Geohash-Index (eine Datei bis etwa 21 kB, keine Geometrie nötig)
oder genauer über die Netzgebiet-Polygone (bbox-Verzeichnis plus GeoJSON).

## Datenformat v1

Basis-URL: `https://the78mole.github.io/vnbdigitaler/daten/v1/`

| Pfad | Inhalt |
|---|---|
| `plz/<plz>.json` | `{"plz": "94469", "vnb_ids": ["135", "1068"], "stand": "2026-11-29"}` |
| `geo/<geohash4>.json` | `{"<geohash5 oder 6>": ["1068"], …}`, alle Zellen einer Geohash-4-Kachel |
| `vnb/<vnb_id>.json` | Stammdaten: `vnb_id, name, website, plz_sitz, ort_sitz, spannungsebenen, adresse, telefon, email, netzanschluss_url, tab_url, veroeffentlichungspflichtig, vnbdigital_url, abgerufen_am` |
| `vnb.json` | `[{"vnb_id": "179", "name": "…"}, …]` für die Namenssuche |
| `gebiete.json` | `[{"vnb_id", "name", "bbox": [w, s, o, n], "geojson": "gebiet/<vnb_id>.geojson"}, …]` |
| `gebiet/<vnb_id>.geojson` | Netzgebiet (Niederspannung) als GeoJSON-Feature, WGS84 |
| `meta.json` | Format, Version, Stand, Quellen, Lizenz, Kennzahlen |
| `../vnbdigitaler.sqlite` | alles in einer SQLite-Datei (auch im Release) |

Regeln:

- `vnb_ids` ist sortiert und ohne Doppelte: reine Ziffern-IDs numerisch zuerst, danach die
  neueren alphanumerischen IDs von vnbdigital (z. B. `errAw7zCn7jKMaxfy`) nach Codepunkt. Leere Liste oder HTTP 404 heißt
  „unbekannt“.
- **PLZ-Abfrage (empfohlen):** `plz/<plz>.json` laden, siehe oben.
- **GPS-Abfrage (optional):** Geohash der Länge 6 bilden, Kachel mit den ersten 4 Zeichen laden,
  erst den Geohash-6 nachsehen, dann die ersten 5 Zeichen.
- **GPS mit Polygonen (optional, am genauesten):** `gebiete.json` laden, nur die VNB behalten, deren `bbox` den Punkt
  enthält, deren GeoJSON laden und Punkt-in-Polygon prüfen. Dabei einen **Sicherheitsabstand
  von 25 m** einrechnen: Jeder VNB, dessen Gebiet näher als 25 m am Punkt liegt, ist Kandidat.
  Die Polygone stammen unverändert aus den Vektorkacheln der vnbdigital-Karte (volle
  Detailstufe, etwa 0,4 m).
- `v1` ändert sich nur kompatibel (neue Felder sind möglich). Ein inkompatibles Format bekommt den
  Pfad `v2`.
- Daten ändern sich höchstens vierteljährlich. Bitte mit `If-None-Match` (ETag) neu laden statt
  in einer Schleife abzufragen.

Die [API-Seite](https://the78mole.github.io/vnbdigitaler/api.html) beschreibt das für
Geräteentwickler: zuerst den PLZ-Weg, danach optional GPS mit Geohash-Code in JavaScript und C.

### Beispiele

```bash
curl -s https://the78mole.github.io/vnbdigitaler/daten/v1/plz/94469.json
# {"plz":"94469","vnb_ids":["135","1068"],"stand":"2026-11-29"}
```

```python
import json, urllib.request

BASIS = "https://the78mole.github.io/vnbdigitaler/daten/v1/"


def laden(pfad):
    return json.load(urllib.request.urlopen(BASIS + pfad))


def kandidaten(plz):
    """PLZ → [(vnb_id, name), …]; ein Eintrag = eindeutig, mehrere = Nutzer wählt."""
    namen = {v["vnb_id"]: v["name"] for v in laden("vnb.json")}
    try:
        ids = laden(f"plz/{plz}.json")["vnb_ids"]
    except urllib.error.HTTPError:
        ids = []
    return [(i, namen.get(i, i)) for i in ids]


print(kandidaten("94469"))  # [('135', 'Stadtwerke Deggendorf GmbH'), ('1068', 'Bayernwerk Netz GmbH')]
```

Optional über die GPS-Position (Geohash-Index):

```python
A = "0123456789bcdefghjkmnpqrstuvwxyz"


def geohash(lat, lon, n=6):
    la, lo, s, bit, v, even = [-90, 90], [-180, 180], "", 0, 0, True
    while len(s) < n:
        r, x = (lo, lon) if even else (la, lat)
        m = (r[0] + r[1]) / 2
        v = v * 2 + (x >= m)
        r[0 if x >= m else 1] = m
        even, bit = not even, bit + 1
        if bit == 5:
            s, bit, v = s + A[v], 0, 0
    return s


def vnb_ids(lat, lon):
    g = geohash(lat, lon)
    kachel = laden(f"geo/{g[:4]}.json")
    return kachel.get(g) or kachel.get(g[:5]) or []


print(vnb_ids(49.2, 11.6))  # ['1068']
```

```sql
-- vnbdigitaler.sqlite
SELECT plz, vnb_id, name, website FROM plz_netzbetreiber WHERE plz = '94469';
SELECT vnb_id FROM geo_vnb WHERE geohash IN ('u28pzu', 'u28pz');  -- erst 6, dann 5 Zeichen
```

```sql
-- Netzgebiete, deren bbox den Punkt enthält (danach Punkt-in-Polygon auf geojson)
SELECT vnb_id, geojson FROM gebiet WHERE 11.6 BETWEEN bbox_w AND bbox_o AND 49.2 BETWEEN bbox_s AND bbox_n;
```

Tabellen: `vnb`, `plz`, `plz_vnb`, `geo_vnb`, `gebiet` (bbox und GeoJSON je VNB), `meta`, dazu die
Sicht `plz_netzbetreiber`.

## Wie der Index entsteht

Details im [Konzept](docs/KONZEPT.md). Kurz:

1. **Stammdaten** (`vnbdigitaler vnb`): Die Liste aller Netzbetreiber kommt aus `vnb_vnbs`
   (eine Abfrage), danach je VNB die Stammdaten. `--scan` probiert stattdessen die IDs durch.
2. **PLZ-Index** (`vnbdigitaler plz`): Jede PLZ aus GeoNames wird in vnbdigital gesucht; für jeden
   Treffer kommen die Netzbetreiber (Niederspannung) und das umschließende Rechteck (`bbox`) der
   PLZ-Fläche.
3. **Netzgebiete** (`vnbdigitaler gebiete`): Die Karte von vnbdigital lädt die Netzgebiete auch
   als Vektorkacheln. Je VNB kommt die Fläche aus Zoom 10, die Grenzen in voller Detailstufe aus
   Zoom 14. Gespeichert wird ohne Vereinfachung und diff-freundlich (ein Punkt je Zeile, feste
   Reihenfolge) in `data/gebiete/<vnb_id>.geojson`.
4. **GPS-Index** (`vnbdigitaler geo`):
   - Stufe A: Für jede Geohash-5-Zelle die Vereinigung der `vnb_id` aller PLZ, deren `bbox` die
     Zelle schneidet. Eine sichere Obermenge, ohne zusätzliche Abfragen.
   - Stufe B (`--stufe-b`): Zellen mit mehreren Kandidaten werden in Geohash-6-Unterzellen
     geteilt und lokal mit den Netzgebiet-Polygonen geschnitten, ohne weitere Abfragen. Ein VNB
     zählt, wenn sein Gebiet näher als 25 m liegt (Sicherheitsabstand). Übernommen wird nur eine
     Teilmenge der Stufe A.
5. **Build** (`vnbdigitaler build`): Pseudo-Datenbank v1 und SQLite.

Die CSV-Dateien in [`data/`](data/) sind die Quelle der Wahrheit:

| Datei | Spalten |
|---|---|
| `vnb.csv` | `vnb_id, name, website, plz_sitz, ort_sitz, spannungsebenen, adresse, telefon, email, netzanschluss_url, tab_url, veroeffentlichungspflichtig, abgerufen_am` |
| `plz.csv` | `plz, ort, bbox_w, bbox_s, bbox_o, bbox_n, abgerufen_am` (leeres `bbox`: vnbdigital kennt die PLZ nicht) |
| `plz_vnb.csv` | `plz, vnb_id` |
| `geo_vnb.csv` | `geohash, vnb_ids` (`\|`-Liste), `stufe` (`A`/`B`) |
| `gebiete/<vnb_id>.geojson` | Netzgebiet (Niederspannung) je VNB, ein Punkt je Zeile |
| `gebiete.csv` | `vnb_id, name, abgerufen_am, zoom, kacheln_grob, kacheln_fein, punkte` |

Nur die Netzgebiete und den GPS-Index erneuert der von Hand startbare Workflow
[`gebiete.yml`](.github/workflows/gebiete.yml). Ein voller Abruf dauert etwa 19 Stunden. Jeder
Lauf hat deshalb ein Zeitbudget von 5 Stunden, schreibt seinen Stand auf den Branch
`daten/netzgebiete` und aktualisiert dort einen Pull Request. Ein erneuter Start macht weiter.

Vierteljährlich (und von Hand startbar) holt der Workflow
[`crawl.yml`](.github/workflows/crawl.yml) die Daten neu und legt einen Pull Request mit einem
Bericht über neue, weggefallene und geänderte Zuordnungen an. Nach dem Merge baut
[`release.yml`](.github/workflows/release.yml) Pages und ein Release mit der SQLite-Datei.

Der Crawler fragt höchstens etwa 1,7-mal pro Sekunde, nie parallel, mit dem User-Agent
`vnbdigitaler/<version> (+https://github.com/the78mole/vnbdigitaler)`, und macht nach einem
Abbruch weiter.

## Entwicklung

```bash
uv sync
uv run pytest --cov                 # Tests ohne Netz, inkl. Datenprüfung und Stichproben
uv run vnbdigitaler plz --nur 91058,94469
uv run vnbdigitaler plz             # alle PLZ, ca. 3–4 h
uv run vnbdigitaler vnb             # Stammdaten aller ca. 800 VNB, ca. 10 min
uv run vnbdigitaler geo             # Stufe A und Zusammenführen
uv run vnbdigitaler gebiete         # Netzgebiete in voller Detailstufe, ca. 19 h, macht nach Abbruch weiter
uv run vnbdigitaler geo --stufe-b   # Stufe B aus den Polygonen, wenige Minuten, ohne Abfragen
uv run vnbdigitaler build           # nach web/public/daten
```

```bash
cd web
npm ci
npm run dev        # SPA lokal, braucht vorher "vnbdigitaler build"
npm test
```

`pre-commit install` richtet Ruff, ESLint und Prettier ein (ESLint/Prettier brauchen vorher
`npm --prefix web ci`). `--commit N` beim Crawler committet alle N Zwischenstände `data/`
(mit `Signed-off-by`).

## Lizenzen und Namensnennung

- **Code:** [MIT](LICENSE).
- **Daten** (`data/`, die Dateien unter `daten/v1/`, `vnbdigitaler.sqlite`):
  [CC BY 4.0](DATA_LICENSE). Bitte nennen:
  **„vnbdigitaler (the78mole), CC BY 4.0“**, Quellen
  [vnbdigital.de](https://www.vnbdigital.de/) und [GeoNames](https://www.geonames.org/)
  (CC BY 4.0).
- Kartenkacheln in der SPA: © [OpenStreetMap](https://www.openstreetmap.org/copyright)-Mitwirkende.

Die Daten sind ohne Gewähr. Verbindlich ist, was der Netzbetreiber selbst veröffentlicht.

Die frühere Streamlit/PostgreSQL-Version liegt im Tag `legacy-streamlit`.
