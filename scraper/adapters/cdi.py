"""CDI Management (https://uscspots.com) - WordPress.

* /wp-json/wp/v2/properties -> the 5 buildings (The Spot, Trojandale, The Tower, The Pointe, The Mirage).
* Each property page has a "Layouts" <select> (1 Bedroom / 2 Bedroom / ... / Studio) whose option value N maps
  to <div id=bedroomN> holding that unit type's floor-plan drawings; a Matterport tour; a Google My Maps
  embed (KML gives the building pin).
* WP Store Locator (admin-ajax store_search) gives street addresses + lat/lng for 3 of the 5 buildings;
  the other two are placed by their My Maps pin and the nearest LA County parcel situs address.
* The site posts NO rents or live availability (leasing is "call the office"), so rent/available are null.
  FAQ occupancy guidance ("Two bedrooms - Up to 4") and "leased as a whole, no per bed charges" are kept
  in description/rawText; priceBasis = unit.
"""
import json, os, re, sys, html
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from net import fetch, get_json
from extract import text_of, find_tours
from address import parcel_index
from _common import record, in_zone, locate, clean, occupancy_lines, save

BASE = "https://uscspots.com"
OPERATOR = "CDI Management"


def faq():
    s, b, _ = fetch(BASE + "/faqs/", cache_hours=6)
    t = text_of(b) if s == 200 else ""
    i = t.find("Frequently Asked Questions")
    t = t[i:] if i >= 0 else t
    j = t.find("CDI Management is not endorsed")
    return t[:j] if j > 0 else t


def stores():
    try:
        d = get_json(BASE + "/wp-admin/admin-ajax.php?action=store_search&lat=34.02&lng=-118.28&max_results=50"
                     "&search_radius=50&autoload=1", cache_hours=6)
    except Exception:
        return {}
    return {clean(x["store"]).lower(): x for x in d}


def kml_pin(b, name):
    m = re.search(r"google\.com/maps/d/embed\?mid=([\w-]+)", b)
    if not m: return None
    s, k, _ = fetch(f"https://www.google.com/maps/d/kml?mid={m.group(1)}&forcekml=1", cache_hours=24)
    for nm, lng, lat in re.findall(r"<Placemark>\s*<name>([^<]*)</name>.*?<coordinates>\s*([-\d.]+),([-\d.]+)", k, re.S):
        if name.lower() in nm.lower(): return float(lat), float(lng)
    return None


def nearest_parcel(lat, lng):
    best, bd = None, 1e9
    for lst in parcel_index().values():
        for _n, p in lst:
            d = (p["CENTER_LAT"] - lat) ** 2 + (p["CENTER_LON"] - lng) ** 2
            if d < bd: best, bd = p, d
    return best if best and bd ** .5 * 111000 < 60 else None


def layouts(b):
    """-> [(label, beds, [floorplan image urls])]"""
    out = []
    for val, label in re.findall(r"<option\s+value=\"?(\d+)\"?>([^<]+)</option>", b):
        m = re.search(r"id=\"?bedroom%s\"?[ >](.*?)(?=id=\"?bedroom\d|class=\"?p_|</section|$)" % val, b, re.S)
        imgs = list(dict.fromkeys(re.findall(r"href=\"?(https://uscspots\.com/wp-content/uploads/[^ >\"]+\.(?:jpe?g|png|webp))", m.group(1) if m else "")))
        label = clean(label)
        bm = re.match(r"(\d+)\s*Bed", label, re.I)
        out.append((label, int(bm.group(1)) if bm else (0 if "studio" in label.lower() else None), imgs))
    return out


