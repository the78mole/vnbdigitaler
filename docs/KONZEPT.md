# Konzept: Netzbetreiber aus PLZ oder GPS-Position finden

Übernommen aus der Par14a-Database (Entwurf vom 2026-11-29) und an dieses Repository angepasst.

## Ziel

Zwei Indizes, die aus einem Ort die möglichen Verteilnetzbetreiber liefern:

| Index | Eingabe | Ausgabe |
|---|---|---|
| PLZ-Index | PLZ des Netzanschlusses (5 Ziffern) | Liste eindeutiger `vnb_id` |
| GPS-Index | Breite, Länge (WGS84) | Liste eindeutiger `vnb_id` |

Vertrag für beide:

- Das Ergebnis ist eine **sortierte Liste ohne Doppelte**. Jede `vnb_id` ist die vnbdigital-ID und
  steht in `data/vnb.csv`. Ein Test prüft das wie einen Fremdschlüssel.
- Die Liste ist eine **Kandidatenliste**: Der richtige Netzbetreiber ist dabei, es können aber
  weitere dabei sein. Bei genau einem Eintrag ist die Zuordnung eindeutig. Bei mehreren wählt der
  Nutzer aus (Name steht auf der Stromrechnung).
- Leere Liste heißt „unbekannt“, nicht „kein Netzbetreiber“.
- Nur **Niederspannung**: Wärmepumpen und Wallboxen nach §14a hängen dort.

Nutzer: die [Par14a-Database](https://github.com/the78mole/Par14a-Database) (§14a-Netzentgelte je
`vnb_id`), Wallbox-Oberflächen (z. B. Tinkerforge WARP4), Home Assistant, evcc und Menschen über
die SPA.

vnbdigital behandeln wir als frei verfügbare Daten: Verteilnetzbetreiber sind zur Veröffentlichung
ihres Netzgebiets verpflichtet. Wir holen die Daten und bauen daraus eine eigene, saubere
Datenbank.

## Was vnbdigital hergibt (geprüft am 2026-11-29)

| Abfrage | Ergebnis | Brauchbar |
|---|---|---|
| `vnb_search(searchTerm)` | Treffer `POSTCODE` (mit internem `postcodeId`) und `LOCATION` (mit Koordinaten) | ja; je Suche nur etwa 5 PLZ, zum Aufzählen aller PLZ nicht geeignet |
| `vnb_postcode(id)` mit Filter `voltageTypes: ["Niederspannung"]` | `vnbs[]._id`, dazu `bbox` der PLZ-Fläche | ja, Kern des PLZ-Index |
| `vnb_coordinates("lat,lon")` mit gleichem Filter | `vnbs[]._id` am Punkt | ja, für Einzelprüfungen |
| `vnbs[].layerUrl` mit Filter Niederspannung | `PROXY_PARAMS` des NS-Layers je VNB | ja, Kern der Stufe B |
| Kachel-Cache (WMS-C, EPSG:4326) | PNG-Kacheln des Netzgebiets je Layer | ja, Kern der Stufe B |
| `vnb_vnbs` ohne Argumente | Liste aller VNB (`_id`, `name`), 814 Stück | ja, statt IDs durchprobieren |
| `vnb_vnb(id)` | Stammdaten (Name, Website, Sitz, Spannungsebenen) | ja, IDs werden durchprobiert |
| `vnb_postcodes(code)` (im Client `search_postcode`) | Fehler: Feld gibt es nicht mehr | nein |
| Geoserver `VNBGeoFeatures` als WFS (Polygone) | `403 Not Authorized` | nein |
| Geoserver als WMS (frei wählbare bbox) | HTTP 400, nur rasterbündige Kacheln | über den Kachel-Cache |

Es gibt Lücken: Der Punkt `49.5510,11.1101` liefert eine leere Liste.

Feste Stichproben (Tests): `91058 → [179]`, `80331 → [7248]`, `94469 → [135, 1068]`,
`91126 → [479, 581]`, `92637 → [1068, 7747]`, Punkt `49.2,11.6 → [1068]`.

## Index 1: PLZ → `vnb_id`

vnbdigital kann die PLZ nicht aufzählen. Die Liste kommt von GeoNames Postal Codes DE
(CC BY 4.0, 10.815 fünfstellige PLZ, darunter Postfach-PLZ, die vnbdigital nicht kennt). Jede PLZ
wird in vnbdigital gesucht; nur ein `POSTCODE`-Treffer mit genau dieser PLZ zählt. Für jeden
Treffer werden die Netzbetreiber (Niederspannung) und die `bbox` abgefragt.

Ablage: `data/plz.csv` (eine Zeile je PLZ, leeres `bbox` = vnbdigital kennt die PLZ nicht) und
`data/plz_vnb.csv` (eine Zeile je Paar).

`vnbdigitaler plz` fragt nur PLZ ab, deren `abgerufen_am` älter als `--alter` Tage ist, speichert
alle 50 PLZ und macht nach einem Abbruch weiter. Zwei Abfragen je PLZ, bei 0,6 s Abstand rund
3–4 Stunden für alle.

## Index 2: GPS → `vnb_id`

