import { has, occ, perPerson, rentOf } from "./pricing.js";

("use strict");
/* Trojan Housing Search — client app (no build step). */

const CAMPUS = { lat: 34.0205, lng: -118.2856 };
const PLACES = {
  rtcc: { name: "RTCC", lat: 34.0204, lng: -118.2863 },
  village: { name: "the Village", lat: 34.0259, lng: -118.2852 },
  leavey: { name: "Leavey", lat: 34.0218, lng: -118.2829 },
  jff: { name: "JFF", lat: 34.0187, lng: -118.2825 },
  parkside: { name: "Parkside", lat: 34.019, lng: -118.2903 },
  lyon: { name: "Lyon Center", lat: 34.0244, lng: -118.2884 },
};
const PLACE_ALIASES = [
  [/\b(?:rtcc|tcc|tutor(?: campus center)?|campus center)\b/, "rtcc"],
  [/\b(?:usc )?village\b/, "village"],
  [/\bleavey(?: library)?\b/, "leavey"],
  [/\b(?:jff|fertitta(?: hall)?|marshall)\b/, "jff"],
  [/\bparkside\b/, "parkside"],
  [/\blyon(?: center| gym| rec)?\b/, "lyon"],
];
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const fmt$ = (v) =>
  v == null ? "—" : "$" + Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 });
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
/* Glyphs instead of words: a walker means walk time, a star means saved. */
const WALK_SVG =
  '<svg class="ico" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><circle cx="9" cy="2.6" r="1.6"/><path d="M8.2 5.2 6.4 9.1l2.3 1.6.8 4.1M8.2 5.2l2.1 2.4 2.1.6M6.4 9.1 5 14.8M8.4 5.3 5.5 6.6 4.6 9" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const STAR_SVG =
  '<svg class="ico star" viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="m8 1.8 1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.6l-3.8 2 .7-4.3-3.1-3 4.3-.6Z" stroke-linejoin="round"/></svg>';
/** Street line only: drops the city, state and ZIP however the source wrote them. */
const street = (a) =>
  String(a || "")
    .replace(/,?\s+Los Angeles\b.*$/i, "")
    .replace(/^(.+?)\s+-\s+\1$/i, "$1");
const walkTag = (x) =>
  `<span class="walk" title="~${x.walkMin} min walk to ${esc(place().name)}">${WALK_SVG}${x.walkMin} min</span>`;
const CMP_SVG =
  '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3 5.5h9.5M10 3l2.5 2.5L10 8M13 10.5H3.5M6 8l-2.5 2.5L6 13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const pplTxt = (n) => n + (n === 1 ? " person" : " people");
/** People sharing a whole unit: the range it fits, and where to start (the same count the result rows assume). */
function shareRange(y) {
  const o = occ(y);
  if (
    y.isRoom ||
    y.catalogRate ||
    y.publishedRate ||
    y.recordType === "property" ||
    rentOf(y) == null ||
    !(o.real?.max > 1)
  )
    return null;
  return [Math.max(1, Math.min(o.real.min || 1, o.real.max)), Math.min(o.real.max, 12)];
}
const shareEach = (y, n) => (n > 1 ? `<b>${fmt$(perPerson(y, n).v)}</b> each` : "");
function shareCalc(y, F) {
  const r = shareRange(y);
  if (!r) return "";
  const start =
      S.shareN && S.shareN >= r[0] && S.shareN <= r[1]
        ? S.shareN
        : perPerson(y, F.people).n || r[0],
    n = Math.max(r[0], Math.min(r[1], start));
  return `<div class="share-calc" data-share="${y.id}" data-n="${n}" data-lo="${r[0]}" data-hi="${r[1]}" role="group" aria-label="Split the rent"><div class="stepper"><button type="button" data-share-step="-1" aria-label="One fewer person" ${n <= r[0] ? "disabled" : ""}>−</button><output aria-live="polite">${pplTxt(n)}</output><button type="button" data-share-step="1" aria-label="One more person" ${n >= r[1] ? "disabled" : ""}>+</button></div><span class="share-out">${shareEach(y, n)}</span></div>`;
}
const favBtn = (id) => {
  const on = S.favs.has(id);
  return `<button type="button" class="fav ${on ? "on" : ""}" data-fav="${id}" aria-pressed="${on}" aria-label="Save" title="${on ? "Saved" : "Save"}">${STAR_SVG}</button>`;
};
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/** Liquid stretch: a moving glass thumb or lens elongates along its path, then settles round.
 *  Uses the individual `scale` property, so it never fights CSS `translate`/`transform`. */
