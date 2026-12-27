"""Inference (v2): fill ML estimates into public/data/{listings,buildings}.json.
Called by scraper/refresh.py after each refresh (and by train.sh). If models are missing it exits 0
and the pure-Python estimates stay.
  listing model  -> unpriced listings          building model -> buildings with no listing (now + fall pre-lease)
A row whose building is in the training data is predicted by the fold models that never saw that building, then
adjusted by the shrunk mean residual of the building's other known prices: the procedure the holdout error measures.
Tier A: same building + bedrooms + basis has posted rents -> their median, adjusted by the model's ratio (±15%).
Tier B: adjusted by this building's own known prices, or the operator has posted rents in training.
Tier C: model only."""
import os, sys, math, glob, datetime, numpy as np, pandas as pd
from common import ROOT, p, load, save, log
import build_dataset
from observations import SCHEMA
from train import op_pref, corr_table, apply_corr, train_mask

def load_bag(d, prefix, use):
    import lightgbm as lgb, xgboost as xgb
    from catboost import CatBoostRegressor
    ms = {}
    for kind in use:
        for f in sorted(glob.glob(os.path.join(d, f"{prefix}_{kind}_*"))):
            if kind == "lgb": m = lgb.Booster(model_file=f)
            elif kind == "xgb": m = xgb.XGBRegressor(); m.load_model(f)
            else: m = CatBoostRegressor(); m.load_model(f)
            ms.setdefault(kind, []).append(m)
    return ms

def run(ms, card, X, ops):
    known = set(card["operators"])
    cats = pd.Categorical([o if o in known else None for o in ops], categories=card["operators"])
    out = np.zeros(len(X))
    for kind, lst in ms.items():
        if kind == "lgb": v = [m.predict(X.assign(op=cats) if card["use_op"] else X) for m in lst]
        elif kind == "xgb": v = [m.predict(X) for m in lst]
        else: v = [m.predict(X.assign(op=[str(o) for o in ops]) if card["use_op"] else X) for m in lst]
        out += card["weights"][kind] * np.mean(v, axis=0)
    return out

def drivers(card, d, X, ops, n=3):
    lg = load_bag(d, "full", ["lgb"]).get("lgb") if "lgb" in card["use"] else None
    if not lg: return [[] for _ in range(len(X))]
    cats = pd.Categorical([o if o in set(card["operators"]) else None for o in ops], categories=card["operators"])
    C = lg[0].predict(X.assign(op=cats) if card["use_op"] else X, pred_contrib=True)[:, :-1]
    names = list(X.columns) + (["operator"] if card["use_op"] else [])
    return [[{"feature": names[i].replace("_", " "), "pct": round(100 * (math.exp(row[i]) - 1), 1)} for i in np.argsort(-np.abs(row))[:n]] for row in C]

def predict_profile(profile, df, rows):
    """-> card, per-bed log prediction, number of other known prices in the building, drivers (or None if untrained)."""
    d = p("models", profile); card = load(os.path.join(d, "card.json"))
    if not card: return None
    if card.get("dataset_schema") != SCHEMA:
        log(f"{profile}: model predates cleaned structured data; keeping fallback estimates until retrained")
        return None
    lab = df[train_mask(df, profile)]; tgt = df[rows]
    X = tgt[[f for f in card["features"] if f != "op_pref"]].copy()
    if "op_pref" in card["features"]: X["op_pref"] = op_pref(lab, tgt, False)
    X = X[card["features"]]; ops = tgt["_operator"].values
    fold = tgt["_cvgroup"].map(card["fold_of"]); pred = np.zeros(len(tgt)); new = fold.isna().values
    if new.any(): pred[new] = run(load_bag(d, "full", card["use"]), card, X[new], ops[new])
    for f in sorted(set(fold.dropna().astype(int))):
        m = (fold == f).values; Xf = X[m].copy()
        if "op_pref" in card["features"]: Xf["op_pref"] = op_pref(lab[lab["_cvgroup"].map(card["fold_of"]) != f], tgt[m], False)
        pred[m] = run(load_bag(d, f"fold{f}", card["use"]), card, Xf, ops[m])
    R = pd.read_parquet(os.path.join(d, "resid.parquet"))
    c, n = apply_corr(corr_table(R["_group"].values, R["_unit"].values, R["r"].values, R["w"].values),
                      tgt["_group"].astype(str).values, tgt["_unit"].fillna("").astype(str).values, card["k"])
    est = tgt["_y"].isna().values
    dr = [[] for _ in range(len(tgt))]
    for j, v in zip(np.where(est)[0], drivers(card, d, X[est], ops[est])): dr[j] = v
    return card, pred + c, n, dr

def band(card, basis, has):
    b = card["bands_log80"]; return b.get(f"{basis}|{'bldg' if has else 'new'}", b.get(basis, b["all"]))

def rnd(v): return int(round(v / 25) * 25)

