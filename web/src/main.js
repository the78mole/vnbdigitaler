import "leaflet/dist/leaflet.css";
import "./style.css";
import L from "leaflet";
import { Index, istPlz, par14aLinks } from "./lookup.js";

const index = new Index("./daten/v1/");
const par14a = par14aLinks();
const $ = (id) => document.getElementById(id);
const ergebnis = $("ergebnis");

function el(tag, attrs = {}, ...kinder) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else e.setAttribute(k, v);
  }
  for (const k of kinder) if (k != null) e.append(k);
  return e;
}

function link(href, text) {
  return el("a", { href, rel: "noopener", target: "_blank" }, text);
}

const FARBEN = ["#b7791f", "#2b6cb0", "#2f855a", "#c53030", "#6b46c1", "#319795"];
let flaechen;

/** Netzgebiete der Kandidaten auf der Karte einzeichnen (falls vorhanden). */
async function zeichne(ids, einpassen) {
  if (flaechen) flaechen.remove();
  flaechen = L.featureGroup().addTo(karte);
  const features = await Promise.all(ids.map((id) => index.gebiet(id).catch(() => null)));
  features.forEach((f, i) => {
    if (!f?.geometry) return;
    L.geoJSON(f, {
      style: { color: FARBEN[i % FARBEN.length], weight: 2, fillOpacity: 0.12 },
    })
      .bindTooltip(f.properties?.name ?? ids[i])
      .addTo(flaechen);
  });
  if (einpassen && flaechen.getLayers().length) karte.fitBounds(flaechen.getBounds().pad(0.05));
}

