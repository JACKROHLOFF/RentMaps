import { $, S, applyDest } from "./core.js";
import { has } from "./pricing.js";
import { run } from "./filters.js";

/* ---------------- data ---------------- */
async function fetchJson(url) {
  const controller = new AbortController(),
    timer = setTimeout(() => controller.abort(), 15000);
  try {
    const r = await fetch(url, { signal: controller.signal });
    if (!r.ok)
      throw Object.assign(new Error("Data request failed (" + r.status + ")"), {
        status: r.status,
      });
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}
async function loadData() {
  const [l, c] = await Promise.all([
    fetchJson("data/search.json"),
    fetchJson("data/coverage.json").catch(() => null),
  ]);
  S.detailBase = l.detailBase;
  S.detailCache = new Map();
  S.listings = l.listings;
  S.buildings = l.buildings;
  S.coverage = c;
  S.byId = new Map(S.listings.map((x) => [x.id, x]));
  S.bById = new Map(S.buildings.map((x) => [x.id, x]));
  applyDest(S.dest);
  for (const x of S.listings) {
    x._b = S.bById.get(x.buildingId);
    x._text = [
      x.propertyName,
      x.operator,
      x.address,
      x.headline,
      x.unitSpecs,
      l.searchTexts[x.searchId] || "",
    ]
      .join(" ")
      .toLowerCase();
  }
  const gen = new Date(l.generated);
  $("#freshness").textContent =
    "Updated " + gen.toLocaleDateString([], { month: "short", day: "numeric" });
  $("#freshness").title =
    `${(c?.rentalOfferings ?? S.listings.filter((x) => x.recordType === "listing").length).toLocaleString()} rental records · ${c?.propertyCatalogRecords || 0} property catalogs · ${c?.universityBuildings || 0} USC buildings · ${gen.toLocaleDateString([], { month: "short", day: "numeric" })}`;
  const select = $("#fPeople"),
    current = select.value;
  select.innerHTML =
    '<option value="">Any group</option>' +
    Array.from(
      { length: 12 },
      (_, i) => `<option value="${i + 1}">${i + 1} ${i ? "people" : "person"}</option>`,
    ).join("");
  select.value = current;
}
async function ensureDetail(record) {
  if (!record || record._detailLoaded || !record.detailShard) return record;
  const url = S.detailBase + record.detailShard + ".json";
  if (!S.detailCache.has(url))
    S.detailCache.set(
      url,
      fetchJson(url).catch((error) => {
        S.detailCache.delete(url);
        throw error;
      }),
    );
  const records = await S.detailCache.get(url),
    full = records[record.id];
  if (!full)
    throw Object.assign(new Error("This record changed since the page loaded."), { stale: true });
  Object.assign(record, full, { _detailLoaded: true });
  return record;
}
/** True when details failed because the page holds an older data version than the server now publishes. */
const isStale = (error) => error?.stale || error?.status === 404;
let staleReload = null;
function reloadStaleRecords() {
  return (staleReload ||= loadData()
    .then(() => {
      run();
    })
    .finally(() => {
      staleReload = null;
    }));
}
async function loadRecords() {
  try {
    await loadData();
    run();
    document.documentElement.dataset.recordsReadyMs = Math.round(performance.now());
  } catch (error) {
    $("#resultCount").textContent = "Records could not load";
    $("#results").innerHTML =
      '<li class="empty">The saved housing data could not load. <button class="btn small" data-retry-records>Try again</button></li>';
    $("#freshness").textContent =
      error.name === "AbortError" ? "Loading timed out. Try again." : error.message;
  }
}

export { fetchJson, loadData, ensureDetail, isStale, staleReload, reloadStaleRecords, loadRecords };