function squish(el, dist, size, axis = "x") {
  if (!el || !el.animate || !(size > 0) || !(dist > 1)) return;
  if (reduceMotion()) return;
  const s = Math.min(axis === "x" ? 0.12 : 0.03, (dist / size) * (axis === "x" ? 0.05 : 0.02));
  if (s < 0.004) return;
  const a = 1 + s,
    b = 1 - s * 0.6,
    mid = axis === "x" ? `${a} ${b}` : `${1 - s * 0.3} ${a}`;
  el._squish?.cancel();
  el._squish = el.animate(
    [{ scale: "1 1" }, { scale: mid, offset: 0.35 }, { scale: "1 1" }],
    { duration: 420, easing: "cubic-bezier(.3,.7,.4,1)" },
  );
}
/** Sit each segmented thumb exactly under its chosen button (buttons can differ in width). */
function placeThumbs(root = document) {
  root.querySelectorAll(".seg.glide").forEach((seg) => {
    const b = seg.querySelector('[aria-pressed="true"],[aria-checked="true"]');
    if (!b || !b.offsetWidth) return;
    const first = !seg.style.getPropertyValue("--x");
    if (first) seg.classList.add("settle"); // new controls appear in place; later changes slide
    else {
      const was = parseFloat(seg.style.getPropertyValue("--x")),
        to = b.offsetLeft - 2;
      // Only a change of choice stretches the thumb; a resize just re-seats it.
      if (seg._pick && seg._pick !== b && Number.isFinite(was) && Math.abs(to - was) > 1)
        squish(seg.querySelector(":scope>.seg-thumb"), Math.abs(to - was), b.offsetWidth);
    }
    seg._pick = b;
    seg.style.setProperty("--x", b.offsetLeft - 2 + "px");
    seg.style.setProperty("--w", b.offsetWidth + "px");
    if (first) {
      void seg.offsetWidth;
      seg.classList.remove("settle");
    }
  });
}
/** Count a number up or down to its new value, so a change reads as cause and effect. */
function rollNumber(el, n, fmt = String) {
  if (!el) return;
  const from = el._n;
  el._n = n;
  cancelAnimationFrame(el._raf);
  if (from == null || from === n || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    el.textContent = fmt(n.toLocaleString());
    return;
  }
  const t0 = performance.now(),
    d = 360;
  const step = (t) => {
    const k = Math.min(1, (t - t0) / d),
      e = 1 - Math.pow(1 - k, 3);
    el.textContent = fmt(Math.round(from + (n - from) * e).toLocaleString());
    if (k < 1) el._raf = requestAnimationFrame(step);
  };
  el._raf = requestAnimationFrame(step);
  setTimeout(() => {
    if (el._n === n) {
      cancelAnimationFrame(el._raf);
      el.textContent = fmt(n.toLocaleString());
    }
  }, d + 80); // frames pause in background tabs
}
const store = {
  get(k, d) {
    try {
      return JSON.parse(localStorage.getItem(k)) ?? d;
    } catch {
      return d;
    }
  },
  set(k, v) {
    try {
      localStorage.setItem(k, JSON.stringify(v));
    } catch {}
  },
};

const S = {
  listings: [],
  buildings: [],
  byId: new Map(),
  bById: new Map(),
  coverage: null,
  results: [],
  selected: null,
  favs: new Set(store.get("favs", [])),
  allIn: store.get("allIn", false) === true,
  compare: new Set(),
  dest: PLACES[store.get("dest", "rtcc")] ? store.get("dest", "rtcc") : "rtcc",
  map: null,
  annotations: new Map(),
  ghostAnns: [],
  textTerms: [],
};

const place = () => PLACES[S.dest];
function walkMinutes(lat, lng, p = place()) {
  // Street-grid estimate: Manhattan distance at 3 mph (matches scraper/geo.py).
  const mi = (a, b, c, d) => {
    const r = 3958.8,
      k = Math.PI / 180,
      h =
        Math.sin(((c - a) * k) / 2) ** 2 +
        Math.cos(a * k) * Math.cos(c * k) * Math.sin(((d - b) * k) / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(h));
  };
  return Math.round((mi(lat, lng, p.lat, lng) + mi(lat, lng, lat, p.lng)) * 20);
}
function applyDest(key) {
  if (!PLACES[key]) return;
  S.dest = key;
  store.set("dest", key);
  if ($("#fDest")) $("#fDest").value = key;
  for (const x of [...S.listings, ...S.buildings])
    if (Number.isFinite(x.lat) && Number.isFinite(x.lng)) x.walkMin = walkMinutes(x.lat, x.lng);
  if (S.campusMarker) {
    S.campusMarker.setLngLat(place());
    S.campusMarker.getElement().title = place().name;
    S.campusMarker.getElement().firstChild.textContent = place().name.replace(/^the /, "");
  }
}

export {
  CAMPUS,
  PLACES,
  PLACE_ALIASES,
  $,
  $$,
  fmt$,
  esc,
  WALK_SVG,
  STAR_SVG,
  street,
  walkTag,
  CMP_SVG,
  pplTxt,
  shareRange,
  shareEach,
  shareCalc,
  favBtn,
  placeThumbs,
  reduceMotion,
  squish,
  rollNumber,
  store,
  S,
  place,
  walkMinutes,
  applyDest,
};
