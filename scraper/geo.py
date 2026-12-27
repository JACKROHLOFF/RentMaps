import json, math, os
ROOT = os.path.join(os.path.dirname(__file__), "..")
CAMPUS = (34.0205, -118.2856)  # Tommy Trojan

def load_zone():
    g = json.load(open(os.path.join(ROOT, "data", "dps_zone.geojson")))
    return g["geometry"]["coordinates"][0]  # [[lon, lat], ...]

EDGE_BUFFER_M = 75  # DPS boundary streets are patrolled on both sides; include buildings fronting them

def _seg_dist_m(x, y, x1, y1, x2, y2):
    kx = 111320 * math.cos(math.radians(y)); ky = 110540
    px, py, ax, ay, bx, by = x * kx, y * ky, x1 * kx, y1 * ky, x2 * kx, y2 * ky
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)

def in_poly(x, y, poly, buffer_m=EDGE_BUFFER_M):
    """Point (lng=x, lat=y) inside the zone polygon, or within buffer_m of its boundary."""
    if _pip(x, y, poly): return True
    if buffer_m:
        for i in range(len(poly) - 1):
            if _seg_dist_m(x, y, poly[i][0], poly[i][1], poly[i + 1][0], poly[i + 1][1]) <= buffer_m: return True
    return False

def _pip(x, y, poly):
    inside = False; j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]; xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi:
            inside = not inside
        j = i
    return inside

def miles(lat1, lon1, lat2, lon2):
    r = 3958.8; p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def walk_minutes(lat, lon):
    """Street-grid walking estimate: Manhattan distance on LA's grid at 3 mph."""
    dy = miles(lat, lon, CAMPUS[0], lon); dx = miles(lat, lon, lat, CAMPUS[1])
    return round((dx + dy) * 20)
