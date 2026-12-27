"""Stage: monthly Zillow rent index for the ZIP codes around campus, used to bring older rents to today's level."""
import csv, io, statistics
from common import p, load, save, log
from net import fetch

ZIPS = ("90007", "90018", "90037", "90089", "90011")
URL = "https://files.zillowstatic.com/research/public_csvs/zori/Zip_zori_uc_sfrcondomfr_sm_month.csv"

def series():
    status, body, _ = fetch(URL, cache_hours=24 * 7, timeout=180)
    if status != 200: raise SystemExit(f"Zillow HTTP {status}")
    rows = list(csv.reader(io.StringIO(body))); months = rows[0][9:]; out = {}
    for i, month in enumerate(months):
        values = [float(r[9 + i]) for r in rows[1:] if r[2] in ZIPS and r[9 + i]]
        if values: out[month[:7]] = statistics.mean(values)
    return out

if __name__ == "__main__":
    state = load(p("history.json"), {}) or {}
    state["zori"] = series(); save(state, p("history.json")); log(f"rent index: {len(state['zori'])} months")
