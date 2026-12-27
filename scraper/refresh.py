"""One-shot refresh: python3 scraper/refresh.py [--skip-universe] [--reuse-raw]
Prints progress lines prefixed with '>>' (the web server streams them to the Refresh button)."""
import fcntl, datetime, importlib, json, os, pkgutil, re, sys, time, traceback, statistics, hashlib
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import adapters
from address import geocode, match_parcel
from geo import load_zone, in_poly, walk_minutes, miles, CAMPUS
from occupancy import analyze
from estimate import Estimator, zori
import universe as universe_mod
ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "public", "data")
HELPERS = {"__init__"}

def log(*a):
    print(">>", *a, flush=True)

def run_adapters():
    mods = [m.name for m in pkgutil.iter_modules(adapters.__path__) if m.name not in HELPERS and not m.name.startswith("_")]
    results, status = [], {}
    def one(name):
        t = time.time()
        try:
            mod = importlib.import_module("adapters." + name)
            if not hasattr(mod, "harvest"): return name, None, "helper"
            rows = mod.harvest(log=lambda *a: log(*a))
            json.dump(rows, open(os.path.join(ROOT, "data", "raw", f"{name}.json"), "w"))
            return name, rows, f"ok {len(rows)} in {time.time()-t:.0f}s"
        except Exception as e:
            traceback.print_exc()
            cached = os.path.join(ROOT, "data", "raw", f"{name}.json")
            rows = json.load(open(cached)) if os.path.exists(cached) else []
            for r in rows: r["stale"] = True
            return name, rows, f"FAILED ({e.__class__.__name__}: {e}); using {len(rows)} cached rows"
    log(f"Running {len(mods)} adapters: {', '.join(mods)}")
    with ThreadPoolExecutor(6) as ex:
        for name, rows, st in ex.map(one, mods):
            if rows is None: continue
            status[name] = st; log(f"adapter {name}: {st}")
            results += rows
    return results, status

def dedupe(rows):
    seen, signatures, out = set(), {}, []
    for r in rows:
        k = (r.get("source"), r.get("sourceId"))
        k2 = (re.sub(r"\W", "", (r.get("address") or "").lower()), r.get("beds"), r.get("rent"), r.get("isRoom"), r.get("roomType"))
        # Stable source IDs distinguish real units that share address/layout/rent.
        # Collapse a repeated ID, or a syndication copy from a different source.
        if k in seen or (r.get("recordType") != "university" and k2 in signatures
                         and r.get("source") not in signatures[k2] and r.get("rent")): continue
        seen.add(k); signatures.setdefault(k2,set()).add(r.get('source')); out.append(r)
    return out

def main(argv):
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    uni_path = os.path.join(ROOT, "data", "universe.json")
    if "--skip-universe" not in argv and (not os.path.exists(uni_path) or time.time() - os.path.getmtime(uni_path) > 7 * 86400):
        log("Rebuilding building universe (assessor parcels + LAHD/LADBS)")
        universe_mod.build(log=log)
    if "--reuse-raw" in argv:
        rows, status = [], {}
        for m in pkgutil.iter_modules(adapters.__path__):
            path=os.path.join(ROOT,"data","raw",m.name+".json")
            if m.name.startswith("_") or not os.path.exists(path):continue
            batch=json.load(open(path));rows.extend(batch);status[m.name]=f"Saved source snapshot: {len(batch)} records"
    else:
        rows, status = run_adapters()
    from location import Locator
    locator=Locator()
    from usc_details import enrich as enrich_usc
    enrich_usc(rows)
    zone = load_zone()
    # geocode + zone filter + parcel match
    clean = []
    for r in rows:
        if not r.get("address"): continue
        if not r.get("lat"):
            lat, lng, apn, how = geocode(r["address"]); r["lat"], r["lng"] = lat, lng
        if not r.get("lat"): continue
        locator.apply(r)
        if not in_poly(r["lng"], r["lat"], zone): continue
        r["recordType"] = r.get("recordType") or ("floorplan" if r["source"] in ("cdi",) else "listing")
        r["checkedAt"] = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(ROOT,"data","raw",r["source"]+".json"))).isoformat(timespec="seconds") if os.path.exists(os.path.join(ROOT,"data","raw",r["source"]+".json")) else datetime.datetime.now().isoformat(timespec="seconds")
        r["walkMin"] = walk_minutes(r["lat"], r["lng"]); r["miles"] = round(miles(r["lat"], r["lng"], *CAMPUS), 2)
        r.setdefault("priceBasis", "room" if r.get("isRoom") else "unit")
        if not r.get("sqft"):
            m = re.search(r"([\d,]{3,5})\s*(?:sq\.?\s*ft|sf|square feet)", (r.get("unitSpecs") or "") + " " + (r.get("headline") or ""), re.I)
            if m and 150 <= int(m.group(1).replace(",", "")) <= 8000: r["sqft"] = int(m.group(1).replace(",", ""))
        if r.get("address"): r["address"] = __import__("html").unescape(r["address"])
        if r.get("rent") is not None and r["rent"] < 300: r["rentText"] = r.get("rentText") or str(r["rent"]); r["rent"] = None
        clean.append(r)
    known = [r for r in clean if r.get("status") in ("waitlist", "unavailable")]
    clean = [r for r in clean if r.get("status") not in ("waitlist", "unavailable")]
    rows = dedupe(clean)
    log(f"{len(rows)} in-zone housing records after location matching and deduplication")
    for r in rows:
        r["occupancy"] = analyze(r, [])
        r.pop("rawText", None)
    from sharing import enrich as enrich_sharing
    enrich_sharing(rows)
    finish(rows, known, status, argv, t0)