def harvest(log=print):
    try:
        props = get_json(BASE + "/wp-json/wp/v2/properties?per_page=100", cache_hours=6)
    except Exception as e:
        log(f"  cdi: properties API failed: {e}"); return []
    st, fq = stores(), faq()
    occ = [l.strip() for l in fq.split("\n") if re.match(r"\s*(Studio|One bedroom|Two bedrooms|Three bedrooms|Four bedrooms)\s*[–-]", l)]
    occ += [l.strip() for l in re.split(r"\n|(?<=\.)\s+", fq) if re.search(r"leased as a whole|recommend the following setups", l)]
    lease = "12 months, August 1 - July 31" if re.search(r"12 months that begin in August", fq) else None
    out = []
    for p in props:
        name = clean(p["title"]["rendered"])
        url = p["link"]
        s, b, _ = fetch(url, cache_hours=6)
        if s != 200:
            log(f"  cdi: {name}: HTTP {s}"); continue
        st_rec = st.get(name.lower())
        how = "store locator"
        if st_rec:
            addr = f"{st_rec['address']}, Los Angeles, CA {st_rec['zip']}"
            lat, lng = float(st_rec["lat"]), float(st_rec["lng"])
        else:
            pin = kml_pin(b, name)
            par = nearest_parcel(*pin) if pin else None
            if not pin:
                log(f"  cdi: {name}: no address/pin, skipped"); continue
            lat, lng = pin
            addr = (par["SitusAddress"].title() + ", Los Angeles, CA 90007") if par else None
            how = "operator map pin; address = nearest parcel (approximate)"
        if not in_zone(lat, lng):
            log(f"  cdi: {name} outside zone, dropped"); continue
        body = p["content"]["rendered"]
        desc = text_of(body.split("These drawings")[0])
        desc = re.sub(r"(?m)^\s*(?:\d Bedroom|Studio)\s*$\n?", "", desc).strip()
        feats = [clean(x) for x in re.findall(r"<li[^>]*>(?!\s*<figure)(.*?)</li>", body, re.S)]
        feats = [f for f in feats if f and len(f) < 200 and "http" not in f]
        page_text = text_of(b)
        i = page_text.find(name, page_text.find("Contact Us", page_text.find("Contact Us") + 10))
        page_text = page_text[i:] if i > 0 else page_text
        tours = find_tours(b) + [{"type": "Video", "url": u} for u in dict.fromkeys(re.findall(r"href=\"?(https://uscspots\.com/wp-content/uploads/[^ >\"]+\.mp4)", b))]
        all_fp = set()
        lays = layouts(b)
        for _l, _b, imgs in lays: all_fp.update(imgs)
        photos = [u for u in dict.fromkeys(re.findall(r"(https://uscspots\.com/wp-content/uploads/\d{4}/\d\d/[^ >\"'?]+\.(?:jpe?g|webp))", b))
                  if u not in all_fp and not re.search(r"-\d+x\d+\.", u)]
        for label, beds, imgs in lays:
            word = {0: "Studio", 1: "One bedroom", 2: "Two bedrooms", 3: "Three bedrooms", 4: "Four bedrooms"}.get(beds, "-")
            occ_line = next((o for o in occ if o.startswith(word)), None)
            out.append(record(
                source="cdi", sourceId=f"cdi:{p['slug']}:{label.lower().replace(' ', '')}", operator=OPERATOR,
                propertyName=name, url=url, applyUrl=BASE + "/wp-content/uploads/2019/05/rental_application.pdf",
                address=addr, lat=lat, lng=lng, rent=None, rentText="Not posted - call office (213.748.4234)",
                priceBasis="unit", unitSpecs=label, beds=beds, baths=None, isRoom=False, roomType=None, sqft=None,
                available=None, availableText="Not posted (first come, first served; call office)",
                leaseTerm=lease, furnished=None, utilitiesIncluded=True if re.search(r"include the water and trash", fq) else None,
                parking=next((f for f in feats if "parking" in f.lower()), "Parking space may be leased for a monthly fee (not guaranteed)"),
                laundry=next((f for f in feats if "laundry" in f.lower()), "On-site coin-operated washers/dryers"),
                pets="No pets" if re.search(r"do not allow any pets", fq) else None,
                headline=f"{name} - {label}",
                description=desc + ("\n\nRecommended occupancy for this unit type (CDI FAQ): " + occ_line if occ_line else "")
                            + "\nCDI FAQ occupancy guidance:\n" + "\n".join(occ)
                            + "\nUtilities: water and trash generally included. Optional furnished package available.",
                amenities=feats, photos=photos[:20], floorplanImages=imgs, tours=tours[:8],
                rawText=page_text + "\n\nFAQ:\n" + fq, geocodeMethod=how,
            ))
        log(f"  cdi: {name}: {len(lays)} layouts @ {addr}")
    return out


if __name__ == "__main__":
    recs = harvest()
    save("cdi", recs)
    for r in recs[:2]:
        print(json.dumps({k: (v[:400] if isinstance(v, str) else v) for k, v in r.items()}, indent=1)[:2500])
