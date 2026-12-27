"""Address normalisation + geocoding. Primary geocoder = LA County parcel situs
addresses already downloaded for the zone (exact building match, gives the APN).
Fallback = US Census geocoder (free, no key)."""
import json, os, re, sys, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
from net import get_json
ROOT = os.path.join(os.path.dirname(__file__), "..")
SUFFIX = {"street": "st", "st": "st", "avenue": "ave", "ave": "ave", "av": "ave", "boulevard": "blvd", "blvd": "blvd",
          "place": "pl", "pl": "pl", "drive": "dr", "dr": "dr", "court": "ct", "ct": "ct", "road": "rd", "way": "way",
          "terrace": "ter", "ter": "ter", "lane": "ln", "park": "park"}
DIRS = {"west": "w", "w": "w", "east": "e", "e": "e", "south": "s", "s": "s", "north": "n", "n": "n"}
ORD = {"first": "1st", "second": "2nd", "third": "3rd"}

def parse(addr):
    """-> (house_number:int|None, street_key:str, unit:str|None). Street key drops direction/suffix."""
    if not addr: return None, "", None
    a = addr.lower().split(",")[0]
    # Floor/building designators are not part of the street name.
    a = re.sub(r"\s+(?:ffl|rfl|fl|floor)\s*[-\d]+.*$", "", a)
    street_end = re.search(r"\b(?:street|st|avenue|ave|av|boulevard|blvd|place|pl|drive|dr|court|ct|road|rd|terrace|ter|park)\b",a)
    if street_end:a=a[:street_end.end()]
    a = re.sub(r"\b(\d+)\s*-\s*\d[\d.]*", r"\1", a)  # 2727-2729.5 -> 2727
    a = re.sub(r"#\s*([a-z0-9-]+)", r" unit \1", a)
    a = a.replace(".", " ")
    unit = None
    m = re.search(r"\b(?:unit|apt|apartment|suite|ste|no|rm|room)\s*([a-z0-9-]+)\b|\s-\s*([a-z0-9]+)$", a)
    if m:
        unit = m.group(1) or m.group(2); a = a[:m.start()]
    a = re.sub(r"\b(\d+)\s+\d/\d\b", r"\1", a)  # 1120 1/2 -> 1120
    a = re.sub(r"\b(\d+)\s*-\s*\d[\d.]*", r"\1", a)  # 2727-2729.5 -> 2727
    toks = [t for t in re.split(r"\s+", a.strip()) if t]
    if not toks or not re.match(r"^\d+", toks[0]): return None, " ".join(toks), unit
    num = int(re.match(r"\d+", toks[0]).group()); rest = toks[1:]
    rest = [ORD.get(t, t) for t in rest if t not in DIRS and t != "-"]
    if rest and rest[-1] in SUFFIX: rest[-1] = SUFFIX[rest[-1]]
    key = " ".join(rest)
    key = re.sub(r"\bmartin luther king(?: jr)?\b", "mlk", key)
    return num, key, unit

_IDX = None
def parcel_index():
    global _IDX
    if _IDX is None:
        P = json.load(open(os.path.join(ROOT, "data", "raw", "parcels.json")))
        idx = {}
        for p in P:
            n, k, _ = parse(p.get("SitusAddress") or "")
            if n: idx.setdefault(k, []).append((n, p))
        _IDX = idx
    return _IDX

def match_parcel(addr, lat=None, lng=None):
    """Match exact situs addresses only. Never attach a listing to a neighbouring lot."""
    n, k, _ = parse(addr)
    if not n: return None
    idx = parcel_index()
    cands = idx.get(k)
    if cands is None:  # source omitted the suffix ("1120 W 30th") -> accept a unique street match
        keys = [kk for kk in idx if kk.rsplit(" ", 1)[0] == k]
        cands = idx[keys[0]] if len(keys) == 1 else (idx.get(k + " st") or idx.get(k + " ave") or [])
    exact = [p for num, p in cands if num == n]
    if exact: return exact[0]
    # County situs may be a building-number range; match only numbers it explicitly covers.
    import re
    for _num, p in cands:
        raw = p.get("SitusAddress") or ""
        m = re.match(r"\s*(\d+)\s*-\s*(\d+)\s", raw)
        if m and int(m.group(1)) <= n <= int(m.group(2)) and n % 2 == int(m.group(1)) % 2:
            return p
    return None

def geocode(addr):
    """-> (lat, lng, apn|None, method)"""
    p = match_parcel(addr)
    if p: return p["CENTER_LAT"], p["CENTER_LON"], p["APN"], "parcel"
    q = addr if re.search(r"los angeles|, ca", addr, re.I) else addr + ", Los Angeles, CA"
    try:
        d = get_json("https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?" +
                     urllib.parse.urlencode({"address": q, "benchmark": "Public_AR_Current", "format": "json"}), cache_hours=24 * 30)
        m = d["result"]["addressMatches"]
        if m: return m[0]["coordinates"]["y"], m[0]["coordinates"]["x"], None, "census"
    except Exception:
        pass
    return None, None, None, "failed"
