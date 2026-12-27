import { bind } from "./events.js";
import { loadMap, renderLocalPreview } from "./map.js";
import { fetchJson, loadRecords } from "./data.js";
import { S } from "./core.js";
import { initGlint } from "./glint.js";

(async function main() {
  bind();
  initGlint();
  loadMap();
  fetchJson("data/dps_zone.geojson")
    .then((zone) => {
      S.zone = zone;
      renderLocalPreview();
    })
    .catch(() => {});
  await loadRecords();
})();
