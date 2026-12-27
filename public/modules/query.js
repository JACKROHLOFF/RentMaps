import { $, PLACE_ALIASES, S, applyDest, place } from "./core.js";
import { has } from "./pricing.js";
import { G, applyPlanHint, groupSize, planSummary } from "./room-plan.js";

/* ---------------- natural-language query parser ---------------- */
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const WORDNUM = {
  one: 1,
  two: 2,
  three: 3,
  four: 4,
  five: 5,
  six: 6,
  seven: 7,
  eight: 8,
  nine: 9,
  ten: 10,
};
function parseQuery(q) {
  let s = " " + q.toLowerCase().replace(/,/g, "") + " ";
  for (const [w, n] of Object.entries(WORDNUM))
    s = s.replace(new RegExp(`\\b${w}\\b`, "g"), String(n));
  const f = {};
  const take = (re, fn) => {
    s = s.replace(re, (...m) => {
      fn(m);
      return " ";
    });
  };
  take(/\bstudios?\b/, () => (f.beds = 0));
  // "2b2b", "2 bed 2 bath", "2bd/2ba", "2x2"
  take(/\b(\d)\s*(?:b|bd|br|bed)\s*\/?\s*(\d(?:\.5)?)\s*(?:b|ba|bth|bath)s?\b/, (m) => {
    f.beds = +m[1];
    f.baths = +m[2];
  });
  take(/\b(\d)\s*x\s*(\d)\b/, (m) => {
    f.beds = +m[1];
    f.baths = +m[2];
  });
  take(/\b(\d(?:\.5)?)\s*(?:-|\s)?(?:bath(?:room)?s?|ba)\b/, (m) => (f.baths = +m[1]));
  take(/\b(\d+)\s*(?:-|\s)?(?:bed(?:room)?s?|br|bd|bdrm)\b/, (m) => (f.beds = +m[1]));
  // Room-plan hints: "2 person/3 person", "I want my own room", "everyone gets their own room", "2 share".
  const plan = {};
  take(
    /\b(\d)\s*(?:person|people|ppl)?\s*(?:\/|\+)\s*(\d)\s*(?:person|people|ppl|split)\b/,
    (m) => (plan.layout = [+m[1], +m[2]]),
  );
  take(
    /\b(?:i|me)\s+(?:want|need|get|would like)s?\s+(?:my|a|an)?\s*(?:own|private|single)\s+(?:bed)?room\b|\b(?:own|private) (?:bed)?room for me\b/,
    () => (plan.me = true),
  );
  take(
    /\b(?:everyone|everybody|each(?: of us)?|all(?: of us)?)\s+(?:gets?|wants?|needs?|has|have|with)?\s*(?:their|a|an|our)?\s*own\s+(?:bed)?rooms?\b|\b(?:separate|individual|own) (?:bed)?rooms\b/,
    () => (plan.allOwn = true),
  );
  take(
    /\b(\d+)\s+(?:of us\s+)?(?:wants?|needs?|gets?)\s+(?:(?:their|a|an|his|her)\s+)?(?:own|private)\s+(?:bed)?rooms?\b|\b(\d+)\s+(?:of us\s+)?(?:wants?|needs?)\s+to be alone\b/,
    (m) => (plan.own = +(m[1] || m[2])),
  );
  take(
    /\b(?:for|fits?|fit|holds?|sleeps?|group of|with)\s*(\d+)\s*(?:people|persons|ppl|students|roommates|friends|of us)?\b/,
    (m) => (f.people = +m[1]),
  );
  take(
    /\b(\d+)\s*(?:people|persons|ppl|roommates|friends|of us|students)\b/,
    (m) => (f.people = +m[1]),
  );
  take(
    /\b(\d+)\s+(?:of us\s+|people\s+)?(?:can\s+|will\s+|would\s+|could\s+)?(?:share|sharing)\b/,
    (m) => (plan.share = +m[1]),
  );
  if (plan.layout && !f.people) f.people = plan.layout[0] + plan.layout[1];
  // Words need a word boundary; a symbol can follow a space. "Under 10 min" is a walk, not a budget.
  take(
    /(?:\b(?:under|below|less than|max|up to|budget)|<=?|≤)\s*\$?\s*(\d+(?:\.\d+)?)\s*(k)?\b(?!\s*-?\s*min)/,
    (m) => (f.max = Math.round(+m[1] * (m[2] ? 1000 : 1))),
  );
  take(
    /\$\s*(\d+(?:\.\d+)?)\s*(k)?\b/,
    (m) => (f.max = f.max || Math.round(+m[1] * (m[2] ? 1000 : 1))),
  );
  take(
    /\b(?:per|a|\/)\s*(?:person|head|bed|student)\b|\bpp\b|\beach\b/,
    () => (f.basis = "person"),
  );
  take(/\b(?:total|whole unit|entire unit|per unit|for the unit)\b/, () => (f.basis = "total"));
  take(/\bshared rooms?\b|\bdouble rooms?\b|\bshare a room\b/, () => (f.type = "shared"));
  take(
    /\b(?:private|single) rooms?\b|\bby the room\b|\brooms?\b/,
    () => (f.type = f.type || "private"),
  );
  take(/\bwhole (?:unit|apartment|house)\b|\bentire\b/, () => (f.type = "unit"));
  for (const [re, key] of PLACE_ALIASES) take(re, () => (f.dest = f.dest || key));
  take(
    /\b(?:within|under|<)?\s*(\d+)\s*(?:-|\s)?min(?:ute)?s?(?:\s*walk)?\b/,
    (m) => (f.walk = +m[1]),
  );
  take(/\bwalk(?:ing distance|able)?\b/, () => (f.walk = f.walk || 15));
  take(/\b(?:fall|autumn)\s*(20\d\d)\b/, (m) => (f.moveBy = `${m[1]}-08-31`));
  take(/\b(?:spring)\s*(20\d\d)\b/, (m) => (f.moveBy = `${m[1]}-01-31`));
  take(/\b(?:summer)\s*(20\d\d)\b/, (m) => (f.moveBy = `${m[1]}-06-30`));
  // Whole month names or abbreviations only: "Marks Tower" is a property, not March.
  take(
    /\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?(?:\s*(\d{1,2})\b)?(?:\s*(20\d\d)\b)?/,
    (m) => {
      const mo = MONTHS.indexOf(m[1].slice(0, 3)) + 1,
        now = new Date();
      let y = m[3] ? +m[3] : now.getFullYear() + (mo < now.getMonth() + 1 ? 1 : 0);
      const d = m[2] ? +m[2] : new Date(y, mo, 0).getDate();
      f.moveBy = `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    },
  );
  take(
    /\b(?:now|asap|immediate(?:ly)?|move in now|available now)\b/,
    () => (f.moveBy = new Date().toISOString().slice(0, 10)),
  );
  take(/\bfurnished\b/, () => (f.furnished = true));
  take(/\bparking|garage\b/, () => (f.parking = true));
  take(/\b(?:in[- ]unit )?(?:laundry|washer|w\/d)\b/, () => (f.laundry = true));
  take(/\bpets?|dogs?|cats?|pet[- ]friendly\b/, () => (f.pets = true));
  take(/\butilities(?: included)?\b/, () => (f.utilities = true));
  take(/\b(?:virtual |3d |video )?tours?\b|\b3d\b|\bmatterport\b/, () => (f.tour = true));
  take(/\bfloor ?plans?\b/, () => (f.floorplan = true));
  take(/\b(?:hidden capacity|holds more|fits more)\b/, () => (f.hidden = true));
  take(/\b(?:cheapest|lowest price|cheap)\b/, () => (f.sort = "pp"));
  take(/\b(?:closest|nearest)\b/, () => (f.sort = "walk"));
  take(/\b(?:houses?|homes?)\b/, () => (f.house = true));
  // For a group, "shared room" / "private room" describe who sleeps where, not a lease type.
  if (f.people >= 2 && (f.type === "shared" || f.type === "private")) {
    if (f.type === "shared") plan.share = plan.share || f.people;
    else if (/\b(?:private|single|own)\s+(?:bed)?room\b/.test(q.toLowerCase())) plan.me = true;
    delete f.type;
  }
  if (Object.keys(plan).length) f.plan = plan;
  const stop = new Set([
    "split",
    "share",
    "shares",
    "sharing",
    "alone",
    "own",
    "wants",
    "us",
    "a",
    "an",
    "the",
    "with",
    "and",
    "in",
    "near",
    "usc",
    "apartment",
    "apartments",
    "apt",
    "place",
    "to",
    "of",
    "on",
    "at",
    "or",
    "i",
    "need",
    "want",
    "looking",
    "for",
    "me",
    "us",
    "my",
    "campus",
    "close",
    "bath",
    "baths",
    "ba",
    "move",
    "by",
    "lease",
    "available",
    "price",
    "rent",
    "month",
    "mo",
    "per",
  ]);
  f.terms = s.split(/[^a-z0-9#'.]+/).filter((w) => w.length > 1 && !stop.has(w));
  return f;
}
function applyParsed(f) {
  const set = (id, v) => {
    if (v !== undefined) {
      const el = $(id);
      if (el.type === "checkbox") el.checked = !!v;
      else el.value = v;
    }
  };
  set("#fBeds", f.beds === undefined ? undefined : f.beds >= 6 ? "6" : String(f.beds));
  set("#fPeople", f.people);
  set("#fBaths", f.baths === undefined ? undefined : String(f.baths));
  set("#fMax", f.max);
  set("#fBasis", f.basis);
  set("#fType", f.type);
  set("#fWalk", f.walk ? String([5, 10, 15, 20, 30].find((x) => x >= f.walk) || 30) : undefined);
  set("#fMoveBy", f.moveBy);
  set("#fSort", f.sort);
  if (f.dest) applyDest(f.dest);
  set("#cFurnished", f.furnished || undefined);
  set("#cParking", f.parking || undefined);
  set("#cLaundry", f.laundry || undefined);
  set("#cPets", f.pets || undefined);
  set("#cUtil", f.utilities || undefined);
  set("#cTour", f.tour || undefined);
  set("#cPlan", f.floorplan || undefined);
  set("#cHidden", f.hidden || undefined);
  if (f.max && !f.basis && f.max < 1800 && !f.type) $("#fBasis").value = "person";
  S.textTerms = f.terms || [];
  S.houseOnly = !!f.house;
  const chips = [];
  if (f.beds !== undefined) chips.push(f.beds === 0 ? "Studio" : `${f.beds} bed`);
  if (f.baths) chips.push(`${f.baths} bath`);
  if (f.people) chips.push(`Fits ${f.people}`);
  if (f.plan && groupSize() >= 2) {
    applyPlanHint(f.plan, groupSize());
    chips.push(planSummary());
  } else if (G.fromHint) {
    G.members.forEach((m) => (m.privacy = "either"));
    G.layout = null;
    G.fromHint = false;
  }
  if (f.max)
    chips.push(
      `≤ $${f.max.toLocaleString()} ${$("#fBasis").value === "person" ? "/person" : "total"}`,
    );
  if (f.type)
    chips.push({ unit: "Whole unit", private: "Private room", shared: "Shared room" }[f.type]);
  if (f.walk || f.dest)
    chips.push(`${f.walk ? "≤ " + f.walk + " min" : "Walk"} to ${place().name}`);
  if (f.moveBy) chips.push(`Move in by ${f.moveBy}`);
  if (f.house) chips.push("Houses");
  for (const t of S.textTerms) chips.push(`“${t}”`);
}

export { MONTHS, WORDNUM, parseQuery, applyParsed };
