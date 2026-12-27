"""Real-occupancy engine.

For every offering decide how many people can actually live in it, with evidence:
  advertised  - what the listing headline/specs claim ("2 bd", "2x4", "Room")
  real        - {min, typical, max} people for the whole UNIT
  offering    - people covered by the price (1 for a private room, 2 for a shared room, unit total otherwise)
  confidence  - stated | floorplan | size | legal
Priority: operator statement > floor-plan bedroom sizes > unit size > conservative bedroom assumption.

Capacity estimates are not permitted-occupancy determinations. The 2-per-bedroom
plus-one value is a screening reference only. The 120 sq ft sharing threshold and
200 sq ft total-area-per-resident estimate are heuristics requiring verification.
"""
import re

NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
       "ten": 10, "eleven": 11, "twelve": 12, "single": 1, "a": 1, "an": 1}
def _n(s):
    s = s.lower().strip()
    return int(s) if s.isdigit() else NUM.get(s)
W = r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"

def legal_max(beds, bedroom_sqft=None):
    if beds is None: return None
    if beds == 0: return 3  # studio: 2 + 1
    return 2 * beds + 1

def stated(text):
    """Operator-stated occupancy facts mined from free text."""
    t = " " + re.sub(r"\s+", " ", text or "") + " "
    f = {"max": None, "maxRange": None, "doubles": None, "allDouble": False, "config": None, "perPerson": [], "quotes": []}
    def q(m): f["quotes"].append(m.group(0).strip(" .,;"))
    pats_max = [
        r"max(?:imum)?\.?\s*(?:occupancy|occupants|capacity|tenants|residents|people|persons)\s*(?:is|of|=|:)?\s*(?:up to\s*)?" + W + r"(?:\s*(?:-|–|to)\s*" + W + r")?",
        r"occupan(?:cy|ce)\s*(?:limit|max(?:imum)?)\s*(?:is|of|=|:)?\s*" + W,
        r"(?:accommodat\w*|sleeps|fits|houses|room for|suitable for|ideal for|perfect for)\s*(?:up to\s*)?" + W + r"\s*(?:people|persons|residents|tenants|students|occupants|roommates)",
        r"up to\s*" + W + r"\s*(?:people|persons|residents|tenants|students|occupants|roommates)",
        r"max:?\s*" + W + r"\s*(?:people|persons|residents|tenants|students)",
        r"" + W + r"\s*(?:people|persons|residents|tenants|students)\s*max(?:imum)?\b",
        r"no more than\s*" + W + r"\s*(?:people|persons|residents|tenants|occupants)",
    ]
    for p in pats_max:
        for m in re.finditer(p, t, re.I):
            a = _n(m.group(1)); b = _n(m.group(2)) if m.lastindex and m.lastindex >= 2 and m.group(2) else None
            if a and a <= 24:
                v = b if b and b <= 24 else a
                if f["max"] is None or v > f["max"]: f["max"] = v
                if b: f["maxRange"] = (a, b)
                q(m)
    for m in re.finditer(W + r"\s*(?:huge |large |big |spacious |oversized |extra[- ]large )*(?:\"|“)?double(?:\"|”)?\s*(?:bed)?rooms?", t, re.I):
        n = _n(m.group(1))
        if n and n <= 12: f["doubles"] = max(f["doubles"] or 0, n); q(m)
    for m in re.finditer(r"(?:all|every|each)\s*(?:of the\s*)?(?:bed)?rooms?\s*(?:are|is|can be)\s*(?:large enough for\s*|big enough for\s*)?(?:a\s*)?(?:double|shared|two people|2 people)|all double|(?:\d|three|four|five)\s*\"?double\"?\s*bedrooms", t, re.I):
        f["allDouble"] = True; q(m)
    m = re.search(r"\b(\d)\s*(?:bed(?:room)?s?|br|bd)\s*[/,|-]?\s*(\d{1,2})\s*(?:person|people|residents|tenants|occupants|beds? spaces?)\b", t, re.I) \
        or re.search(r"\b(\d)\s*x\s*(\d)\b(?=[^.]{0,40}(?:person|people|student|resident|bed space))", t, re.I)
    if m: f["config"] = (int(m.group(1)), int(m.group(2))); q(m)
    for m in re.finditer(r"(?:(\d)\s*(?:person|people|tenants|residents|occupants)\s*[:=\-]?\s*(?:rent\s*[:=]?\s*)?\$\s*([\d,]+))|(?:\$\s*([\d,]+)\s*(?:/mo\w*)?\s*(?:for|with)\s*(\d)\s*(?:person|people|tenants|residents))", t, re.I):
        n = int(m.group(1) or m.group(4)); price = int((m.group(2) or m.group(3)).replace(",", ""))
        f["perPerson"].append({"people": n, "rent": price}); q(m)
    m = re.search(r"additional (?:person|occupant|tenant|resident)[^.]{0,30}?(\d+)\s*%", t, re.I)
    if m: f["extraPersonPct"] = int(m.group(1)); q(m)
    if re.search(r"\bshared (?:bed)?room\b|\bshare a (?:bed)?room\b|\bdouble occupancy\b", t, re.I): f["sharedMention"] = True
    if re.search(r"\bprivate (?:bed)?rooms?\b|\bsingle occupancy\b|\bown (?:bed)?room\b", t, re.I): f["privateMention"] = True
    f["quotes"] = list(dict.fromkeys(f["quotes"]))[:6]
    return f

