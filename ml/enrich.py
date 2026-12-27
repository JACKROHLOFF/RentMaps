"""Stage 1: download unconventional public predictors, keyed by APN or location.
  - assessor roll values (land/improvement value, base year, quality class, effective year)
  - LADBS permits since 2015 (renovation spend, added units/bedrooms)
  - LAPD NIBRS incidents last 12 months (block-level safety)
  - LAHD affordable-housing project parcels (income-restricted)
Writes data/ml/enrich.json. Each source is optional; failures are logged and skipped."""
import json, urllib.parse, datetime, collections
from common import ROOT, p, load, save, log, apn10, mark
from net import get_json
import os

PARCEL_URL = "https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0/query"

def assessor(apns):
    out = {}
    F = "APN,Roll_LandValue,Roll_ImpValue,Roll_LandBaseYear,Roll_ImpBaseYear,QualityClass1,EffectiveYear1,YearBuilt1,SQFTmain1,Shape.STArea()"
    for i in range(0, len(apns), 80):
        chunk = apns[i:i + 80]
        q = {"where": "APN IN (" + ",".join(f"'{a}'" for a in chunk) + ")", "outFields": F, "returnGeometry": "false", "f": "json"}
        try:
            d = get_json(PARCEL_URL + "?" + urllib.parse.urlencode(q), cache_hours=24 * 30, timeout=120)
            for f in d.get("features", []): out[f["attributes"]["APN"]] = f["attributes"]
        except Exception as e: log("  assessor chunk failed", e)
    return out

def permits(apns):
    """LADBS 'Building Permits Feb'15-Present' (6q2s-9pnn) by assessor book/page/parcel."""
    want = {}
    for a in apns:
        parts = a.split("-")
        if len(parts) == 3: want[(parts[0], parts[1], parts[2])] = a
    books = sorted({k[0] for k in want})
    out = collections.defaultdict(lambda: {"n": 0, "valuation": 0.0, "remodel_val": 0.0, "added_units": 0, "bedroom_adds": 0, "latest": None, "adu": 0})
    for b in books:
        off = 0
        while True:
            q = {"$where": f"assessor_book='{b}'", "$limit": 50000, "$offset": off,
                 "$select": "assessor_book,assessor_page,assessor_parcel,issue_date,valuation,permit_type,permit_sub_type,work_description,of_residential_dwelling_units"}
            try: rows = get_json("https://data.lacity.org/resource/6q2s-9pnn.json?" + urllib.parse.urlencode(q), cache_hours=24 * 30, timeout=180)
            except Exception as e: log("  permits book", b, "failed", e); break
            for r in rows:
                k = (r.get("assessor_book", "").strip(), r.get("assessor_page", "").strip().zfill(3), r.get("assessor_parcel", "").strip().zfill(3))
                a = want.get(k)
                if not a: continue
                o = out[a]; v = float(r.get("valuation") or 0); wd = (r.get("work_description") or "").lower()
                o["n"] += 1; o["valuation"] += v
                if any(w in wd for w in ("remodel", "renovat", "kitchen", "bath", "interior", "alteration", "repair")) or "alter" in (r.get("permit_type") or "").lower():
                    o["remodel_val"] += v
                if "bedroom" in wd: o["bedroom_adds"] += 1
                if "adu" in wd or "accessory dwelling" in wd: o["adu"] += 1
                try: o["added_units"] += max(0, int(float(r.get("of_residential_dwelling_units") or 0)))
                except ValueError: pass
                d = (r.get("issue_date") or "")[:10]
                if d and (o["latest"] is None or d > o["latest"]): o["latest"] = d
            if len(rows) < 50000: break
            off += 50000
    return dict(out)

def crime(bbox):
    """NIBRS offences in the zone bbox, last 12 months, at 1/100-degree-block resolution."""
    since = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
    lat0, lon0, lat1, lon1 = bbox
    pts, off = [], 0
    while True:
        q = {"$where": f"date_occ >= '{since}' AND hndrdth_lat between {lat0} and {lat1} AND hndrdth_lon between {lon0} and {lon1}",
             "$select": "hndrdth_lat,hndrdth_lon,crime_against,nibr_description", "$limit": 50000, "$offset": off}
        try: rows = get_json("https://data.lacity.org/resource/k7nn-b2ep.json?" + urllib.parse.urlencode(q), cache_hours=24 * 7, timeout=180)
        except Exception as e: log("  crime failed", e); break
        for r in rows:
            try: pts.append((float(r["hndrdth_lat"]), float(r["hndrdth_lon"]), r.get("crime_against") or "", r.get("nibr_description") or ""))
            except (KeyError, ValueError, TypeError): pass
        if len(rows) < 50000: break
        off += 50000
    return pts

def affordable():
    try:
        rows = get_json("https://data.lacity.org/resource/mymu-zi3s.json?$limit=50000&$select=apn,name,site_units,project_total_units,housing_type", cache_hours=24 * 30, timeout=120)
        return {apn10(r.get("apn")): r for r in rows if r.get("apn")}
    except Exception as e:
        log("  affordable failed", e); return {}

def main():
    parcels = load(os.path.join(ROOT, "data", "raw", "parcels.json"), [])
    apns = sorted({x["APN"] for x in parcels if x.get("APN")})
    lats = [x["CENTER_LAT"] for x in parcels if x.get("CENTER_LAT")]; lons = [x["CENTER_LON"] for x in parcels if x.get("CENTER_LON")]
    bbox = (min(lats) - .005, min(lons) - .005, max(lats) + .005, max(lons) + .005)
    out = load(p("enrich.json"), {}) or {}
    if not out.get("assessor"): log("assessor roll values for", len(apns), "parcels"); out["assessor"] = assessor(apns); save(out, p("enrich.json"))
    if not out.get("permits"): log("LADBS permits"); out["permits"] = permits(apns); save(out, p("enrich.json"))
    if not out.get("crime"): log("LAPD NIBRS incidents"); out["crime"] = crime(bbox); save(out, p("enrich.json"))
    if not out.get("affordable"): log("LAHD affordable projects"); out["affordable"] = affordable(); save(out, p("enrich.json"))
    log(f"enrich: assessor {len(out['assessor'])}, permits {len(out['permits'])}, crime pts {len(out['crime'])}, affordable {len(out['affordable'])}")
    mark("enrich")

if __name__ == "__main__":
    main()
