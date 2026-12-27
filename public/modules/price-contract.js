// Pure price arithmetic: billing period and the people covered are always explicit.
export function quotedBasis(x) {
  return (
    x.priceFacts?.basis ||
    x.catalogRate?.basis ||
    x.publishedRate?.basis ||
    (x.catalogRate || x.publishedRate
      ? "person"
      : x.priceBasis || x.occupancy?.priceBasis || (x.isRoom ? "room" : "unit"))
  );
}

export function comparisonQuote(x, filters = {}) {
  if (x.priceBasisUnconfirmed || quotedBasis(x) === "unconfirmed")
    return { amount: null, reason: "Price basis needs confirmation" };
  const rate = x.catalogRate || x.publishedRate;
  const period = x.priceFacts?.period || rate?.billingPeriod || rate?.period || "month";
  const wanted = filters.records === "university" ? filters.period : "month";
  if (!wanted || period !== wanted)
    return { amount: null, reason: "Choose the same billing period for comparison" };
  const rent = rate?.amount ?? x.rent ?? x.estimate?.mid;
  if (rent == null) return { amount: null, reason: "Price not published" };
  const basis = quotedBasis(x),
    n = Number(filters.people) || null;
  if (basis === "family")
    return {
      amount: null,
      reason: "Family contract; confirm coverage before comparing per person",
    };
  if (filters.basis === "person") {
    if (basis === "bed" || basis === "person")
      return { amount: rent, label: `per person / ${period}` };
    if (basis === "unit")
      return n
        ? { amount: rent / n, label: `per person / ${period}, split ${n} ways`, assumption: true }
        : { amount: null, reason: "Choose a group size to compare per person" };
    const covered = x.sharingDetails?.peopleCoveredByQuotedPrice;
    const privateRoom = x.roomType === "private" || x.sharingDetails?.roomType === "private";
    if (covered || privateRoom)
      return { amount: rent / (covered || 1), label: `per person / ${period}` };
    return { amount: null, reason: "People covered by this room price are unknown" };
  }
  if (basis === "unit") return { amount: rent, label: `whole apartment / ${period}` };
  if (x.floorplanPricing && n)
    return {
      amount: rent * n,
      label: `${n} people / ${period}, published per-person plan`,
      assumption: true,
    };
  const sharedRoom =
    (x.sharingDetails?.roomType || x.occupancy?.roomType || x.roomType) === "shared";
  if (n === 2 && sharedRoom && (basis === "bed" || basis === "person"))
    return { amount: rent * 2, label: `2 people sharing / ${period}`, assumption: true };
  if (
    n === 1 &&
    (basis === "bed" || basis === "person" || x.sharingDetails?.peopleCoveredByQuotedPrice === 1)
  )
    return { amount: rent, label: `one person / ${period}` };
  return { amount: null, reason: "Individual room/bed price; use a room plan for a group total" };
}

/** A short tooltip, e.g. "Seen Nov 4" or "Estimate". Effective date only when one exists. */
export function priceAge(x) {
  const estimated = x.rent == null && !x.catalogRate && !x.publishedRate && !!x.estimate;
  if (estimated) return "Estimate";
  const observed = x.priceFacts?.observedAt || x.checkedAt || x.observedOn || x.sourceFetchedAt;
  const date = observed ? new Date(observed) : null;
  const effective = x.priceFacts?.effectiveDate || x.effectiveDate;
  const seen =
    date && Number.isFinite(date.getTime())
      ? "Seen " + date.toLocaleDateString([], { month: "short", day: "numeric" })
      : "";
  return [seen, effective ? "from " + effective : ""].filter(Boolean).join(" · ");
}
