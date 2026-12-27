// Utilities beside the rent: included, a documented charge, or an estimate — never silently zero.
import { S, esc, fmt$ } from "./core.js";
import { quotedBasis } from "./price-contract.js";

/* City of Los Angeles multi-family utility allowances (HACLA Section 8, effective Dec 1, 2025),
   monthly $ by bedrooms 0–4+. Low = basic use; high adds A/C (electric) or gas space heating.
   https://www.hacla.org/en/about-section-8/utility-allowances
   A public, cited stand-in until real bills support a model; swap the table, keep the UI. */
const ALLOWANCE = {
  electric: { low: [17, 24, 30, 37, 47], high: [25, 35, 44, 54, 69] },
  gas: { low: [13, 18, 23, 29, 36], high: [22, 30, 39, 48, 60] },
  water: { low: [61, 85, 109, 133, 169], high: [61, 85, 109, 133, 169] },
  trash: { low: [56, 56, 56, 56, 56], high: [56, 56, 56, 56, 56] },
};
const SERVICES = Object.keys(ALLOWANCE);
const ALIAS = { electricity: "electric", gas: "gas", water: "water", sewer: "water", "hot water": "water", trash: "trash" };
export const SVC_LABEL = { electric: "Electric", gas: "Gas", water: "Water", trash: "Trash" };
export const BOLT_SVG =
  '<svg class="ico" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M9.2 1.5 3.5 9h4l-.9 5.5L12.5 7h-4z" fill="currentColor"/></svg>';
const CHECK_SVG =
  '<svg class="ico" viewBox="0 0 16 16" width="11" height="11" aria-hidden="true"><path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

/** Per-service status for the whole unit: "incl" | "fee" | "est". Null when nothing can be said. */
export function utilityState(x) {
  if (x._util !== undefined) return x._util;
  const inc = new Set((x.util?.inc || []).map((s) => ALIAS[s]).filter(Boolean));
  // Electric, gas and water named together means a utilities-paid lease; trash rides along.
  if ((inc.has("electric") && inc.has("gas") && inc.has("water")) || (x.utilitiesIncluded === true && !inc.size))
    SERVICES.forEach((s) => inc.add(s));
  const fee = x.util?.fee;
  const b = Math.min(4, Math.max(0, x.beds ?? (x.isRoom ? 1 : -1)));
  let r = null;
  if (inc.size === SERVICES.length) r = { state: "included", svc: Object.fromEntries(SERVICES.map((s) => [s, "incl"])) };
  else if (fee) r = { state: "charge", fee: fee.c / 100, feeBasis: fee.b, svc: Object.fromEntries(SERVICES.map((s) => [s, inc.has(s) ? "incl" : "fee"])) };
  else if (x.beds != null || x.isRoom) {
    const missing = SERVICES.filter((s) => !inc.has(s));
    const sum = (k) => missing.reduce((t, s) => t + ALLOWANCE[s][k][b], 0);
    r = {
      state: "estimate",
      low: sum("low"),
      high: sum("high"),
      svc: Object.fromEntries(SERVICES.map((s) => [s, inc.has(s) ? "incl" : "est"])),
      parts: Object.fromEntries(missing.map((s) => [s, (ALLOWANCE[s].low[b] + ALLOWANCE[s].high[b]) / 2])),
    };
    r.mid = (r.low + r.high) / 2;
  }
  return (x._util = r);
}

/** Monthly utilities on the same basis as the price being shown (person, room or whole unit). */
export function utilAdd(x, F = {}) {
  const u = utilityState(x);
  if (!u) return null;
  if (u.state === "included") return { ...u, add: 0 };
  if (x.catalogRate && x.catalogRate.period !== "month") return null;
  const basis = x.catalogRate || x.publishedRate ? "person" : quotedBasis(x);
  const shared = (x.sharingDetails?.roomType || x.occupancy?.roomType || x.roomType) === "shared";
  const beds = Math.max(1, x.beds || 1),
    n = Number(F.people) || null;
  let people, share;
  if (basis === "bed" || basis === "person") {
    // Cover the same people as the comparison quote: a per-person plan for n, or both beds of a shared room.
    people = F.basis !== "person" && n && (x.floorplanPricing || (shared && n === 2)) ? n : 1;
    share = people / beds / (shared ? 2 : 1);
  } else if (basis === "room") {
    people = shared ? 2 : 1;
    share = 1 / beds;
  } else if (F.basis === "person") {
    if (!n) return null;
    people = 1;
    share = 1 / n;
  } else {
    people = n || beds;
    share = 1;
  }
  if (u.state === "charge") {
    // A per-person charge is billed per occupant; a per-unit charge is split like the rent.
    const add = u.feeBasis === "unit" ? Math.round(u.fee * share) : u.fee * people;
    return { ...u, add, people, share };
  }
  // Round each service, then add: the breakdown always sums to the number added to the price.
  const partAdd = Object.fromEntries(Object.entries(u.parts).map(([s, v]) => [s, Math.round((v * share) / 5) * 5]));
  const add = Object.values(partAdd).reduce((t, v) => t + v, 0);
  return { ...u, add, partAdd, people, share };
}

