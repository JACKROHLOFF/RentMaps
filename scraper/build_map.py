"""Save the background map (streets, buildings, parks and rail) as one file, so the app needs no map service.

Usage: python3 scraper/build_map.py
Data © OpenStreetMap contributors, available under the Open Database License."""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from geo import in_poly, load_zone
from net import TOOL_UA, post_form

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "public", "data", "map.geojson")
OVERPASS = "https://overpass-api.de/api/interpreter"
BBOX = (33.985, -118.33, 34.062, -118.238)
MAJOR = {"primary", "secondary", "tertiary"}
MINOR = {"residential", "unclassified", "living_street", "service"}
PATH = {"footway", "path", "pedestrian", "cycleway", "steps"}
GREEN = {"park", "garden", "pitch", "golf_course", "playground"}


def fetch():
    b = ",".join(map(str, BBOX))
    q = f"""[out:json][timeout:90];(
way["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|unclassified|living_street|service|footway|path|pedestrian|cycleway|steps)(_link)?$"]({b});
way["building"]({b});
way["leisure"~"^(park|garden|pitch|golf_course|playground)$"]({b});relation["leisure"="park"]({b});
way["amenity"="university"]({b});relation["amenity"="university"]({b});
way["railway"~"^(rail|light_rail)$"]({b});node["railway"="station"]({b}););out geom;"""
    status, body, _ = post_form(OVERPASS, {"data": q}, timeout=150, ua=TOOL_UA)
    if status != 200: sys.exit(f"Overpass HTTP {status}: {body[:300]}")
    return json.loads(body)["elements"]


def kind(tags):
    road = (tags.get("highway") or "").replace("_link", "")
    if road in ("motorway", "trunk"): return "motorway"
    if road in MAJOR: return "major"
    if road in MINOR: return "service" if road == "service" else "minor"
    if road in PATH: return "path"
    if tags.get("building"): return "building"
    if tags.get("leisure") in GREEN: return "park"
    if tags.get("amenity") == "university": return "campus"
    if tags.get("railway") == "station": return "station"
    if tags.get("railway"): return "rail"


def line(points):
    out = []
    for p in points:
        q = [round(p["lon"], 5), round(p["lat"], 5)]
        if not out or out[-1] != q: out.append(q)
    return out


def rings(members):
    """Join a relation's outer ways end to end."""
    parts = [line(m["geometry"]) for m in members if m.get("role") == "outer" and m.get("geometry")]
    out = []
    while parts:
        ring = parts.pop()
        while ring[0] != ring[-1]:
            for i, p in enumerate(parts):
                if p[0] == ring[-1]: ring += parts.pop(i)[1:]; break
                if p[-1] == ring[-1]: ring += parts.pop(i)[::-1][1:]; break
            else: break
        if ring[0] == ring[-1] and len(ring) > 3: out.append(ring)
    return out


def features(elements, zone):
    for e in elements:
        tags = e.get("tags") or {}; k = kind(tags)
        if not k: continue
        if e["type"] == "node": geometry = {"type": "Point", "coordinates": [round(e["lon"], 5), round(e["lat"], 5)]}
        elif e["type"] == "relation":
            polygons = [[r] for r in rings(e.get("members", []))]
            if not polygons: continue
            geometry = {"type": "MultiPolygon", "coordinates": polygons}
        else:
            points = line(e.get("geometry") or [])
            if len(points) < 2: continue
            area = k in ("building", "park", "campus")
            if area and (points[0] != points[-1] or len(points) < 4): continue
            # Footprints, driveways and paths matter near campus only; leaving out the rest keeps the file small.
            if k in ("building", "service", "path") and not in_poly(*points[0], zone, buffer_m=250): continue
            geometry = {"type": "Polygon", "coordinates": [points]} if area else {"type": "LineString", "coordinates": points}
        properties = {"kind": k}
        if tags.get("name") and k not in ("building", "service", "path"): properties["name"] = tags["name"]
        yield {"type": "Feature", "properties": properties, "geometry": geometry}


def main():
    found = list(features(fetch(), load_zone()))
    if len(found) < 1000: sys.exit(f"Only {len(found)} map features returned; keeping the saved map")
    data = {"type": "FeatureCollection", "attribution": "© OpenStreetMap contributors, ODbL", "features": found}
    with open(OUT + ".tmp", "w") as f: json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    os.replace(OUT + ".tmp", OUT)
    print(f"Saved {len(found)} map features, {os.path.getsize(OUT) / 1048576:.1f} MB")


if __name__ == "__main__": main()