Polygone gibt es nicht. Der Index entsteht deshalb in zwei Stufen auf einem Geohash-Raster.

### Stufe A: Obermenge aus den PLZ-Flächen (ohne Abfragen)

Für jede Geohash-5-Zelle (etwa 3,2 × 4,9 km) die Vereinigung der `vnb_id` aller PLZ, deren `bbox`
die Zelle schneidet. Weil jede PLZ-Fläche in ihrer `bbox` liegt, ist der richtige Netzbetreiber
sicher dabei, solange Index 1 vollständig ist. Es kommen aber Nachbarn dazu, weil sich die
Rechtecke überlappen.

### Stufe B: Verfeinern mit Rasterkacheln der Netzgebiete

Polygone gibt es nicht, aber Rasterkacheln je Netzbetreiber (geprüft am 2026-11-29):

- Mit dem Filter `voltageTypes: ["Niederspannung"]` liefert vnbdigital je VNB eine `layerUrl`,
  deren `PROXY_PARAMS` nur das Niederspannungsgebiet enthält (Bayernwerk hat getrennte Layer für
  HS, MS und NS). Die Kennung fällt beim PLZ-Abruf mit ab und steht in `data/vnb_layer.csv`.
- Der Kachel-Cache unter `https://www.vnbdigital.de/mapproxy/geoserver` (GeoWebCache, WMS-C,
  EPSG:4326) hat auf Zoomstufe 12 Kacheln von 0,0439453125° × 0,0439453125°, **genau eine
  Geohash-5-Zelle** mit demselben Ursprung. Eine Kachel mit 256 × 256 px hat etwa 15 m pro Pixel;
  jede Geohash-6-Unterzelle ist ein Block von 64 × 32 px.
- Im Netzgebiet ist die Kachel grau gefüllt, außerhalb transparent, der Rand ist schwarz.

Ablauf:

1. Nur Zellen mit mehreren Kandidaten werden verfeinert.
2. Je Kandidat aus Stufe A wird die Kachel der Zelle geladen. Eine Unterzelle bekommt jeden
   Kandidaten, dessen Fläche dort mindestens 4 gefüllte Pixel hat. Das Ergebnis ist damit immer
   eine **Teilmenge der Stufe A**.
3. Hat kein Kandidat Fläche in der Unterzelle: Stufe A bleibt stehen (lieber zu viele als keiner).
4. Fehlt für einen Kandidaten der Layer oder schlägt eine Kachel fehl, bleibt er überall dort
   Kandidat, wo ein anderer Kandidat Fläche hat.

Aufwand: rund 15.300 Zellen mit mehreren Kandidaten × etwa 2,4 Kandidaten, also rund 37.000
Kacheln, bei 0,6 s Abstand etwa 6 Stunden. Die erste Idee mit Punktabfragen (Mitte und Ecken
jeder Geohash-6-Unterzelle über `vnb_coordinates`) hätte rund 1 Mio. Abfragen gebraucht, etwa
7 Tage, und kleine Netzgebiete zwischen den Punkten übersehen. Sie steht als
`--methode punkte` noch zur Verfügung.

Fertige Unterzellen stehen in `data/geo_b.csv` (mit den Kandidaten aus Stufe A, gegen die sie
geprüft wurden), ausgewertete Kacheln in `data/cache/kacheln.csv` (nicht eingecheckt). Ändert
sich Stufe A für eine Zelle, wird sie neu verfeinert.

### Ablage und Abfrage

`data/geo_vnb.csv`: `geohash,vnb_ids,stufe` mit `vnb_ids` als `|`-Liste und `stufe` gleich `A`
oder `B`. Eine Geohash-5-Zelle wird nur dann in 32 Geohash-6-Zeilen aufgeteilt, wenn alle
Unterzellen verfeinert sind und nicht alle dasselbe Ergebnis haben. Sonst steht eine Zeile für die
Geohash-5-Zelle da.

Abfrage: Geohash-6 des Punktes bilden, nachsehen, sonst die ersten 5 Zeichen. Das ist in jeder
Sprache ein paar Zeilen und auch auf einem ESP32 machbar.

## Auslieferung

Format v1 auf GitHub Pages und als SQLite, siehe [README](../README.md#datenformat-v1). Ein Gerät
holt zwei kleine Dateien: zuerst PLZ oder Kachel, danach die Stammdaten des gewählten
Netzbetreibers, und bei der §14a-Frage die Daten aus der Par14a-Database. Bei einem erneuten Abruf
reicht `If-None-Match`.

## Offene Punkte

1. PLZ-Polygone aus OpenStreetMap (ODbL) würden Stufe A genauer machen, aber die ODbL verlangt
   Weitergabe unter gleichen Bedingungen. Deshalb nicht in die CC-BY-Daten übernehmen.
2. `vnbdigital-client`: `search_postcode` reparieren (das Feld `vnb_postcodes` gibt es nicht
   mehr). Eine Funktion „PLZ → `vnb_id`-Liste“ und „Punkt → `vnb_id`-Liste“ direkt im Client
   wäre praktisch; einen eigenen User-Agent sollte der Client auch annehmen.
