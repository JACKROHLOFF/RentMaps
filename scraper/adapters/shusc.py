"""Student Housing by USC (studenthousingbyusc.com) — 3/4/5-bedroom apartments at 1220 W 27th St.
(Independent operator; not affiliated with the university despite the name.)

Small static Next.js (pages router) site with no listing feed:
  /floor-plans  -> one section per floor plan: beds, baths, sq ft, "Monthly rent $X" (whole-apartment
                   price; the site calls it per-unit pricing), furnished option, lease terms
  /gallery      -> its page chunk embeds per-unit media
                   {id, UName:"4BR / 3BA", UPhotos, UFloorplans, UVirtualtour, UVideos}
One record per floor plan (priceBasis "unit"; bedrooms are private: "private bedrooms for each
occupant")."""
import json, re, os, sys, html as _html
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from net import fetch
from geo import load_zone, in_poly
from extract import text_of, find_tours, money
from address import geocode

SRC = "shusc"
BASE = "https://studenthousingbyusc.com"
ADDRESS = "1220 W 27th St, Los Angeles, CA 90007"
IMG_BASE = BASE + "/images/1220W27thSt/"


def _gallery(log):
    """-> {beds:int: {photos, floorplans, tours, unitId}} from the gallery page's JS chunk."""
    s, b, _ = fetch(BASE + "/gallery", cache_hours=6)
    out = {}
    if s != 200: return out, ""
    for c in sorted(set(re.findall(r'/_next/static/chunks/pages/gallery[^"]*\.js', b))):
        s2, js, _ = fetch(BASE + c, cache_hours=6)
        if s2 != 200: continue
        for m in re.finditer(r'\{id:"([^"]+)",UName:"([^"]*)",(.*?)\}(?=,\{id:|\])', js, re.S):
            uid, uname, body = m.group(1), m.group(2), m.group(3)
            def arr(k):
                mm = re.search(k + r':\[(.*?)\]', body, re.S)
                return re.findall(r'"([^"]+)"', mm.group(1)) if mm else []
            bm = re.match(r"\s*(\d+)\s*BR", uname)
            if not bm: continue
            full = lambda p: p if p.startswith("http") else IMG_BASE + p.lstrip("/")
            tours = [{"type": "360 tour", "url": u} for u in arr("UVirtualtour")]
            tours += find_tours(" ".join(arr("UVideos")))
            out[int(bm.group(1))] = {"unitId": uid, "unitName": uname, "photos": [full(p) for p in arr("UPhotos")],
                                     "floorplans": [full(p) for p in arr("UFloorplans")], "tours": tours}
    if not out: log("  shusc: gallery media not found (layout changed?)")
    return out, b


def _unit_address(uid):
    if uid == "unit-1222": return "1222 W 27th St, Los Angeles, CA 90007"
    if uid == "unit-half": return "1220 1/2 W 27th St, Los Angeles, CA 90007"
    return ADDRESS


