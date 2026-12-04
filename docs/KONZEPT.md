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
| `vnb_vnb { layerUrl bbox }` | Kartenlayer aller Spannungsebenen des VNB, bbox | ja, für die Netzgebiete |
| Kachel-Cache als Mapbox Vector Tile (EPSG:900913) | Netzgebiet-Polygone je Kachel mit `vnbId` und `voltageTypes` | ja, Kern der Netzgebiete und der Stufe B |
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

Der Index entsteht in zwei Stufen auf einem Geohash-Raster: Stufe A aus den PLZ-Rechtecken, Stufe B
aus den Netzgebiet-Polygonen.

### Stufe A: Obermenge aus den PLZ-Flächen (ohne Abfragen)

Für jede Geohash-5-Zelle (etwa 3,2 × 4,9 km) die Vereinigung der `vnb_id` aller PLZ, deren `bbox`
die Zelle schneidet. Weil jede PLZ-Fläche in ihrer `bbox` liegt, ist der richtige Netzbetreiber
sicher dabei, solange Index 1 vollständig ist. Es kommen aber Nachbarn dazu, weil sich die
Rechtecke überlappen.

### Netzgebiete als Polygone

Einen Polygon-Export bietet vnbdigital nicht an, und der WFS antwortet mit 403. Die Karte auf
vnbdigital.de lädt den Layer `VNBGeoFeatures` aber nicht nur als Bild, sondern auch als
**Mapbox Vector Tile** (WMS-C über den Kachel-Cache `https://www.vnbdigital.de/mapproxy/geoserver`,
`FORMAT=application/vnd.mapbox-vector-tile`, `SRS=EPSG:900913`, rasterbündige XYZ-Kacheln).
Jedes Feature trägt `properties.vnbId`, `properties.voltageTypes` und die Fläche.

Gespeichert werden die Netzgebiete so genau, wie vnbdigital sie ausliefert. Der Kachel-Server
dünnt die Grenzen auf niedrigen Zoomstufen aus. Gemessen am 2026-12-04 an einer Grenzkachel von
ESTW: Zoom 13 → 14 verschiebt die Grenze um 0,4 m, Zoom 16 → 17 nur noch um 0,06 m. Zoom 14 ist
damit praktisch die volle Detailstufe (eine Kacheleinheit sind dort etwa 0,4 m).

`vnbdigitaler gebiete` arbeitet in zwei Durchgängen:

1. **Grob:** je VNB `layerUrl` und `bbox` (`vnb_vnb`), dann alle Kacheln der bbox auf Zoom 10
   (rund 5.900 Kacheln für alle VNB, etwa 1 Stunde). Ergibt die Fläche jedes VNB.
2. **Fein:** auf Zoom 14 nur die Kacheln, durch die eine Grenze läuft (die eigene oder die eines
   anderen VNB, damit Enklaven erhalten bleiben; 30 m Puffer um die groben Grenzen). In diesen
   Kacheln ersetzt die feine Geometrie die grobe. Außerhalb ist die grobe Fläche exakt, weil
   dort keine Grenze verläuft. Rund 110.000 Kacheln, etwa 18 Stunden.

Es gibt keine eigene Vereinfachung. Die Dateien `data/gebiete/<vnb_id>.geojson` sind auf einen
kleinen Diff ausgelegt: immer ein MultiPolygon, 6 Nachkommastellen (etwa 0,1 m), ein Punkt je
Zeile, Außenringe gegen und Löcher im Uhrzeigersinn, jeder Ring beginnt an seinem kleinsten Punkt,
Löcher und Polygone sind sortiert. Gleiche Daten ergeben denselben Text, eine verschobene Grenze
ändert nur ihre Zeilen. Abrufdatum, Zoomstufe, Kachel- und Punktzahl stehen getrennt in
`data/gebiete.csv`. Der Lauf macht nach einem Abbruch weiter (`data/cache/grob/` und
`gebiete.csv`), mit `--max-minuten` endet er sauber nach einem Zeitbudget.

Veröffentlicht werden die Polygone als `daten/v1/gebiet/<vnb_id>.geojson`, dazu das Verzeichnis
`daten/v1/gebiete.json` mit `vnb_id`, `name`, `bbox` und Pfad. Ein Client filtert über die bbox
vor und prüft nur die passenden Polygone (Punkt-in-Polygon). In der SQLite steht dasselbe in der
Tabelle `gebiet` mit Index auf der bbox.

### Sicherheitsabstand

Ein Standort muss dem richtigen Netzbetreiber zugeordnet werden. Weder die Kacheln noch die
Daten der VNB bei vnbdigital sind an der Grenze auf den Meter verlässlich. Deshalb zählt beim
Matching jeder VNB als Kandidat, dessen Netzgebiet näher als 25 m am Punkt (bzw. an der
Geohash-Zelle) liegt. Liegt ein Hausanschluss nahe an einer Grenze, kommen beide VNB zurück, und
der Nutzer wählt. Die SPA meldet zusätzlich, in welchem Gebiet der Punkt genau liegt.

### Stufe B: Verfeinern mit den Polygonen

1. Nur Geohash-5-Zellen mit mehreren Kandidaten werden verfeinert.
2. Jede der 32 Geohash-6-Unterzellen wird lokal mit den Polygonen geschnitten. Ein Netzgebiet
   zählt, wenn es die Zelle berührt oder **näher als 25 m** an ihr liegt (Sicherheitsabstand).
   An Grenzen bleiben so alle beteiligten VNB Kandidaten.
3. Übernommen wird nur, was auch in Stufe A Kandidat ist (**Teilmenge der Stufe A**). Polygone
   anderer VNB meldet der Bericht als Hinweis auf eine Lücke im PLZ-Index.
4. Hat kein Kandidat Fläche in der Unterzelle: Stufe A bleibt stehen (lieber zu viele als keiner).
5. Hat ein Kandidat kein Polygon, bleibt er überall dort Kandidat, wo ein anderer Fläche hat.

Die Ergebnisse je Unterzelle stehen als Zwischendatei in `data/cache/geo_b.csv` (nicht
eingecheckt). Stufe B braucht keine Abfragen und ist in
wenigen Minuten neu gerechnet.

Verworfen: Punktabfragen (Mitte und Ecken jeder Geohash-6-Unterzelle über `vnb_coordinates`)
hätten rund 1 Mio. Abfragen gebraucht, etwa 7 Tage, und kleine Netzgebiete übersehen.
Rasterkacheln (PNG) je Kandidat und Zelle hätten rund 37.000 Abfragen gebraucht, etwa 6 Stunden.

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
