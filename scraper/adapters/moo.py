"""Moo Housing (moohousing.com) — co-living houses around USC.

The site is a Next.js App Router app: no __NEXT_DATA__ and no JSON API — the listing grid data is
server-rendered into the React Server Component flight payload (self.__next_f.push scripts) and
hydrated client-side. We decode that payload with scraper/rsc.py:
  /usc-student-housing?areas=USC  -> property summaries (id, coordinates, price range, ...)
  /properties/{id}                -> full property: description, amenities, units[] with rooms[]
                                     (room id, price, originalPrice, availableDate), floorPlan image,
                                     threeDTourLink
sitemap.xml is used as a secondary property list (filtered by the DPS zone polygon).

Room semantics: a room whose id contains "whole unit" (or the only room of a <=1-bed unit, e.g.
"studio") is the whole-unit price; every other room ("Room 1", "FL2-3", "Rm 4", "Studio A") is an
individually leased private bedroom (Moo: "Private bedroom for each resident"). Only rooms that are
listed are available (the listed rooms add up to the site's availableRooms count)."""
import json, re, os, sys, datetime
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from net import fetch
from geo import load_zone, in_poly
from extract import find_tours, money
from address import geocode
import rsc

SRC = "moo"
BASE = "https://www.moohousing.com"
LIST = BASE + "/usc-student-housing?areas=USC"


def _rows(url):
    s, b, _ = fetch(url, cache_hours=6, timeout=60)
    if s != 200: return None, b
    return rsc.parse_rows(rsc.flight_text(b)), b


def list_ids(log):
    ids = []
    rows, _ = _rows(LIST)
    if rows:
        for o in rsc.find_objects(rows, lambda o: "availableRooms" in o and "id" in o and "areas" in o):
            if o["id"] not in ids: ids.append(o["id"])
    n_list = len(ids)
    s, b, _ = fetch(BASE + "/sitemap.xml", cache_hours=6)
    if s == 200:
        for pid in re.findall(r"<loc>\s*https?://[^<]*/properties/([^<\s/]+)\s*</loc>", b):
            if pid not in ids: ids.append(pid)
    log(f"  moo: {n_list} properties on USC list page, {len(ids) - n_list} more from sitemap")
    return ids


def _md(t):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t or "")
    t = re.sub(r"(?m)^#+\s*", "", t).replace("__", "")
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _addr(unit_name, full):
    full = (full or "").strip()
    tail = full.split(",", 1)[1].strip() if "," in full else "Los Angeles, CA"
    n = re.sub(r"\s+", " ", (unit_name or "").strip())
    if re.match(r"^\d+", n):
        return f"{n}, {tail}"
    return full


