"""Build data/universe.json: every residential rental building students could live in
inside the USC DPS patrol zone, with LAHD/LADBS safety flags.
Universe = Assessor parcels coded 2-4 units, 5+ apartments, rooming houses, or
mixed-use/commercial parcels that carry dwelling units. Single-family homes join the
universe only when a live listing proves they are rented (rent-by-room houses)."""
import json, os, sys, urllib.parse, collections
sys.path.insert(0, os.path.dirname(__file__))
from net import get_json
from geo import walk_minutes, miles, CAMPUS
from address import parse
ROOT = os.path.join(os.path.dirname(__file__), "..")
SERIOUS = ("ELECTRICAL", "FIRE", "SMOKE", "CARBON", "GAS", "STRUCTURAL", "EXIT", "STAIR", "HAZARD", "VERMIN",
           "RODENT", "ROACH", "MOLD", "SEWAGE", "PLUMBING", "HEAT", "WATER HEATER", "LEAD", "WINDOW", "SECURITY", "BARS", "DOOR")

def units(p): return sum(int(p.get(f"Units{i}") or 0) for i in range(1, 6))
def beds(p): return sum(int(p.get(f"Bedrooms{i}") or 0) for i in range(1, 6))
def baths(p): return sum(int(p.get(f"Bathrooms{i}") or 0) for i in range(1, 6))

def is_candidate(p):
    uc = (p.get("UseCode") or "  ")[:2]
    if uc in ("02", "03", "04", "05", "08"): return True
    if p.get("UseType") == "Commercial" and units(p) > 0: return True
    return False

def soql_in(ids): return ",".join("'" + i + "'" for i in ids)

def fetch_lahd(apns, log=print):
    out = collections.defaultdict(list)
    ids = [a.replace("-", "") for a in apns]
    for i in range(0, len(ids), 150):
        chunk = ids[i:i + 150]
        q = {"$where": f"apn in({soql_in(chunk)})", "$limit": 50000}
        rows = get_json("https://data.lacity.org/resource/cr8f-uc4j.json?" + urllib.parse.urlencode(q), cache_hours=24, timeout=120)
        for r in rows: out[r["apn"]].append(r)
    log(f"  LAHD violation rows for {len(out)} parcels")
    return out

def fetch_ladbs_open(log=print):
    """Open LADBS code-enforcement cases in the zone ZIPs, keyed by (house number, street key)."""
    out = collections.defaultdict(list)
    for z in ("90007", "90018", "90037", "90089", "90011", "90015"):
        q = {"$where": f"starts_with(zip, '{z}')", "$limit": 50000}
        rows = get_json("https://data.lacity.org/resource/u82d-eh7z.json?" + urllib.parse.urlencode(q), cache_hours=24, timeout=120)
        for r in rows:
            n, k, _ = parse(f"{r.get('stno','')} {r.get('predir','')} {r.get('stname','')} {r.get('suffix','')}")
            if n: out[(n, k)].append(r)
    log(f"  LADBS open cases at {len(out)} addresses")
    return out

def build(log=print):
    P = json.load(open(os.path.join(ROOT, "data", "raw", "parcels.json")))
    cands = [p for p in P if is_candidate(p)]
    sfr = [p for p in P if (p.get("UseCode") or "")[:2] == "01"]
    lahd = fetch_lahd([p["APN"] for p in cands + sfr], log)
    ladbs = fetch_ladbs_open(log)
    def record(p, kind):
        apn = p["APN"]; v = lahd.get(apn.replace("-", ""), [])
        open_v = [r for r in v if str(r.get("violations_cleared", "0")) in ("0", "")]
        serious = sorted({r["violationtype"] for r in open_v if any(s in (r.get("violationtype") or "").upper() for s in SERIOUS)})
        cases = sorted({(r.get("casetype"), r.get("opendate", "")[:10]) for r in open_v})
        n, k, _ = parse(p.get("SitusAddress") or "")
        dbs = ladbs.get((n, k), [])
        u = units(p)
        rso_units = max([int(float(r.get("unitcount") or 0)) for r in v] or [0])
        return {
            "apn": apn, "address": (p.get("SitusFullAddress") or p.get("SitusAddress") or "").title(),
            "lat": p["CENTER_LAT"], "lng": p["CENTER_LON"], "zip": (p.get("SitusZIP") or "")[:5],
            "kind": kind, "use": p.get("UseDescription"), "units": u or rso_units or (1 if kind == "house" else None),
            "assessorBedrooms": beds(p) or None, "assessorBaths": baths(p) or None, "sqft": int(p.get("SQFTmain1") or 0) or None,
            "yearBuilt": int(p.get("YearBuilt1") or 0) or None,
            "walkMin": walk_minutes(p["CENTER_LAT"], p["CENTER_LON"]),
            "miles": round(miles(p["CENTER_LAT"], p["CENTER_LON"], *CAMPUS), 2),
            "safety": {"openViolations": len(open_v), "serious": serious[:12], "lahdCases": [c[0] for c in cases][:6],
                       "ladbsOpenCases": len(dbs), "ladbsTypes": sorted({d.get("aptype") for d in dbs if d.get("aptype")})},
        }
    U = [record(p, "multifamily") for p in cands]
    H = [record(p, "house") for p in sfr]
    for r in U + H:
        s = r["safety"]
        r["safety"]["flag"] = "unsafe-order" if (len(s["serious"]) >= 3 or s["ladbsOpenCases"] >= 2) else ("open-violations" if s["openViolations"] or s["ladbsOpenCases"] else "clear")
    json.dump({"multifamily": U, "houses": H}, open(os.path.join(ROOT, "data", "universe.json"), "w"))
    c = collections.Counter(r["safety"]["flag"] for r in U)
    log(f"  universe: {len(U)} multifamily buildings ({sum(r['units'] or 0 for r in U)} units), {len(H)} houses; safety {dict(c)}")
    return U, H

if __name__ == "__main__":
    build()
