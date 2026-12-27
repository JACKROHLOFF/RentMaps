"""Stage 4: one feature table for training (posted rents now, plus optional dated history) and prediction
(unpriced listings + every 'no listing' building, for both an immediate and a fall pre-lease start).
Target = log(monthly rent in today's dollars), indexed by in-zone Zillow ZORI."""
import os, re, math, datetime, statistics, collections, numpy as np, pandas as pd
from common import ROOT, p, load, log, mark, apn10
from geo import miles, CAMPUS, walk_minutes, _pip
from address import match_parcel
from observations import metadata, observation_date, normalized_url, finalize, SCHEMA

def model_basis(r):
    """What one price buys: 'unit' (whole unit), 'room' (one person, private bedroom) or 'shared' (one person, shared
    bedroom). Sources label a private bedroom as 'room' or 'bed'; this keeps those together and shared beds apart."""
    b = r.get("priceBasis") or ("room" if r.get("isRoom") else "unit")
    if b == "unit": return "unit"
    if r.get("roomType") == "shared" or b == "person" or (b == "bed" and r.get("roomType") != "private"): return "shared"
    return "room"

TODAY = datetime.date.today()
POI = {  # approximate public coordinates
    "expo_vermont": (34.0182, -118.2915), "expo_park_usc": (34.0182, -118.2856), "jefferson_usc": (34.0221, -118.2783),
    "st23": (34.0289, -118.2740), "usc_village": (34.0254, -118.2852), "greek_row": (34.0273, -118.2850),
    "tommy_trojan": CAMPUS, "lorenzo_trader_joes": (34.0270, -118.2740),
}
FWY_110_LNG = -118.2735; FWY_10_LAT = 34.0365
LUX = ("quartz", "stainless", "renovated", "remodeled", "brand new", "hardwood", "granite", "luxury", "modern", "designer",
       "in-unit washer", "rooftop", "gym", "pool", "smart lock", "central air", "a/c", "balcony", "new construction")
DATED = ("carpet", "wall unit", "as-is", "as is", "older", "window unit", "shared bathroom", "coin laundry", "street parking only")

def qclass(q):
    if not q: return np.nan, np.nan
    m = re.match(r"([A-D])(\d+(?:\.\d+)?)", str(q).strip().upper())
    return (("DCBA".index(m.group(1)) + 1.0, float(m.group(2))) if m else (np.nan, np.nan))

def season(avail, date_obs=None):
    """months between observation date and move-in; fall pre-lease indicator."""
    ref = date_obs or TODAY
    if not avail: return np.nan, 0
    try: a = datetime.date.fromisoformat(avail[:10])
    except ValueError: return np.nan, 0
    months = (a.year - ref.year) * 12 + a.month - ref.month
    return max(months, 0), int(a.month in (6, 7, 8, 9) and months >= 3)

class Ctx:
    def __init__(self):
        self.parcels = {x["APN"]: x for x in load(os.path.join(ROOT, "data", "raw", "parcels.json"), [])}
        e = load(p("enrich.json"), {}) or {}
        self.ass = e.get("assessor", {}); self.permits = e.get("permits", {}); self.aff = e.get("affordable", {})
        cr = e.get("crime", [])
        self.crime = np.array([(c[0], c[1], 1.0 if c[2] == "Person" else 0.0) for c in cr]) if cr else np.zeros((0, 3))
        h = load(p("history.json"), {}) or {}
        self.zori = h.get("zori", {})
        self.zori_now = self.zori[max(self.zori)] if self.zori else None
        # Legacy embeddings can contain the target price and their PCA was not persisted.
        U = load(os.path.join(ROOT, "data", "universe.json"), {}) or {}
        self.safety = {b["apn"]: b.get("safety", {}) for b in U.get("multifamily", []) + U.get("houses", [])}
        S = load(os.path.join(ROOT, "data", "parcel_shapes.geojson"), {}) or {}
        self.shapes = []
        for ft in S.get("features", []):
            gm = ft["geometry"]; polys = [gm["coordinates"]] if gm["type"] == "Polygon" else gm["coordinates"]
            for poly in polys:
                self.shapes.append((ft["properties"]["apn"], np.asarray(poly[0], float), [np.asarray(h, float) for h in poly[1:]]))
        self.bbox = np.array([[s[1][:, 0].min(), s[1][:, 0].max(), s[1][:, 1].min(), s[1][:, 1].max()] for s in self.shapes]) if self.shapes else np.zeros((0, 4))
    def pip(self, lat, lng):
        """APN of the county parcel polygon containing a point. Used for RentCast geocodes and CV grouping only;
        it never becomes a listing's published parcel claim."""
        if lat is None or lng is None or lat != lat or not len(self.bbox): return None
        for i in np.where((self.bbox[:, 0] <= lng) & (lng <= self.bbox[:, 1]) & (self.bbox[:, 2] <= lat) & (lat <= self.bbox[:, 3]))[0]:
            apn, sh, holes = self.shapes[i]
            if _pip(lng, lat, sh) and not any(_pip(lng, lat, h) for h in holes): return apn
        return None
    def index(self, ym):
        if not self.zori or not ym: return 1.0
        ks = sorted(self.zori); k = ym if ym in self.zori else (ks[0] if ym < ks[0] else max(x for x in ks if x <= ym))
        return self.zori_now / self.zori[k]
    def crime_near(self, lat, lng, r_m):
        if not len(self.crime): return np.nan, np.nan
        dy = (self.crime[:, 0] - lat) * 110540; dx = (self.crime[:, 1] - lng) * 92300
        m = (dx * dx + dy * dy) <= r_m * r_m
        return float(m.sum()), float(self.crime[m, 2].sum())