def harvest(log=print):
    zone = load_zone(); out = []
    today = datetime.date.today().isoformat()
    for pid in list_ids(log):
        url = f"{BASE}/properties/{pid}"
        rows, page = _rows(url)
        if not rows: continue
        objs = list(rsc.find_objects(rows, lambda o: "units" in o and "availableRooms" in o and "id" in o))
        if not objs: continue
        P = rsc.resolve(objs[0], rows)
        if not isinstance(P.get("units"), list): continue
        co = P.get("coordinates") or {}
        lat, lng = co.get("lat"), co.get("lng")
        if lat is None or lng is None:
            lat, lng, _, _ = geocode(P.get("fullAddress") or "")
        if lat is None or not in_poly(lng, lat, zone): continue
        desc_main = _md(P.get("description"))
        amen = [a for a in (P.get("amenities") or []) if isinstance(a, str)] + \
               [h for h in (P.get("highlights") or []) if isinstance(h, str)]
        offers = "; ".join(f"{o.get('name')}: {o.get('description') or ''}".strip() for o in (P.get("offers") or []) if isinstance(o, dict))
        photos = [p for p in (P.get("images") or []) if isinstance(p, str)]
        ptours = find_tours(page)
        furnished = True if any(re.search(r"furnished", a, re.I) for a in amen) else None
        laundry = "; ".join(a for a in amen if re.search(r"w/d|laundry|washer", a, re.I)) or None
        parking = "; ".join(a for a in amen if re.search(r"parking|garage", a, re.I)) or None
        pets = "; ".join(a for a in amen if re.search(r"pet", a, re.I)) or None
        walk = P.get("walkTimeInMinutes")
        for un in P["units"]:
            if not isinstance(un, dict): continue
            rooms = [r for r in (un.get("rooms") or []) if isinstance(r, dict)]
            beds, baths = un.get("bedrooms"), un.get("bathrooms")
            uname = (un.get("name") or "").strip()
            fp = (un.get("floorPlan") or {}) if isinstance(un.get("floorPlan"), dict) else {}
            fpimgs = [fp["image"]] if fp.get("image") else []
            utours = list(ptours)
            if un.get("threeDTourLink"):
                link = un["threeDTourLink"]
                utours.insert(0, {"type": "Zillow 3D tour" if "zillow" in link else "3D tour", "url": link})
            uphotos = [p for p in (un.get("images") or []) if isinstance(p, str)]
            is_studio_unit = bool(re.search(r"\bstudio\b", uname, re.I)) or beds == 0
            spec_beds = 0 if (is_studio_unit and (beds or 0) <= 1) else beds
            spec = ("Studio" if spec_beds == 0 else f"{beds} bd") + (f" / {baths:g} ba" if isinstance(baths, (int, float)) else "")
            room_summary = "; ".join(f"{r.get('id')}: ${r.get('price')}" + (f" (was ${r['originalPrice']})" if r.get("originalPrice") and r["originalPrice"] != r.get("price") else "")
                                     + f" avail {r.get('availableDate')}" for r in rooms)
            unit_line = f"{uname}: {spec}" + (f" (floor plan {fp.get('id')})" if fp.get("id") else "")
            for r in rooms:
                rid = str(r.get("id") or "").strip()
                whole = bool(re.search(r"whole\s*unit", rid, re.I)) or (len(rooms) == 1 and (beds or 0) <= 1)
                rent = money(r.get("price"))
                orig = money(r.get("originalPrice"))
                if whole:
                    is_room, rtype, basis = False, None, "unit"
                    rtxt = f"${rent:,.0f}/mo whole unit" if rent else "Contact for pricing"
                else:
                    is_room, rtype, basis = True, "private", "room"
                    rtxt = f"${rent:,.0f}/mo per private bedroom" if rent else "Contact for pricing"
                if orig and rent and orig > rent: rtxt += f" (was ${orig:,.0f})"
                ad = (r.get("availableDate") or "")[:10]
                avail = (today if ad and ad <= today else ad) or None
                avtxt = ("Available now" if ad and ad <= today else f"Available {ad}") if ad else ""
                room_line = (f"{'Whole unit' if whole else 'Private bedroom ' + rid}" +
                             (f" in a {beds}-bedroom/{baths:g}-bath unit" if not whole and beds and isinstance(baths, (int, float)) else "") +
                             f": {rtxt}; {avtxt}")
                lines = [unit_line, room_line]
                if offers: lines.append("Offer: " + offers)
                if walk: lines.append(f"{walk} min walk to USC.")
                desc = "\n".join(lines + [desc_main])
                out.append({
                    "source": SRC, "sourceId": f"{pid}:{un.get('id')}:{rid}", "operator": "Moo Housing",
                    "propertyName": (P.get("name") or "").strip(), "url": url, "applyUrl": None,
                    "buildingAddress": P.get("fullAddress"), "address": _addr(uname, P.get("fullAddress")), "lat": lat, "lng": lng,
                    "rent": rent, "rentText": rtxt, "priceBasis": basis,
                    "unitSpecs": spec, "beds": spec_beds, "baths": float(baths) if isinstance(baths, (int, float)) else None,
                    "isRoom": is_room, "roomType": rtype, "sqft": None,
                    "available": avail, "availableText": avtxt, "leaseTerm": None,
                    "furnished": furnished, "utilitiesIncluded": None,
                    "parking": parking, "laundry": laundry, "pets": pets,
                    "headline": f"{(P.get('name') or '').strip()} – {uname} – {'whole unit' if whole else rid + ' (private bedroom)'}",
                    "description": desc, "amenities": amen,
                    "photos": list(dict.fromkeys([p for p in (r.get("images") or []) if isinstance(p, str)] + uphotos + photos))[:40],
                    "floorplanImages": fpimgs, "tours": utours[:8],
                    "rawText": (desc + "\nAll listed rooms in this unit: " + room_summary)[:6000],
                })
    log(f"  moo: {len(out)} in-zone room/unit offerings")
    return out


if __name__ == "__main__":
    recs = harvest()
    path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "raw", SRC + ".json")
    json.dump(recs, open(path, "w"), indent=1)
    print("wrote", len(recs), "->", os.path.abspath(path))
