import { $, $$, S, esc, favBtn, fmt$, placeThumbs, rollNumber, store, walkTag } from "./core.js";
import { renderList, thumbGap } from "./list.js";
import { renderMap } from "./map.js";
import { readFilters, run } from "./filters.js";
import { has } from "./pricing.js";
import { debounce } from "./events.js";
import { BOLT_SVG } from "./utilities.js";

("use strict");
/* Room plans: who sleeps where and what each person pays, answered by POST /api/configuration-search.
   Loaded before app.js. Nothing here runs at load time; app.js calls bindPlan() and the hooks below. */

const G = {
  // On by default: picking 2+ people shows room arrangements right away. × / "Turn off plan" opts out.
  active: true,
  members: [],
  layout: null,
  split: "equal_rooms",
  confirmedOnly: false,
  spare: false,
  quotes: true,
  totalBudget: false,
  resp: null,
  status: "idle",
  error: "",
  ticket: 0,
  ctrl: null,
  lastKey: null,
  lastIds: null,
  anyCount: null,
  detail: null,
  custom: new Map(),
  askOpen: false,
  editing: null,
  // Your own monthly bills for the whole apartment, in dollars; they replace the allowance estimate.
  utilAmounts: {},
  utilOpen: false,
};
const UTIL_NAME = { electric: "Electric", gas: "Gas", water: "Water & sewer", trash: "Trash", internet: "Internet" };
const CHECK_SVG =
  '<svg class="ico" viewBox="0 0 16 16" width="11" height="11" aria-hidden="true"><path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
/** Utilities ride on the shares only while the top Utilities switch is on, and only for monthly prices. */
const utilsOn = (g) => S.allIn && g.period === "month" && !!g.costs?.utilities;
const utilOf = (g, i) =>
  utilsOn(g) ? [g.costs.utilities.lowCents[i], g.costs.utilities.highCents[i]] : [0, 0];
const plus = (v, d) => (v == null ? null : v + d);
const PLAN_HUES = [211, 152, 28, 276, 346, 188, 52, 236, 8, 128, 312, 94];
const ROOM_WORD = { 2: "double", 3: "triple", 4: "quad" };
const SPLIT_TEXT = {
  equal_rooms: ["By room", "Each bedroom costs the same; roommates split theirs.", "split by room"],
  equal_people: ["Evenly", "Everyone pays the same, whichever room they get.", "split evenly"],
  budget_fit: [
    "Fit budgets",
    "Shares shift so nobody goes over their max. The rent itself never changes.",
    "fit to budgets",
  ],
};
const LOCK_SVG =
  '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.6" fill="currentColor"/><path d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
const REQ_TEXT = {
  "Full unit rent remains payable with fewer occupants":
    "You pay the full rent for the unit, however many of you move in.",
  "Confirm the exact bedroom arrangement and occupancy permission":
    "Ask the landlord to confirm this arrangement and how many people can live there.",
  "Unused bedrooms remain paid; no partial-unit discount assumed":
    "The spare bedroom is still paid for.",
  "Only the offered bedroom is covered; other bedrooms may have unrelated tenants":
    "Only these rooms are included. Other bedrooms may be rented to other people.",
  "Underoccupancy requires USC approval and an empty-bed/buyout quote":
    "USC has to approve leaving beds empty and quote the price.",
  "Do not multiply per-bed rates only by the reduced group size": null,
  "Sharing surcharge or base occupancy needs a specific quote":
    "Ask what sharing a bedroom adds to the rent.",
  "Provider unit ID matches; confirm simultaneous availability and joint booking":
    "Check that every room is open at the same time and can be booked together.",
  "Each room has its own quoted rent; do not substitute a virtual whole-unit rate":
    "Each room is billed at its own posted price.",
  "Quoted additional-occupant charges are included in the room rent calculation":
    "Includes the posted fee for an extra person in a room.",
  "Catalog configuration, not simultaneous vacancies or a guaranteed group assignment":
    "USC assigns rooms. This is a room type, not a guaranteed group placement.",
};
const UPFRONT = {
  application: "application",
  usc_application: "application",
  usc_confirmation: "confirmation payment, credited later",
  deposit: "deposit",
  security_deposit: "deposit",
  holding_fee: "holding fee",
};

/* ---------- small helpers ---------- */
const groupSize = () => +$("#fPeople").value || 0;
const groupOn = () => G.active && groupSize() >= 2;
function ensureMembers(n) {
  while (G.members.length < n)
    G.members.push({ name: "", privacy: "either", budget: null, level: "" });
}
function planMembers() {
  const n = Math.max(2, groupSize());
  ensureMembers(n);
  return G.members.slice(0, n);
}
const personName = (m, i) => (m?.name || "").trim() || (i ? "Person " + (i + 1) : "You");
const personInitial = (m, i) =>
  (m?.name || "").trim() ? m.name.trim()[0].toUpperCase() : i ? String(i + 1) : "Y";
const avatar = (i, m = G.members[i]) =>
  `<span class="av" style="--h:${PLAN_HUES[i % PLAN_HUES.length]}" title="${esc(personName(m, i))}">${esc(personInitial(m, i))}</span>`;
const cents$ = (c) =>
  c == null
    ? "—"
    : "$" +
      (c / 100).toLocaleString(undefined, {
        minimumFractionDigits: c % 100 ? 2 : 0,
        maximumFractionDigits: 2,
      });
const money = (lo, hi, exact) => {
  const f = (v) => (exact ? cents$(v) : fmt$(v / 100));
  return lo == null ? "—" : hi == null || lo === hi ? f(lo) : f(lo) + "–" + f(hi).slice(1);
};
const shapeOf = (p) => (p || []).filter((v) => v > 0).sort((a, b) => a - b);
const planPeriod = (F) => (F?.records === "university" ? F.period || "semester" : "month");
const periodWord = (p) => (p === "semester" ? "/sem" : "/mo");
const bedBath = (g) =>
  `${g.bedrooms === 0 ? "Studio" : (g.bedrooms ?? "?") + " bd"}${g.bathrooms != null ? " · " + +g.bathrooms + " ba" : ""}`;
