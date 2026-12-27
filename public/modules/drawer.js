import { priceAge, quotedBasis } from "./price-contract.js";
import {
  $,
  $$,
  CMP_SVG,
  S,
  esc,
  favBtn,
  fmt$,
  place,
  placeThumbs,
  reduceMotion,
  shareCalc,
  squish,
  street,
  walkTag,
} from "./core.js";
import { availShort, availText, priceLine } from "./list.js";
import { ensureDetail, isStale, reloadStaleRecords } from "./data.js";
import { readFilters } from "./filters.js";
import { has, isEst, occ, rentOf } from "./pricing.js";
import {
  cityRecText,
  fpRow,
  plural,
  pricingEvidence,
  shortDate,
  srcLink,
} from "./evidence.js";
import { amt, shownF, utilityLine } from "./utilities.js";
import { G, groupDetailHtml, groupForDetail, loadGroupDetail } from "./room-plan.js";
import { highlightPin, updateParcelStyles } from "./map.js";

/* Drawer continuity: patch only what changed, then let moved pieces glide from where they were (FLIP). */
let springEase = null;
function spring() {
  if (springEase) return springEase;
  const v = getComputedStyle(document.documentElement).getPropertyValue("--spring").trim();
  try {
    document
      .createElement("div")
      .animate([{ opacity: 1 }, { opacity: 1 }], { duration: 1, easing: v });
    springEase = v;
  } catch {
    springEase = "cubic-bezier(.22,1,.36,1)";
  }
  return springEase;
}
function patchBody(root, html) {
  const t = document.createElement("template");
  t.innerHTML = html;
  const next = [...t.content.children],
    cur = [...root.children];
  if (
    next.length !== cur.length ||
    next.some((n, i) => n.tagName !== cur[i].tagName || n.className !== cur[i].className)
  ) {
    root.replaceChildren(...next);
    return;
  }
  next.forEach((n, i) => {
    if (cur[i].isEqualNode(n)) return;
    if (cur[i].matches("details[open]")) n.setAttribute("open", "");
    cur[i].replaceWith(n);
  });
}
function flipCapture(root) {
  const m = new Map();
  root.querySelectorAll("[data-flip]").forEach((el) => {
    if (el.getClientRects().length) m.set(el.dataset.flip, el.getBoundingClientRect());
  });
  return m;
}
function flipPlay(root, before) {
  if (reduceMotion() || !Element.prototype.animate) return;
  const ease = spring();
  root.querySelectorAll("[data-flip]").forEach((el) => {
    const k = el.dataset.flip,
      a = before.get(k);
    if (!a) {
      if (k.startsWith("body:"))
        [...el.children].forEach((c, i) =>
          c.animate(
            [
              { opacity: 0, transform: "translateY(6px)" },
              { opacity: 1, transform: "none" },
            ],
            {
              duration: 320,
              delay: 60 + i * 40,
              easing: "cubic-bezier(.22,1,.36,1)",
              fill: "backwards",
            },
          ),
        );
      return;
    }
    if (!el.getClientRects().length) return;
    const b = el.getBoundingClientRect(),
      up = el.parentElement?.closest("[data-flip]"),
      pa = up && before.get(up.dataset.flip),
      pb = pa && up.getBoundingClientRect();
    const dx = a.left - (pa ? pa.left : 0) - (b.left - (pb ? pb.left : 0)),
      dy = a.top - (pa ? pa.top : 0) - (b.top - (pb ? pb.top : 0)),
      size = k === "lens" || k.startsWith("thumb:");
    const resized =
      size && (Math.abs(a.width - b.width) > 0.5 || Math.abs(a.height - b.height) > 0.5);
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5 && !resized) return;
    // Segment thumbs are seated by CSS `translate`; animate from old spot to that seat, not to 0.
    let bx = 0,
      by = 0;
    if (k.startsWith("thumb:")) {
      const t = (getComputedStyle(el).translate || "").split(" ");
      bx = parseFloat(t[0]) || 0;
      by = parseFloat(t[1]) || 0;
    }
    const from = { translate: `${bx + dx}px ${by + dy}px` },
      to = { translate: `${bx}px ${by}px` };
    if (size) {
      from.width = a.width + "px";
      from.height = a.height + "px";
      to.width = b.width + "px";
      to.height = b.height + "px";
    }
    el.animate([from, to], { duration: size ? 560 : 520, easing: ease });
    if (k === "lens") squish(el, Math.abs(dy), b.height, "y");
    else if (k.startsWith("thumb:")) squish(el, Math.abs(dx), b.width);
  });
}
/* One glass lens per picker, laid over the chosen layout; it follows resizes (open groups, narrow drawers). */
const lensRO =
  typeof ResizeObserver === "function"
    ? new ResizeObserver(() => placeLens($("#drawerBody"), true))
    : null;
