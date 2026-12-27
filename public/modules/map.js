import { $, CAMPUS, S, esc, fmt$, place, reduceMotion, street } from "./core.js";
import { has, isEst, occ } from "./pricing.js";
import { clusterMapLabels } from "./map-layout.js";
import { fetchJson } from "./data.js";
import { openDetail, openGhost } from "./drawer.js";
import { groupOn, groupPinLabel } from "./room-plan.js";
import { PALETTES, mapStyle } from "./map-style.js";
import { availShort, priceLine, renderList } from "./list.js";

/* A plain overview shown until the map is drawn, and kept if the browser can't draw it. */
function renderLocalPreview() {
  if (S.map || !S.F) return;
  const zone = S.zone?.geometry?.coordinates?.[0];
  if (!zone) return;
  const w = innerWidth,
    h = innerHeight,
    left = w > 860 ? 440 : 22,
    right = 22,
    top = w > 860 ? 92 : 90,
    bottom = w > 860 ? 38 : Math.round(h * 0.63);
  const xs = zone.map((p) => p[0]),
    ys = zone.map((p) => p[1]),
    minX = Math.min(...xs),
    maxX = Math.max(...xs),
    minY = Math.min(...ys),
    maxY = Math.max(...ys);
  const cosine = Math.cos((34.02 * Math.PI) / 180),
    scale = Math.min(
      (w - left - right) / ((maxX - minX) * cosine),
      (h - top - bottom) / (maxY - minY),
    );
  const px = (lng) =>
    left + (w - left - right - (maxX - minX) * cosine * scale) / 2 + (lng - minX) * cosine * scale;
  const py = (lat) => top + (h - top - bottom - (maxY - minY) * scale) / 2 + (maxY - lat) * scale;
  const groups = new Map();
  for (const r of S.results) {
    const x = r.x;
    if (!Number.isFinite(x.lat) || !Number.isFinite(x.lng)) continue;
    const id = x.buildingId || x.id;
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(r);
  }
  const items = [...groups].map(([id, group]) => ({
    id,
    group,
    x: px(group[0].x.lng),
    y: py(group[0].x.lat),
    width: 10,
    height: 10,
  }));
  S.previewCells = clusterMapLabels(items, S.selectedB, 4);
  const points = S.previewCells
    .map((cell, i) => {
      const selected = cell.members.some((p) => p.id === S.selectedB),
        n = cell.members.length,
        x = cell.members[0].group[0].x;
      return `<g class="overview-point ${selected ? "selected" : ""}" data-preview-cell="${i}" role="button" tabindex="0" aria-label="${esc(n > 1 ? n + " properties" : x.propertyName || x.address)}"><circle cx="${cell.x}" cy="${cell.y}" r="${n > 1 ? 13 : selected ? 6 : 4}"/>${n > 1 ? `<text x="${cell.x}" y="${cell.y + 4}">${n}</text>` : ""}<title>${esc(n > 1 ? n + " properties" : x.propertyName || x.address)}</title></g>`;
    })
    .join("");
  $("#mapPreview").innerHTML =
    `<svg viewBox="0 0 ${w} ${h}" aria-label="Property overview"><path class="overview-boundary" d="${zone.map((p, i) => (i ? "L" : "M") + px(p[0]) + "," + py(p[1])).join(" ")}Z"/>${points}<circle class="overview-campus" cx="${px(CAMPUS.lng)}" cy="${py(CAMPUS.lat)}" r="5"/><text class="overview-campus-label" x="${px(CAMPUS.lng) + 9}" y="${py(CAMPUS.lat) + 4}">USC</text></svg>`;
}
/* Map maths uses a 256-pixel world, one zoom level above MapLibre's own number. */
const zoomLevel = () => S.map.getZoom() + 1;
const toWorld = (lng, lat, size) => {
  const sin = Math.sin((lat * Math.PI) / 180);
  return {
    x: (lng / 360 + 0.5) * size,
    y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * size,
  };
};
const fromWorld = (x, y, size) => [
  (x / size - 0.5) * 360,
  (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / size))) * 180) / Math.PI,
];
const mapBounds = () => {
  const b = S.map.getBounds();
  return { west: b.getWest(), east: b.getEast(), south: b.getSouth(), north: b.getNorth() };
};
const dark = matchMedia("(prefers-color-scheme: dark)");