def main():
    if not load(p("models", "card.json")): log("no trained models; keeping fallback estimates"); return
    df = build_dataset.build(); est = {}
    lst = (df["_kind"] == "current").values; out = predict_profile("listing", df, lst)
    if out:
        card, yhat, n, dr = out; sub = df[lst].copy(); sub["_pred"] = yhat + sub["_off"].values; sub["_n"] = n
        h = card["holdout"]["production"]; ops = set(df.loc[df["_train"], "_operator"]) - {"unknown"}
        posted = sub[sub["_train"]]; comp = {k: g for k, g in posted.groupby(["_group", posted["beds"].fillna(-1), "_basis"])}
        for j, (i, r) in enumerate(sub.iterrows()):
            if r["_y"] == r["_y"]: continue
            g = comp.get((r["_group"], r["beds"] if r["beds"] == r["beds"] else -1, r["_basis"]))
            if g is not None:
                g = g[g["_unit"] != r["_unit"]]
                if g.empty: g = None
            if g is not None:
                adj = float(np.clip(r["_pred"] - g["_pred"].median(), -0.15, 0.15))
                mid = math.exp(g["_y"].median() + adj); spread = max(float(g["_y"].max() - g["_y"].min()) / 2, 0.04)
                lo, hi = mid * math.exp(-spread), mid * math.exp(spread); grade = "A"
                method = f"{len(g)} posted unit(s) with the same layout in this building, adjusted {100*(math.exp(adj)-1):+.0f}% for differences"
            else:
                b = band(card, r["_basis"], r["_n"] > 0); mid = math.exp(r["_pred"]); lo, hi = mid * math.exp(-b), mid * math.exp(b)
                grade = "B" if r["_n"] > 0 or r["_operator"] in ops else "C"
                method = (f"ML ensemble trained on {card['n_train']:,} rents across {card['n_buildings']} buildings"
                          + (f", adjusted by {int(r['_n'])} other known price(s) in this building" if r["_n"] > 0 else "")
                          + f"; on buildings held out of training: median error {100*h['median_ape']:.1f}%, {100*h['within10']:.0f}% within ±10%")
            est[r["_id"]] = {"low": rnd(lo), "mid": rnd(mid), "high": rnd(hi), "confidence": grade, "method": method, "drivers": dr[j], "model": "ml"}
    bl = (df["_kind"] == "building").values; outb = predict_profile("building", df, bl)
    if outb:
        card, yhat, n, dr = outb; sub = df[bl]; h = card["holdout"]["production"]
        for j, (i, r) in enumerate(sub.iterrows()):
            b = band(card, "unit", n[j] > 0); mid = math.exp(yhat[j] + r["_off"])
            method = (f"Building model (location, parcel, assessor and crime data) trained on {card['n_train']:,} whole-unit rents"
                      + (f", adjusted by {int(n[j])} past rent(s) recorded at this parcel" if n[j] > 0 else "")
                      + (f", with {r['_operator']}'s pricing (named on its building list)" if r["_operator"] != "unknown" else "")
                      + f"; on buildings held out of training: median error {100*h['median_ape']:.1f}%, {100*h['within10']:.0f}% within ±10%")
            est[r["_id"]] = {"low": rnd(mid * math.exp(-b)), "mid": rnd(mid), "high": rnd(mid * math.exp(b)), "confidence": "B" if n[j] > 0 or r["_operator"] != "unknown" else "C",
                             "method": method, "drivers": dr[j], "model": "ml"}
    for value in est.values(): value['generatedAt']=datetime.datetime.now(datetime.timezone.utc).isoformat()
    lp = os.path.join(ROOT, "public", "data", "listings.json"); bp = os.path.join(ROOT, "public", "data", "buildings.json")
    L = load(lp); nl = 0
    for l in L["listings"]:
        if l["id"] in est and l.get('recordType')!='property' and not l.get('priceBasisUnconfirmed') and not l.get('priceExpired') and not l.get("rent") and not l.get("catalogRate") and not l.get("publishedRate"):
            e = est[l["id"]]; e['generatedAt']=datetime.datetime.now(datetime.timezone.utc).isoformat(); e["fallback"] = l.get("estimate") if (l.get("estimate") or {}).get("model") != "ml" else (l["estimate"] or {}).get("fallback")
            l["estimate"] = e; nl += 1
    from quality import enrich_prices
    enrich_prices(L['listings'])
    save(L, lp)
    B = load(bp); nb = 0
    for b in B["buildings"]:
        now, fall = est.get(f"bldg:{b['id']}:now"), est.get(f"bldg:{b['id']}:fall")
        if now: b["estimate"] = {**now, "beds": (b.get("estimate") or {}).get("beds"), "fallPrelease": fall}; nb += 1
    save(B, bp)
    cov = load(os.path.join(ROOT, "public", "data", "coverage.json"), {}) or {}
    cov["estimateModel"] = {prof: {k: c[k] for k in ("chosen", "trained", "holdout", "n_train")}
                            for prof in ("listing", "building") for c in [load(p("models", prof, "card.json"))] if c}
    save(cov, os.path.join(ROOT, "public", "data", "coverage.json"))
    sys.path.insert(0, ROOT)
    from webdata import build_index
    build_index(os.path.dirname(lp))
    log(f"ML estimates written: {nl} listings, {nb} buildings")

if __name__ == "__main__":
    main()
