"""Read bedroom sizes from a floor-plan image.

Apple Vision (tools/ocr.swift) finds the text; this decides whether the image is a floor plan and pairs room labels
with dimensions such as 12'6" x 11'0", 12 x 11 or 3.7m x 3.4m, using where each piece of text sits on the page.

Usage on a Mac: swiftc -O tools/ocr.swift -o tools/ocr && python3 scraper/floorplan.py plan.png
The public dataset ships without floor-plan images, so refresh.py does not call this."""
import json, os, re, subprocess, sys
ROOT = os.path.join(os.path.dirname(__file__), "..")
OCR_BIN = os.path.join(ROOT, "tools", "ocr")
ROOM_WORDS = r"\b(bed\s*room|bedroom|bdrm|br\s*\d|master|primary|bed\s*\d|living|kitchen|dining|bath|closet|den|loft|study|office|w\.?i\.?c|laundry|patio|balcony|entry|foyer|great room|family)\b"
DIM = re.compile(r"(\d{1,2})\s*['’′]\s*-?\s*(\d{1,2})?\s*(?:\"|”|″|'')?\s*[x×X\*]\s*(\d{1,2})\s*['’′]\s*-?\s*(\d{1,2})?|(\d{1,2}(?:\.\d)?)\s*[x×X]\s*(\d{1,2}(?:\.\d)?)(?!\s*(?:in|cm|mm))|(\d(?:\.\d{1,2})?)\s*m?\s*[x×X]\s*(\d(?:\.\d{1,2})?)\s*m\b")

def ocr(paths):
    """{path: {w, h, lines}} for local images."""
    out = subprocess.run([OCR_BIN, *paths], capture_output=True, text=True, timeout=600, check=True).stdout
    return {d["path"]: d for d in map(json.loads, out.splitlines())}

def _ft(a, b): return int(a) + (int(b) / 12 if b else 0)

def parse_dims(t):
    m = DIM.search(t)
    if not m: return None
    g = m.groups()
    if g[0]: w, l = _ft(g[0], g[1]), _ft(g[2], g[3])
    elif g[4]: w, l = float(g[4]), float(g[5])
    else: w, l = float(g[6]) * 3.281, float(g[7]) * 3.281
    if not (5 <= w <= 40 and 5 <= l <= 40): return None
    return round(w, 1), round(l, 1)

AREA = re.compile(r"\b(\d{2,4})\s*(?:sq\.?\s*f(?:ee)?t\.?|sf|ft2|ft²|square feet)\b", re.I)

def _size(t):
    d = parse_dims(t)
    if d: return {"w_ft": d[0], "l_ft": d[1], "sqft": round(d[0] * d[1])}
    m = AREA.search(t)
    if m and 30 <= int(m.group(1)) <= 600: return {"w_ft": None, "l_ft": None, "sqft": int(m.group(1))}
    return None

def analyze_ocr(o):
    """-> {isFloorplan, rooms:[{label,w_ft,l_ft,sqft}], header} for one image."""
    if not o or not o.get("lines"): return {"isFloorplan": False, "rooms": []}
    lines = o["lines"]
    labels = [l for l in lines if re.search(ROOM_WORDS, l["t"], re.I) and not re.search(r"\d+\s*bed(room)?s?\s*/|disclaimer", l["t"], re.I)]
    sizes = [(i, l, _size(l["t"])) for i, l in enumerate(lines)]
    sizes = [(i, l, z) for i, l, z in sizes if z]
    header = next((l["t"] for l in lines if re.search(r"\d+\s*bed(room)?s?\s*/\s*[\d.]+\s*bath", l["t"], re.I)), None)
    is_fp = (len(labels) >= 2 and len(sizes) >= 1) or len(sizes) >= 3 or (len(labels) >= 3 and bool(re.search(r"\bbed", " ".join(l["t"] for l in labels), re.I)))
    rooms, used = [], set()
    for lab in labels:
        z = _size(lab["t"])
        if not z:
            best = None
            for i, l, zz in sizes:
                if i in used or l is lab: continue
                dx = abs((l["x"] + l["w"] / 2) - (lab["x"] + lab["w"] / 2)); dy = l["y"] - lab["y"]
                if -0.005 <= dy <= 0.06 and dx <= 0.08:
                    sc = dx + dy
                    if best is None or sc < best[0]: best = (sc, i, zz)
            if best: used.add(best[1]); z = best[2]
        label = re.sub(r"\s+", " ", AREA.sub("", DIM.sub("", lab["t"]))).strip(" :-") or lab["t"]
        rooms.append(dict({"label": label}, **(z or {"w_ft": None, "l_ft": None, "sqft": None})))
    return {"isFloorplan": is_fp, "rooms": rooms, "header": header}

def merge_plans(results):
    """Combine rooms from several floor-plan images of the same unit (dedupe by label)."""
    rooms, seen = [], {}
    for r in results:
        for rm in r.get("rooms", []):
            k = rm["label"].lower()
            if k in ("closet", "bath", "kitchen", "w/d", "dw"):  # generic labels repeat legitimately; keep sized ones only
                if rm.get("sqft"): rooms.append(rm)
                continue
            if k in seen:
                if rm.get("sqft") and not seen[k].get("sqft"): seen[k].update(rm)
                continue
            seen[k] = dict(rm); rooms.append(seen[k])
    return rooms

def sleeping_rooms(fp):
    return [r for r in fp.get("rooms", []) if re.search(r"bed|br\b|bdrm|master|primary", r["label"], re.I) and not re.search(r"bath", r["label"], re.I)]


if __name__ == "__main__":
    plan = merge_plans([analyze_ocr(o) for o in ocr(sys.argv[1:]).values()])
    for room in plan: print(f"{room['label']}: {room['sqft'] or 'no size found'}{' sq ft' if room['sqft'] else ''}")