/** Filters matching a posted price as shown: a bed/person rate stays per person unless a per-person plan is totalled for the group. */
export function shownF(x, F = {}) {
  if (F.basis === "total" && F.people && x.floorplanPricing) return F;
  return x.publishedRate || ["bed", "person"].includes(quotedBasis(x)) ? { ...F, basis: "person" } : F;
}

/** A price number that can roll between rent and all-in. */
export function amt(x, F, value, { est = false, key = "", dollar = true, tilde = true } = {}) {
  const u = utilAdd(x, F);
  const all = value + (u?.add || 0),
    eu = tilde && u?.state === "estimate";
  est = tilde && est;
  const shown = S.allIn ? all : value;
  const pre = (est || (S.allIn && eu) ? "~" : "") + (dollar ? "$" : "");
  return `<span class="amt" data-k="${esc(key || x.id)}" data-r="${value}" data-a="${all}" data-pre-r="${est ? "~" : ""}${dollar ? "$" : ""}" data-pre-a="${est || eu ? "~" : ""}${dollar ? "$" : ""}">${pre}${Math.round(shown).toLocaleString()}</span>`;
}

/** The glass capsule for card rows, shown only while the top "Utilities" button is on. */
export function capsule(x, F) {
  const u = utilAdd(x, F);
  if (!u) return "";
  const inc = SERVICES.filter((s) => u.svc[s] === "incl");
  const names = inc.map((s) => SVC_LABEL[s]).join(", ");
  const partial = inc.length && inc.length < SERVICES.length;
  const word =
    u.state === "included"
      ? "Utilities included"
      : `${inc.length ? names + " included. " : ""}${u.state === "charge" ? `Utility charge ${fmt$(u.add)} a month` : `Remaining utilities about ${fmt$(u.add)} a month, estimated`}`;
  const note = partial ? ` <span class="ucap-inc">(${names} included)</span>` : "";
  // A documented charge reads as exact; an allowance-based estimate says so in visible text.
  const text =
    u.state === "included"
      ? `${CHECK_SVG}Utilities included`
      : u.state === "charge"
        ? `<b>+${fmt$(u.add)}</b> utility charge${note}`
        : `<b>+~${fmt$(u.add)}</b> utilities est.${note}`;
  const tone = u.state === "included" ? "all" : partial ? "some" : "none";
  return `<span class="ucap u-${u.state} t-${tone}" role="note" aria-label="${word}" title="${word}">${text}</span>`;
}

/** Plain text for the posting page. It explains exactly the utility amount added to the shown price:
    included services, a documented charge with its billing basis, or a labelled allowance estimate. */
export function utilityLine(x, F) {
  const u = utilAdd(x, shownF(x, F));
  if (!u) return "";
  if (u.state === "included") return `<p class="util-line"><span class="u-incl">Utilities included ${CHECK_SVG}</span></p>`;
  const parts = SERVICES.filter((s) => u.svc[s] === "incl").map(
    (s) => `<span class="u-incl">${SVC_LABEL[s]} included</span>`,
  );
  if (u.state === "charge") {
    const per =
      u.feeBasis === "unit"
        ? `${fmt$(u.fee)}/mo for the unit${u.add !== u.fee ? ", " + fmt$(u.add) + " share" : ""}`
        : `${fmt$(u.fee)}/mo per person${u.people > 1 ? ` × ${u.people} = ${fmt$(u.add)}` : ""}`;
    parts.push(`<span class="u-bad">Utility charge ${per}</span>`);
  } else {
    const est = SERVICES.filter((s) => u.svc[s] === "est").map((s) => `${SVC_LABEL[s]} ~${fmt$(u.partAdd[s])}`);
    parts.push(
      `<span class="u-est" title="Estimated from Los Angeles utility allowances; the listing does not say who pays">Est. ~${fmt$(u.add)}/mo: ${est.join(", ")}</span>`,
    );
  }
  return `<p class="util-line">${parts.join("")}</p>`;
}