def feats(ctx, r, obs_date=None):
    lat, lng = r.get("lat"), r.get("lng")
    apn = r.get("apn") or ((match_parcel(r["address"]) or {}).get("APN") if r.get("address") else None)
    par = ctx.parcels.get(apn, {}); ass = ctx.ass.get(apn, {}); per = ctx.permits.get(apn, {})
    units = sum(int(par.get(f"Units{i}") or 0) for i in range(1, 6)) or np.nan
    bedsP = sum(int(par.get(f"Bedrooms{i}") or 0) for i in range(1, 6)) or np.nan
    val = (float(ass.get("Roll_LandValue") or 0) + float(ass.get("Roll_ImpValue") or 0)) or np.nan
    base = int(ass.get("Roll_ImpBaseYear") or ass.get("Roll_LandBaseYear") or 0) or np.nan
    yb = int(par.get("YearBuilt1") or ass.get("YearBuilt1") or 0) or np.nan
    qa, qn = qclass(ass.get("QualityClass1"))
    t = " ".join(str(r.get(k) or "") for k in ("headline", "unitSpecs", "description", "text")) + " " + " ".join(a if isinstance(a, str) else " ".join(map(str, a.values())) if isinstance(a, dict) else str(a) for a in (r.get("amenities") or []))
    t += " " + " ".join(r.get("features") or [])  # published facts carry tags instead of the landlord's text
    flags = r.get("amenityFlags") or {}
    tl = t.lower()
    beds = r.get("beds"); baths = r.get("baths"); sqft = r.get("sqft")
    rooms = [x for x in (r.get("floorplanRooms") or []) if re.search(r"bed|br\b|bdrm|master|primary", x.get("label", ""), re.I) and x.get("sqft")]
    occ = (r.get("occupancy") or {}).get("real") or {}
    basis = model_basis(r)
    months, fall = season(r.get("available"), obs_date)
    c150, cp150 = crime_near(ctx, lat, lng, 150) if lat else (np.nan, np.nan)
    c400, cp400 = crime_near(ctx, lat, lng, 400) if lat else (np.nan, np.nan)
    saf = ctx.safety.get(apn, {})
    f = {
        "basis_unit": int(basis == "unit"), "basis_room": int(basis == "room"), "basis_bed": int(basis == "shared"),
        "shared": int(r.get("roomType") == "shared"),
        "beds": beds if beds is not None else np.nan, "baths": baths if baths else np.nan, "sqft": sqft or np.nan,
        "sqft_per_bed": (sqft / max(beds, 1)) if sqft and beds is not None else np.nan,
        "bath_per_bed": (baths / max(beds, 1)) if baths and beds is not None else np.nan,
        "fp_bedroom_mean": statistics.mean(x["sqft"] for x in rooms) if rooms else np.nan,
        "fp_bedroom_max": max(x["sqft"] for x in rooms) if rooms else np.nan,
        "occ_max": occ.get("max") or np.nan, "occ_min": occ.get("min") or np.nan,
        "private_bath": int("private bathroom" in tl or bool(re.search(r"private (?:bath|bathroom|ensuite)|en[- ]suite", tl))),
        "furnished": int(r.get("furnished") is True or flags.get("furnished") is True or (bool(re.search(r"\bfurnished\b", tl)) and "unfurnished" not in tl)),
        "utilities": float(r["utilitiesIncluded"]) if isinstance(r.get("utilitiesIncluded"), bool) else np.nan,
        "utilities_known": int(isinstance(r.get("utilitiesIncluded"), bool)),
        "laundry_unit": int(flags.get("laundry") is True or bool(re.search(r"in[- ]unit (?:washer|laundry)|w/d in|washer (?:and|&) dryer in", tl))),
        "parking": int(bool(r.get("parking")) or flags.get("parking") is True or "parking" in tl or "garage" in tl), "pets": int(flags.get("pets") is True or bool(re.search(r"pets? (?:ok|allowed|friendly)", tl))),
        "lux": sum(w in tl for w in LUX), "dated": sum(w in tl for w in DATED),
        "n_photos": r.get("photoCount") or 0, "has_fp": int(bool(r.get("hasFloorplan"))), "has_tour": int(bool(r.get("tours"))),
        "months_to_move": months, "fall_prelease": fall,
        "lat": lat or np.nan, "lng": lng or np.nan, "dist_campus": miles(lat, lng, *CAMPUS) if lat else np.nan,
        "walk_min": walk_minutes(lat, lng) if lat else np.nan, "north": int(bool(lat and lat > CAMPUS[0] + .004)),
        "bearing": math.atan2((lat or 0) - CAMPUS[0], (lng or 0) - CAMPUS[1]) if lat else np.nan,
        "d_fwy110": abs((lng or 0) - FWY_110_LNG) * 92.3 if lng else np.nan, "d_fwy10": abs((lat or 0) - FWY_10_LAT) * 110.5 if lat else np.nan,
        "crime150": c150, "crime150_person": cp150, "crime400": c400, "crime400_person": cp400,
        "units": units, "parcel_beds_per_unit": bedsP / units if units == units and bedsP == bedsP else np.nan,
        "year_built": yb, "new_build": int(yb == yb and yb >= 2010), "rso": int(yb == yb and yb < 1979 and units == units and units >= 2),
        "value_per_unit": val / units if val == val and units == units else np.nan, "value_per_bed": val / bedsP if val == val and bedsP == bedsP else np.nan,
        "base_year": base, "recent_sale": int(base == base and base >= TODAY.year - 8),
        "quality_letter": qa, "quality_num": qn, "eff_year": int(ass.get("EffectiveYear1") or 0) or np.nan,
        "bldg_sqft": float(par.get("SQFTmain1") or 0) or np.nan,
        "sqft_per_unit": (sum(float(par.get(f"SQFTmain{i}") or 0) for i in range(1, 6)) / units) if units == units and par.get("SQFTmain1") else np.nan,
        "permit_n": per.get("n", 0), "permit_val_per_unit": per.get("valuation", 0) / units if units == units else np.nan,
        "remodel_val_per_unit": per.get("remodel_val", 0) / units if units == units else np.nan,
        "permit_added_units": per.get("added_units", 0), "permit_bedroom_adds": per.get("bedroom_adds", 0), "adu": per.get("adu", 0),
        "affordable": int(apn10(apn) in ctx.aff or bool(r.get("affordable"))),
        "violations": saf.get("openViolations", 0) or 0, "is_house": int((par.get("UseCode") or "")[:2] == "01"),
    }
    for d, xy in POI.items(): f["d_" + d] = miles(lat, lng, *xy) if lat else np.nan
    return f, apn