async function loadParcelShapes() {
  if (S.parcelPromise) return;
  S.parcelPromise = fetchJson("data/parcels.geojson");
  try {
    S.parcels = await S.parcelPromise;
    S.map.getSource("parcels").setData(S.parcels);
  } catch {
    S.parcelPromise = null;
    $("#mapNotice").textContent =
      "Parcel outlines could not load. Toggle parcel outlines to retry; listings remain usable.";
    $("#mapNotice").hidden = false;
  }
}
function updateParcelStyles() {
  if (!S.map) return;
  const set = (id, props) => {
      for (const [k, v] of Object.entries(props)) S.map.setPaintProperty(id, k, v);
    },
    show = (id, on) => S.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  show("patrol", $("#cBoundary").checked);
  const chosen = S.byId?.get(S.selected)?.parcelApns || [],
    near = zoomLevel() >= 16,
    on = $("#cParcels").checked && (near || chosen.length > 0);
  show("parcel-fill", on);
  show("parcel-line", on);
  if (!on) return;
  if (!S.parcels) loadParcelShapes();
  const relevant = [...new Set(S.results.flatMap((r) => r.x.parcelApns || []))],
    signature = [chosen, relevant, near, dark.matches].join("|");
  if (signature === S.parcelStyleSig) return;
  S.parcelStyleSig = signature;
  const c = PALETTES[dark.matches ? "dark" : "light"],
    listed = (apns) => ["in", ["get", "apn"], ["literal", apns]],
    pick = (focus, match, other) => ["case", listed(chosen), focus, listed(relevant), match, other],
    filter = near ? null : listed(chosen);
  S.map.setFilter("parcel-fill", filter);
  S.map.setFilter("parcel-line", filter);
  set("parcel-fill", {
    "fill-color": pick("#efc86c", c.match, c.parcel),
    "fill-opacity": pick(0.22, 0.1, 0),
  });
  set("parcel-line", {
    "line-color": pick("#d9a93f", c.match, c.parcel),
    "line-opacity": pick(1, 0.75, 0.4),
    "line-width": pick(2, 1, 1),
  });
}

/* ---------------- Map ---------------- */
const roomFor = (top) =>
  innerWidth > 860
    ? { top: 70, bottom: 48, left: 440, right: 60 }
    : { top, bottom: Math.round(innerHeight * 0.63), left: 25, right: 25 };
