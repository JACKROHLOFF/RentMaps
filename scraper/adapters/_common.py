"""Small shared helpers for operator adapters (record skeleton, zone filter, save)."""
import json, os, re, sys, html
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from geo import load_zone, in_poly
from address import geocode
from extract import text_of

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
FIELDS = ["source", "sourceId", "operator", "propertyName", "url", "applyUrl", "address", "lat", "lng",
          "rent", "rentText", "priceBasis", "unitSpecs", "beds", "baths", "isRoom", "roomType", "sqft",
          "available", "availableText", "leaseTerm", "furnished", "utilitiesIncluded", "parking", "laundry",
          "pets", "headline", "description", "amenities", "photos", "floorplanImages", "tours", "rawText"]
LISTS = {"amenities", "photos", "floorplanImages", "tours"}


def record(**kw):
    """Spec-ordered record with defaults for every field; extra keys are kept after the spec fields."""
    r = {f: ([] if f in LISTS else None) for f in FIELDS}
    r.update({"isRoom": False, "rentText": "", "unitSpecs": "", "availableText": "", "headline": "",
              "description": "", "rawText": ""})
    r.update(kw)
    r["rawText"] = (r.get("rawText") or "")[:6000]
    return r


_ZONE = None
def in_zone(lat, lng):
    global _ZONE
    if _ZONE is None: _ZONE = load_zone()
    return lat is not None and lng is not None and in_poly(lng, lat, _ZONE)


_GEO = {}
def locate(addr):
    """address.geocode with a per-process memo -> (lat, lng, method)."""
    if addr not in _GEO:
        lat, lng, _apn, method = geocode(addr)
        _GEO[addr] = (lat, lng, method)
    return _GEO[addr]


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def occupancy_lines(text, extra=()):
    """Sentences/lines carrying occupancy evidence, de-duplicated, for description."""
    pat = re.compile(r"(?i)occupan|double|shared|per (?:person|bed|room)|persons?\b|people|students? per|"
                     r"up to \d|maximum|max\b|roommate|dual|group lease|individual lease|private (?:room|bed)"
                     + "".join("|" + e for e in extra))
    out = []
    for line in re.split(r"\n|(?<=[.!?])\s+", text or ""):
        line = line.strip()
        if 6 < len(line) < 400 and pat.search(line) and line not in out: out.append(line)
    return out


def save(name, records, log=print):
    path = os.path.join(ROOT, "data", "raw", f"{name}.json")
    with open(path, "w") as f: json.dump(records, f, indent=1, ensure_ascii=False)
    log(f"  {name}: saved {len(records)} records -> data/raw/{name}.json")
    return path
