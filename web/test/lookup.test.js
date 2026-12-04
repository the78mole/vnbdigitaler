import { describe, expect, it, vi } from "vitest";
import {
  Index,
  abstandZumRand,
  enthaelt,
  geohash,
  istPlz,
  par14aLinks,
  sortiert,
} from "../src/lookup.js";

function fakeFetch(dateien) {
  const fn = vi.fn(async (url) => {
    const name = Object.keys(dateien).find((k) => url.endsWith(k));
    if (!name) return { ok: false, status: 404, json: async () => null };
    if (dateien[name] === 500) return { ok: false, status: 500, json: async () => null };
    return { ok: true, status: 200, json: async () => dateien[name] };
  });
  return fn;
}

describe("geohash", () => {
  it("stimmt mit der Python-Implementierung überein", () => {
    expect(geohash(57.64911, 10.40744, 11)).toBe("u4pruydqqvj");
    expect(geohash(48.137, 11.575, 6)).toBe("u281z7");
    expect(geohash(48.137, 11.575, 5)).toBe("u281z");
  });
  it("lehnt ungültige Koordinaten ab", () => {
    expect(() => geohash(91, 0)).toThrow(RangeError);
    expect(() => geohash(NaN, 0)).toThrow(RangeError);
  });
});

describe("Hilfen", () => {
  it("erkennt PLZ", () => {
    expect(istPlz("01067")).toBe(true);
    expect(istPlz(" 91058 ")).toBe(true);
    expect(istPlz("9105")).toBe(false);
    expect(istPlz("9105a")).toBe(false);
  });
  it("sortiert numerisch ohne Doppelte", () => {
    expect(sortiert(["1068", "135", "1068", 7])).toEqual(["7", "135", "1068"]);
    expect(sortiert(["errA", "5o6c", "1068", "Zz", "135"])).toEqual([
      "135",
      "1068",
      "5o6c",
      "Zz",
      "errA",
    ]);
  });
});

describe("Index", () => {
  const dateien = {
    "v1/plz/94469.json": { plz: "94469", vnb_ids: ["1068", "135"], stand: "2026-11-29" },
    "v1/plz/01001.json": { plz: "01001", vnb_ids: [], stand: "2026-11-29" },
    "v1/geo/u281.json": { u281z: ["7248"], u281y7: ["1068"] },
    "v1/vnb/179.json": { vnb_id: "179", name: "ESTW" },
    "v1/meta.json": { format: "v1" },
  };

  it("PLZ-Abfrage", async () => {
    const idx = new Index("https://x/daten/v1", fakeFetch(dateien));
    expect(await idx.plz("94469")).toEqual({
      vnb_ids: ["135", "1068"],
      stand: "2026-11-29",
      bekannt: true,
    });
    expect((await idx.plz("01001")).vnb_ids).toEqual([]);
    expect(await idx.plz("99999")).toEqual({ vnb_ids: [], stand: null, bekannt: false });
    await expect(idx.plz("123")).rejects.toThrow(/fünfstellige/);
  });

  it("Geohash-Abfrage: erst Geohash-6, dann Geohash-5, Kachel nur einmal laden", async () => {
    const f = fakeFetch(dateien);
    const idx = new Index("./daten/v1/", f);
    expect(await idx.punkt(48.137, 11.575)).toEqual({ vnb_ids: ["7248"], geohash: "u281z" });
    // eine Geohash-6-Zelle hat Vorrang vor ihrer Geohash-5-Zelle
    const f2 = fakeFetch({ "v1/geo/u281.json": { u281z: ["7248"], u281z7: ["1068", "7248"] } });
    expect(await new Index("./daten/v1/", f2).punkt(48.137, 11.575)).toEqual({
      vnb_ids: ["1068", "7248"],
      geohash: "u281z7",
    });
    await idx.punkt(48.14, 11.58);
    expect(f.mock.calls.filter(([u]) => u.includes("geo/u281")).length).toBe(1);
    expect(await idx.punkt(10, 10)).toEqual({ vnb_ids: [], geohash: null });
  });

  it("Stammdaten und Fehler", async () => {
    const idx = new Index("./daten/v1/", fakeFetch({ ...dateien, "v1/vnb/5.json": 500 }));
    expect((await idx.vnb("179")).name).toBe("ESTW");
    expect(await idx.vnb("4")).toBeNull();
    await expect(idx.vnb("5")).rejects.toThrow(/HTTP 500/);
    expect((await idx.meta()).format).toBe("v1");
  });
});