def finish(rows, known, status, argv=(), t0=None, generated=None):
    """Estimates, buildings, coverage counts and the facts-only publish."""
    t0 = t0 or time.time()
    U = json.load(open(os.path.join(ROOT, "data", "universe.json")))
    from usc_details import property_key
    from quality import enrich_prices
    from pricing import enrich
    enrich(rows)
    est = Estimator(rows, zori(log))
    for r in rows:
        if r.get('recordType') == 'property' or r.get('priceBasisUnconfirmed') or r.get('priceExpired'):
            r.pop('estimate', None)
        elif not r.get("rent") and not r.get("catalogRate") and not r.get("publishedRate") and not r.get("estimate"):
            if r.get("isRoom"): r["estimate"] = est.room_estimate(r.get("roomType"), r.get("priceBasis"))
            else: r["estimate"] = est.unit(r.get("beds"), (re.search(r"\b(9\d{4})\b", r.get("address") or "") or [None, None])[1],r.get("lat"),r.get("lng"))
        r["id"] = hashlib.sha1(f"{r['source']}|{r['sourceId']}".encode()).hexdigest()[:12]
    enrich_prices(rows)
    # buildings: universe + listed houses
    by_apn = {}
    for r in rows: by_apn.setdefault(property_key(r), []).append(r)
    buildings = []
    houses = {h["apn"]: h for h in U["houses"]}
    for b in U["multifamily"]:
        b = dict(b); ls = by_apn.pop(b["apn"], [])
        b["listingIds"] = [l["id"] for l in ls]
        b["operators"] = sorted({l.get("operator") for l in ls if l.get("operator")})
        b["names"] = sorted({l.get("propertyName") for l in ls if l.get("propertyName")})
        if not ls:
            ab = b.get("assessorBedrooms"); u = b.get("units") or 1
            avg = round(ab / u) if ab else 2
            b["estimate"] = est.unit(avg, b.get("zip"),b.get("lat"),b.get("lng")); b["estimate"]["beds"] = avg
        buildings.append(b)
    for key, ls in by_apn.items():
        h = houses.get(key)
        if h: b = dict(h); b["kind"] = "house"
        else:
            l0 = ls[0]
            b = {"apn": l0.get('apn') if key.startswith('usc:') else key if not key.startswith("geo:") else None, "address": l0["address"].split(",")[0], "lat": l0["lat"], "lng": l0["lng"],
                 "kind": "unmatched", "units": None, "walkMin": l0["walkMin"], "miles": l0["miles"], "safety": {"flag": "unknown"}}
        if key.startswith('usc:'):
            b['id']=key; b['kind']='university'
        b["listingIds"] = [l["id"] for l in ls]
        b["operators"] = sorted({l.get("operator") for l in ls if l.get("operator")})
        b["names"] = sorted({l.get("propertyName") for l in ls if l.get("propertyName")})
        buildings.append(b)
    kb = {}
    for k in known:
        kb.setdefault(k.get("apn"), []).append({"operator": k.get("operator"), "name": k.get("propertyName"), "url": k.get("url"), "note": k.get("availableText"), "beds": k.get("beds")})
    for b in buildings:
        if b.get("apn") in kb: b["knownOperators"] = kb.pop(b["apn"])
    for i, b in enumerate(buildings): b["id"] = b.get('id') if b.get('kind')=='university' else b.get("apn") or f"b{i}"
    bid = {lid: b["id"] for b in buildings for lid in b["listingIds"]}
    for r in rows: r["buildingId"] = bid.get(r["id"])
    # coverage
    mf = [b for b in buildings if b["kind"] == "multifamily"]
    rental_ids={r['id'] for r in rows if r.get('recordType')=='listing'}
    rental_apns={a for r in rows if r.get('recordType')=='listing' for a in r.get('parcelApns',[])}
    linked_apns={a for r in rows for a in r.get('parcelApns',[])}
    listed_mf = [b for b in mf if b['apn'] in rental_apns]
    cov = {
        "generated": generated or datetime.datetime.now().isoformat(timespec="seconds"),
        "universeBuildings": len(mf), "universeUnits": sum(b.get("units") or 0 for b in mf),
        "buildingsWithLiveListings": len(listed_mf),
        "buildingsOperatorKnownNoVacancy": sum(1 for b in mf if not b["listingIds"] and b.get("knownOperators")), "housesWithLiveListings": sum(1 for b in buildings if b["kind"] == "house"),
        "unmatchedListingLocations": sum(1 for b in buildings if b["kind"] == "unmatched"),
        "records": len(rows), "listings": len(rows),
        "rentalOfferings":sum(r.get('recordType')=='listing' for r in rows),
        "floorplanRecords":sum(r.get('recordType')=='floorplan' for r in rows),
        "propertyCatalogRecords":sum(r.get('recordType')=='property' for r in rows),
        "universityRoomTypes":sum(r.get('recordType')=='university' for r in rows),
        "universityBuildings":len({r['propertyName'] for r in rows if r.get('recordType')=='university'}),
        "verifiedParcelRecords":sum(r.get('locationEvidence',{}).get('verifiedParcel',False) for r in rows),
        "recordsWithPricingReferences":sum(bool(r.get('priceReferences')) for r in rows),
        "parcelShapes":len(json.load(open(os.path.join(ROOT,"data","parcel_shapes.geojson")))["features"]),
        "buildingsWithAnyRecord":sum(b['apn'] in linked_apns for b in mf), "listingsWithPostedPrice": sum(1 for r in rows if r.get("rent")),
        "listingsWithFloorplan": sum(1 for r in rows if r.get("floorplanImages")),
        "listingsWithTour": sum(1 for r in rows if r.get("tours")),
        "occupancyConfidence": {k: sum(1 for r in rows if r["occupancy"]["confidence"] == k) for k in ("stated", "floorplan", "size", "legal")},
        "hiddenCapacity": sum(1 for r in rows if r["occupancy"]["hiddenCapacity"]),
        "needsVerification": sum(1 for r in rows if r["occupancy"]["needsVerification"]),
        "adapters": status, "seconds": round(time.time() - t0),
        "zori": est.z,
    }
    portfolio_status=os.path.join(ROOT,'data/raw/portfolio-status.json')
    if os.path.exists(portfolio_status):
        with open(portfolio_status) as f:cov['portfolioDiscovery']=json.load(f)
        issues=sum(len(v.get('errors',[])) for v in cov['portfolioDiscovery'].values())
        if issues:cov['adapters']['portfolios']=cov['adapters'].get('portfolios','')+f'; {issues} public pages need review (see discovery details)'
    sys.path.insert(0,ROOT)
    from webdata import publish, atomic
    from pathlib import Path
    atomic(Path(OUT)/'coverage.json',cov)
    publish(OUT,rows,buildings,cov['generated'])
    import shutil; shutil.copy(os.path.join(ROOT, "data", "dps_zone.geojson"), os.path.join(OUT, "dps_zone.geojson"))
    if '--data-only' not in argv:
        try:
            import report; report.write(cov, buildings, rows)
        except Exception as e:
            log(f"coverage report failed: {e}")
    log(f"DONE: {len(rows)} housing records across {len(listed_mf)} apartment buildings + {cov['housesWithLiveListings']} houses; "
        f"{cov['listingsWithFloorplan']} with floor plans, {cov['listingsWithTour']} with tours; {cov['seconds']}s")

if __name__ == "__main__":
    # One lock shared by command-line runs and the web Refresh button.
    with open(os.path.join(ROOT, "data", "raw", ".refresh.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("A refresh is already running; leaving it to finish.")
            sys.exit(1)
        main(sys.argv[1:])
