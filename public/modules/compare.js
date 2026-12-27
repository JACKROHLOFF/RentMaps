import { G, groupForDetail, groupOn } from "./room-plan.js";
import { comparisonQuote, priceAge, quotedBasis } from "./price-contract.js";
import { $, S, esc, pplTxt, street, walkTag } from "./core.js";
import { amen, has, occ } from "./pricing.js";
import { cityRecText } from "./evidence.js";
import { availShort, priceLine, thumbGap } from "./list.js";

/* ---------------- compare ---------------- */
/* Compare: each place is a column headed by its photo and name; rows are what people decide on.
   An open dashed column invites another place. Evidence and method details stay in each drawer's Sources. */
function openCompare() {
  const xs = [...S.compare].map((id) => S.byId.get(id)).filter(Boolean);
  if (!xs.length) return;
  const F = S.F,
    slot = xs.length < 4;
  const none = '<span class="muted" title="Not listed">—</span>';
  const layout = (x) =>
    [
      x.beds === 0 ? "Studio" : x.beds != null ? x.beds + " bd" : "",
      x.baths ? +x.baths + " ba" : "",
      x.sqft ? x.sqft.toLocaleString() + " ft²" : "",
    ]
      .filter(Boolean)
      .join(" · ") || none;
  const fits = (x) => {
    const o = occ(x);
    return x.isRoom
      ? (x.sharingDetails?.roomType || o.roomType) === "shared"
        ? "Shared room"
        : (x.sharingDetails?.roomType || x.roomType) === "private"
          ? "Private room"
          : "Room sharing unknown"
      : x.catalogRate
        ? esc(String(x.unitSpecs || "").split(" · ")[0]) || none
        : o.real?.max
          ? pplTxt(o.real.max).replace(/^/, o.confidence === "stated" ? "" : "~")
          : none;
  };
  const has = (x) => {
    const a = amen(x),
      l = [
        a.furnished && "Furnished",
        a.laundry && "In-unit laundry",
        a.parking && "Parking",
        a.utilities && "Utilities",
      ].filter(Boolean);
    return l.length ? l.map((t) => `<span class="cmp-chip">${t}</span>`).join("") : none;
  };
  const city = (x) => {
    const f = x._b?.safety;
    return !f?.flag || f.flag === "unknown" ? none : cityRecText(f);
  };
  const row = (label, fn) =>
    `<tr><th scope="row">${label}</th>${xs.map((x) => `<td>${fn(x)}</td>`).join("")}${slot ? '<td class="cmp-slot-cell"></td>' : ""}</tr>`;
  $("#modalBody").innerHTML =
    `<h2 class="modal-title">Compare</h2><div class="cmp-wrap"><table class="cmpt"><thead><tr><th scope="col"><span class="sr-only">Place</span></th>${xs.map((x) => `<th scope="col"><button type="button" class="cmp-head" data-cmp-open="${x.id}">${thumbGap}<b>${esc(x.propertyName || street(x.address))}</b></button></th>`).join("")}${slot ? `<th scope="col" class="cmp-slot" title="Tap ⇄ on another place to add it"><span aria-hidden="true">+</span><span class="sr-only">Add another place from its details</span></th>` : ""}</tr></thead><tbody>
    ${row("Compared price", (x) => {
      const g = groupOn() ? groupForDetail(x)?.g : null;
      if (g?.rent)
        return g.members
          .map((m, i) =>
            esc(
              (G.members[i]?.name || "Person " + (i + 1)) +
                ": " +
                (m.rentLowCents / 100).toLocaleString("en-US", {
                  style: "currency",
                  currency: "USD",
                }) +
                (m.rentHighCents !== m.rentLowCents
                  ? "–" +
                    (m.rentHighCents / 100).toLocaleString("en-US", {
                      style: "currency",
                      currency: "USD",
                    })
                  : "") +
                " / " +
                g.period,
            ),
          )
          .join("<br>");
      const q = comparisonQuote(x, F);
      return q.amount == null
        ? esc(q.reason)
        : esc(
            q.amount.toLocaleString("en-US", {
              style: "currency",
              currency: "USD",
              maximumFractionDigits: 0,
            }) +
              " · " +
              q.label,
          );
    })}
    ${row("Advertised / estimated", (x) => priceLine(x, F))}
    ${row("Price age", (x) => esc(priceAge(x)))}
    ${row("Quoted basis", (x) => esc(quotedBasis(x)))}
    ${row("Layout", layout)}
    ${row("Fits", fits)}
    ${row("Available", (x) => availShort(x) || none)}
    ${row("Walk", (x) => walkTag(x))}
    ${row("Has", has)}
    ${xs.some((x) => x.tours?.length) ? row("Tour", (x) => (x.tours || []).map((t) => `<a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.type || "Tour")} ↗</a>`).join("<br>") || none) : ""}
    ${row("City records", city)}
    ${row("", (x) => `<a class="btn small" href="${esc(x.url)}" target="_blank" rel="noopener">Listing ↗</a>`)}
  </tbody></table></div>`;
  $("#modal").hidden = false;
}

export { openCompare };
