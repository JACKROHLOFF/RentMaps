import { utilAdd } from "./utilities.js";
import { comparisonQuote } from "./price-contract.js";
import { $, $$, S, WALK_SVG, esc, fmt$, place, placeThumbs } from "./core.js";
import { amen, capacityOK, has, isEst, occ, perPerson, safetyFlag } from "./pricing.js";
import { G, groupOn, runGroup, syncPlanFilters } from "./room-plan.js";
import { renderList } from "./list.js";
import { renderMap } from "./map.js";

/* ---------------- filtering / ranking ---------------- */
function readFilters() {
  return {
    period: $("#fPeriod").value,
    records: $("#fRecords").value,
    verified: $("#cVerified").checked,
    people: +$("#fPeople").value || null,
    beds: $("#fBeds").value,
    baths: $("#fBaths").value,
    max: $("#fMax").disabled ? null : +$("#fMax").value || null,
    basis: $("#fBasis").value,
    type: $("#fType").value,
    moveBy: $("#fMoveBy").value,
    walk: +$("#fWalk").value || null,
    sort: $("#fSort").value,
    posted: $("#cPosted").checked,
    furnished: $("#cFurnished").checked,
    parking: $("#cParking").checked,
    laundry: $("#cLaundry").checked,
    pets: $("#cPets").checked,
    util: $("#cUtil").checked,
    tour: $("#cTour").checked,
    plan: $("#cPlan").checked,
    hidden: $("#cHidden").checked,
    safe: $("#cSafe").checked,
    fav: $("#cFav").checked,
    ghost: $("#cGhost").checked,
  };
}
/* ---------------- filter controls: pills, stepper, budget ----------------
   The hidden native inputs remain the source of truth; these mirror and write to them. */
const PILL_TEXT = {
  fBeds: { "": "Any", 0: "Studio", 6: "6+" },
  fType: { unit: "Whole", private: "Own room", shared: "Shared" },
};
function syncFilterUI(F = readFilters()) {
  $$("[data-pills]").forEach((box) => {
    const sel = $("#" + box.dataset.pills),
      opts = [...sel.options],
      unit = box.dataset.unit;
    if (box.querySelectorAll("[data-pill]").length !== opts.length) {
      box.innerHTML =
        '<span class="seg-thumb" aria-hidden="true"></span>' +
        opts
          .map(
            (o) =>
              `<button type="button" role="radio" data-pill="${esc(o.value)}" aria-label="${esc(o.text)}${unit && o.value ? " " + unit : ""}">${esc(PILL_TEXT[sel.id]?.[o.value] ?? o.text)}</button>`,
          )
          .join("") +
        (unit ? `<span class="seg-unit" aria-hidden="true">${esc(unit)}</span>` : "");
      box.style.setProperty("--n", opts.length);
    }
    const i = Math.max(0, sel.selectedIndex);
    box.style.setProperty("--i", i);
    box.querySelectorAll("[data-pill]").forEach((b, k) => {
      b.setAttribute("aria-checked", k === i);
      b.tabIndex = k === i ? 0 : -1;
    });
  });
  const n = +$("#fPeople").value || 0;
  $("#peopleOut").textContent = n ? n + (n === 1 ? " person" : " people") : "Any";
  $('[data-people-step="-1"]').disabled = !n;
  $('[data-people-step="1"]').disabled = n >= 12;
  const unit = F.basis === "total",
    tag = $("#basisToggle");
  tag.textContent = unit ? "/unit" : "/person";
  tag.setAttribute(
    "aria-label",
    unit
      ? "Budget is for the whole unit. Switch to per person"
      : "Budget is per person. Switch to whole unit",
  );
  $("#cListing").checked = F.records === "listing";
  syncBudget(F);
  placeThumbs($("#filterPopover"));
}
/* Budget: a histogram of what places cost (in the current mode) behind one slider. Far right means any price. */
let histKey = null,
  hist = { top: 6000, bins: 28 };
