"""Minimal parser for Next.js App Router React Server Component (RSC) flight payloads embedded in HTML
as `self.__next_f.push([1,"..."])` scripts. Lets adapters read server-rendered data objects (with
"$<hex>" row references resolved) without executing any JavaScript."""
import json, re

_PUSH = re.compile(r'self\.__next_f\.push\(\[1,\s*"((?:[^"\\]|\\.)*)"\]\)', re.S)


def flight_text(html):
    """Concatenate the decoded flight chunks from a page's HTML."""
    return "".join(json.loads('"' + c + '"') for c in _PUSH.findall(html))


def parse_rows(flight):
    """-> {row_id: parsed value}. Handles JSON rows and length-prefixed 'T' text rows."""
    data = flight.encode("utf-8")
    rows, i, n = {}, 0, len(data)
    while i < n:
        c = data.find(b":", i)
        if c < 0: break
        rid = data[i:c].decode("utf-8", "replace").strip()
        j = c + 1
        if data[j:j + 1] == b"T":  # T<hexlen>,<text>
            k = data.find(b",", j)
            ln = int(data[j + 1:k], 16)
            rows[rid] = data[k + 1:k + 1 + ln].decode("utf-8", "replace")
            i = k + 1 + ln
            continue
        e = data.find(b"\n", j)
        if e < 0: e = n
        raw = data[j:e].decode("utf-8", "replace")
        body = re.sub(r"^[A-Z]+(?=[\[{\"])", "", raw)
        try: rows[rid] = json.loads(body)
        except ValueError: rows[rid] = raw
        i = e + 1
    return rows


def resolve(v, rows, depth=0, _seen=None):
    """Replace "$<hex>" references with their row values (recursively)."""
    if depth > 60: return v
    if isinstance(v, str) and v.startswith("$") and len(v) > 1:
        if v.startswith("$$"): return v[1:]
        key = v[1:]
        if re.match(r"^[0-9a-f]+$", key) and key in rows:   # plain "$<hex>" reference
            return resolve(rows[key], rows, depth + 1)
        return v  # "$L..", "$S..", "$undefined" etc. left as-is
    if isinstance(v, list): return [resolve(x, rows, depth + 1) for x in v]
    if isinstance(v, dict): return {k: resolve(x, rows, depth + 1) for k, x in v.items()}
    return v


def find_objects(rows, pred):
    """Yield every dict (anywhere in any row, unresolved) for which pred(dict) is true."""
    def walk(o):
        if isinstance(o, dict):
            if pred(o): yield o
            for x in o.values(): yield from walk(x)
        elif isinstance(o, list):
            for x in o: yield from walk(x)
    for r in rows.values(): yield from walk(r)