def harvest(log=print):
    zone = load_zone()
    s, b, _ = fetch(BASE + "/floor-plans", cache_hours=6)
    if s != 200:
        log(f"  shusc: floor-plans HTTP {s}"); return []
    lat, lng, _, how = geocode(ADDRESS)
    if lat is None or not in_poly(lng, lat, zone):
        log(f"  shusc: {ADDRESS} not in zone ({how})"); return []
    t = text_of(b)
    t = t[:t.find("Captcha Google")] if "Captcha Google" in t else t
    gal, gal_html = _gallery(log)
    s3, am_html, _ = fetch(BASE + "/amenities", cache_hours=6)
    amen = []
    if s3 == 200:
        at = text_of(am_html)
        amen = [a for a in ("In-Unit Laundry", "Air Conditioning", "Full Kitchen", "Gated Entry", "Outdoor Common Area",
                            "Gated On-Site Parking") if a.lower() in at.lower()]
    # card blurbs ("3-Bedroom Apartment\n <blurb>\n 3\n BEDS ... SQ FT")
    cards = {int(m.group(1)): m.group(2).strip() for m in
             re.finditer(r"(\d)-Bedroom Apartment\s*\n\s*([^\n]+)\n", t)}
    lease_block = ""
    m = re.search(r"LEASE TERMS — FALL AND SPRING(.*?)(?:Contact Us|USC LIVING)", t, re.S)
    if m: lease_block = " ".join(x.strip() for x in m.group(1).split("\n") if x.strip())
    general = ""
    m = re.search(r"(Every unit includes[^\n]+)", t)
    if m: general = m.group(1).strip()
    out = []
    for m in re.finditer(r"(\d)-BEDROOM APARTMENT NEAR USC\s*\n\s*FROM (\$[\d,]+)\s*\n(.*?)(?=\d-BEDROOM APARTMENT NEAR USC|LEASE TERMS —|$)", t, re.S):
        beds, from_price, body = int(m.group(1)), m.group(2), m.group(3)
        def field(label):
            mm = re.search(label + r"\s*\n\s*([^\n]+)", body)
            return mm.group(1).strip() if mm else None
        baths = field("Bathrooms"); sqft = field("Sq footage"); rent_txt = field("Monthly rent") or from_price
        furn = re.search(r"Furnished option:\s*([^\n]+)", body); lease = re.search(r"Lease terms:\s*([^\n]+)", body)
        intro = body.split("\n Bedrooms")[0].strip()
        g = gal.get(beds, {})
        rent = money(rent_txt)
        desc = "\n".join(x for x in [
            f"{beds}-bedroom / {baths} bath apartment, about {sqft} sq ft. Monthly rent {rent_txt} for the whole apartment (from {from_price})." if rent else "",
            cards.get(beds, ""), intro,
            f"Furnished option: {furn.group(1).strip()}" if furn else "",
            f"Lease terms: {lease.group(1).strip()}" if lease else "", lease_block, general,
            "Security deposit: two months' rent unfurnished, up to three months' furnished (site FAQ).",
        ] if x)
        out.append({
            "source": SRC, "sourceId": f"1220-w-27th:{beds}br", "operator": "Student Housing by USC",
            "propertyName": "Student Housing by USC – 1220 W 27th St",
            "url": BASE + "/floor-plans", "applyUrl": BASE + "/apply-now",
            "address": _unit_address(g.get("unitId")) if g else ADDRESS, "lat": lat, "lng": lng,
            "rent": rent, "rentText": f"{rent_txt}/mo whole apartment (from {from_price})", "priceBasis": "unit",
            "unitSpecs": f"{beds} BR / {baths} BA", "beds": beds, "baths": float(baths) if baths and re.match(r"^[\d.]+$", baths) else None,
            "isRoom": False, "roomType": None,
            "sqft": int(sqft.replace(",", "")) if sqft and re.match(r"^[\d,]+$", sqft) else None,
            "available": None,
            "availableText": "Spring leases (January start) available now; Fall (August/September start) pre-leasing open",
            "leaseTerm": lease.group(1).strip() if lease else None,
            "furnished": False, "utilitiesIncluded": None,
            "parking": "Gated on-site parking" if "Gated On-Site Parking" in amen else None,
            "laundry": "In-unit washer/dryer" if "In-Unit Laundry" in amen else None, "pets": None,
            "headline": f"{beds}-Bedroom Apartment near USC – {rent_txt}/mo",
            "description": desc, "amenities": amen,
            "photos": g.get("photos", [])[:40],
            "floorplanImages": g.get("floorplans", []) + [BASE + f"/images/floor-plans/{beds}bed.png"],
            "tours": g.get("tours", []), "rawText": (desc + "\n\n" + t)[:6000],
        })
    log(f"  shusc: {len(out)} floor plans")
    return out


if __name__ == "__main__":
    recs = harvest()
    path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "raw", SRC + ".json")
    json.dump(recs, open(path, "w"), indent=1)
    print("wrote", len(recs), "->", os.path.abspath(path))
