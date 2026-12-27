"""Tripalink (tripalink.com) — co-living houses + apartments around USC.

List pages are Next.js SSR; __NEXT_DATA__ .props.pageProps.data.ESProperties holds 20 properties per
page, paginated via a "/{n}-page" path segment. Each property page's __NEXT_DATA__ .props.pageProps.data
has floorPlanModeUnit[].availableUnits[].rooms[] with room-level prices/availability.

Room semantics (verified against the site):
  unit.rentWhole == 2 -> rented by the room only
  unit.rentWhole == 0 -> by the room OR whole unit (a `virtual` room named "Whole Unit" carries the unit price)
  unit.rentWhole == 1 -> whole unit only (a single `virtual` room carries the unit price)
Non-virtual rooms are individually leased bedrooms ("Rm 101") -> isRoom, roomType private (Tripalink
co-living bedrooms are private; occupancy policy like "2 tenant max per room" is kept in description).
The GraphQL gateway (gateway.tripalink.com) needs an auth token, so it is NOT used."""
import json, re, os, sys, datetime
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from net import fetch
from geo import load_zone, in_poly
from extract import text_of, find_tours, money, parse_date
from address import geocode

SRC = "tripalink"
BASE = "https://tripalink.com"
LIST_PAGES = [
    BASE + "/usc-off-campus-student-housing/apartments-for-rent",
    BASE + "/usc-off-campus-student-housing/homes-for-rent",
]
PROP_URL = BASE + "/apartments/los-angeles/usc-off-campus-student-housing/{}"


def _next_data(url, log):
    s, b, final = fetch(url, cache_hours=6, timeout=60)
    if s != 200 or "tripalink.com" not in final:
        log(f"  tripalink: {url} -> HTTP {s} {final[:80]} (skipped)")
        return None, b
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', b, re.S)
    if not m:
        log(f"  tripalink: no __NEXT_DATA__ at {url}")
        return None, b
    return json.loads(m.group(1)).get("props", {}).get("pageProps", {}), b


def list_properties(log):
    props = {}
    for base in LIST_PAGES:
        page = 1
        while page <= 20:
            pp, _ = _next_data(base if page == 1 else f"{base}/{page}-page", log)
            if not pp: break
            E = ((pp.get("data") or {}).get("ESProperties") or {})
            data = E.get("data") or []
            for p in data: props.setdefault(str(p["id"]), p)
            total = (E.get("pageInfo") or {}).get("total") or 0
            size = (pp.get("filters") or {}).get("pageSize") or 20
            if not data or page * size >= total: break
            page += 1
    return props


def _f(v):
    try:
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _int(v):
    v = _f(v)
    return int(v) if v is not None else None


def _avail(txt):
    txt = (txt or "").strip()
    if not txt or re.search(r"rented out|unavailable", txt, re.I): return None
    if re.search(r"available now", txt, re.I): return datetime.date.today().isoformat()
    return parse_date(txt)


def _utilities(policy):
    u = " ".join(policy.get("Utility Fees", []))
    if not u: return None
    if re.search(r"flat rate|\$\s*\d+\s*/\s*(person|month)|not included|separately", u, re.I): return False
    if re.search(r"included", u, re.I): return True
    return None


def _addr_for(unit_name, prop):
    """Unit names are either a street address ('1362 1/2 W 35th St') or 'Unit 301'."""
    base = prop.get("address") or ""
    n = (unit_name or "").strip()
    if re.match(r"^\d+(\s+\d/\d)?\s+\w", n) and not re.match(r"^\d+$", n):
        city = base.split(",", 1)[1].strip() if "," in base else "Los Angeles, CA"
        return f"{n}, {city}"
    if n:
        street, _, rest = base.partition(",")
        unit = re.sub(r"(?i)^(unit|apt)\s*", "", n)
        return f"{street} Unit {unit}, {rest.strip()}" if rest else f"{street} Unit {unit}"
    return base