function fitPoints(points, top = 70) {
  const lng = points.map((p) => p[0]),
    lat = points.map((p) => p[1]);
  S.map.fitBounds(
    [
      [Math.min(...lng), Math.min(...lat)],
      [Math.max(...lng), Math.max(...lat)],
    ],
    { padding: roomFor(top), maxZoom: 18, duration: S.fitted && !reduceMotion() ? 500 : 0 },
  );
  S.fitted = true;
}
function fitPatrolMap() {
  if (S.map && S.zone) fitPoints(S.zone.geometry.coordinates[0]);
}
/* A marker is a plain wrapper that MapLibre moves; the pin inside keeps its own motion. */
function addMarker(content, lngLat, title, zIndex, onClick) {
  const element = document.createElement("div");
  element.className = "map-marker";
  element.append(content);
  element.style.zIndex = zIndex;
  element.title = title;
  if (onClick) {
    element.tabIndex = 0;
    element.addEventListener("click", (event) => {
      event.stopPropagation();
      onClick();
    });
    element.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      onClick();
    });
  }
  const marker = new S.maplibre.Marker({ element }).setLngLat(lngLat).addTo(S.map);
  element.setAttribute("aria-label", title);
  element.setAttribute("role", onClick ? "button" : "img");
  return marker;
}
let mapLoading = false;
async function loadMap() {
  if (mapLoading || S.map) return;
  mapLoading = true;
  $("#loadMapBtn").hidden = true;
  $("#mapLoadBar").hidden = true;
  let map;
  try {
    S.maplibre = await import("../vendor/maplibre/maplibre-gl.mjs");
    S.zone ||= await fetchJson("data/dps_zone.geojson");
    map = new S.maplibre.Map({
      container: "map",
      style: mapStyle(dark.matches),
      center: [-118.285, 34.0245],
      zoom: 13,
      minZoom: 11.5,
      maxZoom: 19,
      maxBounds: [
        [-118.42, 33.94],
        [-118.16, 34.11],
      ],
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
    });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("The map took too long to load.")), 20000);
      map.once("load", () => {
        clearTimeout(timer);
        resolve();
      });
      map.once("error", (event) => {
        clearTimeout(timer);
        reject(event.error);
      });
    });
    S.map = map;
    map.addControl(new S.maplibre.AttributionControl({ compact: false }), "bottom-right");
    map.addControl(new S.maplibre.NavigationControl({ showCompass: false }), "bottom-right");
    map.getSource("patrol").setData(S.zone);
    const campus = document.createElement("div");
    campus.className = "campus-pin";
    campus.textContent = place().name.replace(/^the /, "");
    S.campusMarker = addMarker(campus, place(), place().name, 1500);
    S.mapMobile = innerWidth <= 860;
    if (!S.selected) fitPatrolMap();
    map.on("click", "parcel-fill", (event) => {
      const apn = event.features[0].properties.apn,
        match = S.results.find((r) => (r.x.parcelApns || []).includes(apn));
      if (match) {
        openDetail(match.x.id, false);
        scrollCardIntoView(match.x.id);
      } else {
        const building = S.bById?.get(apn);
        if (building) openGhost(building);
      }
    });
    map.on("moveend", renderMap);
    dark.addEventListener("change", () => {
      for (const layer of mapStyle(dark.matches).layers)
        for (const [k, v] of Object.entries(layer.paint)) map.setPaintProperty(layer.id, k, v);
      S.parcelStyleSig = null;
      updateParcelStyles();
    });
    $("#mapKey").hidden = false;
    $("#mapPreview").hidden = true;
    const selected = S.selected && S.byId.get(S.selected);
    if (selected) highlightPin(selected.buildingId, selected);
    renderMap();
  } catch {
    map?.remove();
    $("#mapLoadMessage").textContent = "Simple map";
    $("#mapLoadBar").hidden = false;
    $("#loadMapBtn").hidden = false;
  } finally {
    mapLoading = false;
  }
}
/* A pin is a price. The unit and period stay silent when they match the search (per person or per unit,
   monthly, or the USC period chosen); only a different unit or period, an estimate (~) or an unknown ($?) speaks.
   More options at one place show as a stacked pin rather than a "+N". */