const capFirst = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** "Own room + double", "2 doubles", "Everyone's own room". */
function layoutLabel(p) {
  const own = p.filter((v) => v === 1).length,
    shared = p.filter((v) => v > 1),
    n = p.reduce((a, b) => a + b, 0);
  if (!shared.length)
    return own === 1 ? "Own room" : own === n && own > 2 ? "Everyone's own room" : "Own rooms";
  if (shared.length === 1 && !own && n > 1)
    return n === 2 ? "Share one room" : "All in one " + (ROOM_WORD[n] || "room");
  const counts = {};
  for (const v of shared) {
    const w = ROOM_WORD[v] || v + "-person room";
    counts[w] = (counts[w] || 0) + 1;
  }
  const sharedText = Object.entries(counts)
    .map(([w, k]) => (k > 1 ? k + " " + w + "s" : w))
    .join(" + ");
  return own
    ? (own === 1 ? "Own room" : own + " own rooms") + " + " + sharedText
    : capFirst(sharedText);
}
/** Tiny floor plan: one rounded box per bedroom, one dot per person. */
function glyph(p) {
  let x = 0,
    out = "";
  const h = 14;
  for (const n of p) {
    const w = 6 + n * 5;
    out += `<rect x="${x + 0.5}" y=".5" width="${w}" height="${h - 1}" rx="3"/>`;
    for (let k = 0; k < n; k++) out += `<circle cx="${x + 5.5 + k * 5}" cy="${h / 2}" r="1.6"/>`;
    x += w + 3;
  }
  return `<svg class="glyph" viewBox="0 0 ${Math.max(1, x - 2)} ${h}" width="${Math.max(1, x - 2)}" height="${h}" aria-hidden="true">${out}</svg>`;
}
function layoutFits(l, ms) {
  const ones = l.filter((v) => v === 1).length,
    multi = l.filter((v) => v > 1).reduce((a, b) => a + b, 0);
  return (
    ms.filter((m) => m.privacy === "private").length <= ones &&
    ms.filter((m) => m.privacy === "shared").length <= multi
  );
}
function apportionCents(total, weights) {
  // Largest remainder, like the backend: shares always add back to the exact total.
  let w = weights.map((v) => Math.max(0, v));
  if (!w.some(Boolean)) w = w.map(() => 1);
  const den = w.reduce((a, b) => a + b, 0),
    exact = w.map((v) => (total * v) / den),
    out = exact.map(Math.floor);
  let rem = total - out.reduce((a, b) => a + b, 0);
  const order = exact.map((e, i) => [e - out[i], i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  for (let k = 0; rem > 0; k++, rem--) out[order[k % order.length][1]]++;
  return out;
}
function planSummary() {
  const ms = planMembers().slice(0, groupSize()),
    n = ms.length;
  if (G.layout) return layoutLabel(G.layout);
  const own = ms.filter((m) => m.privacy === "private").length,
    sh = ms.filter((m) => m.privacy === "shared").length;
  if (own === n) return "Everyone gets their own room";
  if (sh === n) return "Everyone shares";
  const parts = [];
  if (own)
    parts.push(
      own === 1 && ms[0].privacy === "private"
        ? personName(ms[0], 0) === "You"
          ? "You get your own room"
          : personName(ms[0], 0) + " gets their own room"
        : own + " own rooms",
    );
  if (sh) parts.push(sh + (sh === 1 ? " shares" : " share"));
  return parts.length
    ? parts.join(", ") + (own + sh < n ? ", rest flexible" : "")
    : "Any arrangement";
}

/* ---------- persistence (per-viewer convenience only) ---------- */
function planLoad() {
  const s = store.get("roomPlan", null);
  if (!s) return;
  G.members = (s.members || []).slice(0, 12).map((m) => ({
    name: String(m.name || "").slice(0, 40),
    privacy: ["private", "shared", "either"].includes(m.privacy) ? m.privacy : "either",
    budget: Number.isFinite(m.budget) && m.budget > 0 ? m.budget : null,
    level: ["first_year", "undergraduate", "graduate"].includes(m.level) ? m.level : "",
  }));
  G.split = SPLIT_TEXT[s.split] ? s.split : "equal_rooms";
  G.confirmedOnly = !!s.confirmedOnly;
  G.spare = !!s.spare;
  G.quotes = s.quotes !== false;
  G.totalBudget = !!s.totalBudget;
  G.utilAmounts = Object.fromEntries(
    Object.entries(s.utilAmounts || {}).filter(
      ([k, v]) => k in UTIL_NAME && Number.isFinite(v) && v >= 0 && v <= 5000,
    ),
  );
}
function planSave() {
  store.set("roomPlan", {
    members: G.members.map(({ name, privacy, budget, level }) => ({
      name,
      privacy: G.fromHint ? "either" : privacy,
      budget,
      level,
    })),
    split: G.split,
    confirmedOnly: G.confirmedOnly,
    spare: G.spare,
    quotes: G.quotes,
    totalBudget: G.totalBudget,
    utilAmounts: G.utilAmounts,
  });
}

/** Parser hook: "I want my own room", "2 of us share", "2/3 split" → a plan. */
function applyPlanHint(h, n) {
  ensureMembers(n);
  G.members.forEach((m) => (m.privacy = "either"));
  const ms = G.members.slice(0, n);
  G.layout =
    h.layout && h.layout.reduce((a, b) => a + b, 0) === n
      ? [...h.layout].sort((a, b) => a - b)
      : null;
  const own = Math.min(n, h.allOwn ? n : Math.max(h.own || 0, h.me ? 1 : 0));
  for (let i = 0; i < own; i++) ms[i].privacy = "private";
  const share = Math.min(h.share || 0, n - own);
  if (share >= 2) for (let i = own; i < own + share; i++) ms[i].privacy = "shared";
  G.active = true;
  G.fromHint = true;
  G.custom.clear();
  planSave();
}

/* ---------- search ---------- */
function planRequest(F, extra = {}) {
  const period = planPeriod(F),
    ms = planMembers().slice(0, groupSize());
  // The search box's budget is a rent cap: per person joins each member's own cap, a total caps the combined rent.
  const boxCap = F.max > 0 && period === "month" ? Math.round(F.max * 100) : null,
    eachCap = boxCap != null && F.basis !== "total" ? boxCap : null;
  const q = {
    members: ms.map((m, i) => {
      const o = { id: "p" + (i + 1), privacy: m.privacy };
      if (m.budget > 0)
        o[G.totalBudget ? "totalBudgetCents" : "rentBudgetCents"] = Math.round(m.budget * 100);
      if (eachCap != null)
        o.rentBudgetCents = Math.min(o.rentBudgetCents ?? Infinity, eachCap);
      if (period === "semester" && m.level) o.studentLevel = m.level;
      return o;
    }),
    period,
    includePossible: !G.confirmedOnly,
    includeUnknownPrices: G.quotes,
    includeEstimates: !F.posted,
    allowUnusedBedrooms: G.spare,
    split: { method: G.split, providerFallback: true },
    utilities: {
      estimate: true,
      unitMonthlyCents: Object.fromEntries(
        Object.entries(G.utilAmounts).map(([k, v]) => [k, Math.round(v * 100)]),
      ),
    },
  };
  if (boxCap != null && F.basis === "total") q.groupRentBudgetCents = boxCap;
  if (F.beds !== "" && F.beds !== "6") q.bedrooms = +F.beds;
  if (F.baths) q.bathrooms = +F.baths;
  if (G.layout && G.layout.reduce((a, b) => a + b, 0) === ms.length) q.layout = G.layout;
  return Object.assign(q, extra);
}
async function postSearch(body, signal) {
  const r = await fetch("/api/configuration-search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    signal,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Error(
      r.status === 404
        ? "Room plans need the updated server. Restart server.py, then reload this page."
        : j.error || "Room search failed (" + r.status + ").",
    );
  return j;
}
async function runGroup(F, ids) {
  G.lastIds = ids;
  S.F = F;
  const body = JSON.stringify(planRequest(F, { offerIds: ids, collapse: "building", limit: 400 }));
  if (body === G.lastKey && G.status !== "error") {
    if (G.status === "ok") applyGroup(F);
    return;
  }
  G.lastKey = body;
  G.ctrl?.abort();
  const ctrl = (G.ctrl = new AbortController()),
    ticket = ++G.ticket;
  G.status = "loading";
  $("#results").classList.add("pending");
  if (!G.resp) renderList();
  renderPlanFoot();
  $("#planLayouts")?.classList.add("pending");
  try {
    G.resp = await postSearch(body, ctrl.signal);
    if (ticket !== G.ticket) return;
    G.status = "ok";
    G.error = "";
    if (!G.layout) G.anyCount = G.resp.matchedBuildings;
  } catch (e) {
    if (e.name === "AbortError" || ticket !== G.ticket) return;
    G.status = "error";
    G.error =
      e.message === "Failed to fetch"
        ? "Could not reach the local server. Is server.py running?"
        : e.message;
    G.resp = null;
    G.lastKey = null;
  }
  $("#results").classList.remove("pending");
  applyGroup(F);
}
function applyGroup(F) {
  S.F = F;
  const out = [];
  for (const g of G.resp?.results || []) {
    if (F.beds === "6" && !(g.bedrooms >= 6)) continue;
    const x = S.byId.get(g.offerIds[0]);
    if (!x) continue;
    const priced = !!g.rent,
      hi = priced ? g.members.map((m, i) => m.rentHighCents + utilOf(g, i)[1]) : [];
    out.push({
      x,
      g,
      quote: !priced || g.budgetStatus === "indeterminate",
      pp: priced ? Math.max(...hi) / 100 : null,
      price: priced
        ? (g.rent.fullRentHighCents + g.members.reduce((t, _, i) => t + utilOf(g, i)[1], 0)) / 100
        : null,
      score: 0,
    });
  }
  const key = {
    pp: (r) => r.pp ?? 1e9,
    price: (r) => r.price ?? 1e9,
    walk: (r) => r.x.walkMin,
    avail: (r) => r.g.availability?.allRoomsAvailableOn || "9999",
    capacity: (r) => -(r.g.bedrooms || 0),
  }[F.sort];
  if (key)
    out.sort((a, b) => {
      const p = key(a),
        q = key(b);
      return p < q ? -1 : p > q ? 1 : 0;
    });
  S.results = out;
  S.listLimit = 40;
  S.resultVersion = (S.resultVersion || 0) + 1;
  renderList();
  renderMap();
  renderStrip();
  renderPlanFoot();
  renderPlanLayouts();
  if (G.detail && !$("#drawer").hidden) refreshGroupDetail();
}

/* ---------- sidebar: strip, filter note ---------- */
function renderStrip() {
  const n = groupSize(),
    el = $("#groupStrip");
  if (n < 2) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  const ms = planMembers().slice(0, n),
    on = G.active;
  el.classList.toggle("on", on);
  const faces = `<span class="av-stack">${ms
    .slice(0, 4)
    .map((m, i) => avatar(i, m))
    .join("")}</span>`;
  if (!on) {
    el.innerHTML = `<button type="button" class="gs-main" data-plan-open aria-label="Plan rooms for ${n} people">${faces}<span class="gs-text"><b>Plan rooms</b></span><span class="gs-chev" aria-hidden="true"></span></button>`;
    return;
  }
  const b = ms.map((m) => m.budget).filter(Boolean),
    lo = Math.min(...b),
    hi = Math.max(...b);
  const detail = [
    b.length
      ? lo === hi
        ? "max " + fmt$(lo) + " each"
        : fmt$(lo) + "–" + fmt$(hi).slice(1) + " max"
      : "",
    G.split !== "equal_rooms" ? SPLIT_TEXT[G.split][2] : "",
  ]
    .filter(Boolean)
    .join(" · ");
  el.innerHTML = `<button type="button" class="gs-main" data-plan-open aria-label="Edit room plan">${G.layout ? glyph(G.layout) : faces}<span class="gs-text"><b>${esc(planSummary())}</b>${detail ? `<small>${esc(detail)}</small>` : ""}</span><span class="gs-chev" aria-hidden="true"></span></button><button type="button" class="gs-x" data-plan-off aria-label="Turn off room plan" title="Turn off room plan">×</button>`;
}
function syncPlanFilters() {
  const n = groupSize(),
    on = groupOn(),
    note = $("#planNote");
  note.hidden = n < 2;
  note.innerHTML =
    n < 2
      ? ""
      : `<button type="button" class="plan-pill ${on ? "on" : ""}" data-plan-open aria-label="${on ? "Edit room plan" : "Plan rooms"}"><span class="av-stack">${planMembers()
          .slice(0, Math.min(n, 4))
          .map((m, i) => avatar(i, m))
          .join(
            "",
          )}</span><span>${on ? esc(planSummary()) : "Plan rooms"}</span><span class="gs-chev" aria-hidden="true"></span></button>`;
  if (on) $("#budgetLabel").hidden = true;
  $("#leaseRow").hidden = on;
  renderStrip();
}

/* ---------- results ---------- */
function supportText(g) {
  if (g.availability?.kind === "floorplan_group_booking_unconfirmed" && g.rooms.length > 1)
    return ["Confirm rooms open together", "warn"];
  if (g.support === "explicit" || g.support === "explicit_catalog")
    return ["Advertised layout", "ok"];
  if (g.support === "policy_supported") return ["Allowed by the operator's room policy", ""];
  return ["Ask landlord to confirm", "warn"];
}
function quoteReason(g) {
  if (g.pricingMode === "requires_quote") {
    const empty = (g.rooms || []).reduce((s, r) => s + (r.maxPeople || 0), 0) - g.groupSize;
    return (g.requirements || []).some((t) => /underoccupancy/i.test(t)) && empty > 0
      ? `Quote needed · ${empty} ${empty === 1 ? "bed" : "beds"} left empty`
      : "Quote needed for your group";
  }
  if (!g.rent) return "Rent not published";
  return G.totalBudget ? "Fees unknown · may not fit" : "Price range crosses a budget";
}
function roomsOf(g) {
  const rooms = (g.rooms || []).map((room, ri) => ({ ri, room, idx: [] }));
  g.members.forEach((m, i) => rooms[m.roomIndex]?.idx.push(i));
  return rooms.sort(
    (a, b) => !a.idx.length - !b.idx.length || a.idx.length - b.idx.length || a.ri - b.ri,
  );
}
function shareLine(g) {
  const tilde =
      g.rent.priceEvidence === "model_estimate" || (utilsOn(g) && g.costs.utilities.containsEstimate),
    est = (g.rent.priceEvidence === "posted_starting" ? "From " : "") + (tilde ? "~" : ""),
    all = g.members.map((m, i) => {
      const u = utilOf(g, i);
      return [plus(m.rentLowCents, u[0]), plus(m.rentHighCents, u[1])];
    });
  // Compare what people see (whole dollars), so $1,117.33 and $1,117.34 read as one "each".
  const d = (c) => (c == null ? null : Math.round(c / 100)),
    same = (list) => list.every((v) => d(v[0]) === d(list[0][0]) && d(v[1]) === d(list[0][1]));
  const chip = (idx, a, each) =>
    `<span class="share"><span class="av-stack">${idx.map((i) => avatar(i)).join("")}</span><b>${est}${money(a[0], a[1])}</b>${each ? "<small>each</small>" : ""}</span>`;
  const chips =
    same(all) && all.length > 1
      ? [
          chip(
            all.map((_, i) => i),
            all[0],
            true,
          ),
        ]
      : roomsOf(g)
          .filter((r) => r.idx.length)
          .flatMap((r) => {
            const a = r.idx.map((i) => all[i]);
            return same(a)
              ? [chip(r.idx, a[0], r.idx.length > 1)]
              : r.idx.map((i) => chip([i], all[i]));
          });
  const last = chips
    .pop()
    .replace(/<\/span>$/, `<small class="per">${periodWord(g.period)}</small></span>`);
  return `<div class="shares">${chips.join("")}${last}</div>`;
}
function groupCard(r) {
  const { x, g } = r,
    short = x.address.split(/,|\s+Los Angeles/i)[0],
    title = x.propertyName || short;
  const shape = shapeOf(g.pattern),
    [sup, tone] = supportText(g);
  const meta = [esc(bedBath(g)), walkTag(x)];
  const ev = [
    r.quote && g.rent ? quoteReason(g) : "",
    tone === "warn" ? sup : "",
    g.scope === "room" ? "Rooms in a shared unit" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const sel = S.selected && S.byId.get(S.selected)?.buildingId === x.buildingId;
  return `<li class="card gcard ${sel ? "active" : ""}" data-id="${x.id}" data-bid="${esc(x.buildingId)}">${thumbGap}
    <div><button class="row-title" data-open="${x.id}">${esc(title)}</button><div class="addr" title="${esc(x.address)}">${esc(title.trim().toLowerCase() === short.trim().toLowerCase() ? x.operator || x.source : short)}</div>
    ${G.layout ? "" : `<div class="layout-line" title="${esc(layoutLabel(shape))}">${glyph(shape)}<span class="sr-only">${esc(layoutLabel(shape))}</span></div>`}
    ${g.rent ? shareLine(g) : `<span class="price est">${esc(quoteReason(g))}</span>`}
    <div class="meta">${meta.map((m) => `<span>${m}</span>`).join("")}</div>
    ${ev ? `<div class="row-evidence warn">${esc(ev)}</div>` : ""}
${favBtn(x.id)}</div></li>`;
}
function emptyPlanHtml(asks) {
  const ms = planMembers().slice(0, groupSize()),
    F = S.F,
    tips = [],
    rej = G.resp?.rejections || {};
  if (G.layout) tips.push(["layout", "Any arrangement"]);
  if (ms.some((m) => m.privacy !== "either")) tips.push(["privacy", "Anyone in any room"]);
  if (ms.some((m) => m.budget) && G.split !== "budget_fit")
    tips.push(["fit", "Fit shares to budgets"]);
  if (G.confirmedOnly) tips.push(["confirmed", "Include unconfirmed layouts"]);
  if (F.beds !== "" || F.baths) tips.push(["size", "Any bed & bath count"]);
  const over = rej.individual_budget_exceeded || rej.budgets_cannot_cover_rent || rej.group_budget_exceeded;
  return `<li class="empty plan-empty"><strong>${asks ? "No priced place fits this plan yet." : "No place we know of fits this plan yet."}</strong>${over ? "Some options were over someone's max. " : ""}${G.resp?.searchIncomplete ? "The search stopped early, so this isn't the final word. " : ""}${tips.length ? "Try one of these:" : ""}<span class="relax">${tips.map(([k, t]) => `<button class="btn small" data-relax="${k}">${t}</button>`).join("")}</span></li>`;
}
function renderGroupList() {
  const ol = $("#results"),
    F = S.F;
  if (G.status === "error") {
    $("#resultCount").textContent = "Room plan unavailable";
    $("#resultNote").textContent = "";
    ol.innerHTML = `<li class="empty"><strong>${esc(G.error)}</strong>Everything else still works without the plan. <button class="btn small" data-plan-off>Turn off room plan</button></li>`;
    return;
  }
  if (!G.resp) {
    $("#resultCount").textContent = "Finding places for your group…";
    $("#resultNote").textContent = "";
    ol.innerHTML = "";
    return;
  }
  const fit = S.results.filter((r) => !r.quote),
    ask = S.results.filter((r) => r.quote),
    lim = S.listLimit || 40;
  $("#resultCount").textContent = fit.length
    ? `${fit.length.toLocaleString()} ${fit.length === 1 ? "place fits" : "places fit"}`
    : "No exact fits yet";
  $("#resultNote").textContent = [
    planPeriod(F) === "semester" ? "per semester" : "",
    G.resp.searchIncomplete ? "search stopped early" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  rollNumber($("#showResults"), fit.length, (v) => `Show ${v}`);
  S.displayGroups = [...fit, ...ask].map((r) => ({ x: r.x }));
  let html = fit.length ? "" : emptyPlanHtml(ask.length);
  html += fit.slice(0, lim).map(groupCard).join("");
  if (fit.length > lim)
    html += `<li class="load-more"><span>Showing ${lim} of ${fit.length} places</span><button class="btn small" data-more>Show more places</button></li>`;
  if (ask.length)
    html += `<li class="ask-group"><details ${G.askOpen || !fit.length ? "open" : ""}><summary><span>${ask.length} more with a quote</span></summary><ol class="ask-list">${ask.slice(0, 80).map(groupCard).join("")}</ol></details></li>`;
  ol.innerHTML = html;
}
function groupPinLabel(group) {
  const r = group.find((v) => !v.quote) || group[0],
    k = (v) =>
      v >= 1000 ? "$" + (v / 1000).toFixed(1).replace(/\.0$/, "") + "k" : "$" + Math.round(v);
  if (r.quote || !r.g.rent) return { text: "$?", est: true, description: quoteReason(r.g) };
  const hi = r.g.members.map((m) => m.rentHighCents / 100),
    lo = Math.min(...hi),
    top = Math.max(...hi),
    est = r.g.rent.priceEvidence === "model_estimate";
  const a = k(lo),
    z = k(top); // compare what is shown, so $1,580 and $1,620 read as one "$1.6k", not "$1.6k–1.6k"
  return {
    text: (est ? "~" : "") + (a === z ? a : a + "–" + z.slice(1)),
    est,
    stack: group.length > 1,
    description: `Your group pays ${fmt$(lo)}${lo === top ? " each" : "–" + fmt$(top) + " per person"} per ${r.g.period}`,
  };
}

/* ---------- plan sheet ---------- */
/* People are their avatars. Tap one to set their name, room and max; "+" adds someone. Defaults stay silent. */
const PRIVACY = [
  ["either", "Any room"],
  ["private", "Own room"],
  ["shared", "Shares"],
];
function faceBadge(m) {
  if (m.privacy === "private") return `<span class="av-badge" title="Own room">${LOCK_SVG}</span>`;
  if (m.privacy === "shared")
    return `<span class="av-badge pair" title="Shares a room"><i></i><i></i></span>`;
  return m.budget ? `<span class="av-badge" title="Max ${fmt$(m.budget)}">$</span>` : "";
}
function renderFaces() {
  const n = groupSize(),
    ms = planMembers().slice(0, n);
  $("#planFaces").innerHTML =
    ms
      .map(
        (m, i) =>
          `<button type="button" class="pp-face ${G.editing === i ? "on" : ""}" data-edit="${i}" aria-expanded="${G.editing === i}" aria-label="${esc(personName(m, i))}${m.privacy !== "either" ? ", " + (m.privacy === "private" ? "own room" : "shares") : ""}${m.budget ? ", max " + fmt$(m.budget) : ""}">${avatar(i, m)}${faceBadge(m)}</button>`,
      )
      .join("") +
    (n < 12
      ? `<button type="button" class="pp-add" data-add aria-label="Add a person" title="Add a person">+</button>`
      : "");
}
function renderPlanPeople() {
  const n = groupSize(),
    ms = planMembers().slice(0, n),
    per = periodWord(planPeriod(S.F || readFilters()));
  if (G.editing != null && G.editing >= n) G.editing = null;
  renderFaces();
  const i = G.editing,
    m = i == null ? null : ms[i],
    box = $("#planPeople");
  box.hidden = !m;
  box.innerHTML = m
    ? `<div class="pp-row" data-i="${i}"><input class="pp-name" data-f="name" value="${esc(m.name)}" placeholder="${i ? "Person " + (i + 1) : "You"}" aria-label="Name" maxlength="40" autocomplete="off" spellcheck="false">${n > 2 ? `<button type="button" class="pp-x" data-remove="${i}" aria-label="Remove ${esc(personName(m, i))}" title="Remove">×</button>` : ""}
    <div class="seg glide pp-privacy" role="group" aria-label="Room for ${esc(personName(m, i))}" style="--n:3;--i:${Math.max(
      0,
      PRIVACY.findIndex(([v]) => v === m.privacy),
    )}"><span class="seg-thumb" aria-hidden="true"></span>${PRIVACY.map(([v, t]) => `<button type="button" data-privacy="${v}" aria-pressed="${m.privacy === v}">${t}</button>`).join("")}</div>
    <label class="pp-budget"><span aria-hidden="true">$</span><input data-f="budget" type="number" inputmode="numeric" min="0" step="50" value="${m.budget ?? ""}" placeholder="No max ${G.totalBudget ? "total " : ""}${per}" aria-label="Max ${G.totalBudget ? "total " : "rent "}${per} for ${esc(personName(m, i))}"></label></div>`
    : "";
  placeThumbs(box);
  const sem = planPeriod(S.F || readFilters()) === "semester";
  $("#planStanding").hidden = !sem;
  if (sem)
    $("#planStandingList").innerHTML = ms
      .map(
        (m, i) =>
          `<label>${avatar(i, m)}<span>${esc(personName(m, i))}</span><select data-level="${i}">${[
            ["", "Not set"],
            ["first_year", "First-year"],
            ["undergraduate", "Undergrad"],
            ["graduate", "Graduate"],
          ]
            .map(
              ([v, t]) => `<option value="${v}" ${m.level === v ? "selected" : ""}>${t}</option>`,
            )
            .join("")}</select></label>`,
      )
      .join("");
}
function renderPlanLayouts() {
  const n = groupSize(),
    sel = G.layout ? G.layout.join(",") : "";
  const list = (G.resp?.layouts || [])
    .filter((f) => f.pattern.reduce((a, b) => a + b, 0) === n)
    .slice(0, 8);
  if (sel && !list.some((f) => f.pattern.join(",") === sel))
    list.push({ pattern: G.layout, buildings: 0 });
  const html =
    `<button type="button" class="lchip" role="radio" aria-checked="${!sel}" data-layout=""><span>Any way</span>${G.anyCount != null ? `<small>${G.anyCount}</small>` : ""}</button>` +
    list
      .map((f) => {
        const k = f.pattern.join(",");
        return `<button type="button" class="lchip" role="radio" aria-checked="${k === sel}" data-layout="${k}" title="${f.buildings} ${f.buildings === 1 ? "place" : "places"}">${glyph(f.pattern)}<span>${esc(layoutLabel(f.pattern))}</span><small>${f.buildings}</small></button>`;
      })
      .join("");
  const box = $("#planLayouts");
  box.innerHTML = html;
  box.classList.toggle("pending", G.status === "loading");
  const hint =
    G.status === "error"
      ? G.error
      : G.resp && !list.length
        ? "Nothing fits yet. Try “Any room” for someone."
        : "";
  $("#layoutHint").textContent = hint;
  $("#layoutHint").hidden = !hint;
}
function renderPlanSplit() {
  const btns = $$("#planSplit [data-split-method]"),
    i = Math.max(
      0,
      btns.findIndex((b) => b.dataset.splitMethod === G.split),
    );
  btns.forEach((b) => {
    b.setAttribute("aria-pressed", b.dataset.splitMethod === G.split);
    b.title = SPLIT_TEXT[b.dataset.splitMethod][1];
  });
  $("#planSplit").style.setProperty("--i", i);
  placeThumbs($("#planSplit").parentNode);
  // A live example: the top match's shares under the chosen method. Switching methods reshapes it.
  const top =
      groupOn() && G.status !== "loading"
        ? S.results.find((r) => !r.quote && r.g?.rent && r.g.pricingMode === "unit_total")
        : null,
    out = $("#planSplitNote");
  out.hidden = !top;
  out.innerHTML = top ? shareLine(top.g) : "";
}
function renderPlanFoot() {
  const btn = $("#planShow");
  if (!btn) return;
  const fit = groupOn() && G.resp ? S.results.filter((r) => !r.quote).length : null;
  if (G.status === "loading" && !G.resp) btn.textContent = "Searching…";
  else if (fit == null) btn.textContent = "Done";
  else rollNumber(btn, fit, (v) => `Show ${v}`);
  if ($("#planPopover").matches(":popover-open")) renderPlanSplit();
}
function renderPlan() {
  renderPlanPeople();
  renderPlanLayouts();
  renderPlanSplit();
  $("#pConfirmed").checked = G.confirmedOnly;
  $("#pSpare").checked = G.spare;
  $("#pQuotes").checked = G.quotes;
  $("#pTotal").checked = G.totalBudget;
  renderPlanFoot();
}
function setGroupSize(n) {
  n = Math.max(2, Math.min(12, n));
  $("#fPeople").value = String(n);
  ensureMembers(n);
  if (G.layout && G.layout.reduce((a, b) => a + b, 0) !== n) G.layout = null;
  G.custom.clear();
  if (G.editing != null && G.editing >= n) G.editing = null;
  renderPlanPeople();
  run();
}

/* ---------- property drawer ---------- */
const currentG = () => {
  const d = G.detail;
  return d && (d.list.find((g) => g.configurationId === d.sel) || d.list[0]);
};
function amountsFor(g) {
  const c = G.custom.get(g.configurationId);
  return (i) =>
    c ? [c.amounts[i], c.amounts[i]] : [g.members[i].rentLowCents, g.members[i].rentHighCents];
}
function roomTiles(g, amt) {
  const priced = g.rent || G.custom.has(g.configurationId);
  return roomsOf(g)
    .map((r) => {
      if (!r.idx.length)
        return `<div class="gd-room spare"><span class="gd-k">Spare room</span><small>Still paid for</small></div>`;
      const a = r.idx.map(amt),
        uniform = a.every((v) => v[0] === a[0][0] && v[1] === a[0][1]);
      const label =
        r.idx.length === 1
          ? "Own room"
          : capFirst(ROOM_WORD[r.idx.length] || r.idx.length + " people");
      return `<div class="gd-room"><span class="gd-k">${label}</span><ul>${r.idx.map((i, k) => `<li>${avatar(i)}<span>${esc(personName(G.members[i], i))}</span>${uniform || !priced ? "" : `<b>${money(a[k][0], a[k][1], true)}</b>`}</li>`).join("")}</ul>${uniform ? `<b class="gd-amt">${priced ? money(a[0][0], a[0][1], true) : "Quote"}${priced && r.idx.length > 1 ? "<small>each</small>" : ""}</b>` : ""}</div>`;
    })
    .join("");
}
function budgetLine(g, amt) {
  const over = [],
    maybe = [];
  let any = false;
  g.members.forEach((_, i) => {
    const m = G.members[i];
    if (!m?.budget) return;
    any = true;
    const [lo, hi] = amt(i);
    if (lo == null) {
      maybe.push(i);
      return;
    }
    const known = G.totalBudget ? g.costs?.high?.[i] || 0 : 0,
      u = G.totalBudget ? utilOf(g, i) : [0, 0],
      cap = Math.round(m.budget * 100);
    if (lo + known + u[0] > cap) over.push([i, lo + known + u[0] - cap]);
    else if (hi + known + u[1] > cap) maybe.push(i);
  });
  if (!any) return "";
  if (over.length)
    return `<span class="bad">${over.map(([i, d]) => `${esc(personName(G.members[i], i))} is ${cents$(d)} over their max`).join(" · ")}</span>`;
  if (maybe.length)
    return `<span class="warn">Might go over for ${maybe.map((i) => esc(personName(G.members[i], i))).join(", ")}</span>`;
  const u = G.totalBudget && utilsOn(g) ? g.costs.utilities : null,
    note = u
      ? u.missing.length
        ? ", not counting " + u.missing.map((s) => UTIL_NAME[s].toLowerCase()).join(", ")
        : u.containsEstimate
          ? ", with estimated utilities"
          : ", with utilities"
      : G.totalBudget && g.costs?.completeness === "incomplete"
        ? ", counting known charges"
        : "";
  return `<span class="ok">✓ Within everyone's max${note}</span>`;
}
function sumText(g, c) {
  const diff = g.rent.fullRentLowCents - c.amounts.reduce((a, b) => a + b, 0);
  if (!diff)
    return `<span class="ok">✓ Adds up to the full ${cents$(g.rent.fullRentLowCents)}</span>${c.locked.some(Boolean) ? "" : " · change anyone's amount and the rest even out"}`;
  return diff > 0
    ? `<span class="warn">${cents$(diff)} still to assign</span>`
    : `<span class="bad">${cents$(-diff)} more than the rent</span>`;
}
function customHtml(g, c) {
  return `<div class="gd-custom" id="gdCustom">${g.members
    .map((_, i) => {
      const nm = esc(personName(G.members[i], i));
      return `<div class="gc-row">${avatar(i)}<span class="gc-name">${nm}</span><label class="pp-budget"><span aria-hidden="true">$</span><input data-gamt="${i}" type="number" inputmode="decimal" min="0" step="10" value="${(c.amounts[i] / 100).toFixed(c.amounts[i] % 100 ? 2 : 0)}" aria-label="Amount for ${nm}"></label><button type="button" class="gc-lock" data-gunlock="${i}" ${c.locked[i] ? "" : "hidden"} aria-label="Let ${nm}'s amount adjust" title="You set this. Tap to let it adjust.">${LOCK_SVG}</button></div>`;
    })
    .join("")}<p class="gc-sum" id="gcSum">${sumText(g, c)}</p></div>`;
}
function rebalance(g, c) {
  const free = c.amounts.map((_, i) => i).filter((i) => !c.locked[i]);
  if (!free.length) return;
  const rem = g.rent.fullRentLowCents - c.amounts.reduce((s, v, i) => s + (c.locked[i] ? v : 0), 0);
  const shares =
    rem > 0
      ? apportionCents(
          rem,
          free.map((i) => c.base[i] || 1),
        )
      : free.map(() => 0);
  free.forEach((i, k) => (c.amounts[i] = shares[k]));
}
function costText(t) {
  if (/utilit|required charges/i.test(t)) return "utilities or other required charges";
  if (/insurance/i.test(t)) return "renter's insurance";
  if (/Student standing/i.test(t)) return "meal plans (set each person's year in More options)";
  if (/silently converted/i.test(t)) return "the semester meal plan";
  if (/billing period/i.test(t)) return "a charge billed on another schedule";
  if (/assessment basis/i.test(t)) return "a fee with an unclear basis";
  return t.charAt(0).toLowerCase() + t.slice(1);
}
function checkList(g) {
  const items = [];
  for (const t of g.requirements || []) {
    const s = t in REQ_TEXT ? REQ_TEXT[t] : t;
    if (s && !items.includes(s) && !(t.startsWith("Unused bedrooms") && !g.unusedRoomCount))
      items.push(s);
  }
  const un = [...new Set((g.costs?.unresolved || []).map(costText))];
  if (un.length) items.push("Not counted yet: " + un.join(", ") + ".");
  const up = (g.costs?.upfront || []).map(
    (u) =>
      `${cents$(u.lowCents)}${u.basis === "person" ? " each" : ""} ${UPFRONT[u.id] || String(u.id).replace(/_/g, " ")}`,
  );
  if (up.length) items.push("Up front: " + up.join(" · ") + ".");
  const av = g.availability || {};
  if (av.allRoomsAvailableOn)
    items.push(
      `Listed as open from ${new Date(av.allRoomsAvailableOn + "T12:00").toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}. Check it's still free.`,
    );
  for (const note of av.sourceNotes || []) items.push(String(note));
  if (g.academicYear) items.push(g.academicYear.replace("-", "–") + " USC rates.");
  const src = (g.sourceOffers || []).map(
    (o) =>
      `<a href="${esc(o.sourceUrl)}" target="_blank" rel="noopener">${esc(((o.headline || "Listing").split("–").pop() || "Listing").trim().slice(0, 48))} ↗</a>`,
  );
  return `<details class="fineprint gd-check"><summary>Before you apply · ${items.length}</summary><ul class="gd-list">${items.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>${src.length ? `<p class="fp-foot">Sources: ${src.join(" · ")}</p>` : ""}</details>`;
}
function optHtml(o, sel) {
  const s = shapeOf(o.pattern),
    off = o.sourceOffers?.[0],
    unit = (off?.headline || "").split("–").slice(1).join("–").trim() || off?.unitSpecs || "";
  const hi = o.rent ? o.members.map((m) => m.rentHighCents) : [],
    priced = o.rent && o.budgetStatus !== "indeterminate";
  return `<button type="button" class="opt ${sel ? "sel" : ""}" data-gopt="${o.configurationId}" ${sel ? 'aria-current="true"' : ""}><span class="opt-main"><b>${glyph(s)}${esc(layoutLabel(s))}</b><small>${esc([unit.slice(0, 60), bedBath(o)].filter(Boolean).join(" · "))}</small></span><span class="opt-price">${priced ? money(Math.min(...hi), Math.max(...hi)) + `<small>${Math.min(...hi) === Math.max(...hi) && hi.length > 1 ? " each" : ""}${periodWord(o.period)}</small>` : "<small>Quote</small>"}</span></button>`;
}
/** One row per service: included, in a listed charge, your bill, an allowance estimate, or not counted. */
function utilHtml(g) {
  if (!utilsOn(g)) return "";
  const u = g.costs.utilities,
    lo = Math.min(...u.lowCents),
    hi = Math.max(...u.highCents),
    each = g.members.length > 1 ? "<small>each</small>" : "",
    missing = u.missing.map((s) => UTIL_NAME[s]);
  const head =
    hi === 0 && !missing.length
      ? `<span class="u-incl">${CHECK_SVG}Utilities covered</span>`
      : `${BOLT_SVG}<b>+${u.containsEstimate ? "~" : ""}${money(lo, hi)}</b>${each}<small>/mo utilities</small>${missing.length ? `<small class="u-miss">${esc(missing.join(", "))} not counted</small>` : ""}`;
  const rows = u.services
    .map((r) => {
      const name = UTIL_NAME[r.service];
      let val;
      if (r.status === "included") val = `<span class="u-incl">${CHECK_SVG}Included</span>`;
      else if (r.status === "package")
        val = `<span title="Assumed covered by the listed utility charge. Confirm with the landlord.">In utility charge</span>`;
      else {
        const v = G.utilAmounts[r.service],
          ph = r.status === "allowance" ? "~" + money(r.unitLowCents, r.unitHighCents).slice(1) : "—";
        val = `<label class="pp-budget"><span aria-hidden="true">$</span><input data-gutil="${r.service}" type="number" inputmode="numeric" min="0" max="5000" step="5" value="${v ?? ""}" placeholder="${esc(ph)}" aria-label="${esc(name)} per month for the whole apartment"></label>`;
      }
      return `<div class="gu-row ${r.status}"><span>${esc(name)}</span>${val}</div>`;
    })
    .join("");
  const src = u.allowanceSource
    ? ` <a href="${esc(u.allowanceSource.sourceUrl)}" target="_blank" rel="noopener">LA allowances ↗</a>`
    : "";
  return `<details class="fineprint gd-util" ${G.utilOpen ? "open" : ""}><summary><span class="gu-head">${head}</span></summary><div class="gu-rows">${rows}</div><p class="fp-foot">Whole apartment, per month, split evenly. Type a bill to replace the estimate.${src}</p></details>`;
}
function groupDetailHtml(g, d) {
  const x = d?.x || S.byId.get(g.offerIds[0]),
    per = periodWord(g.period),
    cust = G.custom.get(g.configurationId),
    amt = amountsFor(g);
  const shape = shapeOf(g.pattern),
    [sup, tone] = supportText(g),
    shared = g.pricingMode === "unit_total" && g.rent;
  const fixedRent = shared && g.rent.fullRentLowCents === g.rent.fullRentHighCents;
  let html = `<div class="gd-head">${glyph(shape)}<b>${esc(layoutLabel(shape))}</b><span class="muted">${esc(bedBath(g))}</span></div><div class="gd-rooms" id="gdRooms">${roomTiles(g, amt)}</div>`;
  html += g.rent
    ? `<p class="gd-total"><b>${money(g.rent.fullRentLowCents, g.rent.fullRentHighCents)}</b>${per} ${g.rent.billingKind === "monthly_installment" ? "group installments" : g.scope === "room" ? "for your group’s rooms" : "full rent"}${g.unusedRoomCount ? ", spare room included" : ""}${g.rent.priceEvidence === "model_estimate" ? " · estimate" : ""}</p>`
    : `<p class="gd-total warn">${esc(quoteReason(g))}</p>`;
  if (shared)
    html += `<div class="gd-split"><label>Split<select data-gsplit aria-label="How to split rent">${Object.entries(
      SPLIT_TEXT,
    )
      .map(([k, v]) => `<option value="${k}" ${G.split === k ? "selected" : ""}>${v[0]}</option>`)
      .join(
        "",
      )}</select></label>${fixedRent ? (cust ? `<button type="button" class="text-button" data-greset>Undo my amounts</button>` : `<button type="button" class="text-button" data-gadjust>Set amounts yourselves</button>`) : ""}</div>${cust ? customHtml(g, cust) : ""}`;
  html += utilHtml(g);
  html += `<p class="gd-budget" id="gdBudget">${budgetLine(g, amt)}</p>${tone === "warn" ? `<p class="avail warn">${esc(sup)}</p>` : ""}${checkList(g)}`;
  if (d?.list.length > 1)
    html += `<div class="gd-opts"><h3>${d.list.length} ways to fit here</h3>${d.list.map((o) => optHtml(o, o.configurationId === g.configurationId)).join("")}</div>`;
  else if (d?.loading) html += `<p class="muted gd-loading">Checking other units here…</p>`;
  return html;
}
function renderGroupDetail() {
  const el = $("#groupDetail"),
    g = currentG();
  if (!el) return;
  el.innerHTML = g
    ? groupDetailHtml(g, G.detail)
    : `<p class="gd-total warn">This place no longer fits the plan.</p><div class="gd-split"><label>Split<select data-gsplit>${Object.entries(
        SPLIT_TEXT,
      )
        .map(([k, v]) => `<option value="${k}" ${G.split === k ? "selected" : ""}>${v[0]}</option>`)
        .join("")}</select></label></div>`;
  const go = $("#drawerBody .dfoot .btn.primary"),
    url = g && (g.sourceOffers?.[0]?.sourceUrl || G.detail?.x?.url);
  if (go && url) {
    go.href = url;
    go.textContent = g.academicYear ? "USC housing details" : "View listing";
  }
}
function groupForDetail(x) {
  return groupOn()
    ? S.results.find((r) => x.buildingId && r.x.buildingId === x.buildingId) ||
        S.results.find((r) => r.x.id === x.id) ||
        null
    : null;
}
function loadGroupDetail(r, x) {
  G.detail = {
    bid: x.buildingId,
    x,
    sel: r.g.configurationId,
    list: [r.g],
    loading: true,
    reqKey: null,
  };
  refreshGroupDetail(true);
}
async function refreshGroupDetail(force) {
  const d = G.detail;
  if (!d) return;
  // Same search, new view state (e.g. the Utilities switch): redraw without refetching.
  if (!force && d.reqKey === G.lastKey) return renderGroupDetail();
  d.reqKey = G.lastKey;
  const card = S.results.find((v) => v.x.buildingId === d.bid),
    ticket = (d.ticket = (d.ticket || 0) + 1);
  d.loading = true;
  renderGroupDetail();
  try {
    const j = await postSearch(
      JSON.stringify(
        planRequest(S.F, { buildingId: d.bid, limit: 100, offerIds: G.lastIds || undefined }),
      ),
    );
    if (G.detail !== d || ticket !== d.ticket) return;
    d.list = j.results || [];
    if (!d.list.some((g) => g.configurationId === d.sel))
      d.sel =
        card && d.list.some((g) => g.configurationId === card.g.configurationId)
          ? card.g.configurationId
          : d.list[0]?.configurationId;
  } catch {
    if (G.detail !== d) return;
  }
  d.loading = false;
  renderGroupDetail();
}

/* ---------- wiring ---------- */
function bindPlan() {
  planLoad();
  const pop = $("#planPopover"),
    runSoon = debounce(run, 350),
    redrawSoon = debounce(() => {
      if (groupOn()) renderList();
      renderStrip();
      if (G.detail) renderGroupDetail();
    }, 200);
  pop.addEventListener("beforetoggle", (e) => {
    if (e.newState !== "open") return;
    if (groupSize() < 2) $("#fPeople").value = "2";
    ensureMembers(groupSize());
    if (!G.active) {
      G.active = true;
      run();
    }
    renderPlan();
    const side = $("#sidebar").getBoundingClientRect();
    if (innerWidth > 860) {
      pop.style.left = Math.min(side.right + 12, innerWidth - 412) + "px";
      pop.style.top = Math.max(12, Math.min(side.top + 56, innerHeight - 660)) + "px";
    } else {
      pop.style.removeProperty("left");
      pop.style.removeProperty("top");
    }
  });
  window.addEventListener("resize", () => {
    if (pop.matches(":popover-open")) pop.hidePopover();
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-plan-open]")) {
      const f = $("#filterPopover");
      if (f.matches(":popover-open")) f.hidePopover();
      pop.showPopover();
      return;
    }
    if (e.target.closest("[data-plan-off]")) {
      G.active = false;
      G.detail = null;
      run();
      return;
    }
    const relax = e.target.closest("[data-relax]");
    if (relax) {
      const k = relax.dataset.relax;
      if (k === "layout") G.layout = null;
      if (k === "privacy") G.members.forEach((m) => (m.privacy = "either"));
      if (k === "fit") G.split = "budget_fit";
      if (k === "confirmed") G.confirmedOnly = false;
      if (k === "size") {
        $("#fBeds").value = "";
        $("#fBaths").value = "";
      }
      planSave();
      run();
    }
  });
  const onPlanClick = (e) => {
    const face = e.target.closest("[data-edit]");
    if (face) {
      const i = +face.dataset.edit;
      G.editing = G.editing === i ? null : i;
      renderPlanPeople();
      if (G.editing != null) $("#planPeople .pp-name")?.focus({ preventScroll: true });
      return;
    }
    if (e.target.closest("[data-add]")) {
      G.editing = groupSize();
      setGroupSize(groupSize() + 1);
      $("#planPeople .pp-name")?.focus({ preventScroll: true });
      return;
    }
    const del = e.target.closest("[data-remove]");
    if (del) {
      G.members.splice(+del.dataset.remove, 1);
      G.editing = null;
      planSave();
      setGroupSize(groupSize() - 1);
      return;
    }
    const pv = e.target.closest("[data-privacy]");
    if (pv) {
      const i = +pv.closest(".pp-row").dataset.i,
        seg = pv.parentNode;
      G.fromHint = false;
      G.members[i].privacy = pv.dataset.privacy;
      seg.querySelectorAll("[data-privacy]").forEach((b, k) => {
        b.setAttribute("aria-pressed", b === pv);
        if (b === pv) seg.style.setProperty("--i", k);
      });
      if (G.layout && !layoutFits(G.layout, planMembers().slice(0, groupSize()))) G.layout = null;
      placeThumbs(seg.parentNode);
      planSave();
      renderFaces();
      run();
      return;
    }
    const chip = e.target.closest("[data-layout]");
    if (chip) {
      G.fromHint = false;
      G.layout = chip.dataset.layout ? chip.dataset.layout.split(",").map(Number) : null;
      if (G.layout && !layoutFits(G.layout, planMembers().slice(0, groupSize())))
        (G.members.forEach((m) => (m.privacy = "either")), renderPlanPeople());
      G.custom.clear();
      renderPlanLayouts();
      run();
      return;
    }
    const sp = e.target.closest("[data-split-method]");
    if (sp) {
      G.split = sp.dataset.splitMethod;
      G.custom.clear();
      planSave();
      renderPlanSplit();
      run();
    }
  };
  pop.addEventListener("click", onPlanClick);
  $("#planPeople").addEventListener("input", (e) => {
    const row = e.target.closest(".pp-row");
    if (!row) return;
    const i = +row.dataset.i,
      m = G.members[i],
      f = e.target.dataset.f;
    if (f === "name") {
      m.name = e.target.value;
      planSave();
      renderFaces();
      redrawSoon();
    }
    if (f === "budget") {
      const v = parseFloat(e.target.value);
      m.budget = v > 0 ? v : null;
      planSave();
      renderFaces();
      runSoon();
    }
  });
  $("#planStandingList").addEventListener("change", (e) => {
    const s = e.target.closest("[data-level]");
    if (!s) return;
    G.members[+s.dataset.level].level = s.value;
    planSave();
    run();
  });
  for (const [id, key] of [
    ["#pConfirmed", "confirmedOnly"],
    ["#pSpare", "spare"],
    ["#pQuotes", "quotes"],
    ["#pTotal", "totalBudget"],
  ])
    $(id).addEventListener("change", (e) => {
      G[key] = e.target.checked;
      planSave();
      if (key === "totalBudget") renderPlanPeople();
      run();
    });
  $("#planClear").addEventListener("click", () => {
    G.active = false;
    G.detail = null;
    pop.hidePopover();
    run();
  });
  $("#results").addEventListener(
    "toggle",
    (e) => {
      if (e.target.closest?.(".ask-group")) G.askOpen = e.target.open;
    },
    true,
  );
  // Drawer: pick another unit, change the split, or set amounts by hand.
  const drawer = $("#drawer");
  drawer.addEventListener("click", (e) => {
    const o = e.target.closest("[data-gopt]");
    if (o) {
      G.detail.sel = o.dataset.gopt;
      renderGroupDetail();
      return;
    }
    const g = currentG();
    if (!g) return;
    if (e.target.closest("[data-gadjust]")) {
      const base = g.members.map((m) => m.rentLowCents);
      G.custom.set(g.configurationId, { amounts: [...base], base, locked: base.map(() => false) });
      renderGroupDetail();
      $("#gdCustom input")?.focus();
      return;
    }
    if (e.target.closest("[data-greset]")) {
      G.custom.delete(g.configurationId);
      renderGroupDetail();
      return;
    }
    const u = e.target.closest("[data-gunlock]");
    if (u) {
      const c = G.custom.get(g.configurationId);
      c.locked[+u.dataset.gunlock] = false;
      rebalance(g, c);
      renderGroupDetail();
    }
  });
  // Redraws after typing a bill keep the utilities panel where the person left it.
  drawer.addEventListener(
    "toggle",
    (e) => {
      if (e.target.matches?.(".gd-util")) G.utilOpen = e.target.open;
    },
    true,
  );
  drawer.addEventListener("change", (e) => {
    const ut = e.target.closest("[data-gutil]");
    if (ut) {
      const v = parseFloat(ut.value);
      if (Number.isFinite(v) && v >= 0) G.utilAmounts[ut.dataset.gutil] = Math.min(5000, Math.round(v));
      else delete G.utilAmounts[ut.dataset.gutil];
      planSave();
      run();
      return;
    }
    const s = e.target.closest("[data-gsplit]");
    if (s) {
      G.split = s.value;
      G.custom.clear();
      planSave();
      run();
    }
  });
  drawer.addEventListener("input", (e) => {
    const a = e.target.closest("[data-gamt]"),
      g = currentG();
    if (!a || !g) return;
    const c = G.custom.get(g.configurationId),
      i = +a.dataset.gamt,
      v = parseFloat(a.value);
    if (Number.isFinite(v) && v >= 0) {
      c.amounts[i] = Math.round(v * 100);
      c.locked[i] = true;
    } else c.locked[i] = false;
    rebalance(g, c);
    $$("#gdCustom [data-gamt]").forEach((inp) => {
      const j = +inp.dataset.gamt;
      if (j !== i) inp.value = (c.amounts[j] / 100).toFixed(c.amounts[j] % 100 ? 2 : 0);
    });
    $$("#gdCustom [data-gunlock]").forEach((b) => (b.hidden = !c.locked[+b.dataset.gunlock]));
    const amt = amountsFor(g);
    $("#gcSum").innerHTML = sumText(g, c);
    $("#gdRooms").innerHTML = roomTiles(g, amt);
    $("#gdBudget").innerHTML = budgetLine(g, amt);
  });
}

export {
  G,
  PLAN_HUES,
  ROOM_WORD,
  SPLIT_TEXT,
  LOCK_SVG,
  REQ_TEXT,
  UPFRONT,
  groupSize,
  groupOn,
  ensureMembers,
  planMembers,
  personName,
  personInitial,
  avatar,
  cents$,
  money,
  shapeOf,
  planPeriod,
  periodWord,
  bedBath,
  capFirst,
  layoutLabel,
  glyph,
  layoutFits,
  apportionCents,
  planSummary,
  planLoad,
  planSave,
  applyPlanHint,
  planRequest,
  postSearch,
  runGroup,
  applyGroup,
  renderStrip,
  syncPlanFilters,
  supportText,
  quoteReason,
  roomsOf,
  shareLine,
  groupCard,
  emptyPlanHtml,
  renderGroupList,
  groupPinLabel,
  PRIVACY,
  faceBadge,
  renderFaces,
  renderPlanPeople,
  renderPlanLayouts,
  renderPlanSplit,
  renderPlanFoot,
  renderPlan,
  setGroupSize,
  currentG,
  amountsFor,
  roomTiles,
  budgetLine,
  sumText,
  customHtml,
  rebalance,
  costText,
  checkList,
  optHtml,
  groupDetailHtml,
  renderGroupDetail,
  groupForDetail,
  loadGroupDetail,
  refreshGroupDetail,
  bindPlan,
};