def harvest(log=print):
    zone = load_zone()
    out, seen = [], set()
    props = list_properties(log)
    log(f"  tripalink: {len(props)} USC-area properties listed")
    today = datetime.date.today().isoformat()
    for pid, lp in props.items():
        lat, lng = _f(lp.get("latitude")), _f(lp.get("longitude"))
        if lat is None or lng is None:
            lat, lng, _, _ = geocode(lp.get("address") or "")
        if lat is None or not in_poly(lng, lat, zone):
            continue
        url = PROP_URL.format(pid)
        pp, html_ = _next_data(url, log)
        if not pp or not pp.get("data"): continue
        d = pp["data"]
        policy = {r.get("type"): r.get("values") or [] for r in (pp.get("rentalPolicyData") or [])}
        policy_txt = "\n".join(f"{k}: {'; '.join(v)}" for k, v in policy.items())
        amen = [a["catalogName"] for a in (d.get("amenities") or []) if a.get("catalogValue")]
        amen = list(dict.fromkeys(amen + (lp.get("formattedAmenities") or [])))
        photos = list(dict.fromkeys(p["url"] for p in (d.get("picList") or []) if p.get("url")))[:40]
        fp_prop = [p["url"] for p in (d.get("floorPlans") or []) if p.get("url")]
        tours = find_tours(json.dumps(d))  # property data only (page HTML also embeds nearby properties)
        for v in (d.get("vrUrl") or []) + (d.get("aerialVideo") or []):
            u = v.get("shortUrl") or v.get("url")
            if u and u not in {t["url"] for t in tours}:
                kind = "Matterport 3D" if "matterport" in u else ("Aerial video" if v.get("type") == "aerial video" else "3D tour")
                tours.append({"type": kind, "url": u})
        campaign = (d.get("campaign") or {}).get("campaignDescription") or ""
        intro = (d.get("introduce") or "").strip()
        desc_parts = [intro]
        if d.get("aiIntroduceKeywords"): desc_parts.append("Highlights: " + ", ".join(d["aiIntroduceKeywords"]))
        if policy_txt: desc_parts.append(policy_txt)
        if campaign: desc_parts.append(campaign)
        if d.get("isColiving"): desc_parts.append("Co-living: bedrooms leased individually.")
        base_desc = "\n".join(p for p in desc_parts if p)
        parking = "; ".join(x for x in amen if re.search(r"parking|garage", x, re.I)) or None
        laundry = "; ".join(x for x in amen if re.search(r"laundry|w/d|washer", x, re.I)) or None
        pets = "; ".join(policy.get("Pet", [])) or None
        furnished = True if any(re.search(r"furnish", x, re.I) for x in amen) or re.search(r"fully furnished", intro, re.I) else None
        util = _utilities(policy)
        units = []
        for fpm in d.get("floorPlanModeUnit") or []:
            for u in fpm.get("availableUnits") or []:
                units.append((fpm, u))
        known = {u["id"] for _, u in units}
        for u in d.get("availableUnits") or []:
            if u.get("id") not in known: units.append(({}, u))
        for fpm, u in units:
            beds = _int(u.get("floorPlanBedroomNum") or fpm.get("floorPlanBedroomNum"))
            baths = _f(u.get("floorPlanBathroomNum") or fpm.get("floorPlanBathroomNum"))
            usqft = _int(u.get("totalArea") or fpm.get("totalArea")) or None
            fpimgs = list(dict.fromkeys(([fpm["floorUrl"]] if fpm.get("floorUrl") else []) +
                                        [p["url"] for p in (u.get("floorPlans") or []) if p.get("url")]))
            unit_tours = list(tours)
            for v in u.get("vrUrl") or []:
                if v.get("url") and v["url"] not in {t["url"] for t in unit_tours}:
                    unit_tours.append({"type": "3D tour", "url": v["url"]})
            addr = _addr_for(u.get("name"), d)
            mode = {2: "rooms only", 0: "rooms or whole unit", 1: "whole unit only"}.get(u.get("rentWhole"), "")
            spec = f"{beds} bd / {baths:g} ba" if beds is not None and baths is not None else ""
            if beds == 0: spec = "Studio" + (f" / {baths:g} ba" if baths else "")
            uname = u.get("name") or ""
            unit_line = (f"{'' if re.match(r'(?i)unit', uname) else 'Unit '}{uname}: {spec}; leasing {mode}; "
                         f"{'shared bathroom' if u.get('sharedBathroom') else ''}").strip("; ")
            unit_rooms = "Rooms in this unit: " + "; ".join(
                f"{r.get('name')} ${money(r.get('price')) or 0:,.0f} ({r.get('availableContent')})" for r in (u.get("rooms") or []))
            for r in u.get("rooms") or []:
                if r.get("show") is False: continue
                avtxt = r.get("availableContent") or u.get("availableContent") or ""
                if re.search(r"rented out", avtxt, re.I): continue
                virtual = bool(r.get("virtual"))
                sid = f"{pid}:{u.get('id')}:{r.get('id')}"
                if sid in seen: continue
                seen.add(sid)
                rent = money(r.get("price"))
                ramen = [a["catalogName"] for a in (r.get("amenities") or []) if a.get("catalogValue")]
                rsq = _int(r.get("totalArea")) or None
                if virtual:
                    is_room, rtype, basis = False, None, "unit"
                    rtxt = f"${rent:,.0f}/mo (whole unit)" if rent else (r.get("price") or "")
                    head = f"{d.get('name')} – {u.get('name')} (whole {spec or 'unit'})"
                    sqft = rsq or usqft
                else:
                    shared = bool(re.search(r"\b(shared|double|twin)\b", (r.get("name") or "") + " " + " ".join(ramen), re.I))
                    is_room, rtype, basis = True, ("shared" if shared else "private"), "room"
                    rtxt = f"${rent:,.0f}/mo per room" if rent else (r.get("price") or "")
                    bath = "private bathroom" if "Private Bathroom" in ramen else ("shared bathroom" if (u.get("sharedBathroom") or "Shared Bathroom" in ramen) else "bathroom not specified")
                    head = f"{d.get('name')} – {u.get('name')} {r.get('name')} ({rtype} room, {bath}, in {spec or 'shared unit'})"
                    sqft = rsq
                orig = money(r.get("originalPrice"))
                if orig and rent and orig > rent: rtxt += f" (was ${orig:,.0f})"
                room_line = (f"{r.get('name')}: {rtxt}; {avtxt}; room amenities: {', '.join(ramen)}"
                             + (f"; {r['roomConcessionDesc']}" if r.get("roomConcessionDesc") else ""))
                desc = "\n".join(x for x in [unit_line, room_line, base_desc] if x)
                out.append({
                    "source": SRC, "sourceId": sid, "operator": "Tripalink",
                    "propertyName": d.get("name"), "url": url, "applyUrl": None,
                    "buildingAddress": lp.get("address"), "address": addr, "lat": lat, "lng": lng,
                    "rent": rent, "rentText": rtxt, "priceBasis": basis,
                    "unitSpecs": spec, "beds": beds, "baths": baths,
                    "isRoom": is_room, "roomType": rtype, "sqft": sqft,
                    "available": _avail(avtxt), "availableText": avtxt,
                    "leaseTerm": None, "furnished": furnished, "utilitiesIncluded": util,
                    "parking": parking, "laundry": laundry, "pets": pets,
                    "headline": head, "description": desc,
                    "amenities": list(dict.fromkeys(amen + ramen)),
                    "photos": photos, "floorplanImages": fpimgs or fp_prop,
                    "tours": unit_tours[:10],
                    "rawText": (desc + "\n" + unit_rooms)[:6000],
                })
    log(f"  tripalink: {len(out)} in-zone room/unit offerings")
    return out


if __name__ == "__main__":
    recs = harvest()
    path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "raw", SRC + ".json")
    json.dump(recs, open(path, "w"), indent=1)
    print("wrote", len(recs), "->", os.path.abspath(path))
