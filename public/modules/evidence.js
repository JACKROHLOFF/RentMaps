import { priceAge } from "./price-contract.js";
import { esc, fmt$ } from "./core.js";
import { occ } from "./pricing.js";

/* Sources, quietly: each source is one fact and one link. Comparables fold away. */
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const srcLink = (u, t) =>
  u ? ` <a href="${esc(u)}" target="_blank" rel="noopener">${t} ↗</a>` : "";
const fpRow = (k, v) =>
  `<div class="fp-row"><span class="fp-k">${k}</span><div class="fp-v">${v}</div></div>`;
const shortDate = (d) => {
  const t = new Date(d + "T12:00");
  return isNaN(t)
    ? esc(d)
    : t.toLocaleDateString(
        [],
        t.getFullYear() === new Date().getFullYear()
          ? { month: "short", day: "numeric" }
          : { month: "short", day: "numeric", year: "numeric" },
      );
};
function cityRecText(sf) {
  if (!sf?.flag || sf.flag === "unknown") return "No parcel match";
  if (sf.flag === "clear") return "No open cases";
  return (
    [
      sf.openViolations ? plural(sf.openViolations, "LAHD violation") : "",
      sf.ladbsOpenCases ? plural(sf.ladbsOpenCases, "open LADBS case") : "",
    ]
      .filter(Boolean)
      .join(" · ") || esc(sf.flag.replace(/-/g, " "))
  );
}
function pricingEvidence(x) {
  let html = "";
  const range = (a, b) => fmt$(a) + (b != null && b !== a ? "–" + fmt$(b).slice(1) : "");
  if (x.publishedRate) {
    const p = x.publishedRate,
      note = [
        p.baseAmount && p.baseAmount !== p.amount ? "Base rent " + fmt$(p.baseAmount) : "",
        p.note ? esc(p.note) : "",
      ]
        .filter(Boolean)
        .join(" · ");
    html += `<p>${fmt$(p.amount)} <small>/person · ${p.billingPeriod === "month" ? "monthly installment" : esc(p.period)}</small>${srcLink(p.sourceUrl, "Rates")}</p>${note ? `<p class="muted">${note}</p>` : ""}`;
  }
  if (x.catalogRate) {
    const p = x.catalogRate;
    html += `<p>${fmt$(p.amount)} <small>/${p.basis === "family" ? "family contract" : "person"} · ${esc(p.period)}</small>${srcLink(p.sourceUrl, "USC " + esc(p.academicYear || "") + " rates")}</p>`;
  } else if (x.rent != null) {
    const b = occ(x).priceBasis;
    html += `<p>${fmt$(x.rent)} <small>/mo${b && b !== "unit" ? " · per " + esc(b) : ""}</small>${srcLink(x.url, "Listing")}</p>`;
  }
  const refs = x.priceReferences || [];
  if (refs.length)
    html += `<ul class="fp-list">${refs.map((v) => `<li title="${esc(v.kind)}">${range(v.amount, v.high)} <small>/${v.period === "month" ? "mo" : esc(v.period)}${v.basis && v.basis !== "unit" ? " · " + esc(v.basis) : ""}</small>${srcLink(v.sourceUrl, esc(v.sourceName))}<br><small>${esc(priceAge(v))}</small></li>`).join("")}</ul>`;
  if (x.estimate) {
    const e = x.estimate;
    const more = e.sources?.length
      ? '<ul class="fp-list">' +
        e.sources.map((r) => `<li>${fmt$(r.amount)}${srcLink(r.url, esc(r.source))}</li>`).join("") +
        "</ul>"
      : "";
    html += `<p title="${esc(e.method || "Estimate")}">~${fmt$(e.mid)} <small>/mo estimate</small> <span class="muted">${range(e.low, e.high)}</span></p>${more ? `<details class="fp-more"><summary>${plural(e.sources.length, "comparable")}</summary>${more}</details>` : ""}`;
  }
  return (
    (html || '<p class="muted">Not published</p>') + `<p class="muted">${esc(priceAge(x))}</p>`
  );
}
export { plural, srcLink, fpRow, shortDate, cityRecText, pricingEvidence };