function placeLens(root, fromObserver) {
  root.querySelectorAll(".opts").forEach((box) => {
    const lens = box.querySelector(":scope>.opts-lens"),
      sel = box.querySelector(".lay.sel");
    if (!lens) return;
    const gone = !sel || !!sel.closest("details:not([open])");
    lens.hidden = gone;
    if (gone) return;
    // Layout offsets, not client rects: the observer can fire while FLIP is still
    // translating the row, and a rect would freeze the lens at that mid-flight spot.
    let top = 0,
      el = sel;
    while (el && el !== box) {
      top += el.offsetTop;
      el = el.offsetParent;
    }
    if (el !== box) top = sel.getBoundingClientRect().top - box.getBoundingClientRect().top;
    lens.style.top = top + "px";
    lens.style.height = sel.offsetHeight + "px";
  });
  if (lensRO && !fromObserver) {
    lensRO.disconnect();
    root.querySelectorAll(".opts,.lay.sel").forEach((el) => lensRO.observe(el));
  }
}
async function openDetail(id, pan = true, retried = false) {
  const x = S.byId.get(id);
  if (!x) return;
  const wasOpen = !$("#drawer").hidden,
    prevB = S.byId.get(S.selected)?.buildingId,
    same = wasOpen && !!prevB && prevB === x.buildingId;
  const ticket = (S.detailTicket = (S.detailTicket || 0) + 1);
  S.selected = id;
  const cached = (r) => !r || r._detailLoaded || !r.detailShard;
  if (same) {
    if (!(cached(x) && cached(x._b))) $("#drawerBody").classList.add("swapping");
  } else if (!x._detailLoaded) {
    $("#drawerBody").innerHTML =
      `<div class="dsec"><h2 id="dTitle">${esc(x.propertyName || x.address)}</h2>${priceLine(x, S.F)}<p class="sr-only" role="status">Loading property details…</p></div>`;
    $("#drawer").hidden = false;
    $("#sidebar").inert = true;
    $("#drawerClose").focus({ preventScroll: true });
  }
  try {
    await Promise.all([ensureDetail(x), ensureDetail(x._b)]);
  } catch (error) {
    if (ticket !== S.detailTicket || S.selected !== id) return;
    if (isStale(error) && !retried) {
      const bid = x.buildingId;
      try {
        await reloadStaleRecords();
      } catch {}
      if (ticket !== S.detailTicket) return;
      const next = S.byId.get(id) || S.listings.find((y) => bid && y.buildingId === bid);
      if (next) return openDetail(next.id, pan, true);
      $("#drawerBody").classList.remove("swapping");
      $("#drawerBody").innerHTML =
        `<div class="dsec"><h2 id="dTitle">${esc(x.propertyName || street(x.address))}</h2><p class="muted">No longer listed.</p></div>`;
      return;
    }
    $("#drawerBody").classList.remove("swapping");
    $("#drawerBody").innerHTML =
      `<div class="dsec"><h2 id="dTitle">${esc(x.propertyName || x.address)}</h2><p>Details could not load. Your search is still available.</p><button class="btn" data-retry-detail="${id}">Try again</button> <a href="${esc(x.url)}" target="_blank" rel="noopener">View source</a></div>`;
    return;
  }
  if (ticket !== S.detailTicket || S.selected !== id) return;
  S.selected = id;
  const F = S.F || readFilters(),
    o = occ(x),
    b = x._b || {},
    loc = x.locationEvidence || {},
    sf = b.safety || {};
  $$(".card.active").forEach((e) => e.classList.remove("active"));
  (
    $(`.card[data-id="${id}"]`) || $(`.card[data-bid="${CSS.escape(x.buildingId || "")}"]`)
  )?.classList.add("active");
  const tours = x.tours || [];
  const claim = x.isRoom
    ? o.roomType === "shared"
      ? "Shared room"
      : "Private room"
    : [
        o.advertisedPeople != null ? "Listed for " + o.advertisedPeople : "",
        o.real?.max && o.real.max !== o.advertisedPeople
          ? "fits " + (o.confidence === "stated" ? "" : "~") + o.real.max
          : "",
      ]
        .filter(Boolean)
        .join(" · ") || "Not stated";
  const capacity =
    x.recordType === "property"
      ? "<p>Ask the landlord how many each unit fits.</p>"
      : x.floorplanPricing
        ? `<p>${x.roomType === "shared" ? "Shared bedroom; each person pays this rate." : "Own bedroom; other bedrooms may have roommates."}</p>`
        : x.catalogRate
          ? `<p>${esc(x.unitSpecs || "Room type")}</p>`
          : `<p title="${o.confidence === "stated" ? "Stated by the operator" : "Estimated"}">${claim}</p>${(o.conflicts || []).map((c) => `<p class="conflict">${esc(c)}</p>`).join("")}${(o.evidence || []).length ? `<details class="fp-more"><summary>Evidence</summary><ul class="fp-list muted">${o.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>` : ""}`;
  const exactPin = loc.verifiedParcel || loc.method === "official-usc-building-pin";
  const location = `<p>${loc.verifiedParcel ? `Parcel ${esc(x.apn)}${x.parcelApns?.length > 1 ? " · " + x.parcelApns.length + " parcels" : ""}${srcLink(loc.sourceUrl, "Assessor")}` : loc.method === "official-usc-building-pin" ? "USC building pin" : "Approximate pin"}${srcLink(loc.mapSourceUrl, "Map")}</p>${loc.insidePatrolBoundary === false ? '<p class="conflict">Edge of patrol area</p>' : ""}`;
  const other = S.results
    .map((r) => r.x)
    .filter((y) => y.buildingId === x.buildingId && y.id !== x.id);
  const bedTxt = (y) => (y.beds === 0 ? "Studio" : y.beds != null ? y.beds + " bed" : "");
  const roomTxt = (y) =>
    y.recordType === "property"
      ? "Property catalog"
      : y.isRoom
        ? (y.sharingDetails?.roomType || occ(y).roomType) === "shared"
          ? "Shared room"
          : (y.sharingDetails?.roomType || y.roomType) === "private"
            ? "Private room"
            : "Room sharing unknown"
        : y.catalogRate
          ? ""
          : "Whole unit";
  const optAmt = (y) =>
    y.priceBasisUnconfirmed
      ? null
      : (y.publishedRate?.amount ?? (y.catalogRate ? y.catalogRate.amount : rentOf(y)));
  const all = x.buildingId
      ? [x, ...other].sort(
          (p, q) =>
            (optAmt(p) ?? Infinity) - (optAmt(q) ?? Infinity) ||
            String(p.id).localeCompare(String(q.id)),
        )
      : [x],
    multi = all.length > 1;
  if (!same && x.recordType === "property") {
    const real = all.find((y) => y.recordType !== "property");
    if (real) return openDetail(real.id, pan);
  }
  const openGroups = same
    ? new Set($$("#drawerBody .opt-group[open]").map((el) => el.dataset.group))
    : new Set();
  const amts = all.map(optAmt).filter(Number.isFinite),
    lo = Math.min(...amts),
    hi = Math.max(...amts);
  const availN = {};
  all.forEach((y) => {
    const t = availText(y);
    availN[t] = (availN[t] || 0) + 1;
  });
  const commonAvail = Object.keys(availN).length === 1 ? Object.keys(availN)[0] : "";
  /* Say the price unit once: when every option shares it, rows carry bare amounts. Mixed periods never merge. */
  const unitK = (y) =>
    quotedBasis(y) +
    "|" +
    (y.priceFacts?.period ||
      y.publishedRate?.billingPeriod ||
      y.publishedRate?.period ||
      y.catalogRate?.period ||
      "month");
  const unitHead = (k) => {
    const [basis, period] = k.split("|");
    return (
      ({
        unit: "whole apartment",
        room: "per room",
        bed: "per bed/person",
        person: "per person",
        family: "family contract",
        unconfirmed: "basis unconfirmed",
      }[basis] || "basis unconfirmed") +
      " · " +
      period
    );
  };
  const unitRow = (k) => unitHead(k);
  const unitKs = new Set(all.map(unitK)),
    oneUnit = unitKs.size === 1 ? [...unitKs][0] : "";
  const amtTxt = (y) => {
    const a = optAmt(y);
    return a == null
      ? "Ask"
      : `${isEst(y) ? "~" : ""}${fmt$(a)}${oneUnit ? "" : `<small> ${unitRow(unitK(y))}</small>`}`;
  };
  /* Layouts: one row per floor plan. Room types and price points are that layout's variants. */
  const planName = (y) => {
    const fp = y.floorplanPricing?.name;
    if (fp)
      return {
        main: fp.replace(/^\s*\d+\s*(?:b|br|bd|beds?|bedrooms?)\b\s*[-–·:]?\s*/i, "").trim(),
        sub: "",
      };
    const m = String(y.unitSpecs || "").match(/^(.+?)\s*\(\s*\d+\s*bd/i);
    return { main: "", sub: m ? m[1].trim() : "" };
  };
  const layKey = (y) => {
    const n = planName(y).sub;
    return y.floorplanPricing?.id
      ? "fp" + y.floorplanPricing.id
      : y.catalogRate
        ? "c" + (y.unitSpecs || y.id)
        : y.recordType === "property"
          ? "p" + y.id
          : n
            ? ["n", y.beds, y.baths, n.toLowerCase()].join("|")
            : [y.beds, y.baths].join("|");
  };
  const sqTxt = (list) => {
    const q = list.map((y) => y.sqft).filter(Boolean);
    if (!q.length) return "";
    const a = Math.min(...q),
      b = Math.max(...q);
    return (a === b ? a.toLocaleString() : a.toLocaleString() + "–" + b.toLocaleString()) + " ft²";
  };
  const layLabel = (y, list = [y]) => {
    if (y.recordType === "property") return { main: "Other units", sub: "" };
    if (y.catalogRate && y.unitSpecs) {
      const [a, ...b] = String(y.unitSpecs).split(" · ");
      return { main: esc(a), sub: esc(b.join(" · ")) };
    }
    const n = planName(y),
      main = [bedTxt(y), y.baths ? +y.baths + " bath" : "", esc(n.main), sqTxt(list)]
        .filter(Boolean)
        .join(" · ");
    return { main: main || esc(y.headline || "Option"), sub: esc(n.sub) };
  };
  /* A layout's choices are its distinct units. Each is named only by what differs between them
     (room type, size, move-in date); the price shows on the choice only when prices differ. */
  const varKey = (y) => [roomTxt(y), optAmt(y), y.sqft || "", availShort(y)].join("|");
  const varsOf = (list) => {
    const m = new Map();
    for (const y of list) {
      const k = varKey(y);
      if (!m.has(k)) m.set(k, []);
      m.get(k).push(y);
    }
    return [...m.values()]
      .map((g) => ({ y: g.find((v) => v.id === x.id) || g[0], has: g.includes(x) }))
      .sort(
        (p, q) =>
          (optAmt(p.y) ?? Infinity) - (optAmt(q.y) ?? Infinity) ||
          String(p.y.available || "").localeCompare(String(q.y.available || "")) ||
          (p.y.sqft || 0) - (q.y.sqft || 0),
      );
  };
  const varies = (vs, f) => new Set(vs.map((v) => f(v.y))).size > 1;
  /* Dates within one choice share a format: the year appears only when the choices span years. */
  const dateIn = (y, vs) => {
    const a = availShort(y);
    if (!/^\d{4}-/.test(y.available || "") || a === "Now") return a;
    const yrs = new Set(vs.map((v) => String(v.y.available || "").slice(0, 4)).filter(Boolean));
    return new Date(y.available + "T12:00").toLocaleDateString(
      [],
      yrs.size > 1
        ? { month: "short", day: "numeric", year: "numeric" }
        : { month: "short", day: "numeric" },
    );
  };
  const varName = (v, vs) =>
    [
      varies(vs, roomTxt) ? roomTxt(v.y).replace(/ room$/, "") : "",
      varies(vs, (y) => y.sqft || 0) && v.y.sqft ? v.y.sqft.toLocaleString() + " ft²" : "",
      varies(vs, availShort) ? dateIn(v.y, vs) : "",
    ]
      .filter(Boolean)
      .join(" · ");
  const varBtn = (v, vs, cls) => {
    const n = varName(v, vs),
      pv = varies(vs, optAmt);
    return `<button type="button" ${cls ? `class="${cls}" ` : ""}data-open="${v.y.id}" title="${esc(priceAge(v.y))}" aria-pressed="${v.has}">${n ? `<span>${n}</span>${pv ? `<small>${amtTxt(v.y)}</small>` : ""}` : `<span>${amtTxt(v.y)}</span>`}</button>`;
  };
  const lays = [
    ...all.reduce((m, y) => {
      const k = layKey(y);
      if (!m.has(k)) m.set(k, []);
      m.get(k).push(y);
      return m;
    }, new Map()),
  ]
    .map(([k, list]) => {
      const vs = varsOf(list),
        ms = list.map(optAmt).filter(Number.isFinite);
      return {
        k,
        vs,
        list,
        lo: ms.length ? Math.min(...ms) : null,
        sel: list.includes(x),
        y: list[0],
      };
    })
    .sort((p, q) => (p.lo ?? Infinity) - (q.lo ?? Infinity) || p.k.localeCompare(q.k));
  const fk = (s) => esc(String(s).replace(/[^\w-]/g, "_"));
  const facts = [
    bedTxt(x),
    x.baths ? x.baths + " bath" : "",
    x.sqft ? x.sqft.toLocaleString() + " ft²" : "",
    x.isRoom ? roomTxt(x) : o.real?.max ? "fits up to " + o.real.max : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const warnOcc = o.needsVerification ? '<p class="avail warn">Check occupancy</p>' : "";
  const optionBody = `<p class="place-price">${priceLine(x, F)}</p>${utilityLine(x, F)}${facts ? `<p class="facts">${facts}</p>` : ""}${availText(x) ? `<p class="avail">${availText(x)}</p>` : ""}${warnOcc}${shareCalc(x, F)}`;
  /* Only the chosen layout grows: its unit choice, its own date when it differs, and the rent split. Actions live in the footer. */
  const layBody = (l) => {
    const vs = l.vs,
      i = Math.max(
        0,
        vs.findIndex((v) => v.has),
      );
    const pick =
      vs.length < 2
        ? ""
        : vs.length <= 3
          ? `<div class="seg glide" role="group" aria-label="Units" style="--n:${vs.length};--i:${i}"><span class="seg-thumb" data-flip="thumb:${fk(l.k)}" aria-hidden="true"></span>${vs.map((v) => varBtn(v, vs, "")).join("")}</div>`
          : `<div class="var-chips" role="group" aria-label="Units">${vs.map((v) => varBtn(v, vs, "lchip")).join("")}</div>`;
    const shared = x.isRoom && (x.roomType === "shared" || occ(x).roomType === "shared"),
      own =
        !commonAvail && !varies(vs, availShort) && x.recordType !== "property" && availText(x)
          ? availText(x)
          : "";
    const inner = `${pick}${shared && x.floorplanPricing?.occupantsPerRoom > 1 ? `<p class="lay-note">${x.floorplanPricing.occupantsPerRoom} people per bedroom</p>` : ""}${own ? `<p class="avail">${own}</p>` : ""}${warnOcc}${shareCalc(x, F)}`;
    return inner ? `<div class="lay-body" data-flip="body:${fk(l.k)}">${inner}</div>` : "";
  };
  const layRow = (l) => {
    const lb = layLabel(l.y, l.list),
      cheap = l.vs[0].y,
      to = l.sel ? x : (l.vs.find((v) => roomTxt(v.y) === roomTxt(x)) || l.vs[0]).y,
      prop = l.y.recordType === "property";
    return `<div class="lay ${l.sel ? "sel" : ""}${prop ? " lay-prop" : ""}" data-flip="lay:${fk(l.k)}"><button type="button" class="lay-head" data-open="${to.id}" aria-pressed="${l.sel}"><span class="opt-main"><b>${lb.main}</b>${lb.sub ? `<small>${lb.sub}</small>` : ""}</span><span class="opt-price">${(l.vs.length > 1 && varies(l.vs, optAmt)) || cheap.publishedRate ? '<small class="from">from</small>' : ""}${amtTxt(cheap)}</span></button>${l.sel ? layBody(l) : ""}</div>`;
  };
  let optionsHtml = "";
  if (multi) {
    const bedK = (l) => bedTxt(l.y) || "Other",
      keys = [...new Set(lays.map(bedK))];
    if (lays.length <= 6) optionsHtml = lays.map(layRow).join("");
    else if (keys.length === 1) {
      const rest = lays.slice(5);
      optionsHtml =
        lays.slice(0, 5).map(layRow).join("") +
        `<details class="opt-group" data-group="more" data-flip="g:more" ${rest.some((l) => l.sel) || openGroups.has("more") ? "open" : ""}><summary><span>${rest.length} more</span></summary>${rest.map(layRow).join("")}</details>`;
    } else
      optionsHtml = keys
        .sort(
          (p, q) =>
            (lays.find((l) => bedK(l) === p).y.beds ?? 99) -
            (lays.find((l) => bedK(l) === q).y.beds ?? 99),
        )
        .map((k) => {
          const g = lays.filter((l) => bedK(l) === k),
            m = g.map((l) => l.lo).filter(Number.isFinite);
          return `<details class="opt-group" data-group="${esc(k)}" data-flip="g:${fk(k)}" ${g.some((l) => l.sel) || openGroups.has(k) ? "open" : ""}><summary><span>${esc(k)}</span><span class="hint">${m.length ? "from " + fmt$(Math.min(...m)) : g.length + " layouts"}</span></summary>${g.map(layRow).join("")}</details>`;
        })
        .join("");
  }
  const heroCap = utilityLine(x, F);
  const heroPrice = `${amts.length && oneUnit && hi > lo ? `<p class="place-price"><span class="price">${amt(x, shownF(x, F), lo, { key: "hero:lo" })}–${amt(x, shownF(x, F), hi, { key: "hero:hi", tilde: false })}<small>${unitRow(oneUnit)}</small></span></p>${heroCap}` : heroCap}${commonAvail ? `<p class="avail">${commonAvail}</p>` : ""}`;
  const optsSec = `<section class="dsec opts-sec" data-flip="sec:opts"><div class="opts-head"><h3>${lays.length > 1 ? "Choose a layout" : "Choose a room"}</h3>${oneUnit ? `<span>${unitHead(oneUnit)}</span>` : ""}</div><div class="opts" role="group" aria-label="Layouts"><span class="opts-lens" data-flip="lens" aria-hidden="true"></span>${optionsHtml}</div></section>`;
  /* One footer, always in the same place: open the chosen unit, apply, save, compare. */
  const foot = `<div class="dfoot"><a class="btn primary" href="${esc(x.url)}" target="_blank" rel="noopener">${x.catalogRate ? "USC housing details" : x.recordType === "property" ? "View rental property" : "View listing"}</a>${x.applyUrl ? `<a class="quiet-btn" href="${esc(x.applyUrl)}" target="_blank" rel="noopener">Apply ↗</a>` : ""}<span class="dfoot-tools">${favBtn(x.id)}<label class="cmp-toggle" title="Compare"><input type="checkbox" data-cmp="${x.id}" ${S.compare.has(x.id) ? "checked" : ""}>${CMP_SVG}<span class="sr-only">Compare</span></label></span></div>`;
  /* Outlines keep the layout of the full version, which shows this media, and say why it is missing. */
  const gallery = x.photoCount
    ? `<figure class="gap-block"><div class="gap-photos" aria-hidden="true">${"<i></i>".repeat(Math.min(x.photoCount, 3))}</div><figcaption><b>${plural(x.photoCount, "photo")} left out.</b> We don’t have the landlord’s permission to show ${x.photoCount === 1 ? "it" : "them"}. <a href="${esc(x.url)}" target="_blank" rel="noopener">See the listing ↗</a></figcaption></figure>`
    : "";
  const plan = x.hasFloorplan
    ? `<figure class="gap-block"><div class="gap-plan" aria-hidden="true"><i></i><i></i><i></i><i></i></div><div class="gap-rooms" aria-hidden="true"><i></i><i></i></div><figcaption><b>${plural(x.planCount || 1, "floor plan")} left out.</b> Shown only with the landlord’s permission, along with any room sizes read from it.</figcaption></figure>`
    : "";
  /* Photos, plans and tours stay with the landlord; these links open them there. */
  const see = [
    x.hasFloorplan ? { type: "Floor plan", url: x.url } : null,
    ...tours,
  ].filter(Boolean);
  const inside = see.length
    ? `<section class="dsec" data-flip="sec:inside"><h3>${tours.length ? "Look inside" : "Floor plan"}</h3>${plan}<div class="tour-row">${see.map((t) => `<a class="quiet-btn" href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.type)} ↗</a>`).join("")}</div></section>`
    : "";
  const openRec = (sf.openViolations || 0) + (sf.ladbsOpenCases || 0);
  const meta = [
    b.units ? plural(b.units, "unit") : "",
    b.yearBuilt ? "Built " + b.yearBuilt : "",
    exactPin ? "" : "Approx. location",
    sf.flag && !["clear", "unknown"].includes(sf.flag)
      ? openRec
        ? plural(openRec, "open city record")
        : "City records flagged"
      : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const list = (x.features || []).join(" · "),
    features = list.charAt(0).toUpperCase() + list.slice(1);
  const about = `<section class="dsec" data-flip="sec:about"><h3>${multi ? "About the building" : "About this place"}</h3>${x.photoCount || x.hasFloorplan ? `<div class="gap-text" title="Description left out: it is the landlord’s writing" aria-hidden="true"><i></i><i></i><i></i></div><p class="muted gap-note">Description left out: it is the landlord’s writing.</p>` : ""}${features ? `<p class="features">${esc(features)}</p>` : ""}${meta ? `<p class="building-meta">${meta}</p>` : ""}<a class="quiet-link" href="https://www.google.com/maps/dir/?api=1&origin=${x.lat},${x.lng}&destination=${place().lat},${place().lng}&travelmode=walking" target="_blank" rel="noopener">Walking directions ↗</a></section>`;
  const checked = (x.checkedAt || S.coverage?.generated || "").slice(0, 10);
  const fine = `<details class="fineprint" data-flip="sec:fine"><summary>Sources</summary><div class="fp">${fpRow("Price", pricingEvidence(x))}${fpRow("Occupancy", capacity)}${fpRow("Location", location)}${fpRow("City records", `<p>${cityRecText(sf)}</p>`)}<p class="fp-foot">${esc(x.operator || x.source)}${checked ? " · checked " + shortDate(checked) : ""}</p></div></details>`;
  const gr = groupForDetail(x);
  if (!gr) G.detail = null;
  const title = multi
    ? all.find((y) => y.propertyName)?.propertyName || b.names?.[0] || street(x.address)
    : x.propertyName || street(x.address);
  const html = `${gallery}
    <div class="dsec place"><h2 id="dTitle">${esc(title)}</h2><p class="muted place-sub">${multi || street(x.address).toLowerCase() === title.toLowerCase() ? "" : `<span title="${esc(x.address)}">${esc(street(x.address))}</span> · `}${walkTag(x)}</p>${gr ? `<div id="groupDetail" class="group-detail">${groupDetailHtml(gr.g, { x, list: [gr.g], loading: true })}</div>` : multi ? heroPrice : optionBody}</div>
    ${!gr && multi ? optsSec : ""}
    ${inside}${about}${fine}${foot}`;
  const body = $("#drawerBody"),
    focus = document.activeElement,
    refocus =
      same && body.contains(focus) && focus.closest("[data-open]")
        ? focus.closest(".seg,.var-chips")
          ? `.lay.sel :is(.seg,.var-chips) [data-open="${id}"]`
          : ".lay.sel .lay-head"
        : null;
  const before = same ? flipCapture(body) : null;
  if (same) patchBody(body, html);
  else {
    body.innerHTML = html;
    // Hopping between buildings with the drawer open: the new page settles in instead of snapping.
    if (wasOpen && body.animate && !reduceMotion())
      body.animate([{ opacity: 0 }, { opacity: 1 }], {
        duration: 240,
        easing: "cubic-bezier(.22,1,.36,1)",
      });
  }
  placeThumbs(body);
  placeLens(body);
  if (before) flipPlay(body, before);
  body.classList.remove("swapping");
  $("#drawer").hidden = false;
  if (!same) $("#drawer").scrollTop = 0;
  $("#sidebar").inert = true;
  highlightPin(x.buildingId, pan ? x : null);
  updateParcelStyles();
  if (!same) $("#drawerClose").focus({ preventScroll: true });
  else if (refocus) body.querySelector(refocus)?.focus({ preventScroll: true });
  if (gr) loadGroupDetail(gr, x);
}

async function openGhost(b) {
  S.selected = null;
  const ticket = (S.detailTicket = (S.detailTicket || 0) + 1);
  try {
    await ensureDetail(b);
  } catch (error) {
    if (isStale(error) && !b._retried) {
      try {
        await reloadStaleRecords();
      } catch {}
      const nb = S.bById.get(b.id);
      if (nb) {
        nb._retried = true;
        return openGhost(nb);
      }
    }
    $("#mapNotice").textContent =
      "Building details could not load. Try selecting the parcel again.";
    $("#mapNotice").hidden = false;
    return;
  }
  if (ticket !== S.detailTicket) return;
  const wasOpen = !$("#drawer").hidden,
    e = b.estimate,
    facts = [b.units ? plural(b.units, "unit") : "", b.yearBuilt ? "Built " + b.yearBuilt : ""]
      .filter(Boolean)
      .join(" · ");
  $("#drawerBody").innerHTML =
    `<div class="dsec place"><h2 id="dTitle">${esc(street(b.address))}</h2><p class="muted place-sub"><span title="No rental listing linked to this parcel">Not listed</span>${Number.isFinite(b.walkMin) ? " · " + walkTag(b) : ""}</p>${e?.mid ? `<p class="place-price"><span class="price est">~${fmt$(e.mid)}<small>/mo estimate</small></span></p>` : ""}${facts ? `<p class="building-meta">${facts}</p>` : ""}<a class="quiet-link" href="https://www.google.com/maps/search/?api=1&query=${b.lat},${b.lng}" target="_blank" rel="noopener">Open in Google Maps ↗</a></div>
    <details class="fineprint"><summary>Sources</summary><div class="fp">${fpRow("Price", pricingEvidence(b))}${fpRow("Location", `<p>Parcel ${esc(b.apn || b.id)}</p>`)}${fpRow("City records", `<p>${cityRecText(b.safety)}</p>`)}</div></details>`;
  if (wasOpen && $("#drawerBody").animate && !reduceMotion())
    $("#drawerBody").animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: 240,
      easing: "cubic-bezier(.22,1,.36,1)",
    });
  $("#drawer").hidden = false;
  $("#drawer").scrollTop = 0;
  $("#sidebar").inert = true;
  $("#drawerClose").focus({ preventScroll: true });
}

export {
  reduceMotion,
  springEase,
  spring,
  patchBody,
  flipCapture,
  flipPlay,
  lensRO,
  placeLens,
  openDetail,
  openGhost,
};
