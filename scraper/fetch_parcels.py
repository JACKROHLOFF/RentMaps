"""Pull every LA County Assessor parcel inside the DPS patrol-zone bbox and keep
those whose centroid falls inside the zone polygon. Writes data/raw/parcels.json."""
import json, os, sys, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
from net import get_json
from geo import load_zone, in_poly

URL = "https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0/query"
FIELDS = ("AIN,APN,SitusHouseNo,SitusFraction,SitusDirection,SitusStreet,SitusAddress,SitusZIP,SitusFullAddress,"
          "UseCode,UseType,UseDescription,DesignType1,YearBuilt1,Units1,Bedrooms1,Bathrooms1,SQFTmain1,"
          "Units2,Bedrooms2,Bathrooms2,SQFTmain2,Units3,Bedrooms3,Bathrooms3,Units4,Bedrooms4,Bathrooms4,Units5,Bedrooms5,Bathrooms5,"
          "CENTER_LAT,CENTER_LON,LegalDescription")

def main():
    zone = load_zone()
    xs = [p[0] for p in zone]; ys = [p[1] for p in zone]
    env = f"{min(xs)-0.001},{min(ys)-0.001},{max(xs)+0.001},{max(ys)+0.001}"
    out, offset = [], 0
    while True:
        q = {"where": "1=1", "geometry": env, "geometryType": "esriGeometryEnvelope", "inSR": "4326",
             "spatialRel": "esriSpatialRelIntersects", "outFields": FIELDS, "returnGeometry": "false",
             "f": "json", "resultOffset": offset, "resultRecordCount": 1000, "orderByFields": "OBJECTID"}
        d = get_json(URL + "?" + urllib.parse.urlencode(q), timeout=120)
        feats = d.get("features", [])
        for f in feats:
            a = f["attributes"]
            if a.get("CENTER_LAT") and in_poly(a["CENTER_LON"], a["CENTER_LAT"], zone):
                out.append(a)
        print(f"offset {offset}: +{len(feats)} (kept {len(out)})", flush=True)
        if len(feats) < 1000 and not d.get("exceededTransferLimit"): break
        offset += len(feats)
    path = os.path.join(os.path.dirname(__file__), "..", "data", "raw", "parcels.json")
    json.dump(out, open(path, "w"))
    print("parcels in zone:", len(out))

if __name__ == "__main__":
    main()
