import { comparisonQuote } from "./price-contract.js";

/* ---------------- derived values ---------------- */
const isUnit = (x) => !x.isRoom;
function rentOf(x) {
  return x.catalogRate
    ? null
    : x.publishedRate
      ? x.publishedRate.billingPeriod === "month"
        ? x.publishedRate.amount
        : null
      : (x.rent ?? x.estimate?.mid ?? null);
}
function isEst(x) {
  return x.rent == null && !x.catalogRate && !x.publishedRate;
}
function totalPrice(x, n) {
  const amount = rentOf(x);
  return x.floorplanPricing && amount != null ? amount * (n || 1) : amount;
}
function occ(x) {
  return x.occupancy || { real: {} };
}
/** price per person for a given group size n (falls back to typical). Returns {v, n, ok} */
function perPerson(x, n) {
  const q = comparisonQuote(x, {
    basis: "person",
    people: n,
    records: x.catalogRate ? "university" : "rental",
    period: x.catalogRate?.period,
  });
  return { v: q.amount, n: n || 1, ok: q.amount != null, reason: q.reason };
}
function capacityOK(x, n) {
  if (!n) return true;
  if (x.catalogRate) return (x.catalogCapacity || 1) >= n;
  if (x.floorplanPricing) return n <= x.beds * x.floorplanPricing.occupantsPerRoom;
  const o = occ(x);
  // A shared room holds two: a pair can take both beds, each paying the bed rate.
  if (x.isRoom) return n <= (o.roomType === "shared" ? 2 : 1);
  return (o.real.max || o.real.min || 0) >= n && (x.beds == null || n >= Math.min(x.beds, 1));
}
const has = (x, re) => re.test(x._text);
function amen(x) {
  if (x.amenityFlags) return x.amenityFlags;
  const t = x._text;
  return {
    furnished: x.furnished === true || (/\bfurnished\b/.test(t) && !/\bunfurnished\b/.test(t)),
    parking: !!x.parking || /\bparking\b|\bgarage\b/.test(t),
    laundry:
      /in[- ]unit (?:washer|laundry)|washer\/dryer in|w\/d in|in-unit w\/d|washer and dryer \(in|in-unit laundry|washer & dryer in unit/.test(
        t,
      ) || /in[- ]unit/.test(String(x.laundry || "").toLowerCase()),
    pets:
      (/pets? (?:ok|allowed|friendly|welcome)|cats? ok|dogs? ok/.test(t) ||
        /yes|allowed|ok/i.test(String(x.pets || ""))) &&
      !/no pets/.test(t),
    utilities:
      x.utilitiesIncluded === true || /utilities included|all utilities|utilities incl/.test(t),
  };
}
function safetyFlag(x) {
  return x._b?.safety?.flag || "unknown";
}

export { isUnit, rentOf, isEst, totalPrice, occ, perPerson, capacityOK, has, amen, safetyFlag };
