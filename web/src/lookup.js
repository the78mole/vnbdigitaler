// Abfrage der Pseudo-Datenbank v1, ohne Server: nur fetch auf statische JSON-Dateien.
// Dieselbe Logik eignet sich für Geräte (Wallbox, Home Assistant, evcc), siehe api.html.

const ALPHABET = "0123456789bcdefghjkmnpqrstuvwxyz";

/** Geohash eines Punktes (WGS84). Länge 6 reicht für den Index. */
export function geohash(lat, lon, laenge = 6) {
  if (!(lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180)) {
    throw new RangeError(`Koordinate außerhalb des gültigen Bereichs: ${lat}, ${lon}`);
  }
  let [latMin, latMax, lonMin, lonMax] = [-90, 90, -180, 180];
  let gh = "";
  let bit = 0;
  let wert = 0;
  let laengeBit = true; // das erste Bit gehört zur Länge (lon)
  while (gh.length < laenge) {
    if (laengeBit) {
      const mitte = (lonMin + lonMax) / 2;
      if (lon >= mitte) {
        wert = (wert << 1) | 1;
        lonMin = mitte;
      } else {
        wert <<= 1;
        lonMax = mitte;
      }
    } else {
      const mitte = (latMin + latMax) / 2;
      if (lat >= mitte) {
        wert = (wert << 1) | 1;
        latMin = mitte;
      } else {
        wert <<= 1;
        latMax = mitte;
      }
    }
    laengeBit = !laengeBit;
    if (++bit === 5) {
      gh += ALPHABET[wert];
      bit = 0;
      wert = 0;
    }
  }
  return gh;
}

function imRing(ring, x, y) {
  let drin = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) drin = !drin;
  }
  return drin;
}

/** Punkt-in-Polygon für GeoJSON Polygon/MultiPolygon (Löcher werden beachtet). */
export function enthaelt(geometrie, lon, lat) {
  const polygone =
    geometrie.type === "Polygon"
      ? [geometrie.coordinates]
      : geometrie.type === "MultiPolygon"
        ? geometrie.coordinates
        : [];
  return polygone.some(
    ([aussen, ...loecher]) =>
      imRing(aussen, lon, lat) && !loecher.some((loch) => imRing(loch, lon, lat)),
  );
}

export const SICHERHEITSABSTAND_M = 25;

/** Kürzester Abstand in Metern vom Punkt zum Rand eines Polygons (lokal eben genähert). */
export function abstandZumRand(geometrie, lon, lat) {
  const kx = 111320 * Math.cos((lat * Math.PI) / 180);
  const ky = 111320;
  const polygone =
    geometrie.type === "Polygon"
      ? [geometrie.coordinates]
      : geometrie.type === "MultiPolygon"
        ? geometrie.coordinates
        : [];
  let best = Infinity;
  for (const poly of polygone) {
    for (const ring of poly) {
      for (let i = 1; i < ring.length; i++) {
        const ax = (ring[i - 1][0] - lon) * kx;
        const ay = (ring[i - 1][1] - lat) * ky;
        const bx = (ring[i][0] - lon) * kx;
        const by = (ring[i][1] - lat) * ky;
        const dx = bx - ax;
        const dy = by - ay;
        const t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
        best = Math.min(best, Math.hypot(ax + t * dx, ay + t * dy));
      }
    }
  }
  return best;
}

/** Fünf Ziffern? Führende Nullen zählen (01067 Dresden). */
export function istPlz(text) {
  return /^\d{5}$/.test(String(text).trim());
}