function pinLabel(group) {
  if (groupOn() && group[0]?.g) return groupPinLabel(group);
  const F = S.F,
    stack = group.length > 1,
    usc = group.every((r) => r.x.catalogRate);
  const compact = (v) =>
    v >= 1000 ? "$" + (v / 1000).toFixed(1).replace(/\.0$/, "") + "k" : fmt$(Math.round(v));
  const perPeriod = F.records === "university" && F.period ? F.period : "month";
  const per = (w) => (w ? "<small>/" + w + "</small>" : "");
  const vary = (description) => ({ text: "Rates vary", est: false, stack, usc, description });
  if (group.some((r) => r.x.publishedRate)) {
    if (!group.every((r) => r.x.publishedRate)) return vary("Rates use different billing periods");
    const amount = Math.min(...group.map((r) => r.x.publishedRate.amount));
    const monthly = group.every((r) => r.x.publishedRate.billingPeriod === "month"),
      total = monthly && F.basis === "total" && F.people;
    return {
      text:
        compact(total ? amount * F.people : amount) +
        per(!monthly ? "inst" : F.basis === "total" && !total ? "pp" : ""),
      est: false,
      stack,
      usc: false,
      description: monthly
        ? `Starting at ${fmt$(total ? amount * F.people : amount)} per ${total ? "group" : "person"} per monthly installment; not prorated`
        : `Starting at ${fmt$(amount)} per person per lease installment; not monthly rent`,
    };
  }
  if (group.some((r) => r.x.catalogRate) && !usc) return vary("USC and rental rates");
  if (usc) {
    if (group.some((r) => r.x.catalogRate.basis === "family"))
      return vary("Family contract rate; not a per-person quote");
    const rates = group.map((r) => r.x.catalogRate),
      periods = new Set(rates.map((r) => r.period));
    if (periods.size > 1) return vary("Published USC rates with different billing periods");
    const rate = rates.reduce((a, b) => (a.amount < b.amount ? a : b)),
      pw =
        rate.period === perPeriod
          ? ""
          : rate.period === "semester"
            ? "sem"
            : rate.period === "month"
              ? "mo"
              : rate.period;
    return {
      text:
        compact(rate.amount) +
        per(
          [F.basis === "total" && F.records !== "university" ? "pp" : "", pw]
            .filter(Boolean)
            .join("/"),
        ),
      est: false,
      stack,
      usc,
      description: `Lowest matching USC rate: ${fmt$(rate.amount)} per person per ${rate.period}`,
    };
  }
  const range = group
    .map((r) => r.x)
    .find(
      (x) =>
        x.rent == null &&
        (x.priceReferences || []).some((p) => p.kind === "Published property-wide rent range"),
    );
  if (range && !F.people && !F.max && group.every((r) => r.x.rent == null)) {
    const ref = range.priceReferences.find((p) => p.kind === "Published property-wide rent range");
    if (ref.basis === "unconfirmed")
      return vary("Building marketing range; room/bed/unit basis unresolved");
    const a = compact(ref.amount),
      z = compact(ref.high);
    return {
      text: (a === z ? a : a + "–" + z.slice(1)) + per(F.basis === "total" ? "" : "unit"),
      est: false,
      stack,
      usc: false,
      description: `Published building range ${fmt$(ref.amount)}–${fmt$(ref.high)} per unit per month`,
    };
  }
  let best = null,
    bestRecord = null;
  for (const r of group) {
    const value = F.basis === "person" ? r.pp : r.price;
    if (value != null && (best == null || value < best)) {
      best = value;
      bestRecord = r.x;
    }
  }
  if (best == null)
    return { text: "$?", est: true, stack, usc: false, description: "Price not published" };
  const est = isEst(bestRecord),
    sourceBasis = occ(bestRecord).priceBasis;
  const basis =
    F.basis === "person"
      ? "person"
      : sourceBasis === "bed" || sourceBasis === "person"
        ? "person"
        : bestRecord.isRoom
          ? "room"
          : "unit";
  return {
    text:
      (est ? "~" : "") +
      compact(best) +
      per(F.basis === "person" || basis === "unit" ? "" : basis === "person" ? "pp" : "room"),
    est,
    stack,
    usc: false,
    description: `${est ? "Estimate" : F.basis === "person" && !["bed", "person"].includes(sourceBasis) ? "Per-person calculation from posted rent" : "Lowest matching posted rent"}: ${fmt$(best)} per ${basis} per month`,
  };
}
function openMapCluster(members) {
  const n = members.length;
  $("#modalBody").innerHTML = `<h2>${n} places here</h2><ul class="cluster-options">${members
    .map(({ group }) => {
      const x = group[0].x,
        a = availShort(x);
      return `<li><button class="text-button" data-cluster-open="${x.id}">${esc(x.propertyName || street(x.address))}</button><p>${priceLine(x, S.F)}</p>${a ? `<p class="row-evidence avail-dot">${a}</p>` : ""}</li>`;
    })
    .join("")}</ul>`;
  $("#modal").hidden = false;
  $("#modalClose").focus({ preventScroll: true });
}
function renderMap() {
  if (!S.F) return;
  if (!S.map) {
    renderLocalPreview();
    return;
  }
  /* Markers are rebuilt only when the zoom, results or visible property set changes. */
  const zoom = zoomLevel(),
    bounds = mapBounds(),
    padding = (150 * 360) / (256 * 2 ** zoom);
  const inView = (x) =>
    (x.lng >= bounds.west - padding &&
      x.lng <= bounds.east + padding &&
      x.lat >= bounds.south - padding &&
      x.lat <= bounds.north + padding);
  const groups = new Map();
  for (const r of S.results) {
    if (!Number.isFinite(r.x.lat) || !Number.isFinite(r.x.lng)) continue;
    const id = r.x.buildingId || r.x.id;
    if (!inView(r.x) && id !== S.selectedB) continue;
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(r);
  }
  const signature = [
    S.resultVersion,
    S.selectedB,
    zoom.toFixed(2),
    S.F.ghost,
    S.F.ghost
      ? Object.values(bounds)
          .map((v) => v.toFixed(4))
          .join(",")
      : "",
    [...groups.keys()].join(","),
  ].join("|");
  if (signature === S.markerSignature) {
    updateParcelStyles();
    return;
  }
  S.markerSignature = signature;
  for (const marker of [...S.annotations.values(), ...S.ghostAnns, ...(S.clusters || [])])
    marker.remove();
  S.annotations.clear();
  S.ghostAnns = [];
  S.clusters = [];
  document.documentElement.dataset.markerBuilds = String(
    (+document.documentElement.dataset.markerBuilds || 0) + 1,
  );
  const scale = 256 * 2 ** zoom;
  const ctx =
    renderMap.measure || (renderMap.measure = document.createElement("canvas").getContext("2d"));
  ctx.font = "600 11px -apple-system, BlinkMacSystemFont, sans-serif";
  const items = [];
  for (const [id, group] of groups) {
    const x = group[0].x,
      p = toWorld(x.lng, x.lat, scale),
      label = pinLabel(group);
    const plain = label.text.replace(/<[^>]+>/g, "");
    items.push({
      id,
      group,
      label,
      x: p.x,
      y: p.y,
      width: ctx.measureText(plain).width + 24,
      height: 30,
    });
  }
  const cells = clusterMapLabels(items, S.selectedB, 8),
    seen = S.pinKeys || new Set(),
    keys = new Set();
  const enter = (el, k) => {
    keys.add(k);
    if (S.pinKeys && !seen.has(k)) el.classList.add("enter");
  };
  for (const cell of cells) {
    if (cell.members.length > 1) {
      const points = [];
      let records = 0;
      for (const item of cell.members) {
        const x = item.group[0].x;
        points.push([x.lng, x.lat]);
        records += item.group.length;
      }
      const el = document.createElement("div"),
        n = cell.members.length;
      el.className = "cluster" + (n >= 50 ? " l" : n >= 10 ? " m" : "");
      el.textContent = n;
      enter(
        el,
        "c:" +
          cell.members
            .map((m) => m.id)
            .sort()
            .join(","),
      );
      S.clusters.push(
        addMarker(
          el,
          fromWorld(cell.x, cell.y, scale),
          `${n} places · ${records} options`,
          1000,
          () => {
            const spread = Math.max(
              ...cell.members.map((p) => Math.hypot(p.x - cell.x, p.y - cell.y)),
            );
            if (zoom >= 19 || spread < 1) openMapCluster(cell.members);
            else fitPoints(points, 40);
          },
        ),
      );
      continue;
    }
    const { id, group, label } = cell.members[0],
      x = group[0].x,
      selected = S.selectedB === id;
    const el = document.createElement("div");
    el.className =
      "pin" +
      (label.est ? " est" : "") +
      (label.usc ? " usc" : "") +
      (label.stack ? " stack" : "") +
      (selected ? " sel" : "");
    el.innerHTML = label.text;
    el.dataset.bid = id;
    enter(el, "p:" + id);
    const marker = addMarker(
      el,
      [x.lng, x.lat],
      `${x.propertyName || street(x.address)} · ${label.description}${group.length > 1 ? ` · ${group.length} options` : ""}`,
      selected ? 2000 : label.est ? 500 : 750,
      () => {
        openDetail(x.id, false);
        scrollCardIntoView(x.id);
      },
    );
    marker._pin = el;
    S.annotations.set(id, marker);
  }
  if (S.F.ghost)
    for (const b of S.buildings) {
      if (!inView(b)) continue;
      if (
        b.kind !== "multifamily" ||
        b.listingIds?.length ||
        !Number.isFinite(b.lat) ||
        !Number.isFinite(b.lng)
      )
        continue;
      if (S.F.safe && ["unsafe-order", "open-violations"].includes(b.safety?.flag)) continue;
      if (S.F.walk && b.walkMin > S.F.walk) continue;
      const el = document.createElement("div");
      el.className = "ghost-dot";
      S.ghostAnns.push(
        addMarker(
          el,
          [b.lng, b.lat],
          `${street(b.address)} · not listed${b.estimate?.mid ? " · ~" + fmt$(b.estimate.mid) + "/mo" : ""}`,
          100,
          () => openGhost(b),
        ),
      );
    }
  S.pinKeys = keys;
  $("#mapKey .key-usc")?.toggleAttribute("hidden", !items.some((i) => i.label.usc));
  updateParcelStyles();
}
function highlightPin(bid, panTo) {
  S.selectedB = bid;
  if (!S.map) renderLocalPreview();
  for (const [id, marker] of S.annotations) {
    marker._pin.classList.toggle("sel", id === bid);
    marker.getElement().style.zIndex =
      id === bid ? 2000 : marker._pin.classList.contains("est") ? 500 : 750;
  }
  updateParcelStyles();
  if (S.map && panTo) {
    // Keep the pin centred in the part of the map the details panel doesn't cover.
    let overlap = 0;
    if (innerWidth > 860 && !$("#drawer").hidden) {
      const mapRect = $("#map").getBoundingClientRect(),
        drawerRect = $("#drawer").getBoundingClientRect();
      overlap = Math.min(
        Math.max(
          0,
          Math.min(mapRect.right, drawerRect.right) - Math.max(mapRect.left, drawerRect.left),
        ),
        mapRect.width - 80,
      );
    }
    S.map.easeTo({
      center: [panTo.lng, panTo.lat],
      zoom: Math.max(S.map.getZoom(), 16),
      offset: [overlap / 2, 0],
      duration: reduceMotion() ? 0 : 500,
    });
  }
}
function scrollCardIntoView(id) {
  const index = (S.displayGroups || []).findIndex(
    (g) => g.x.id === id || g.x.buildingId === S.byId.get(id)?.buildingId,
  );
  if (index >= (S.listLimit || 40)) {
    S.listLimit = Math.ceil((index + 1) / 40) * 40;
    renderList();
  }
  const row =
    $(`.card[data-id="${id}"]`) ||
    $(`.card[data-bid="${CSS.escape(S.byId.get(id)?.buildingId || "")}"]`);
  row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

export {
  renderLocalPreview,
  loadParcelShapes,
  updateParcelStyles,
  fitPatrolMap,
  loadMap,
  pinLabel,
  openMapCluster,
  renderMap,
  highlightPin,
  scrollCardIntoView,
};