describe("Par14a-Links", () => {
  it("nimmt das aktuelle Jahr, sonst das neueste", async () => {
    const f = fakeFetch({
      "daten/jahre.json": ["2027", "2026"],
      "daten/2026.json": [
        {
          vnb_id: "179",
          netzentgelt_seite_url: "https://e/ne",
          pb: { preisblatt_url: "https://e/pb.pdf" },
        },
      ],
      "daten/2027.json": [{ vnb_id: "1068" }],
    });
    const l = await par14aLinks(f, new Date("2026-06-01"));
    expect(l.jahr).toBe("2026");
    expect(l.url("179")).toBe("https://the78mole.github.io/Par14a-Database/#2026/179");
    expect(l.url("1068")).toBeNull();
    expect(l.preise("179")).toEqual({
      preisblatt_url: "https://e/pb.pdf",
      netzentgelt_seite_url: "https://e/ne",
    });
    expect(l.preise("1068")).toBeNull();
    const l2 = await par14aLinks(f, new Date("2030-01-01"));
    expect(l2.jahr).toBe("2027");
  });
  it("liefert null ohne Netz", async () => {
    const f = vi.fn(async () => {
      throw new TypeError("offline");
    });
    expect(await par14aLinks(f)).toBeNull();
    expect(await par14aLinks(fakeFetch({}))).toBeNull();
  });
});

describe("Netzgebiete", () => {
  const quadrat = (w, s, o, n) => [
    [w, s],
    [o, s],
    [o, n],
    [w, n],
    [w, s],
  ];
  it("Punkt-in-Polygon mit Loch und MultiPolygon", () => {
    const poly = { type: "Polygon", coordinates: [quadrat(0, 0, 10, 10), quadrat(4, 4, 6, 6)] };
    expect(enthaelt(poly, 1, 1)).toBe(true);
    expect(enthaelt(poly, 5, 5)).toBe(false);
    expect(enthaelt(poly, 11, 5)).toBe(false);
    const multi = {
      type: "MultiPolygon",
      coordinates: [[quadrat(0, 0, 1, 1)], [quadrat(5, 5, 6, 6)]],
    };
    expect(enthaelt(multi, 5.5, 5.5)).toBe(true);
    expect(enthaelt({ type: "Point", coordinates: [0, 0] }, 0, 0)).toBe(false);
    // Abstand: 0,001° Breite ≈ 111 m
    expect(abstandZumRand(poly, 5, 10.001)).toBeCloseTo(111.3, 0);
    expect(abstandZumRand({ type: "Point", coordinates: [0, 0] }, 0, 0)).toBe(Infinity);
  });
  it("filtert über die bbox und lädt nur passende Gebiete", async () => {
    const f = fakeFetch({
      "v1/gebiete.json": [
        { vnb_id: "179", bbox: [10.9, 49.5, 11.1, 49.7], geojson: "gebiet/179.geojson" },
        { vnb_id: "1068", bbox: [9, 47, 14, 51], geojson: "gebiet/1068.geojson" },
        { vnb_id: "7248", bbox: [11.3, 48, 12, 48.5], geojson: "gebiet/7248.geojson" },
      ],
      "v1/gebiet/179.geojson": {
        geometry: { type: "Polygon", coordinates: [quadrat(10.9, 49.5, 11.1, 49.7)] },
      },
      "v1/gebiet/1068.geojson": {
        geometry: { type: "Polygon", coordinates: [quadrat(9, 47, 14, 49.55)] },
      },
    });
    const idx = new Index("./daten/v1/", f);
    expect(await idx.gebieteAm(49.6, 11.0)).toEqual({ kandidaten: ["179"], drin: ["179"] });
    expect(await idx.gebieteAm(49.52, 11.0)).toEqual({
      kandidaten: ["179", "1068"],
      drin: ["179", "1068"],
    });
    // 10 m nördlich der Bayernwerk-Grenze (49.55): drin nur ESTW, Kandidat auch Bayernwerk
    const nah = await idx.gebieteAm(49.55 + 10 / 111320, 11.0);
    expect(nah).toEqual({ kandidaten: ["179", "1068"], drin: ["179"] });
    // 100 m nördlich: Bayernwerk fällt raus
    expect((await idx.gebieteAm(49.55 + 100 / 111320, 11.0)).kandidaten).toEqual(["179"]);
    expect(f.mock.calls.some(([u]) => u.includes("7248"))).toBe(false);
  });
});
