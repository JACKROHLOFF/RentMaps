"""Shared text extraction helpers."""
import re, html, datetime
TOUR_PATS = [
    (r"https?://my\.matterport\.com/show/?\?m=[A-Za-z0-9]+[^\s\"'<>]*", "Matterport 3D"),
    (r"https?://(?:www\.)?youtube\.com/(?:watch\?v=|embed/)[A-Za-z0-9_-]{11}", "YouTube video"),
    (r"https?://youtu\.be/[A-Za-z0-9_-]{11}", "YouTube video"),
    (r"https?://(?:player\.)?vimeo\.com/(?:video/)?\d+", "Vimeo video"),
    (r"https?://(?:www\.)?peek\.us/[^\s\"'<>]+", "Peek 3D tour"),
    (r"https?://[a-z0-9.]*realync\.com/[^\s\"'<>]+", "Realync tour"),
    (r"https?://(?:www\.)?sightmap\.com/(?:embed|app)/[a-z0-9]+", "SightMap"),
    (r"https?://[a-z0-9.]*kuula\.co/[^\s\"'<>]+", "Kuula 360"),
    (r"https?://[a-z0-9.]*tour\.giraffe360\.com/[^\s\"'<>]+", "Giraffe360 tour"),
    (r"https?://[a-z0-9.]*cloudpano\.com/[^\s\"'<>]+", "CloudPano 360"),
    (r"https?://[a-z0-9.]*360\.[a-z0-9.-]+/[^\s\"'<>]+", "360 tour"),
]

def text_of(b):
    b = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", b, flags=re.S | re.I)
    b = re.sub(r"<br\s*/?>|</(p|div|li|h\d|dt|dd|tr)>", "\n", b, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", b))
    t = re.sub(r"[ \t\xa0]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()

def find_tours(b):
    out, seen = [], set()
    for pat, label in TOUR_PATS:
        for u in re.findall(pat, b, re.I):
            u = html.unescape(u).rstrip("\\);,.")
            k = re.sub(r"[?&].*$", "", u) if "matterport" not in u else u
            if k in seen: continue
            seen.add(k); out.append({"type": label, "url": u})
    return out[:8]

def money(s):
    if s is None: return None
    if isinstance(s, (int, float)): return float(s) or None
    m = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", str(s))
    if not m: return None
    v = float(m.group(1).replace(",", ""))
    return v if v > 0 else None

def parse_date(s, today=None):
    """'NOW' / '10/15/26' / '8/1/2027' / 'August 1, 2027' -> ISO date or None."""
    if not s: return None
    today = today or datetime.date.today()
    s = s.strip()
    if re.match(r"(?i)^(now|available now|immediately|today)", s): return today.isoformat()
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s)
    if m:
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100: y += 2000
        try: return datetime.date(y, mo, d).isoformat()
        except ValueError: return None
    m = re.search(r"(?i)(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})?,?\s*(\d{4})", s)
    if m:
        mo = ["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"].index(m.group(1).lower()[:3]) + 1
        try: return datetime.date(int(m.group(3)), mo, int(m.group(2) or 1)).isoformat()
        except ValueError: return None
    return None