async function zeige(titel, ids, zusatz, imGebiet = null) {
  ergebnis.replaceChildren(el("p", { class: "leise" }, "Suche …"));
  const [vnbs, p14] = await Promise.all([Promise.all(ids.map((id) => index.vnb(id))), par14a]);
  const kopf = el("h2", {}, titel);
  if (!ids.length) {
    ergebnis.replaceChildren(
      kopf,
      el(
        "p",
        { class: "hinweis" },
        "Unbekannt: Für diesen Ort ist kein Netzbetreiber im Index. Das heißt nicht, dass es keinen gibt.",
      ),
    );
    return;
  }
  const liste = el("ul", { class: "vnbs" });
  ids.forEach((id, i) => {
    const v = vnbs[i];
    const name = v?.name ?? `Netzbetreiber ${id}`;
    const zeile = el(
      "li",
      {},
      el("span", { class: "farbe", style: `background:${FARBEN[i % FARBEN.length]}` }),
      el("strong", {}, name),
      " ",
      el("span", { class: "id" }, `vnb_id ${id}`),
      imGebiet?.includes(id) ? el("span", { class: "marke" }, "Punkt liegt im Netzgebiet") : null,
    );
    const unter = el("div", { class: "links" });
    if (v?.website)
      unter.append(link(v.website, v.website.replace(/^https?:\/\//, "").replace(/\/$/, "")));
    if (v?.netzanschluss_url) unter.append(link(v.netzanschluss_url, "Netzanschluss"));
    if (v?.tab_url) unter.append(link(v.tab_url, "TAB"));
    const preise = p14?.preise(id);
    if (preise?.preisblatt_url) unter.append(link(preise.preisblatt_url, `Preisblatt ${p14.jahr}`));
    else if (preise?.netzentgelt_seite_url)
      unter.append(link(preise.netzentgelt_seite_url, "Netzentgelte"));
    const p = p14?.url(id);
    if (p) unter.append(link(p, `§14a-Netzentgelte ${p14.jahr}`));
    if (v?.ort_sitz)
      unter.append(el("span", { class: "leise" }, `Sitz: ${v.plz_sitz ?? ""} ${v.ort_sitz}`));
    zeile.append(unter);
    liste.append(zeile);
  });
  const teile = [kopf];
  if (ids.length > 1 && imGebiet?.length === 1) {
    teile.push(
      el(
        "p",
        { class: "hinweis" },
        `${ids.length} Kandidaten im Index; laut Netzgebietskarte liegt der Punkt im Gebiet von ${
          vnbs[ids.indexOf(imGebiet[0])]?.name ?? imGebiet[0]
        }.`,
      ),
    );
  } else if (ids.length > 1) {
    teile.push(
      el(
        "p",
        { class: "hinweis" },
        `${ids.length} Kandidaten möglich. Welcher zuständig ist, steht auf der Stromrechnung.`,
      ),
    );
  }
  teile.push(liste);
  if (zusatz) teile.push(el("p", { class: "leise" }, zusatz));
  ergebnis.replaceChildren(...teile);
}

function fehler(e) {
  ergebnis.replaceChildren(el("p", { class: "fehler" }, String(e.message ?? e)));
}

async function sucheplz(plz) {
  try {
    const r = await index.plz(plz);
    await zeige(`PLZ ${plz}`, r.vnb_ids, r.stand ? `Stand ${r.stand}` : "PLZ nicht im Index.");
    zeichne(r.vnb_ids, true);
    history.replaceState(null, "", `#plz=${plz}`);
  } catch (e) {
    fehler(e);
  }
}

let marker;
async function suchepunkt(lat, lon, quelle) {
  try {
    if (marker) marker.setLatLng([lat, lon]);
    else marker = L.marker([lat, lon]).addTo(karte);
    const [r, nah] = await Promise.all([
      index.punkt(lat, lon),
      index.gebieteAm(lat, lon).catch(() => null),
    ]);
    const imGebiet = nah?.drin ?? null;
    const pos = `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
    // Polygone mit Sicherheitsabstand gehen vor; der Geohash-Index ist der Rückfall
    const ids = nah?.kandidaten.length ? nah.kandidaten : r.vnb_ids;
    await zeige(`${quelle} ${pos}`, ids, r.geohash ? `Geohash-Zelle ${r.geohash}` : null, imGebiet);
    zeichne(ids, false);
    history.replaceState(null, "", `#punkt=${lat.toFixed(5)},${lon.toFixed(5)}`);
  } catch (e) {
    fehler(e);
  }
}

const karte = L.map("karte").setView([51.1, 10.4], 6);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(karte);
karte.on("click", (e) => suchepunkt(e.latlng.lat, e.latlng.lng, "Punkt"));

$("plz-form").addEventListener("submit", (e) => {
  e.preventDefault();
  sucheplz($("plz").value.trim());
});
$("plz").addEventListener("input", (e) => {
  if (istPlz(e.target.value)) sucheplz(e.target.value.trim());
});

$("standort").addEventListener("click", () => {
  if (!navigator.geolocation)
    return fehler(new Error("Der Browser kann den Standort nicht ermitteln."));
  ergebnis.replaceChildren(el("p", { class: "leise" }, "Standort wird ermittelt …"));
  navigator.geolocation.getCurrentPosition(
    (p) => {
      karte.setView([p.coords.latitude, p.coords.longitude], 13);
      suchepunkt(p.coords.latitude, p.coords.longitude, "Standort");
    },
    (e) => fehler(new Error(`Standort nicht verfügbar: ${e.message}`)),
    { enableHighAccuracy: true, timeout: 15000 },
  );
});

index
  .meta()
  .then((m) => {
    if (m) $("stand").textContent = `Stand ${m.stand}.`;
  })
  .catch(() => {});

const hash = new URLSearchParams(location.hash.slice(1));
if (hash.get("plz")) {
  $("plz").value = hash.get("plz");
  sucheplz(hash.get("plz"));
} else if (hash.get("punkt")) {
  const [lat, lon] = hash.get("punkt").split(",").map(Number);
  if (Number.isFinite(lat) && Number.isFinite(lon)) {
    karte.setView([lat, lon], 12);
    suchepunkt(lat, lon, "Punkt");
  }
}
