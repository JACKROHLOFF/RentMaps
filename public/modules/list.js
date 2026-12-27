import { quotedBasis } from "./price-contract.js";
import { $, $$, S, STAR_SVG, esc, favBtn, fmt$, rollNumber, squish } from "./core.js";
import { has, isEst, occ, perPerson, rentOf, totalPrice } from "./pricing.js";
import { renderChips } from "./filters.js";
import { amt, capsule, shownF, utilityState } from "./utilities.js";
import { groupOn, renderGroupList } from "./room-plan.js";

/* ---------------- list ---------------- */
/** The utilities indicator for a card's meta row; mirrors which price lines used to carry one. */
function metaCap(x, F) {
  if (x.priceBasisUnconfirmed) return "";
  if (x.publishedRate) {
    const p = x.publishedRate;
    if (p.billingPeriod !== "month") return "";
    return F.basis === "total" && F.people ? capsule(x, F) : capsule(x, { ...F, basis: "person" });
  }
  if (x.catalogRate)
    return x.catalogRate.period === "month" || utilityState(x)?.state === "included" ? capsule(x, F) : "";
  const range = (x.priceReferences || []).find((v) => v.kind === "Published property-wide rent range");
  if (x.rent == null && range && !F.max && !F.people) return "";
  const r = rentOf(x);
  if (r == null) return "";
  if (!(x.isRoom || ["room", "bed", "person"].includes(quotedBasis(x))) && F.basis === "person" && perPerson(x, F.people).v == null) return "";
  // A posted bed/person rate is shown as-is, so its utilities are for that one person too.
  return capsule(x, shownF(x, F));
}
function priceLine(x, F, opt = {}) {
  if (x.priceBasisUnconfirmed) return '<span class="price est">Confirm price basis</span>';
  if (x.publishedRate) {
    const p = x.publishedRate;
    if (p.billingPeriod === "month" && F.basis === "total" && F.people)
      return `<span class="price">From ${amt(x, F, totalPrice(x, F.people))}<small>/mo for ${F.people}${x.roomType === "shared" ? " · shared rooms" : ""}</small></span>`;
    if (p.billingPeriod === "month")
      return `<span class="price">From ${amt(x, { ...F, basis: "person" }, p.amount)}<small>/person${x.roomType === "shared" ? " · shared room" : ""}</small></span>`;
    return `<span class="price">From ${fmt$(p.amount)}<small>/person · ${esc(p.period)}${x.roomType === "shared" ? " · shared room" : ""}</small></span>`;
  }
  if (x.catalogRate) {
    const p = x.catalogRate;
    return `<span class="price">${fmt$(p.amount)}<small>/${p.basis === "family" ? "family contract" : "person"} · ${esc(p.period)}</small></span>`;
  }
  const publishedRange = (x.priceReferences || []).find(
    (v) => v.kind === "Published property-wide rent range",
  );
  if (x.rent == null && publishedRange && !F.max && !F.people)
    return `<span class="price">${fmt$(publishedRange.amount)}–${fmt$(publishedRange.high)}<small>/mo · building range${publishedRange.basis === "unconfirmed" ? " · basis unconfirmed" : ""}</small></span>`;
  const pp = perPerson(x, F.people),
    r = rentOf(x),
    est = isEst(x);
  if (r == null) return `<span class="price est">Ask for price</span>`;
  if (x.isRoom || ["room", "bed", "person"].includes(quotedBasis(x)))
    return `<span class="price ${est ? "est" : ""}">${amt(x, shownF(x, F), r, { est })}<small>/${["bed", "person"].includes(quotedBasis(x)) ? "person" : "room"}/mo${(x.sharingDetails?.roomType || occ(x).roomType) === "shared" ? " · shared bedroom" : ""}</small></span>`;
  if (F.basis === "person" && pp.v == null)
    return (
      '<span class="price est">Choose group size<small>Whole apartment ' +
      fmt$(r) +
      "/mo</small></span>"
    );
  if (F.basis === "person")
    return `<span class="price ${est ? "est" : ""}" title="${fmt$(r)} total${F.people ? " for " + F.people : ""}">${amt(x, F, pp.v, { est })}<small>/person</small></span>`;
  return `<span class="price ${est ? "est" : ""}">${amt(x, F, r, { est })}<small>/mo</small></span>`;
}
function occBadge(x) {
  if (x.recordType === "property") return "";
  const o = occ(x),
    max = o.real?.max;
  if (!max) return "";
  const conf =
    {
      stated: "operator stated",
      floorplan: "floor-plan estimate",
      size: "size estimate",
      legal: "assumed",
    }[o.confidence] || "unverified";
  return `<span class="badge ${o.needsVerification ? "warn" : ""}">${x.isRoom ? "Room offering" : "Up to " + max + " people"} · ${conf}${o.needsVerification ? " · verify" : ""}</span>`;
}
function availText(x) {
  if (x.recordType === "property") return "Rental property · ask about available units";
  if (x.publishedRate) return esc(x.availableText || "Confirm private lease availability");
  if (x.recordType === "university") return `${esc(x.catalogRate?.academicYear || "USC")} rates`;
  if (x.recordType === "floorplan" || x.availabilityEvidence?.certainty === "unconfirmed")
    return "";
  const t = new Date().toLocaleDateString("en-CA");
  if (x.available && x.available <= t) return "Available now";
  if (x.available)
    return (
      "From " +
      new Date(x.available + "T12:00").toLocaleDateString([], {
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    );
  return x.availableText && !/confirm|not publi/i.test(x.availableText)
    ? esc(String(x.availableText).slice(0, 60))
    : "";
}
/** Row-sized availability: "Now", "Aug 10" (year only when far off), or the operator's short label. */
function availShort(x) {
  if (x.recordType === "property") return "Ask about units";
  if (x.recordType === "university") return "";
  if (x.publishedRate)
    return esc(
      String(x.availableText || "")
        .replace(/^now leasing for /i, "")
        .slice(0, 28),
    );
  if (x.recordType === "floorplan" || x.availabilityEvidence?.certainty === "unconfirmed")
    return "";
  const t = new Date().toLocaleDateString("en-CA");
  if (x.available && x.available <= t) return "Now";
  if (x.available) {
    const d = new Date(x.available + "T12:00"),
      far = d - Date.now() > 300 * 864e5;
    return d.toLocaleDateString(
      [],
      far
        ? { month: "short", day: "numeric", year: "numeric" }
        : { month: "short", day: "numeric" },
    );
  }
  return "";
}
/** One end of a price range that rolls between rent and all-in. */
function rangeAmt(key, r, a, dollar = true, est = false) {
  const d = dollar ? "$" : "",
    t = dollar && est && a > r ? "~" : "";
  return `<span class="amt" data-k="${esc(key)}" data-r="${r}" data-a="${a}" data-pre-r="${d}" data-pre-a="${t}${d}">${S.allIn ? t : ""}${d}${Math.round(S.allIn ? a : r).toLocaleString()}</span>`;
}
function renderList() {
  const F = S.F,
    ol = $("#results");
  const groups = new Map();
  for (const r of S.results) {
    const k = r.x.buildingId || r.x.id;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(r);
  }
  const display = [...groups.values()].map((g) => {
    const sorted = [...g].sort((a, b) => {
      if (
        a.x.publishedRate &&
        b.x.publishedRate &&
        a.x.publishedRate.period === b.x.publishedRate.period
      )
        return a.x.publishedRate.amount - b.x.publishedRate.amount;
      const ap = F.basis === "person" ? a.pp : a.price,
        bp = F.basis === "person" ? b.pp : b.price;
      return (
        (["pp", "price"].includes(F.sort) ? 0 : isEst(a.x) - isEst(b.x)) ||
        (ap ?? Infinity) - (bp ?? Infinity)
      );
    });
    const base = (r) => (F.basis === "person" ? r.pp0 : r.price0),
      withU = (r) => base(r) + (F.basis === "person" ? r.uPP : r.uPrice);
    const rows = g.filter((r) => Number.isFinite(base(r)));
    const ext = (f, m) => (rows.length ? m(...rows.map(f)) : null);
    return {
      x: sorted[0].x,
      options: g.length,
      lo: ext(base, Math.min),
      hi: ext(base, Math.max),
      loA: ext(withU, Math.min),
      hiA: ext(withU, Math.max),
    };
  });
  S.displayGroups = display;
  $("#resultCount").textContent =
    `${groups.size.toLocaleString()} ${groups.size === 1 ? "place" : "places"}`;
  $("#resultNote").textContent =
    F.records === "university" ? (F.period ? "per " + F.period : "USC rates") : "";
  const active =
    $$("#moreFilters input[type=checkbox]").filter((x) => x.checked).length +
    ["#fBaths", "#fType", "#fMoveBy"].filter((id) => $(id).value).length;
  $("#filterCount").textContent = active || "";
  const filterTotal =
    $$(".filters input[type=checkbox]:checked").length +
    [
      "#fPeople",
      "#fBeds",
      "#fBaths",
      "#fMax",
      "#fWalk",
      "#fType",
      "#fMoveBy",
      ...(F.records === "university" ? ["#fPeriod"] : []),
    ].filter((id) => $(id).value !== "" && !$(id).disabled).length;
  $("#activeFilters").textContent = filterTotal || "";
  $("#resetBtn").hidden = !filterTotal && !$("#q").value;
  renderChips(F);
  const modes = $$("[data-records]"),
    picked = () => modes.findIndex((b) => b.getAttribute("aria-pressed") === "true"),
    was = picked();
  modes.forEach((b) =>
    b.setAttribute(
      "aria-pressed",
      b.dataset.records === (F.records === "listing" ? "rental" : F.records),
    ),
  );
  // The mode thumb slides by CSS; give it the same liquid stretch, and only after first paint.
  const seg = $(".mode-seg"),
    now = picked();
  if (seg?.classList.contains("ready")) {
    if (was >= 0 && now >= 0 && was !== now)
      squish(
        seg.querySelector(":scope>.seg-thumb"),
        Math.abs(now - was) * modes[now].offsetWidth,
        modes[now].offsetWidth,
      );
  } else if (seg && !seg._readying) {
    seg._readying = true;
    requestAnimationFrame(() => requestAnimationFrame(() => seg.classList.add("ready")));
  }
  rollNumber($("#showResults"), groups.size, (v) => `Show ${v}`);
  if (groupOn()) {
    renderGroupList();
    return;
  }
  if (!S.results.length) {
    const tips = [
      F.max && !$("#fMax").disabled ? ["fMax", "Any budget"] : null,
      F.walk ? ["fWalk", "Any walk"] : null,
      F.beds !== "" ? ["fBeds", "Any beds"] : null,
      $$("#mustHaves input:checked").length ? ["must", "Clear must-haves"] : null,
    ].filter(Boolean);
    ol.innerHTML =
      F.fav && !S.favs.size
        ? `<li class="empty"><strong>No saved places yet.</strong>Tap ${STAR_SVG} on any place to keep it here.</li>`
        : `<li class="empty"><strong>Nothing matches yet.</strong>${tips.length ? `<span class="relax">${tips.map(([k, t]) => `<button class="btn small" data-unchip="${k}">${t}</button>`).join("")}</span>` : ""}</li>`;
    return;
  }
  ol.innerHTML =
    display
      .slice(0, S.listLimit || 40)
      .map(({ x, options, lo, hi, loA, hiA }) => {
        const o = occ(x),
          loc = x.locationEvidence;
        const shortAddress = x.address.split(/,|\s+Los Angeles/i)[0];
        const title = x.propertyName || shortAddress;
        const showsBuildingRange =
          x.rent == null &&
          !F.max &&
          !F.people &&
          (x.priceReferences || []).some((v) => v.kind === "Published property-wide rent range");

        return `<li class="card ${S.selected === x.id ? "active" : ""}" data-id="${x.id}" data-bid="${esc(x.buildingId)}">${thumbGap}
      <div><button class="row-title" data-open="${x.id}">${esc(title)}</button><div class="addr" title="${esc(x.address)}">${esc(title.trim().toLowerCase() === shortAddress.trim().toLowerCase() ? x.operator || x.source : shortAddress)}</div>
      ${options > 1 && lo != null && !x.catalogRate && !x.publishedRate ? `<span class="price">${rangeAmt(x.id + ":lo", lo, loA, true, utilityState(x)?.state === "estimate")}${hi > lo || hiA > loA ? "–" + rangeAmt(x.id + ":hi", hi, hiA, false) : ""}<small>${F.basis === "person" ? "/person/mo" : F.people ? "/mo for " + F.people + " people" : "/apartment/mo"}</small></span>` : priceLine(x, F)}<div class="meta"><span>${x.beds === 0 ? "Studio" : x.beds != null ? x.beds + " bd" : "Beds?"}${x.baths ? " · " + +x.baths + " ba" : ""}</span>${metaCap(x, F)}</div>
      ${availShort(x) ? `<div class="row-evidence avail-dot">${availShort(x)}</div>` : ""}${favBtn(x.id)}</div></li>`;
      })
      .join("") +
    (display.length > (S.listLimit || 40)
      ? `<li class="load-more"><button class="btn small" data-more title="Showing ${S.listLimit || 40} of ${display.length}">Show more</button></li>`
      : "");
}
/* Photos belong to the landlord. An outline marks where each one goes in the full version. */
export const thumbGap = `<div class="thumb gap" title="Photo left out: we don’t have the landlord’s permission" aria-hidden="true"></div>`;
function uscCostEvidence(x) {
  const c = x.costInfo;
  if (!c) return "";
  const m = c.mealPlan,
    full = m.category === "full",
    grad = m.category === "graduate-family";
  const meal = grad
    ? "Graduate students have no required meal plan."
    : full
      ? `Required Cardinal plan: ${fmt$(m.cardinalPerSemester)} per semester (${fmt$(m.cardinalPerSemester * 2)} for fall + spring).`
      : `Sophomores, juniors and seniors: required Flex120 plan ${fmt$(m.flex120PerSemester)} per semester (${fmt$(m.flex120PerSemester * 2)} for fall + spring). First-year residents require Cardinal, ${fmt$(m.cardinalPerSemester)} per semester.`;
  return `<p>${meal} <a href="${esc(m.sourceUrl)}" target="_blank" rel="noopener">USC meal plans</a></p><p>Rent includes ${c.utilities.included.map(esc).join(", ")}. <a href="${esc(c.utilities.sourceUrl)}" target="_blank" rel="noopener">Included utilities</a></p><p>Application: ${fmt$(c.fees.application)}, nonrefundable. Contract confirmation: ${fmt$(c.fees.confirmationPayment)} (${fmt$(c.fees.springSummerConfirmationPayment)} for spring/summer), credited to the account when the contract is fulfilled. <a href="${esc(c.fees.sourceUrl)}" target="_blank" rel="noopener">Housing fees</a></p><p>${esc(c.laundry)} ${esc(c.parking)}</p>`;
}
export { priceLine, occBadge, availText, availShort, renderList, uscCostEvidence };