def analyze(rec, floorplan_rooms=None):
    """rec: listing record (spec). floorplan_rooms: [{label, w_ft, l_ft, sqft}] from OCR."""
    beds = rec.get("beds"); sqft = rec.get("sqft")
    text = " ".join(filter(None, [rec.get("headline"), rec.get("unitSpecs"), rec.get("description"), rec.get("rawText")]))
    s = stated(text); ev = []; conflict = []
    is_room = rec.get("isRoom"); room_type = rec.get("roomType")
    if is_room and room_type is None:
        room_type = "shared" if re.search(r"shared room|double room|share a room", (rec.get("headline") or "") + " " + (rec.get("unitSpecs") or ""), re.I) else "private"

    advertised = rec.get("unitSpecs") or (f"{beds} bd" if beds is not None else "")
    adv_people = None
    if s["config"]:
        adv_people = s["config"][1]; advertised = f"{s['config'][0]} bed / {s['config'][1]} person"
    elif beds is not None and not is_room:
        adv_people = max(beds, 1)

    bed_rooms = [r for r in (floorplan_rooms or []) if re.search(r"bed|br\b|master|room", r.get("label", ""), re.I)]
    room_sizes = [r["sqft"] for r in bed_rooms if r.get("sqft")]
    leg = legal_max(beds, room_sizes or None)

    real_min = max(beds or 1, 1) if beds is not None else None
    typical = adv_people
    real_max = None; conf = None

    if s["max"]:
        real_max = s["max"]; conf = "stated"
        ev.append(f"Operator states max occupancy {s['max']}" + (f" (range {s['maxRange'][0]}–{s['maxRange'][1]})" if s["maxRange"] else ""))
    if s["config"] and beds and s["config"][0] != beds:
        conflict.append(f"Text says {s['config'][0]} bed / {s['config'][1]} person but specs say {beds} bd")
    if s["doubles"] is not None or s["allDouble"]:
        d = beds if s["allDouble"] and beds else (s["doubles"] or 0)
        derived = (beds or d) + d
        ev.append(f"{d} bedroom(s) described as double rooms → {derived} people")
        if real_max is None: real_max, conf = derived, "stated"
        elif derived > real_max: conflict.append(f"Double rooms imply {derived} but stated max is {real_max}")
        typical = max(typical or 0, derived)
    if s["config"]:
        ev.append(f"Advertised configuration {s['config'][0]} bed / {s['config'][1]} person")
        if real_max is None: real_max, conf = s["config"][1], "stated"
    if s["perPerson"]:
        tiers = sorted(s["perPerson"], key=lambda x: x["people"])
        ev.append("Per-person pricing tiers: " + ", ".join(f"{x['people']} → ${x['rent']:,}" for x in tiers))
        if real_max is None or tiers[-1]["people"] > real_max:
            real_max = max(real_max or 0, tiers[-1]["people"]); conf = conf or "stated"

    if room_sizes and (beds is None or len(room_sizes) == max(beds,1)):
        shareable = [x for x in room_sizes if x >= 120]
        fp_cap = max(len(room_sizes), beds or 0) + len(shareable)
        sizes = ", ".join(f"{int(x)} sq ft" for x in room_sizes)
        ev.append(f"Floor plan bedrooms: {sizes} → {len(shareable)} of {len(room_sizes)} fit 2 beds (≥120 sq ft)")
        if real_max is None: real_max, conf = fp_cap, "floorplan"
        elif fp_cap > real_max and conf != "stated": real_max = fp_cap
        elif fp_cap < real_max and conf == "stated":
            conflict.append(f"Stated max {real_max} exceeds what floor-plan bedroom sizes comfortably fit ({fp_cap})")
        if beds and len(room_sizes) != beds and len(room_sizes) > 0:
            conflict.append(f"Floor plan shows {len(room_sizes)} sleeping rooms, listing says {beds} bd")

    if room_sizes and beds is not None and len(room_sizes) != max(beds,1):
        conflict.append(f"Only {len(room_sizes)} measured bedrooms for {beds} advertised bedrooms; floor-plan capacity not used")
    if real_max is None and beds is not None and not is_room:
        if sqft:
            # ~ 200 sq ft of total unit area per resident is the practical floor for student shares
            size_cap = max(max(beds,1), min(2 * max(beds,1), int(sqft // 200)))
            real_max, conf = size_cap, "size"
            ev.append(f"No operator statement; {sqft} sq ft unit supports about {size_cap} residents (~200 sq ft/person)")
        else:
            real_max, conf = beds if beds else 2, "legal"
            ev.append(f"No operator statement or size data; assuming one person per bedroom")
    if leg and beds is not None:
        ev.append(f"Screening reference (2 per bedroom + 1; not a legal occupancy determination): {leg}")
        if real_max and real_max > leg and conf != "stated":
            real_max = leg
        elif real_max and real_max > leg:
            conflict.append(f"Stated occupancy {real_max} exceeds the 2+1 screening reference ({leg}); confirm lease and permitted occupancy")

    if is_room and real_max is None and beds:
        real_max, conf = beds, conf or "stated"
    if is_room:
        per_bed=rec.get('priceBasis') in ('bed','person')
        offering = 1 if per_bed else 2 if room_type == 'shared' else 1
        subject='bed space' if per_bed else 'shared bedroom' if room_type=='shared' else 'private bedroom'
        ev.insert(0,f"Price covers one {subject} in a {beds or '?'}-bedroom unit")
    else:
        offering = None
    rent = rec.get("rent"); basis = rec.get("priceBasis") or ("room" if is_room else "unit")
    tiers = {t["people"]: t["rent"] for t in s["perPerson"]}
    def per_person(n):
        if not n: return None
        if n in tiers and basis == "unit": return round(tiers[n] / n)
        if not rent: return None
        if basis in ("bed", "person"): return rent
        if basis == "room": return round(rent / (2 if room_type == "shared" else 1))
        return round(rent / n)
    if real_max:
        real_min=min(real_min or 1,real_max)
        typical=min(typical or real_min,real_max)
    typical = typical or real_min
    out = {
        "advertised": advertised, "advertisedPeople": adv_people,
        "real": {"min": real_min, "typical": typical, "max": real_max},
        "confidence": conf or ("stated" if is_room else "legal"),
        "evidence": ev, "quotes": s["quotes"], "conflicts": conflict, "needsVerification": bool(conflict),
        "roomType": room_type, "priceBasis": basis,
        "pricePerPerson": {"atMin": per_person(real_min), "atTypical": per_person(typical), "atMax": per_person(real_max)},
        "perPersonTiers": s["perPerson"], "extraPersonPct": s.get("extraPersonPct"),
        "hiddenCapacity": bool(real_max and adv_people and real_max > adv_people and (conf in ("stated", "floorplan"))),
    }
    return out
