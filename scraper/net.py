"""HTTP helper. macOS system Python 3.9 + LibreSSL fails TLS handshakes on many
modern hosts, so every request goes through the system curl binary."""
import json, re, subprocess, threading, time, hashlib, os, urllib.parse

UA = "Mozilla/5.0 (compatible; HousingFactsBot/1.0)"
CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "raw", "http-cache")
# Overpass asks tools to use a plain name of their own.
TOOL_UA = "housing-map-builder/1.0"
_last = {}
# Government and research endpoints published for programs to call. Everything else must allow us in robots.txt.
OPEN_DATA = {"public.gis.lacounty.gov", "arcgis.gis.lacounty.gov", "data.lacity.org", "geocoding.geo.census.gov",
             "overpass-api.de", "files.zillowstatic.com"}
_robots = {}
_robots_lock = threading.Lock()

def parse_robots(text):
    """[(allow, pattern)] for the '*' group."""
    rules, agents, in_rules = [], [], False
    for line in text.splitlines():
        key, _, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules: agents, in_rules = [], False
            agents.append(value.lower())
        elif key in ("allow", "disallow"):
            in_rules = True
            if "*" in agents and value: rules.append((key == "allow", value))
    return rules

def rules_allow(rules, path):
    """RFC 9309: the longest matching rule wins; an equal-length Allow beats a Disallow."""
    best = (-1, True)
    for allow, pattern in rules:
        rx = re.escape(pattern).replace(r"\*", ".*")
        if rx.endswith(r"\$"): rx = rx[:-2] + "$"
        if re.match(rx, path): best = max(best, (len(pattern), allow))
    return best[1]

def robots_allow(url):
    u = urllib.parse.urlsplit(url)
    if u.netloc in OPEN_DATA: return True
    with _robots_lock:
        if u.netloc not in _robots:
            p = subprocess.run(["curl", "-sL", "--compressed", "-m", "15", "-A", UA, "-w", "\n%{http_code}",
                                f"{u.scheme}://{u.netloc}/robots.txt"], capture_output=True)
            body, _, code = p.stdout.decode("utf-8", "replace").rpartition("\n")
            # No robots.txt means no rules; a server that will not answer means stay out.
            _robots[u.netloc] = parse_robots(body) if code == "200" else [] if code in ("404", "410") else [(False, "/")]
        rules = _robots[u.netloc]
    return rules_allow(rules, (u.path or "/") + ("?" + u.query if u.query else ""))

def _throttle(url, gap=1.0):
    host = urllib.parse.urlparse(url).netloc
    wait = _last.get(host, 0) + gap - time.time()
    if wait > 0: time.sleep(wait)
    _last[host] = time.time()

def fetch(url, data=None, headers=None, timeout=45, cache_hours=0, gap=1.0, method=None, ua=None):
    """Return (status, body_text, final_url). Cached on disk when cache_hours>0."""
    key = hashlib.sha1((url + "|" + (data or "") + "|" + (method or "")).encode()).hexdigest()
    path = os.path.join(CACHE, key)
    if cache_hours and os.path.exists(path) and time.time() - os.path.getmtime(path) < cache_hours * 3600:
        with open(path) as f: c = json.load(f)
        return c["s"], c["b"], c["u"]
    if not robots_allow(url): raise PermissionError(f"robots.txt does not allow {url}")
    _throttle(url, gap)
    cmd = ["curl", "-sL", "--compressed", "-m", str(timeout), "-A", ua or UA,
           "-w", "\n__CURLMETA__%{http_code} %{url_effective}"]
    for k, v in (headers or {}).items(): cmd += ["-H", f"{k}: {v}"]
    if method: cmd += ["-X", method]
    if data is not None: cmd += ["--data-binary", "@-"]
    cmd.append(url)
    p = subprocess.run(cmd, input=(data or "").encode(), capture_output=True)
    out = p.stdout.decode("utf-8", "replace")
    body, _, meta = out.rpartition("\n__CURLMETA__")
    try: status, final = meta.split(" ", 1)
    except ValueError: status, final = "0", url
    status = int(status or 0)
    if cache_hours and status == 200:
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w") as f: json.dump({"s": status, "b": body, "u": final}, f)
    return status, body, final

def get_json(url, **kw):
    s, b, _ = fetch(url, **kw)
    if s != 200: raise RuntimeError(f"HTTP {s} for {url}: {b[:200]}")
    return json.loads(b)

def post_form(url, form, **kw):
    return fetch(url, data=urllib.parse.urlencode(form), headers={"Content-Type": "application/x-www-form-urlencoded"}, **kw)
