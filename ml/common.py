"""Shared paths/helpers for the rent ML pipeline. Runs under .venv (Python 3.12)."""
import json, os, sys, time
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ML = os.path.join(ROOT, "data", "ml")
sys.path.insert(0, os.path.join(ROOT, "scraper"))
os.makedirs(ML, exist_ok=True)

def p(*a): return os.path.join(ML, *a)
def load(path, default=None):
    try:
        with open(path) as f: return json.load(f)
    except Exception: return default
def save(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f)
    os.replace(tmp, path)
def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def done(stage): return os.path.exists(p(f".done-{stage}"))
def mark(stage): open(p(f".done-{stage}"), "w").write(time.ctime())
def apn10(apn): return (apn or "").replace("-", "")
