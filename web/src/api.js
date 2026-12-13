import "./style.css";
import { geohash } from "./lookup.js";

// Beispiel-Kachel aus dem Rechenweg ableiten, damit die Seite nicht von Hand gepflegt werden muss
const g = geohash(49.2, 11.6, 6);
// Nur Textknoten anfassen (kein innerHTML), damit kein Markup interpretiert wird
for (const code of document.querySelectorAll("code")) {
  const walker = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    node.nodeValue = node.nodeValue
      .replaceAll("u0zz…", g)
      .replaceAll("geo/u0zz.json", `geo/${g.slice(0, 4)}.json`);
  }
}
