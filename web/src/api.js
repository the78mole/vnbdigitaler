import "./style.css";
import { geohash } from "./lookup.js";

// Beispiel-Kachel aus dem Rechenweg ableiten, damit die Seite nicht von Hand gepflegt werden muss
const g = geohash(49.2, 11.6, 6);
for (const code of document.querySelectorAll("code")) {
  code.innerHTML = code.innerHTML
    .replaceAll("u0zz…", `${g}`)
    .replaceAll("geo/u0zz.json", `geo/${g.slice(0, 4)}.json`);
}
