"""Stage: RentCast rental listings (active + inactive, with dated price history) around USC.
Free tier = 50 requests/month. Hard cap: 40/month (data/ml/rentcast_usage.json); responses cached forever
in data/ml/rentcast/, so reruns cost nothing. Key comes from .env (RENTCAST_API_KEY), never from code.
Output: data/ml/rentcast.json = list of dated rent observations inside the DPS zone."""
import os, json, time, hashlib, subprocess, urllib.parse
from common import ROOT, p, load, save, log, mark
from geo import load_zone, in_poly
from address import match_parcel

CAP = int(os.environ.get("RENTCAST_MONTHLY_CAP", 45))  # hard stop below the 50 free requests
CENTER, RADIUS = (34.0255, -118.2840), 1.35  # smallest circle covering the DPS zone

def key():
    for line in open(os.path.join(ROOT, ".env")):
        if line.startswith("RENTCAST_API_KEY="): return line.split("=", 1)[1].strip()
    raise SystemExit("RENTCAST_API_KEY missing from .env")

def get(params):
    os.makedirs(p("rentcast"), exist_ok=True)
    q = urllib.parse.urlencode(params); f = p("rentcast", hashlib.sha1(q.encode()).hexdigest() + ".json")
    if os.path.exists(f): return load(f)
    usage = load(p("rentcast_usage.json"), {}) or {}; month = time.strftime("%Y-%m")
    if usage.get(month, 0) >= CAP: log(f"  RentCast monthly cap {CAP} reached; stopping"); return None
    r = subprocess.run(["curl", "-s", "-m", "90", "-H", f"X-Api-Key: {key()}", "-H", "Accept: application/json",
                        "-w", "\n%{http_code}", "https://api.rentcast.io/v1/listings/rental/long-term?" + q], capture_output=True, text=True)
    usage[month] = usage.get(month, 0) + 1; save(usage, p("rentcast_usage.json"))
    body, _, code = r.stdout.rpartition("\n")
    if code != "200": log(f"  RentCast HTTP {code}: {body[:200]}"); return None
    data = json.loads(body); save(data, f); return data

def main():
    zone = load_zone(); obs, seen = [], set()
    for status in ("Active", "Inactive"):
        off = 0
        while True:
            d = get({"latitude": CENTER[0], "longitude": CENTER[1], "radius": RADIUS, "status": status, "limit": 500, "offset": off})
            if d is None: break
            for l in d:
                lat, lng = l.get("latitude"), l.get("longitude")
                if not lat or not in_poly(lng, lat, zone): continue
                addr = l.get("formattedAddress") or ""
                par = match_parcel(addr) or {}
                base = {"src": "rentcast", "address": addr, "apn": par.get("APN"), "lat": lat, "lng": lng, "beds": l.get("bedrooms"),
                        "baths": l.get("bathrooms"), "sqft": l.get("squareFootage"), "yearBuilt": l.get("yearBuilt"),
                        "propertyType": l.get("propertyType"), "priceBasis": "unit", "isRoom": False, "url": "rentcast:" + (l.get("id") or addr)}
                events = [(dt, e.get("price")) for dt, e in (l.get("history") or {}).items() if e.get("price")]
                if l.get("price") and l.get("listedDate"): events.append((l["listedDate"][:10], l["price"]))
                for dt, price in events:
                    k = (addr, dt, price)
                    if k in seen or not (300 <= price <= 30000): continue
                    seen.add(k); obs.append({**base, "date": dt[:7], "observedAt": dt,
                                            "observationDateSource": "rentcast_price_event",
                                            "rent": price, "daysOnMarket": l.get("daysOnMarket")})
            log(f"  {status} offset {off}: {len(d)} listings, {len(obs)} in-zone observations so far")
            if len(d) < 500: break
            off += 500
    save(obs, p("rentcast.json"))
    dates = sorted(o["date"] for o in obs)
    log(f"rentcast: {len(obs)} observations" + (f", {dates[0]} → {dates[-1]}" if dates else "") +
        f"; requests used this month: {(load(p('rentcast_usage.json'), {}) or {}).get(time.strftime('%Y-%m'))}")
    mark("rentcast")

if __name__ == "__main__":
    main()
