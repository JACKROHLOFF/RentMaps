/* The background map: streets, parks and buildings from data/map.geojson, drawn with local fonts.
   No tiles, fonts or icons are requested from an outside service. */
const PALETTES = {
  light: {
    land: "#eceef0", campus: "#f3e9dc", park: "#d5e6d1", building: "#dfe2e5", buildingLine: "#cfd4d8",
    path: "#d3d7da", minor: "#ffffff", major: "#ffffff", casing: "#cdd3d8", motorway: "#f3d9a4", rail: "#b9c0c6",
    text: "#56616b", parkText: "#4b7350", halo: "#f7f8f9", parcel: "#6a747d", match: "#a45558", zone: "#b98c42",
  },
  dark: {
    land: "#1b2028", campus: "#2b2723", park: "#20322a", building: "#262d37", buildingLine: "#323a46",
    path: "#303842", minor: "#333c48", major: "#414c5a", casing: "#161a21", motorway: "#65563a", rail: "#465160",
    text: "#aeb8c3", parkText: "#8fb398", halo: "#1b2028", parcel: "#8792a0", match: "#cf8386", zone: "#c6a465",
  },
};
const FONT = ["-apple-system", "BlinkMacSystemFont", "Segoe UI", "Arial", "sans-serif"];
const is = (...kinds) => ["in", ["get", "kind"], ["literal", kinds]];
const grow = (...stops) => ["interpolate", ["exponential", 1.5], ["zoom"], ...stops];

function mapStyle(dark) {
  const c = PALETTES[dark ? "dark" : "light"];
  const round = { "line-cap": "round", "line-join": "round" };
  const line = (id, kinds, color, width, extra = {}) => ({
    id, type: "line", source: "base", filter: is(...kinds), layout: round,
    paint: { "line-color": color, "line-width": width }, ...extra,
  });
  const label = (id, kinds, size, color, layout, extra = {}) => ({
    id, type: "symbol", source: "base", filter: ["all", is(...kinds), ["has", "name"]],
    layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": size, ...layout },
    paint: { "text-color": color, "text-halo-color": c.halo, "text-halo-width": 1.4 }, ...extra,
  });
  const along = { "symbol-placement": "line", "symbol-spacing": 320 };
  const empty = { type: "FeatureCollection", features: [] };
  return {
    version: 8,
    sources: {
      base: { type: "geojson", data: new URL("data/map.geojson", document.baseURI).href, attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>' },
      parcels: { type: "geojson", data: empty },
      patrol: { type: "geojson", data: empty },
    },
    layers: [
      { id: "land", type: "background", paint: { "background-color": c.land } },
      { id: "campus", type: "fill", source: "base", filter: is("campus"), paint: { "fill-color": c.campus } },
      { id: "park", type: "fill", source: "base", filter: is("park"), paint: { "fill-color": c.park } },
      { id: "building", type: "fill", source: "base", minzoom: 14, filter: is("building"), paint: { "fill-color": c.building, "fill-outline-color": c.buildingLine } },
      line("path", ["path"], c.path, 1, { minzoom: 14.5 }),
      line("rail", ["rail"], c.rail, 1),
      line("minor-casing", ["service", "minor"], c.casing, grow(13, 1.4, 18, 17), { minzoom: 13.5, filter: is("minor") }),
      line("major-casing", ["major", "motorway"], c.casing, grow(11, 1.6, 14, 6, 18, 27)),
      line("service", ["service"], c.minor, grow(14, 0.6, 18, 6), { minzoom: 14.5 }),
      line("minor", ["minor"], c.minor, grow(12, 0.6, 14, 1.6, 18, 15), { minzoom: 12 }),
      line("major", ["major"], c.major, grow(11, 1, 14, 4.6, 18, 25)),
      line("motorway", ["motorway"], c.motorway, grow(11, 1.4, 14, 5, 18, 25)),
      { id: "parcel-fill", type: "fill", source: "parcels", paint: { "fill-color": c.match, "fill-opacity": 0 } },
      { id: "parcel-line", type: "line", source: "parcels", paint: { "line-color": c.parcel, "line-opacity": 0.4, "line-width": 1 } },
      { id: "patrol", type: "line", source: "patrol", layout: round, paint: { "line-color": c.zone, "line-width": 2, "line-opacity": 0.9 } },
      label("minor-name", ["minor"], 10.5, c.text, along, { minzoom: 15 }),
      label("major-name", ["major"], 11.5, c.text, along, { minzoom: 12.5 }),
      label("park-name", ["park"], 11, c.parkText, { "text-max-width": 7 }, { minzoom: 14.5 }),
      label("station-name", ["station"], 11, c.text, { "text-max-width": 8 }, { minzoom: 14 }),
    ],
  };
}
export { PALETTES, mapStyle };
