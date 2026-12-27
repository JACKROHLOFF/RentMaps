"""Rent estimates for buildings/units with no posted price.
Model: comparable posted whole-unit listings inside the zone with the same bedroom
count (median + IQR), nudged by the ZIP's Zillow ZORI relative to the zone average.
Falls back to ZORI-scaled per-bedroom ratios when a bedroom count has <4 comps."""
import csv, io, json, os, statistics, sys
sys.path.insert(0, os.path.dirname(__file__))
from net import fetch
ROOT = os.path.join(os.path.dirname(__file__), "..")
ZIPS = ("90007", "90018", "90037", "90089", "90011", "90015")

def zori(log=print):
    path = os.path.join(ROOT, "data", "raw", "zori.json")
    try:
        s, b, _ = fetch("https://files.zillowstatic.com/research/public_csvs/zori/Zip_zori_uc_sfrcondomfr_sm_month.csv", cache_hours=24 * 7, timeout=180)
        rows = list(csv.reader(io.StringIO(b)))
        h = rows[0]; out = {"month": h[-1], "zip": {}}
        for r in rows[1:]:
            if r[2] in ZIPS:
                v = next((float(x) for x in reversed(r[9:]) if x), None)
                if v: out["zip"][r[2]] = round(v)
        json.dump(out, open(path, "w"))
        log(f"  ZORI {out['month']}: {out['zip']}")
        return out
    except Exception as e:
        log(f"  ZORI download failed ({e}); using cached")
        return json.load(open(path)) if os.path.exists(path) else {"month": None, "zip": {}}

def q(vals, p):
    vals = sorted(vals); k = (len(vals) - 1) * p; f = int(k); c = min(f + 1, len(vals) - 1)
    return vals[f] + (vals[c] - vals[f]) * (k - f)

class Estimator:
    def __init__(self, listings, z):
        self.z = z; zz = [v for v in z["zip"].values()]
        self.zavg = statistics.mean(zz) if zz else None
        from address import parse
        groups={}
        for l in listings:
            if l.get('rent') and not l.get('isRoom') and l.get('priceBasis','unit')=='unit' and l.get('beds') is not None and 500<l['rent']<30000 and not l.get('stale'):
                key=(l.get('apn') or parse(l.get('buildingAddress') or l.get('address'))[:2],min(l['beds'],8))
                groups.setdefault(key,[]).append(l)
        self.by_beds={};self.unit_examples={}
        for (_,beds),records in groups.items():
            median=statistics.median(x['rent'] for x in records)
            example=min(records,key=lambda x:abs(x['rent']-median))
            self.by_beds.setdefault(beds,[]).append(median)
            self.unit_examples.setdefault(beds,[]).append((median,example))
        self.per_bed = {}
        allpb = [r / max(b, 1) for b, rs in self.by_beds.items() for r in rs]
        self.per_bed_med = statistics.median(allpb) if allpb else 1100
        self.room_groups={}
        for l in listings:
            if l.get('isRoom') and l.get('rent') and not l.get('stale'):
                key=(l.get('roomType') or 'private',l.get('priceBasis') or 'room')
                self.room_groups.setdefault(key,[]).append(l)
        rooms = [l["rent"] for l in listings if l.get("isRoom") and l.get("rent") and l.get("roomType") != "shared"]
        self.room = (q(rooms, .25), statistics.median(rooms), q(rooms, .75)) if len(rooms) >= 4 else None

    def unit(self, beds, zip_=None, lat=None, lng=None):
        beds = 0 if beds is None else min(int(beds), 8)
        adj = (self.z["zip"].get(zip_, self.zavg) / self.zavg) if self.zavg and zip_ in self.z["zip"] else 1.0
        examples=self.unit_examples.get(beds,[])
        local=False
        if lat is not None and lng is not None:
            from geo import miles
            ranked=sorted(examples,key=lambda e:miles(lat,lng,e[1]['lat'],e[1]['lng']))
            nearby=[e for e in ranked if miles(lat,lng,e[1]['lat'],e[1]['lng'])<=.65]
            if len(nearby)>=4:examples=nearby[:12];local=True
        comps=[e[0] for e in examples]
        if len(comps) >= 4:
            lo, med, hi = q(comps, .25), statistics.median(comps), q(comps, .75)
            method = f"Median {beds or 'studio'}{'-bed' if beds else ''} rent across {len(comps)} distinct properties {'within 0.65 miles' if local else 'in the search area'}; one building-level median per property (IQR shown)"
        else:
            med = self.per_bed_med * max(beds, 0.75); lo, hi = med * .85, med * 1.15
            method = f"Zone median ${self.per_bed_med:,.0f}/bedroom × {beds or 'studio'} (only {len(comps)} direct comps)"
        if adj != 1.0: method += f"; ZIP {zip_} adj ×{adj:.2f} (Zillow ZORI {self.z['month']})"
        r = lambda v: int(round(v * adj / 25) * 25)
        return {"low":r(lo),"mid":r(med),"high":r(hi),"method":method,"comps":len(comps),"scope":"nearby-properties" if local else "zone-properties",
                "sources":[{"url":example['url'],"amount":example['rent'],"source":example['source'],"address":example.get('address')} for _,example in examples[:8]]}

    def room_estimate(self, room_type='private', basis='room'):
        matches=self.room_groups.get((room_type or 'private',basis or 'room'),[])
        if len(matches)<4:return None
        vals=[r['rent'] for r in matches]
        return {'low':round(q(vals,.25)),'mid':round(statistics.median(vals)),'high':round(q(vals,.75)),
                'method':f"Median of {len(matches)} posted {room_type or 'private'} offerings with the same {basis or 'room'} price basis; interquartile range",
                'comps':len(matches),'scope':'zone','sources':[{'url':r['url'],'amount':r['rent'],'source':r['source']} for r in matches[:6]]}
