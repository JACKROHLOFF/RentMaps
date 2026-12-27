#!/usr/bin/env python3
"""USC Housing Search local server.  Run:  python3 server.py   then open http://localhost:8304
  POST /api/refresh    run scraper/refresh.py, streams progress (text/event-stream)
  GET  /*              static files from public/"""
import base64, hmac, fcntl, gzip, hashlib, io, time, json, os, re, subprocess, sys, threading, http.server, socketserver, urllib.parse
from collections import OrderedDict
ROOT = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(ROOT, "public")
PORT = int(os.environ.get("PORT", 8304))
HOSTED = os.environ.get("HOSTED") == "1"          # hosted copy: password-gated, read-only
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
_refresh_lock = threading.Lock()
_static_cache=OrderedDict()
_cache_lock=threading.Lock()

def refresh_running():
    if _refresh_lock.locked(): return True
    path = os.path.join(ROOT, "data", "raw", ".refresh.lock")
    with open(path, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw): super().__init__(*a, directory=PUBLIC, **kw)
    def log_message(self, fmt, *a):
        first = str(a[0]) if a else ""
        if "/api/" in first or "/token" in first: sys.stderr.write("%s\n" % (fmt % a))
    def end_headers(self):
        if self.path.startswith("/api/"): self.send_header("Cache-Control", "no-store")
        super().end_headers()
    def _json(self, code, obj):
        b = json.dumps(obj, separators=(",", ":")).encode()
        zipped = len(b) > 4096 and "gzip" in self.headers.get("Accept-Encoding", "")
        if zipped: b = gzip.compress(b, compresslevel=5)
        self.send_response(code); self.send_header("Content-Type", "application/json")
        if zipped: self.send_header("Content-Encoding", "gzip"); self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def send_head(self):
        path=self.translate_path(self.path)
        if not os.path.isfile(path) or not path.endswith(('.json','.geojson','.js','.mjs','.css','.html','.svg')):
            return super().send_head()
        stat=os.stat(path);etag='W/"%x-%x"'%(stat.st_mtime_ns,stat.st_size)
        if self.headers.get('If-None-Match')==etag:
            self.send_response(304);self.send_header('ETag',etag);self.send_header('Cache-Control','no-cache');self.send_header('Vary','Accept-Encoding');self.end_headers();return None
        zipped='gzip' in self.headers.get('Accept-Encoding','')
        key=(path,stat.st_mtime_ns,stat.st_size,zipped)
        with _cache_lock:
            data=_static_cache.get(key)
            if data is None:
                with open(path,'rb') as file:data=file.read()
                if zipped:data=gzip.compress(data,compresslevel=5)
                _static_cache[key]=data
                while len(_static_cache)>64:_static_cache.popitem(last=False)
            else:_static_cache.move_to_end(key)
        self.send_response(200);self.send_header('Content-Type',self.guess_type(path));self.send_header('Content-Length',str(len(data)))
        self.send_header('ETag',etag);self.send_header('Cache-Control','no-cache');self.send_header('Vary','Accept-Encoding')
        if zipped:self.send_header('Content-Encoding','gzip')
        self.end_headers();return io.BytesIO(data)
    def _authed(self):
        if not HOSTED: return True
        try: given = base64.b64decode(self.headers.get("Authorization", "")[6:]).decode().partition(":")[2]
        except Exception: given = ""
        if APP_PASSWORD and hmac.compare_digest(given.encode(), APP_PASSWORD.encode()): return True
        self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="USC Housing"')
        self.send_header("Content-Length", "0"); self.end_headers(); return False
    def _from_page(self):
        """The request came from this app's own page: same Origin plus the app header (forces a CORS preflight)."""
        host=self.headers.get('Host','')
        expected=(self.headers.get('X-Forwarded-Proto') or 'http')+'://'+host
        if self.headers.get('Origin')!=expected or self.headers.get('X-Requested-With')!='HousingSearch':return False
        # Locally, a rebound DNS name could make Host and Origin agree; only loopback names are this server.
        return HOSTED or urllib.parse.urlsplit('http://'+host).hostname in ('localhost','127.0.0.1','::1')
    def do_HEAD(self):
        if self._authed(): super().do_HEAD()
    def do_GET(self):
        if not self._authed(): return
        return super().do_GET()
    def do_POST(self):
        if not self._authed(): return
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
        if HOSTED:
            if u.path != "/api/configuration-search": return self._json(403, {"error": "disabled on hosted copy"})
        elif self.client_address[0] not in ("127.0.0.1", "::1"): return self._json(403, {"error": "local only"})
        if u.path == '/api/configuration-search':
            if n>262144:return self._json(413,{'error':'Search request is too large'})
            try:
                from housing_configurations.api import search
                result=search(json.loads(body or b'{}'))
            except FileNotFoundError:
                return self._json(503,{'error':'Configuration data is not built. Run python3 scraper/refresh.py.'})
            except (ValueError,TypeError) as error:
                return self._json(400,{'error':str(error)})
            return self._json(200,result)
        if u.path == "/api/refresh" and not self._from_page():
            return self._json(403, {"error": "Local changes must come from this housing page."})
        if u.path == "/api/refresh":
            if refresh_running() or not _refresh_lock.acquire(blocking=False): return self._json(409, {"error": "A refresh is already running"})
            try:
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-store"); self.end_headers()
                args = [sys.executable, "-u", os.path.join(ROOT, "scraper", "refresh.py")]
                p = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                for line in p.stdout:
                    if line.startswith(">>"):
                        try: self.wfile.write(f"data: {json.dumps(line[2:].strip())}\n\n".encode()); self.wfile.flush()
                        except BrokenPipeError: pass
                p.wait()
                self.wfile.write(f"event: done\ndata: {p.returncode}\n\n".encode()); self.wfile.flush()
            except BrokenPipeError: pass
            finally: _refresh_lock.release()
            return
        self._json(404, {"error": "not found"})

class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True

if __name__ == "__main__":
    from pathlib import Path
    data=Path(PUBLIC)/'data'
    sources=[data/'listings.json',data/'buildings.json',data/'configurations.json'];index=data/'search.json'
    if not index.exists() or index.stat().st_mtime_ns<max(path.stat().st_mtime_ns for path in sources):
        from webdata import build_index
        build_index(data)
    print(f"USC Housing Search → http://localhost:{PORT}")
    Server(("0.0.0.0" if HOSTED else "127.0.0.1", PORT), H).serve_forever()