def group_key(apn, r): return apn or f"geo:{round(r.get('lat') or 0, 4)},{round(r.get('lng') or 0, 4)}"

def build():
    ctx = Ctx(); rows = []
    L = load(os.path.join(ROOT, "public", "data", "listings.json"), {}).get("listings", [])
    for r in L:
        if not r.get("lat"): continue
        observed, _ = observation_date(r)
        obs_day = datetime.date.fromisoformat(observed[:10]) if observed and len(observed) >= 10 else None
        f, apn = feats(ctx, r, obs_date=obs_day)
        rent = r.get("rent") if isinstance(r.get("rent"), (int, float)) and r["rent"] > 0 else None
        idx = ctx.index(observed[:7]) if observed else 1.0
        age = max(0, (TODAY - obs_day).days / 365.25) if obs_day else 0.0
        rows.append({**f, "_id": r["id"], "_kind": "current", "_group": group_key(apn, r), "_apn": apn, "_operator": r.get("operator") or r.get("source"),
                     "_basis": model_basis(r), "_beds": r.get("beds"),
                     "_rent": rent * idx if rent else None, "_y": math.log(rent * idx) if rent else np.nan, "_w": 0.5 ** (age / 2),
                     "_addr": r.get("address"), **metadata(r, apn=apn)})
    by_id = {r["id"]: r for r in L}
    by_url = collections.defaultdict(list)
    for r in L: by_url[normalized_url(r.get('url'))].append(r)
    # dated snapshots saved by every refresh (data/history/YYYY-MM-DD.json); today's equals the current rows
    import glob as _g
    for fpath in sorted(_g.glob(os.path.join(ROOT, "data", "history", "*.json"))):
        snap = load(fpath, {}) or {}; ds = snap.get("date", "")
        if not ds or ds >= TODAY.isoformat(): continue
        d = datetime.date.fromisoformat(ds); idx = ctx.index(ds[:7]); yrs = (TODAY - d).days / 365.25
        for s in snap.get("rows", []):
            if not s.get("lat") or not s.get("rent") or not (300 <= s["rent"] <= 30000): continue
            # Carry explicit contract evidence into old compact snapshots, never current price/dates.
            live = by_id.get(s.get('id'), {})
            s = {**{k: live[k] for k in ('sourceId', 'rentText', 'priceBasisUnconfirmed', 'recordType', 'catalogRate', 'publishedRate') if k in live}, **s}
            f, apn = feats(ctx, s, obs_date=d)
            rows.append({**f, "_id": f"snap:{s.get('id')}|{ds}", "_kind": "history", "_group": group_key(s.get("apn") or apn, s), "_apn": s.get("apn") or apn,
                         "_operator": s.get("operator") or s.get("source"), "_basis": model_basis(s),
                         "_beds": s.get("beds"), "_rent": s["rent"] * idx, "_y": math.log(s["rent"] * idx), "_w": 0.7 * 0.5 ** (yrs / 2.0),
                         "_addr": s.get("address"), **metadata(s, ds, apn=apn)})
    # RentCast active + inactive listings with dated price history (ml/rentcast.py)
    for s in load(p("rentcast.json"), []) or []:
        if not s.get("lat") or not s.get("rent"): continue
        apn = s.get("apn") or ctx.pip(s["lat"], s["lng"])
        s = {**s, "apn": apn}
        ym = s["date"]; d = datetime.date(int(ym[:4]), int(ym[5:7]), 15)
        idx = ctx.index(ym); yrs = max(0.0, (TODAY - d).days / 365.25)
        f, apn = feats(ctx, s, obs_date=d)
        rows.append({**f, "_id": f"rc:{s['url']}|{ym}|{s['rent']}", "_kind": "history", "_group": group_key(s.get("apn") or apn, s),
                     "_apn": s.get("apn") or apn, "_operator": "unknown", "_basis": "unit", "_beds": s.get("beds"),
                     "_rent": s["rent"] * idx, "_y": math.log(s["rent"] * idx), "_w": 0.7 * 0.5 ** (yrs / 2.0),
                     "_addr": s.get("address"), **metadata(s, ym, apn=apn)})
    H = load(p("history.json"), {}).get("obs", [])
    for h in H:
        if not h.get("lat") or not h.get("rent"): continue
        candidates = by_url.get(normalized_url(h.get('url')), [])
        live = by_id.get(h.get('currentId')) or (candidates[0] if len(candidates) == 1 else None)
        alias = metadata(live, apn=live.get('buildingId')) if live else None
        ym = h["date"]; d = datetime.date(int(ym[:4]), int(ym[5:7]), 15)
        f, apn = feats(ctx, {**h, "id": None}, obs_date=d)
        idx = ctx.index(ym); yrs = (TODAY - d).days / 365.25
        rows.append({**f, "_id": "h:" + h["url"] + "|" + ym, "_kind": "history", "_group": group_key(h.get("apn") or apn, h),
                     "_apn": h.get("apn") or apn, "_operator": h.get("operator"), "_basis": model_basis(h),
                     "_beds": h.get("beds"), "_rent": h["rent"] * idx, "_y": math.log(h["rent"] * idx), "_w": 0.5 ** (yrs / 2.0),
                     "_addr": h.get("address"), **metadata(h, ym, apn=apn, alias=alias)})
    B = load(os.path.join(ROOT, "public", "data", "buildings.json"), {}).get("buildings", [])
    for b in B:
        if b.get("listingIds") or b.get("kind") != "multifamily": continue
        u = b.get("units") or 1; ab = b.get("assessorBedrooms")
        beds = max(0, min(8, round(ab / u))) if ab else 2
        for tag, avail in (("now", TODAY.isoformat()), ("fall", f"{TODAY.year + (1 if TODAY.month >= 6 else 0)}-08-15")):
            r = {"apn": b.get("apn"), "lat": b["lat"], "lng": b["lng"], "beds": beds, "baths": None, "sqft": None,
                 "priceBasis": "unit", "available": avail, "address": b.get("address")}
            f, apn = feats(ctx, r)
            rows.append({**f, "_id": f"bldg:{b['id']}:{tag}", "_kind": "building", "_group": b.get("apn") or b["id"], "_apn": b.get("apn"),
                         "_operator": (b.get("knownOperators") or [{}])[0].get("operator"), "_basis": "unit", "_beds": beds, "_rent": None, "_y": np.nan, "_w": 0.0,
                         "_addr": b.get("address"), **metadata(r, apn=apn)})
    df = pd.DataFrame(rows)
    df["_operator"] = df["_operator"].fillna("unknown").astype(str)
    df["_why"] = df["_why"].fillna("").astype(str); df["_src"] = df["_src"].fillna("").astype(str)
    # No global MAD trimming: plausible extremes belong in evaluation too.
    # Utilities, occupancy, age and affordable status never invalidate an observed rent.
    df = finalize(df)
    # target per bedroom-equivalent: whole units are divided by max(beds, 1); rooms/beds are already per person
    df["_off"] = np.where(df["_basis"] == "unit", np.log(df["beds"].fillna(1).clip(lower=1)), 0.0)
    df["_t"] = df["_y"] - df["_off"]
    # CV group: documented parcel, else the parcel polygon under the point, so one building never sits in two folds.
    # Building and operator premiums are NOT computed here: train.py fits them inside each fold (no label leakage).
    df["_cvgroup"] = [a if isinstance(a, str) and a else (ctx.pip(la, ln) or g) for a, la, ln, g in zip(df["_apn"], df["lat"], df["lng"], df["_group"])]
    # Nominal prices and full evidence dates survive alongside indexed training targets.
    df.to_parquet(p("dataset.parquet"), index=False)
    from common import save
    summary = {"schema": SCHEMA, "builtAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "rows": len(df), "trainingRows": int(df['_train'].sum()),
               "trainingBySource": df.loc[df['_train'], '_src'].value_counts().to_dict(),
               "exclusions": df.loc[~df['_train'], '_why'].value_counts().to_dict(),
               "trainingWithUnknownUtilities": int((df['_train'] & df['utilities'].isna()).sum()),
               "trainingWithUnknownDates": int((df['_train'] & ~df['_date_known']).sum()),
               "featurePolicy": "structured; no cached text/image vectors; unknown utilities retained"}
    save(summary, p('dataset-quality.json'))
    ex = df.loc[df["_y"].notna() & ~df["_train"], "_why"].value_counts().to_dict()
    log(f"dataset: {int(df['_train'].sum())} training rows ({int((df['_train'] & (df['_kind']=='history')).sum())} historical), "
        f"{int(df['_y'].isna().sum())} rows to predict, {len([c for c in df.columns if not c.startswith('_')])} features; excluded {ex}")
    mark("dataset")
    return df

def crime_near(ctx, lat, lng, r): return ctx.crime_near(lat, lng, r)

if __name__ == "__main__":
    build()