async function holeJson(fetchFn, url) {
  const r = await fetchFn(url);
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

/**
 * Sortiert wie die Python-Seite und ohne Doppelte: reine Ziffernfolgen numerisch zuerst,
 * danach alphanumerische vnb_id (neuere vnbdigital-IDs, z. B. "errAw7zCn7jKMaxfy") nach Codepunkt.
 */
export function sortiert(ids) {
  const schluessel = (x) => (/^\d+$/.test(x) ? [0, Number(x), ""] : [1, 0, x]);
  return [...new Set(ids.map(String))].sort((a, b) => {
    const [ka, kb] = [schluessel(a), schluessel(b)];
    return ka[0] - kb[0] || ka[1] - kb[1] || (ka[2] < kb[2] ? -1 : ka[2] > kb[2] ? 1 : 0);
  });
}

export class Index {
  /**
   * @param {string} basis URL bis einschließlich "v1/", z. B. "./daten/v1/"
   * @param {typeof fetch} fetchFn
   */
  constructor(basis = "./daten/v1/", fetchFn = globalThis.fetch.bind(globalThis)) {
    this.basis = basis.endsWith("/") ? basis : `${basis}/`;
    this.fetch = fetchFn;
    this.kacheln = new Map();
    this.vnbCache = new Map();
  }

  /** PLZ → sortierte Liste der vnb_id ([] = unbekannt). */
  async plz(plz) {
    const p = String(plz).trim();
    if (!istPlz(p)) throw new Error("Bitte eine fünfstellige PLZ eingeben.");
    const d = await holeJson(this.fetch, `${this.basis}plz/${p}.json`);
    return { vnb_ids: d ? sortiert(d.vnb_ids) : [], stand: d?.stand ?? null, bekannt: Boolean(d) };
  }

  /** Punkt (lat, lon) → sortierte Liste der vnb_id ([] = unbekannt). */
  async punkt(lat, lon) {
    const g6 = geohash(lat, lon, 6);
    const kachel = g6.slice(0, 4);
    if (!this.kacheln.has(kachel)) {
      this.kacheln.set(kachel, holeJson(this.fetch, `${this.basis}geo/${kachel}.json`));
    }
    const zellen = (await this.kacheln.get(kachel)) ?? {};
    for (const k of [g6, g6.slice(0, 5)]) {
      if (zellen[k]) return { vnb_ids: sortiert(zellen[k]), geohash: k };
    }
    return { vnb_ids: [], geohash: null };
  }

  /** Stammdaten eines Netzbetreibers oder null. */
  async vnb(id) {
    if (!this.vnbCache.has(id)) {
      this.vnbCache.set(id, holeJson(this.fetch, `${this.basis}vnb/${id}.json`));
    }
    return this.vnbCache.get(id);
  }

  /** GeoJSON-Feature des Netzgebiets (Niederspannung) oder null. */
  async gebiet(id) {
    return holeJson(this.fetch, `${this.basis}gebiet/${id}.geojson`);
  }

  /**
   * Netzgebiete am Punkt, mit Sicherheitsabstand: erst über die bbox in gebiete.json vorfiltern
   * (um den Abstand erweitert), dann nur die passenden GeoJSON-Dateien laden.
   * Ergebnis: `kandidaten` (im Gebiet oder näher als `abstandM`), `drin` (genau im Gebiet).
   */
  async gebieteAm(lat, lon, abstandM = SICHERHEITSABSTAND_M) {
    this.verzeichnis ??= holeJson(this.fetch, `${this.basis}gebiete.json`);
    const liste = (await this.verzeichnis) ?? [];
    const dLat = abstandM / 111320;
    const dLon = abstandM / (111320 * Math.cos((lat * Math.PI) / 180));
    const vorauswahl = liste.filter(
      ({ bbox: [w, s, o, n] }) =>
        lon >= w - dLon && lon <= o + dLon && lat >= s - dLat && lat <= n + dLat,
    );
    const kandidaten = [];
    const drin = [];
    for (const k of vorauswahl) {
      const f = await this.gebiet(k.vnb_id);
      if (!f?.geometry) continue;
      if (enthaelt(f.geometry, lon, lat)) {
        drin.push(k.vnb_id);
        kandidaten.push(k.vnb_id);
      } else if (abstandZumRand(f.geometry, lon, lat) < abstandM) {
        kandidaten.push(k.vnb_id);
      }
    }
    return { kandidaten: sortiert(kandidaten), drin: sortiert(drin) };
  }

  async meta() {
    return holeJson(this.fetch, `${this.basis}meta.json`);
  }
}

export const PAR14A_BASIS = "https://the78mole.github.io/Par14a-Database/";

/**
 * Links zur Par14a-Database: ermittelt das passende Jahr (aktuelles, sonst neuestes) und die
 * vnb_id, die dort einen Eintrag haben. Fehler (offline, CORS) führen zu "keine Links".
 */
export async function par14aLinks(fetchFn = globalThis.fetch.bind(globalThis), heute = new Date()) {
  try {
    const jahre = (await holeJson(fetchFn, `${PAR14A_BASIS}daten/jahre.json`)) ?? [];
    if (!jahre.length) return null;
    const aktuell = String(heute.getFullYear());
    const jahr = jahre.includes(aktuell) ? aktuell : [...jahre].sort().at(-1);
    const eintraege = (await holeJson(fetchFn, `${PAR14A_BASIS}daten/${jahr}.json`)) ?? [];
    const ids = new Set(eintraege.map((e) => String(e.vnb_id)));
    const nachId = new Map(eintraege.map((e) => [String(e.vnb_id), e]));
    return {
      jahr,
      ids,
      /** Preisblatt und Netzentgelt-Seite laut Par14a-Database, soweit vorhanden. */
      preise: (id) => {
        const e = nachId.get(String(id));
        if (!e) return null;
        return {
          preisblatt_url: e.pb?.preisblatt_url ?? null,
          netzentgelt_seite_url: e.netzentgelt_seite_url ?? null,
        };
      },
      url: (id) => (ids.has(String(id)) ? `${PAR14A_BASIS}#${jahr}/${id}` : null),
    };
  } catch {
    return null;
  }
}