function syncBudget(F = readFilters()) {
  const range = $("#fMaxRange"),
    box = $("#budgetHist");
  if (!range || !S.listings) return;
  const key = [F.records, F.basis, F.people].join("|");
  if (key !== histKey) {
    histKey = key;
    const vals = [];
    for (const x of S.listings) {
      if (x.recordType === "university" || (F.records === "listing" && x.recordType !== "listing"))
        continue;
      const v = F.basis === "person" ? perPerson(x, F.people).v : comparisonQuote(x, F).amount;
      if (Number.isFinite(v) && v > 0) vals.push(v);
    }
    vals.sort((a, b) => a - b);
    const top = Math.max(
        1000,
        Math.ceil((vals[Math.floor(vals.length * 0.95)] || 3000) / 500) * 500,
      ),
      counts = Array(hist.bins).fill(0);
    for (const v of vals) counts[Math.min(hist.bins - 1, Math.floor((v / top) * hist.bins))]++;
    const peak = Math.max(1, ...counts);
    hist.top = top;
    range.max = top;
    box.innerHTML = counts
      .map((c) => `<i style="--h:${c ? Math.max(8, Math.round((c / peak) * 100)) : 0}%"></i>`)
      .join("");
  }
  const max = +$("#fMax").value || 0;
  if (document.activeElement !== range) range.value = max && max < hist.top ? max : hist.top;
  range.style.setProperty("--p", (+range.value / hist.top) * 100 + "%");
  box
    .querySelectorAll("i")
    .forEach((b, i) => b.classList.toggle("in", !max || ((i + 0.5) / hist.bins) * hist.top <= max));
}
/* Active filters as chips: they appear only when something is set, and × removes just that one. */
function renderChips(F) {
  const c = [],
    add = (k, label, title = "") =>
      c.push(
        `<span class="chip" role="listitem"${title ? ` title="${esc(title)}"` : ""}>${label}<button type="button" data-unchip="${esc(k)}" aria-label="Remove ${esc(label.replace(/<[^>]+>/g, ""))}">×</button></span>`,
      );
  if (F.people && !groupOn()) add("fPeople", F.people + (F.people === 1 ? " person" : " people"));
  if (F.beds !== "")
    add("fBeds", F.beds === "0" ? "Studio" : F.beds === "6" ? "6+ bed" : F.beds + " bed");
  if (F.baths) add("fBaths", F.baths + " bath");
  if (F.max && !$("#fMax").disabled)
    add("fMax", "≤ " + fmt$(F.max) + (F.basis === "total" ? "/unit" : "/person"));
  if (F.records === "university" && F.period)
    add("fPeriod", F.period === "semester" ? "Semester" : "Month");
  if (F.type && !groupOn())
    add("fType", { unit: "Whole unit", private: "Own room", shared: "Shared room" }[F.type]);
  if (F.walk) add("fWalk", `${WALK_SVG}≤ ${F.walk} min`, "Walk to " + place().name);
  if (F.moveBy)
    add(
      "fMoveBy",
      "By " +
        new Date(F.moveBy + "T12:00").toLocaleDateString([], { month: "short", day: "numeric" }),
    );
  $$("#mustHaves input:checked").forEach((i) => add(i.id, esc(i.parentNode.textContent.trim())));
  $("#chips").innerHTML = c.join("");
  $("#chips").hidden = !c.length;
}
function unchip(k) {
  if (k === "must") $$("#mustHaves input").forEach((i) => (i.checked = false));
  else {
    const el = $("#" + k);
    if (!el) return;
    if (el.type === "checkbox") el.checked = false;
    else el.value = "";
  }
  run();
}
function run() {
  const lc = $("#cListing"),
    rec = $("#fRecords");
  if (lc.checked && rec.value !== "listing" && rec.value !== "university") rec.value = "listing";
  else if (!lc.checked && rec.value === "listing") rec.value = "rental";
  const F = readFilters();
  const campus = F.records === "university";
  if (campus && !F.period && ["pp", "price"].includes(F.sort)) {
    F.sort = "match";
    $("#fSort").value = "match";
  }
  $("#budgetLabel").hidden = campus;
  $("#periodLabel").hidden = !campus;
  $("#fMax").disabled = campus;
  for (const value of ["pp", "price"])
    $('#fSort option[value="' + value + '"]').disabled = campus && !F.period;
  syncFilterUI(F);
  // With a room plan, the configuration engine replaces people/budget/lease-type math (perPerson, capacityOK).
  const grp = groupOn(),
    ids = [];
  syncPlanFilters();
  // Leaving group mode cancels an in-flight room search, so its late answer can't replace these results.
  if (!grp && G.status === "loading") {
    G.ctrl?.abort();
    G.ticket++;
    G.lastKey = null;
    G.status = "idle";
    $("#results").classList.remove("pending");
  }
  const today = new Date().toLocaleDateString("en-CA");
  const out = [];
  for (const x of S.listings) {
    if (F.records === "rental" && x.recordType === "university") continue;
    if (F.records === "listing" && x.recordType !== "listing") continue;
    if (F.records === "university" && x.recordType !== "university") continue;
    if (campus && F.period && x.catalogRate?.period !== F.period) continue;
    if (F.verified && !x.locationEvidence?.verifiedParcel) continue;
    if (F.fav && !S.favs.has(x.id)) continue;
    if (F.posted && isEst(x) && !x.catalogRate) continue;
    let pp = { v: null };
    if (!grp) {
      if (F.beds !== "") {
        const b = +F.beds;
        if (b === 6 ? (x.beds ?? -1) < 6 : x.beds !== b) continue;
      }
      if (F.baths && x.baths !== +F.baths) continue;
      if (F.type === "unit" && x.isRoom) continue;
      if (F.type === "private" && !(x.isRoom && occ(x).roomType !== "shared")) continue;
      if (F.type === "shared" && !(x.isRoom && occ(x).roomType === "shared")) continue;
      // One person asking for a studio or 1-bed wants the whole place: price it as the unit, never a shared bed.
      if (
        F.people === 1 &&
        (F.beds === "0" || F.beds === "1") &&
        F.type !== "shared" &&
        x.isRoom &&
        occ(x).roomType === "shared"
      )
        continue;
      if (!capacityOK(x, F.people)) continue;
      pp = perPerson(x, F.people);
      // Budget and sort share one normalized quote: a shared bed for two is two beds, not one.
      let price = F.basis === "person" ? pp.v : comparisonQuote(x, F).amount;
      if (S.allIn && price != null) price += utilAdd(x, F)?.add || 0;
      if (F.max && (price == null || price > F.max)) continue;
    }
    if (F.moveBy && x.available && x.available > F.moveBy) continue;
    const leaseYear = (x.availableText || "").match(
      /(?:pre[- ]?leas(?:ing|e)|fall)\D{0,15}(20\d{2})/i,
    );
    if (F.moveBy && leaseYear && +leaseYear[1] > +F.moveBy.slice(0, 4)) continue;
    if (F.moveBy && !x.available && F.moveBy <= today) continue;
    if (F.walk && x.walkMin > F.walk) continue;
    const a = amen(x);
    if (F.furnished && !a.furnished) continue;
    if (F.parking && !a.parking) continue;
    if (F.laundry && !a.laundry) continue;
    if (F.pets && !a.pets) continue;
    if (F.util && !a.utilities) continue;
    if (F.tour && !(x.tours || []).length) continue;
    if (F.plan && !x.hasFloorplan) continue;
    if (F.hidden && !grp && !occ(x).hiddenCapacity) continue;
    if (F.safe && ["unsafe-order", "open-violations"].includes(safetyFlag(x))) continue;
    if (S.houseOnly && x._b?.kind !== "house" && !/house|home/.test(x._text)) continue;
    let score = 0;
    if (S.textTerms.length) {
      let hit = 0,
        nameHits = 0;
      for (const term of S.textTerms) {
        const match = (text) =>
          /^\d+$/.test(term)
            ? new RegExp("(^|[^0-9])" + term + "([^0-9]|$)").test(text)
            : text.includes(term);
        if (match(x._text)) hit++;
        if (match((x.propertyName || "").toLowerCase()) || match((x.operator || "").toLowerCase()))
          nameHits++;
      }
      if (hit < S.textTerms.length) continue;
      score += hit * 10 + (nameHits === S.textTerms.length ? 80 : 0);
    }
    if (grp) {
      ids.push(x.id);
      continue;
    }
    score += isEst(x) ? 0 : 6;
    score -= x.recordType === "floorplan" ? 3 : x.recordType === "university" ? 4 : 0;
    score += x.hasFloorplan ? 3 : 0;
    score += (x.tours || []).length ? 2 : 0;
    score += occ(x).confidence === "stated" ? 2 : occ(x).confidence === "floorplan" ? 1.5 : 0;
    score -= x.walkMin / 10;
    const pp0 = campus ? comparisonQuote(x, { ...F, basis: "person" }).amount : pp.v,
      price0 = comparisonQuote(x, F).amount,
      uPP = pp0 == null ? 0 : utilAdd(x, { ...F, basis: "person" })?.add || 0,
      uPrice = price0 == null ? 0 : utilAdd(x, F)?.add || 0;
    // Sorting follows what the rows show: rent, or rent plus utilities once all-in is on.
    out.push({
      x,
      pp0,
      price0,
      uPP,
      uPrice,
      pp: pp0 == null ? null : pp0 + (S.allIn ? uPP : 0),
      price: price0 == null ? null : price0 + (S.allIn ? uPrice : 0),
      score,
    });
  }
  if (grp) {
    runGroup(F, ids);
    return;
  }
  const key = {
    match: (r) => -r.score,
    pp: (r) => r.pp ?? 1e9,
    price: (r) => r.price ?? 1e9,
    walk: (r) => r.x.walkMin,
    avail: (r) => r.x.available || "9999",
    capacity: (r) => -(occ(r.x).real.max || 0),
  }[F.sort];
  out.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
  S.results = out;
  S.F = F;
  S.listLimit = 40;
  S.resultVersion = (S.resultVersion || 0) + 1;
  renderList();
  renderMap();
}

export {
  readFilters,
  PILL_TEXT,
  syncFilterUI,
  histKey,
  hist,
  syncBudget,
  renderChips,
  unchip,
  run,
};
