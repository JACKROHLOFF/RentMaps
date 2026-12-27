import { G, bindPlan } from "./room-plan.js";
import {
  $,
  $$,
  S,
  applyDest,
  esc,
  placeThumbs,
  pplTxt,
  reduceMotion,
  rollNumber,
  shareEach,
  store,
} from "./core.js";
import { applyParsed, parseQuery } from "./query.js";
import { run, syncBudget, unchip } from "./filters.js";
import {
  fitPatrolMap,
  highlightPin,
  loadMap,
  openMapCluster,
  renderLocalPreview,
  renderMap,
  updateParcelStyles,
} from "./map.js";
import { loadRecords } from "./data.js";
import { renderList } from "./list.js";
import { openDetail } from "./drawer.js";
import { openCompare } from "./compare.js";
import { has, perPerson } from "./pricing.js";
import { doRefresh } from "./refresh.js";

/* ---------------- wiring ---------------- */
/** The options-menu switch flips every price between rent and all-in; numbers roll from where they were. */
function toggleAllIn() {
  const before = new Map($$(".amt[data-k]").map((el) => [el.dataset.k, +(el._n ?? (S.allIn ? el.dataset.a : el.dataset.r))]));
  S.allIn = !S.allIn;
  store.set("allIn", S.allIn);
  document.documentElement.classList.toggle("allin", S.allIn);
  run();
  for (const el of $$(".amt[data-k]")) {
    const to = Math.round(+(S.allIn ? el.dataset.a : el.dataset.r)),
      pre = S.allIn ? el.dataset.preA : el.dataset.preR;
    const from = before.get(el.dataset.k);
    el._n = from == null ? null : Math.round(from);
    rollNumber(el, to, (s) => pre + s);
  }
  $$("[data-allin]").forEach((b) => {
    b.setAttribute("aria-pressed", S.allIn);
    b.classList.remove("pulse");
    void b.offsetWidth;
    b.classList.add("pulse");
  });
}
function bind() {
  bindPlan();
  document.documentElement.classList.toggle("allin", S.allIn);
  $$("[data-allin]").forEach((b) => b.setAttribute("aria-pressed", S.allIn));
  document.addEventListener(
    "click",
    (e) => {
      if (!e.target.closest("[data-allin]")) return;
      e.preventDefault();
      e.stopPropagation();
      toggleAllIn();
    },
    true,
  );
  const filterPopover = $("#filterPopover");
  filterPopover.addEventListener("beforetoggle", (e) => {
    if (e.newState !== "open") return;
    $$(".utilities[open],.map-controls[open]").forEach((d) => (d.open = false));
    const side = $("#sidebar").getBoundingClientRect();
    if (innerWidth > 860) {
      filterPopover.style.left = Math.min(side.right + 12, innerWidth - 372) + "px";
      filterPopover.style.top = side.top + "px";
    } else {
      filterPopover.style.removeProperty("left");
      filterPopover.style.removeProperty("top");
    }
  });
  window.addEventListener("resize", () => {
    if (filterPopover.matches(":popover-open")) filterPopover.hidePopover();
  });
  $("#q").addEventListener("input", (e) => (e.target.title = e.target.value));
  $("#searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("#q").value.trim();
    resetFilters(false);
    if (q) applyParsed(parseQuery(q));
    else {
      S.textTerms = [];
      S.houseOnly = false;
    }
    run();
  });
  $("#fDest").value = S.dest;
  $("#fDest").addEventListener("change", (e) => {
    applyDest(e.target.value);
    S.markerSignature = null;
  });
  $$(".filters select, .filters input, #fSort").forEach((el) => el.addEventListener("change", run));
  $("#cBoundary").addEventListener("change", updateParcelStyles);
  $("#cParcels").addEventListener("change", updateParcelStyles);
  $("#cGhost").addEventListener("change", () => {
    S.F.ghost = $("#cGhost").checked;
    S.markerSignature = null;
    renderMap();
  });
  $("#fMax").addEventListener("input", debounce(run, 250));
  $("#resetBtn").addEventListener("click", () => {
    $("#q").value = "";
    resetFilters(true);
    G.active = true;
    G.layout = null;
    run();
  });
  // Filter controls: pills, people stepper, budget slider and unit tag write into the native inputs.
  const fire = (el, type = "change") => el.dispatchEvent(new Event(type, { bubbles: true }));
  $("#filterPopover").addEventListener("click", (e) => {
    const pill = e.target.closest("[data-pill]");
    if (pill) {
      const sel = $("#" + pill.closest("[data-pills]").dataset.pills);
      if (sel.value !== pill.dataset.pill) {
        sel.value = pill.dataset.pill;
        fire(sel);
      }
      return;
    }
    const st = e.target.closest("[data-people-step]");
    if (st) {
      const sel = $("#fPeople"),
        n = Math.max(0, Math.min(12, (+sel.value || 0) + +st.dataset.peopleStep));
      sel.value = n ? String(n) : "";
      fire(sel);
      return;
    }
    if (e.target.closest("#basisToggle")) {
      const b = $("#fBasis");
      b.value = b.value === "total" ? "person" : "total";
      fire(b);
      return;
    }
    const more = e.target.closest("#moreChips");
    if (more) {
      $("#mustHaves").classList.add("all");
      more.hidden = true;
      $("#mustHaves label.extra input")?.focus();
    }
  });
  $("#filterPopover").addEventListener("keydown", (e) => {
    const pill = e.target.closest("[data-pill]");
    if (
      !pill ||
      !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)
    )
      return;
    e.preventDefault();
    const all = [...pill.parentNode.querySelectorAll("[data-pill]")],
      i = all.indexOf(pill);
    const j =
      e.key === "Home"
        ? 0
        : e.key === "End"
          ? all.length - 1
          : Math.max(0, Math.min(all.length - 1, i + (/Right|Down/.test(e.key) ? 1 : -1)));
    all[j].click();
    all[j].focus();
  });
  for (const id of ["#filterPopover", "#planPopover"])
    $(id).addEventListener("toggle", (e) => {
      if (e.newState === "open") placeThumbs(e.target);
    });
  window.addEventListener(
    "resize",
    debounce(() => placeThumbs(), 120),
  );
  $("#fMaxRange").addEventListener("input", (e) => {
    const r = e.target,
      v = +r.value;
    $("#fMax").value = v >= +r.max ? "" : String(v);
    fire($("#fMax"), "input");
  });
  $("#fMax").addEventListener("input", () => syncBudget());
  $("#cFav").addEventListener("change", run);
  $("#chips").addEventListener("click", (e) => {
    const b = e.target.closest("[data-unchip]");
    if (!b) return;
    const chips = [...$$("#chips [data-unchip]")],
      i = chips.indexOf(b);
    unchip(b.dataset.unchip);
    const left = $$("#chips [data-unchip]");
    (left[Math.min(i, left.length - 1)] || $("#filterBtn")).focus({ preventScroll: true });
  });
  $("#results").addEventListener("click", (e) => {
    if (e.target.closest("[data-retry-records]")) {
      loadRecords();
      return;
    }
    const un = e.target.closest("[data-unchip]");
    if (un) {
      unchip(un.dataset.unchip);
      return;
    }
    if (e.target.closest("[data-more]")) {
      const top = $("#results").scrollTop;
      S.listLimit = (S.listLimit || 40) + 40;
      renderList();
      $("#results").scrollTop = top;
      return;
    }
    const fav = e.target.closest("[data-fav]");
    if (fav) {
      toggleFav(fav.dataset.fav);
      return;
    }
    if (e.target.closest("[data-cmp]")) return;
    const card = e.target.closest(".card");
    if (card) openDetail(card.dataset.id);
  });
  function compareChanged(e) {
    const c = e.target.closest("[data-cmp]");
    if (!c) return;
    if (c.checked) {
      if (S.compare.size >= 4) {
        c.checked = false;
        alert("Compare up to 4 at a time.");
        return;
      }
      S.compare.add(c.dataset.cmp);
    } else S.compare.delete(c.dataset.cmp);
    $("#compareCount").textContent = S.compare.size;
    $("#compareBtn").disabled = !S.compare.size;
    $("#compareBtn").hidden = !S.compare.size;
  }
  $("#results").addEventListener("change", compareChanged);
  $("#drawer").addEventListener("change", compareChanged);
  $("#compareBtn").addEventListener("click", openCompare);
  function closeDetail() {
    S.detailTicket = (S.detailTicket || 0) + 1;
    G.detail = null;
    $$(".card.active").forEach((el) => el.classList.remove("active"));
    $("#drawer").hidden = true;
    $("#sidebar").inert = false;
    const id = S.selected;
    S.selected = null;
    highlightPin(null);
    ($(`[data-open="${id}"]`) || $("#q")).focus({ preventScroll: true });
  }
  $("#drawerClose").addEventListener("click", closeDetail);
  $("#drawer").addEventListener("click", (e) => {
    const retry = e.target.closest("[data-retry-detail]");
    if (retry) {
      openDetail(retry.dataset.retryDetail);
      return;
    }
    const st = e.target.closest("[data-share-step]");
    if (st) {
      const box = st.closest("[data-share]"),
        y = S.byId.get(box.dataset.share),
        lo = +box.dataset.lo,
        hi = +box.dataset.hi,
        n = Math.max(lo, Math.min(hi, +box.dataset.n + +st.dataset.shareStep));
      box.dataset.n = n;
      S.shareN = n;
      box.querySelector("output").textContent = pplTxt(n);
      box.querySelector('[data-share-step="-1"]').disabled = n <= lo;
      box.querySelector('[data-share-step="1"]').disabled = n >= hi;
      const out = box.querySelector(".share-out"),
        b = out.querySelector("b");
      if (b && n > 1) {
        b._n ??= +b.textContent.replace(/\D/g, "");
        rollNumber(b, Math.round(perPerson(y, n).v), (v) => "$" + v);
      } else out.innerHTML = shareEach(y, n);
      return;
    }
    const f = e.target.closest("[data-fav]");
    if (f) {
      toggleFav(f.dataset.fav);
      return;
    }
    const o = e.target.closest("[data-open]");
    if (o) openDetail(o.dataset.open);
  });
  $("#modalClose").addEventListener("click", () => ($("#modal").hidden = true));
  $("#modal").addEventListener("click", (e) => {
    const item = e.target.closest("[data-cluster-open],[data-cmp-open]");
    if (item) {
      $("#modal").hidden = true;
      openDetail(item.dataset.clusterOpen || item.dataset.cmpOpen);
      return;
    }
    if (e.target.id === "modal") $("#modal").hidden = true;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (filterPopover.matches(":popover-open") || $("#planPopover").matches(":popover-open"))
        return;
      if (!$("#modal").hidden) $("#modal").hidden = true;
      else if (!$("#drawer").hidden) closeDetail();
    }
  });
  $("#refreshBtn").addEventListener("click", doRefresh);
  $("#cSolid").checked = store.get("reduceTransparency", false);
  document.documentElement.classList.toggle("solid-material", $("#cSolid").checked);
  $("#cSolid").addEventListener("change", () => {
    const solid = $("#cSolid").checked;
    document.documentElement.classList.toggle("solid-material", solid);
    store.set("reduceTransparency", solid);
  });
  document.addEventListener("click", (e) => {
    $$(".utilities[open],.map-controls[open]").forEach((d) => {
      if (!d.contains(e.target)) d.open = false;
    });
  });
  $("#refreshClose").addEventListener("click", () => ($("#refreshPanel").hidden = true));
  $("#fRecords").addEventListener("change", () => {
    const uni = $("#fRecords").value === "university";
    $("#fMax").disabled = uni;
    if (uni) $("#fMax").value = "";
    run();
  });
  // Mode segmented control drives the existing records select.
  $$("[data-records]").forEach((b) =>
    b.addEventListener("click", () => {
      $("#cListing").checked = false;
      $("#fRecords").value = b.dataset.records;
      $("#fRecords").dispatchEvent(new Event("change", { bubbles: true }));
    }),
  );
  // Hovering a result lifts its map pin.
  let hoverPin = null;
  $("#results").addEventListener("pointerover", (e) => {
    const pin = S.annotations?.get?.(e.target.closest(".card")?.dataset.bid)?._pin || null;
    if (pin === hoverPin) return;
    hoverPin?.classList.remove("hover");
    hoverPin = pin;
    pin?.classList.add("hover");
  });
  $("#results").addEventListener("pointerleave", () => {
    hoverPin?.classList.remove("hover");
    hoverPin = null;
  });
  // Bottom sheet: tap toggles; drag follows one finger (rubber-banding past its limits), then a
  // damped spring carries the release velocity into the chosen snap point.
  const sheet = $("#sidebar"),
    handle = $("#sheetHandle");
  let drag = null,
    suppressClick = false,
    springRaf = 0;
  const MIN_H = 120,
    maxH = () => sheet.parentElement.clientHeight - 24,
    rub = (x, d = 60) => (1 - 1 / ((x * 0.55) / d + 1)) * d,
    band = (h, lo, hi) => (h > hi ? hi + rub(h - hi) : h < lo ? lo - rub(lo - h) : h);
  const setAria = (expanded) => {
    handle.setAttribute("aria-expanded", expanded);
    handle.setAttribute("aria-label", expanded ? "Collapse listings" : "Expand listings");
  };
  const stopSpring = () => {
    cancelAnimationFrame(springRaf);
    springRaf = 0;
    sheet.classList.remove("springing");
  };
  const setSheet = (expanded) => {
    void sheet.offsetHeight; // commit the current height so the CSS spring starts from it
    stopSpring();
    sheet.classList.toggle("expanded", expanded);
    sheet.style.height = "";
    setAria(expanded);
  };
  // v: release speed in px/s, positive = growing. Height transitions stay off until it rests.
  const springSheet = (expanded, v) => {
    stopSpring();
    sheet.classList.add("springing");
    sheet.classList.remove("dragging");
    const from = sheet.offsetHeight;
    sheet.classList.toggle("expanded", expanded);
    setAria(expanded);
    sheet.style.height = "";
    const to = sheet.offsetHeight; // snap point, measured before any paint
    sheet.style.height = from + "px";
    const rest = () => {
      springRaf = 0;
      sheet.style.height = to + "px";
      void sheet.offsetHeight; // hand over at the snap point, so re-enabled transitions have nothing to do
      sheet.classList.remove("springing");
      sheet.style.height = "";
    };
    if (reduceMotion()) return rest();
    const K = 380,
      C = 2 * 0.82 * Math.sqrt(K),
      hi = maxH();
    let x = from,
      vel = Math.max(-3000, Math.min(3000, v)),
      last = performance.now();
    const step = (t) => {
      const dt = Math.min(1 / 30, Math.max(0, (t - last) / 1000));
      last = t;
      for (let i = 0; i < 4; i++) {
        vel += (-K * (x - to) - C * vel) * (dt / 4);
        x += vel * (dt / 4);
      }
      if (Math.abs(x - to) < 0.5 && Math.abs(vel) < 20) return rest();
      sheet.style.height = band(x, MIN_H, hi) + "px";
      springRaf = requestAnimationFrame(step);
    };
    springRaf = requestAnimationFrame(step);
  };
  handle.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.button > 0 || !matchMedia("(max-width:860px)").matches) return;
    if (drag) {
      if (handle.hasPointerCapture(drag.id)) return; // a live gesture keeps the sheet
      const stale = drag; // its end event never came: settle it, then take the new pointer
      drag = null;
      if (stale.moved) springSheet(sheet.classList.contains("expanded"), 0);
    }
    drag = { id: e.pointerId, t0: e.timeStamp, y: e.clientY, h: 0, moved: false, trail: [] };
    handle.setPointerCapture(e.pointerId);
  });
  handle.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dy = e.clientY - drag.y;
    if (!drag.moved && Math.abs(dy) < 5) return;
    if (!drag.moved) {
      drag.moved = true;
      sheet.classList.add("dragging");
      stopSpring(); // catching the sheet mid-flight continues from where it is
      drag.h = sheet.offsetHeight;
    }
    drag.raw = Math.max(MIN_H, Math.min(maxH(), drag.h - dy));
    sheet.style.height = band(drag.h - dy, MIN_H, maxH()) + "px";
    // Velocity over the last ~100 ms, not the last (noisy) segment.
    drag.trail.push({ y: e.clientY, t: e.timeStamp });
    while (drag.trail.length > 2 && e.timeStamp - drag.trail[0].t > 100) drag.trail.shift();
  });
  const endDrag = (e) => {
    // Ignore other pointers, and a previous gesture's late lostpointercapture (mice reuse ids).
    if (!drag || e.pointerId !== drag.id || e.timeStamp < drag.t0) return;
    const d = drag;
    drag = null;
    if (!d.moved) return;
    suppressClick = e.type === "pointerup";
    const win = d.trail.filter((p) => e.timeStamp - p.t <= 100),
      a = win[0],
      z = win[win.length - 1],
      v = win.length > 1 && z.t > a.t ? (z.y - a.y) / (z.t - a.t) : 0, // px/ms, + = finger down
      H = sheet.parentElement.clientHeight,
      projected = (d.raw ?? sheet.offsetHeight) - v * 220;
    springSheet(projected > (H * 0.61 + H - 24) / 2, -v * 1000);
  };
  handle.addEventListener("pointerup", endDrag);
  handle.addEventListener("pointercancel", endDrag);
  handle.addEventListener("lostpointercapture", endDrag);
  handle.addEventListener("click", () => {
    if (suppressClick) {
      suppressClick = false;
      return;
    }
    setSheet(!sheet.classList.contains("expanded"));
  });
  $("#loadMapBtn").addEventListener("click", loadMap);
  $("#mapPreview").addEventListener("click", (event) => {
    const el = event.target.closest("[data-preview-cell]");
    if (!el) return;
    const cell = S.previewCells[+el.dataset.previewCell];
    if (cell.members.length > 1) openMapCluster(cell.members);
    else openDetail(cell.members[0].group[0].x.id, false);
  });
  $("#mapPreview").addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      const el = event.target.closest("[data-preview-cell]");
      if (el) {
        event.preventDefault();
        el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      }
    }
  });
  document.addEventListener(
    "error",
    (event) => {
      const img = event.target;
      if (img.tagName === "IMG" && img.classList.contains("thumb")) {
        const placeholder = document.createElement("div");
        placeholder.className = "thumb ph";
        placeholder.textContent = "Photo unavailable";
        img.replaceWith(placeholder);
      }
    },
    true,
  );
  window.addEventListener(
    "resize",
    debounce(() => {
      if (!S.map) {
        renderLocalPreview();
        return;
      }
      const mobile = innerWidth <= 860;
      if (mobile !== S.mapMobile) {
        S.mapMobile = mobile;
        const selected = S.byId.get(S.selected);
        if (selected) highlightPin(selected.buildingId, selected);
        else fitPatrolMap();
      }
    }, 100),
  );
}
function resetFilters(all) {
  const mode = $("#fRecords").value;
  $("#fMax").disabled = false;
  $("#fSort").selectedIndex = 0;
  $$(".filters select").forEach((s) => (s.selectedIndex = 0));
  $("#fDest").value = S.dest;
  $("#fMax").value = "";
  $("#fMoveBy").value = "";
  $$(".check-grid input").forEach((c) => (c.checked = false));
  if (all) $("#cGhost").checked = false;
  if (!all) $("#fRecords").value = mode;
  $("#fMax").disabled = !all && mode === "university";
  S.textTerms = [];
  S.houseOnly = false;
  $("#cFav").checked = false;
}
function toggleFav(id) {
  S.favs.has(id) ? S.favs.delete(id) : S.favs.add(id);
  store.set("favs", [...S.favs]);
  const on = S.favs.has(id);
  $$(`.fav[data-fav="${id}"]`).forEach((b) => {
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on);
    b.title = on ? "Saved" : "Save";
  });
  if ($("#cFav").checked) run();
}
function debounce(fn, ms) {
  let t;
  return (...a) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}
export { bind, resetFilters, toggleFav, debounce };
