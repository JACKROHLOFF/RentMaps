"""Stage 5 (v2): two rent models with leak-free evaluation.
  python ml/train.py --profile listing|building [--trials 200] [--seeds 10] [--folds 5] [--holdout 0.2] [--tag v2]
listing : every priced offering (whole unit, private room, shared bed) with all listing features (text, photos, operator).
building: whole-unit rents only, using just what an unlisted building also has (location, parcel, assessor, crime, beds,
          move-in season), so estimates for buildings with no listing never rely on features they lack.
Honesty rules
  * 20% of buildings are locked away before any tuning; their error is the headline number.
  * Optuna tunes on grouped K-fold over the rest (a building never sits in train and validation at once).
  * The operator premium is target-encoded inside each fold, leaving the row's own building out.
  * A building's other known prices enter only as a post-hoc correction: the shrunk mean of their out-of-sample
    residuals, sum(w*r) / (sum(w) + k), with k chosen on the CV predictions. At inference, rows in a building with
    known prices use the fold models that never saw that building, so serving matches what was measured."""
import os, sys, json, math, argparse, time, glob, warnings, numpy as np, pandas as pd
from common import p, log, mark, save, load as jload
from observations import training_mask, SCHEMA
import re, hashlib, tempfile, shutil
warnings.filterwarnings("ignore")

MONO_UP = ("baths", "sqft", "fp_bedroom_mean")       # target is rent per bedroom, so bed count itself is unconstrained
MONO_DOWN = ("dist_campus", "walk_min")
BUILDING_FEATS = {"beds", "months_to_move", "fall_prelease", "lat", "lng", "dist_campus", "walk_min", "north", "bearing",
                  "crime150", "crime150_person", "crime400", "crime400_person", "units", "parcel_beds_per_unit", "year_built",
                  "new_build", "rso", "value_per_unit", "value_per_bed", "base_year", "recent_sale", "quality_letter", "quality_num",
                  "eff_year", "bldg_sqft", "permit_n", "permit_val_per_unit", "remodel_val_per_unit", "permit_added_units",
                  "permit_bedroom_adds", "adu", "violations", "is_house", "sqft_per_unit"}
KGRID = [0.02, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 12, 20, 50, 1e9]

def train_mask(df, profile):
    return training_mask(df, profile)

def feature_list(df, profile):
    cols = [c for c in df.columns if not c.startswith("_") and not re.fullmatch(r"[ti]\d+", c) and not c.startswith("img_")]
    if profile == "building": cols = [c for c in cols if c in BUILDING_FEATS or c.startswith("d_")]
    return cols + ["op_pref"]  # building rows carry an operator only when an operator's own building list names them

# ---------- leak-free encodings (shared with predict.py) ----------
def op_pref(src, dst, own_out):
    """Shrunk mean deviation of an operator's per-bed rents from the typical (basis, beds) rent, using src rows only.
    own_out=True leaves each dst row's own building out (training rows), so the feature never holds its own label."""
    med = src.groupby(["_basis", src["beds"].clip(upper=8)])["_t"].median()
    key = pd.MultiIndex.from_arrays([src["_basis"], src["beds"].clip(upper=8)])
    s = pd.DataFrame({"op": src["_operator"].values, "g": src["_cvgroup"].values, "d": src["_t"].values - med.reindex(key).values})
    s = s[(s["op"] != "unknown") & s["d"].notna()]
    tot = s.groupby("op")["d"].agg(["sum", "count"]); byg = s.groupby(["op", "g"])["d"].agg(["sum", "count"])
    d = pd.DataFrame({"op": dst["_operator"].values, "g": dst["_cvgroup"].values})
    a = d.join(tot, on="op"); b = d.join(byg, on=["op", "g"]).fillna(0) if own_out else None
    sm = a["sum"] - (b["sum"] if own_out else 0); c = a["count"] - (b["count"] if own_out else 0)
    return np.where((c > 0) & (d["op"] != "unknown"), sm / (c + 5.0), np.nan)

def corr_table(group, unit, r, w):
    t = pd.DataFrame({"g": group, "u": unit, "wr": w * r, "w": w, "n": 1.0})
    return t.groupby("g")[["wr", "w", "n"]].sum(), t.groupby(["g", "u"])[["wr", "w", "n"]].sum()

def apply_corr(tabs, group, unit, k):
    """Building correction for each row from the OTHER units of its building (its own unit's rows excluded)."""
    G, GU = tabs; d = pd.DataFrame({"g": group, "u": unit})
    a = d.join(G, on="g").fillna(0); b = d.join(GU, on=["g", "u"]).fillna(0)
    wr, ww, n = (a["wr"] - b["wr"]).values, (a["w"] - b["w"]).values, (a["n"] - b["n"]).values
    return np.where(n > 0, wr / (np.maximum(ww, 0) + k), 0.0), n

# ---------- data ----------
class Data:
    def __init__(self, profile, recent_months=12):
        df = pd.read_parquet(p("dataset.parquet"))
        if "_schema" not in df or not df["_schema"].eq(SCHEMA).all():
            raise ValueError("Rebuild the cleaned dataset with build_dataset.py before training")
        tr = df[train_mask(df, profile)].reset_index(drop=True)
        tr["_y"] = tr["_t"]  # rent per bedroom-equivalent (log); % errors are identical on the offering's own scale
        cutoff = (pd.Timestamp.today() - pd.DateOffset(months=recent_months)).strftime("%Y-%m")
        sc = tr["_kind"].isin(["current", "user"]) & tr["_market_status"].eq("observed")
        if profile == "building": sc |= tr["_id"].str.startswith("rc:") & (tr["_obs"] >= cutoff)  # recent market rents
        tr["_scored"] = sc.values
        tr["_opcode"] = tr["_operator"].astype("category")
        self.profile, self.tr, self.feats = profile, tr, feature_list(df, profile)
        fingerprint_cols = ['_id', '_unit', '_cvgroup', '_t', '_w'] + [f for f in self.feats if f != 'op_pref']
        self.fingerprint = hashlib.sha256(pd.util.hash_pandas_object(tr[fingerprint_cols], index=False).values.tobytes()).hexdigest()[:16]
        self.base = [f for f in self.feats if f != "op_pref"]; self.use_op = profile == "listing"
        self.y = tr["_y"].values; self.scored = tr["_scored"].values
        self.w = tr["_w"].values / np.sqrt(tr.groupby("_cvgroup")["_cvgroup"].transform("size").values)
        self.grp = tr["_group"].astype(str).values; self.unit = tr["_unit"].fillna("").astype(str).values; self.rw = tr["_w"].values
    def X(self, src, dst, own_out):
        X = self.tr.iloc[dst][self.base].copy()
        if "op_pref" in self.feats: X["op_pref"] = op_pref(self.tr.iloc[src], self.tr.iloc[dst], own_out)
        return X
    def op(self, idx): return self.tr["_opcode"].iloc[idx] if self.use_op else None

def make_folds(groups, k, seed=7):
    from sklearn.model_selection import GroupKFold
    uniq = np.unique(groups); perm = dict(zip(uniq, np.random.RandomState(seed).permutation(len(uniq))))
    return list(GroupKFold(n_splits=k).split(np.zeros(len(groups)), groups=[perm[g] for g in groups]))

def score(pred, D, idx):
    m = idx[D.scored[idx]]
    return float(np.average(np.abs(pred[m] - D.y[m]), weights=D.w[m]))

def metrics(pred, D, idx):
    m = idx[D.scored[idx]]
    if not len(m): return None
    act = np.exp(D.y[m]); ape = np.abs(np.exp(pred[m]) - act) / act
    return {"n": int(len(m)), "buildings": int(len(set(D.tr["_cvgroup"].values[m]))), "median_ape": float(np.median(ape)), "mape": float(ape.mean()),
            "within10": float((ape <= .1).mean()), "within20": float((ape <= .2).mean()), "score": score(pred, D, idx)}

# ---------- models ----------
def fit_predict(kind, params, Xtr, ytr, wtr, Xva, seed, op_tr=None, op_va=None):
    import lightgbm as lgb, xgboost as xgb
    from catboost import CatBoostRegressor, Pool
    mono = [1 if f in MONO_UP else -1 if f in MONO_DOWN else 0 for f in Xtr.columns]
    if kind == "lgb":
        m = lgb.LGBMRegressor(objective="huber", alpha=0.12, n_estimators=params.pop("n", 800), random_state=seed, verbose=-1,
                              monotone_constraints=mono + ([0] if op_tr is not None else []), monotone_constraints_method="advanced", **params)
        Xa = Xtr.assign(op=op_tr) if op_tr is not None else Xtr; Xb = Xva.assign(op=op_va) if op_va is not None else Xva
        m.fit(Xa, ytr, sample_weight=wtr); return m, m.predict(Xb)
    if kind == "xgb":
        m = xgb.XGBRegressor(objective="reg:pseudohubererror", huber_slope=0.12, base_score=float(np.average(ytr, weights=wtr)),
                             n_estimators=params.pop("n", 800), random_state=seed, tree_method="hist", monotone_constraints=tuple(mono), **params)
        m.fit(Xtr, ytr, sample_weight=wtr); return m, m.predict(Xva)
    m = CatBoostRegressor(loss_function="Huber:delta=0.12", iterations=params.pop("n", 1500), random_seed=seed, verbose=False, thread_count=-1,
                          allow_writing_files=False, monotone_constraints={f: v for f, v in zip(Xtr.columns, mono) if v} or None, **params)
    Xa = Xtr.assign(op=op_tr.astype(str).values) if op_tr is not None else Xtr
    Xb = Xva.assign(op=op_va.astype(str).values) if op_va is not None else Xva
    m.fit(Pool(Xa, ytr, weight=wtr, cat_features=["op"] if op_tr is not None else None)); return m, m.predict(Xb)

def save_model(m, kind, path):
    if kind == "lgb": m.booster_.save_model(path + ".txt")
    elif kind == "xgb": m.save_model(path + ".json")
    else: m.save_model(path + ".cbm")

def space(trial, kind):
    if kind == "lgb":
        return {"n": trial.suggest_int("n", 300, 3000, log=True), "learning_rate": trial.suggest_float("learning_rate", 0.005, 0.1, log=True),
                "num_leaves": trial.suggest_int("num_leaves", 4, 64, log=True), "min_child_samples": trial.suggest_int("min_child_samples", 3, 40),
                "subsample": trial.suggest_float("subsample", 0.5, 1.0), "subsample_freq": 1, "colsample_bytree": trial.suggest_float("colsample_bytree", 0.2, 1.0),
                "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 30, log=True), "reg_alpha": trial.suggest_float("reg_alpha", 1e-3, 10, log=True),
                "max_cat_to_onehot": 8, "cat_smooth": trial.suggest_float("cat_smooth", 1, 50, log=True)}
    if kind == "xgb":
        return {"n": trial.suggest_int("n", 300, 3000, log=True), "learning_rate": trial.suggest_float("learning_rate", 0.005, 0.1, log=True),
                "max_depth": trial.suggest_int("max_depth", 2, 8), "min_child_weight": trial.suggest_float("min_child_weight", 0.5, 20, log=True),
                "subsample": trial.suggest_float("subsample", 0.5, 1.0), "colsample_bytree": trial.suggest_float("colsample_bytree", 0.2, 1.0),
                "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 30, log=True), "reg_alpha": trial.suggest_float("reg_alpha", 1e-3, 10, log=True)}
    return {"n": trial.suggest_int("n", 400, 2500, log=True), "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.15, log=True),
            "depth": trial.suggest_int("depth", 3, 7), "l2_leaf_reg": trial.suggest_float("l2_leaf_reg", 0.5, 30, log=True),
            "rsm": trial.suggest_float("rsm", 0.2, 1.0), "subsample": trial.suggest_float("subsample", 0.5, 1.0), "bootstrap_type": "Bernoulli"}

def oof(kind, params, D, fl, cache, seed=0, trial=None):
    import optuna
    pred = np.zeros(len(D.y))
    for i, (a, b) in enumerate(fl):
        Xa, Xb = cache[i]
        pred[b] = fit_predict(kind, dict(params), Xa, D.y[a], D.w[a], Xb, seed, D.op(a), D.op(b))[1]
        if trial is not None:
            trial.report(score(pred, D, np.concatenate([fl[j][1] for j in range(i + 1)])), i)
            if trial.should_prune(): raise optuna.TrialPruned()
    return pred

def main():
    import optuna, lightgbm as lgb
    from scipy.optimize import nnls
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    ap = argparse.ArgumentParser(); ap.add_argument("--profile", choices=["listing", "building"], required=True)
    ap.add_argument("--trials", type=int, default=200); ap.add_argument("--seeds", type=int, default=10); ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--holdout", type=float, default=0.2); ap.add_argument("--models", default="lgb,cat,xgb"); ap.add_argument("--tag", default="structured-v3")
    a = ap.parse_args(); D = Data(a.profile); tr = D.tr; N = len(tr)
    # 1. lock away 20% of buildings that have scored rows; nothing below looks at them until step 5
    gs = np.unique(tr.loc[tr["_scored"], "_cvgroup"]); rng = np.random.RandomState(11)
    test_g = set(rng.choice(gs, int(round(a.holdout * len(gs))), replace=False))
    is_test = tr["_cvgroup"].isin(test_g).values; di, ti = np.where(~is_test)[0], np.where(is_test)[0]
    log(f"[{a.profile}] {N} training rows ({int(D.scored.sum())} scored) in {tr['_cvgroup'].nunique()} buildings, {len(D.feats)} features; "
        f"holdout {len(test_g)} buildings / {int(D.scored[ti].sum())} scored rows")
    fl = [(di[x], di[y]) for x, y in make_folds(tr["_cvgroup"].values[di], a.folds)]
    cache = [(D.X(x, x, True), D.X(x, y, False)) for x, y in fl]
    # 2. tune each model family on grouped CV (median pruning after fold 2)
    storage = f"sqlite:///{p('optuna.db')}"; params, oofs = {}, {}
    for kind in a.models.split(","):
        st = optuna.create_study(direction="minimize", study_name=f"{SCHEMA}-{D.fingerprint}-f{a.folds}-h{a.holdout}-{a.tag}-{a.profile}-{kind}", storage=storage, load_if_exists=True,
                                 sampler=optuna.samplers.TPESampler(seed=1, multivariate=True),
                                 pruner=optuna.pruners.MedianPruner(n_startup_trials=20, n_warmup_steps=1))
        left = a.trials - sum(t.state.name in ("COMPLETE", "PRUNED") for t in st.trials); t0 = time.time()
        def cb(s, t, kind=kind):
            if t.number % 10 == 0 and any(x.state.name == "COMPLETE" for x in s.trials):
                log(f"  {a.profile} {kind} trial {t.number}: {'pruned' if t.value is None else f'{t.value:.4f}'} (best {s.best_value:.4f})")
        if left > 0: st.optimize(lambda t: score(oof(kind, space(t, kind), D, fl, cache, trial=t), D, di), n_trials=left, callbacks=[cb])
        params[kind] = space(optuna.trial.FixedTrial(st.best_params), kind)  # includes the fixed settings, not just tuned ones
        log(f"{a.profile} {kind}: best CV |log err| {st.best_value:.4f} ({time.time()-t0:.0f}s, {sum(t.state.name == 'PRUNED' for t in st.trials)} pruned)")
        oofs[kind] = np.mean([oof(kind, params[kind], D, fl, cache, seed=s) for s in range(min(a.seeds, 3))], axis=0)
    # 3. blend (NNLS on CV predictions) and pick the best candidate
    K = list(oofs); M = np.column_stack([oofs[k] for k in K]); sm = di[D.scored[di]]; sw = np.sqrt(D.w[sm])
    coef, _ = nnls(M[sm] * sw[:, None], D.y[sm] * sw); coef = coef / coef.sum() if coef.sum() else np.ones(len(K)) / len(K)
    cands = {k: oofs[k] for k in K}; cands["stack"] = M @ coef
    chosen = min(cands, key=lambda k: score(cands[k], D, di))
    wts = dict(zip(K, coef)) if chosen == "stack" else {chosen: 1.0}
    wts = {k: v for k, v in wts.items() if v > 0.01}; tot = sum(wts.values()); wts = {k: float(v / tot) for k, v in wts.items()}; use = list(wts)
    plain = sum(wts[k] * oofs[k] for k in use)
    # 4. building correction strength k, chosen on CV predictions only
    def prod(pred, src, dst, k):
        c, n = apply_corr(corr_table(D.grp[src], D.unit[src], (D.y - pred)[src], D.rw[src]), D.grp[dst], D.unit[dst], k)
        out = pred.copy(); out[dst] = pred[dst] + c; nn = np.zeros(N); nn[dst] = n; return out, nn
    kscore = {k: score(prod(plain, di, di, k)[0], D, di) for k in KGRID}; kbest = min(kscore, key=kscore.get)
    prod_dev, n_dev = prod(plain, di, di, kbest)
    basis = tr["_basis"].values; res = np.abs(prod_dev - D.y)
    key = lambda i, n: f"{basis[i]}|{'bldg' if n[i] > 0 else 'new'}"
    bands = {"all": float(np.quantile(res[sm], 0.8))}
    for grp_of in (lambda i: basis[i], lambda i: key(i, n_dev)):
        lab = np.array([grp_of(i) for i in sm])
        for g in set(lab):
            if (lab == g).sum() >= 15: bands[g] = float(np.quantile(res[sm[lab == g]], 0.8))
    band = lambda i, n: bands.get(key(i, n), bands.get(basis[i], bands["all"]))
    log(f"{a.profile} chosen {chosen} {wts}; building correction k={kbest} (CV score {kscore[kbest]:.4f} vs {kscore[1e9]:.4f} without)")
    # 5. holdout: fit on all tuning buildings, score the locked-away ones once
    Xd, Xt = D.X(di, di, True), D.X(di, ti, False); pt = np.zeros(N)
    for kind in use:
        pt[ti] += wts[kind] * np.mean([fit_predict(kind, dict(params[kind]), Xd, D.y[di], D.w[di], Xt, s, D.op(di), D.op(ti))[1] for s in range(3)], axis=0)
    prod_t, n_t = prod(pt, ti, ti, kbest)
    dl = tr.iloc[di]; med = dl.groupby(["_basis", dl["beds"].clip(upper=8)])["_y"].median()
    base_t = np.full(N, float(dl["_y"].median()))
    kk = pd.MultiIndex.from_arrays([tr["_basis"].values[ti], tr["beds"].clip(upper=8).values[ti]])
    base_t[ti] = np.where(np.isnan(med.reindex(kk).values), base_t[ti], med.reindex(kk).values)
    st_ = ti[D.scored[ti]]
    cover = float(np.mean([abs(prod_t[i] - D.y[i]) <= band(i, n_t) for i in st_])) if len(st_) else None
    holdout = {"production": metrics(prod_t, D, ti), "model_only": metrics(pt, D, ti), "baseline": metrics(base_t, D, ti),
               "with_building_prices": metrics(prod_t, D, ti[n_t[ti] > 0]), "new_building": metrics(prod_t, D, ti[n_t[ti] == 0]),
               "band_coverage": cover}
    if a.profile == "building":
        holdout["current_listings"] = metrics(prod_t, D, ti[tr["_kind"].values[ti] == "current"])
        holdout["recent_rentcast"] = metrics(prod_t, D, ti[tr["_id"].str.startswith("rc:").values[ti]])
    log(f"{a.profile} HOLDOUT production {holdout['production']}")
    log(f"{a.profile} HOLDOUT baseline   {holdout['baseline']}")
    # 6. production models: fold models (serve buildings with known prices, and give every labeled row an
    #    out-of-sample residual) plus a full-data seed bag for buildings never seen in training
    os.makedirs(p('models'), exist_ok=True)
    out = tempfile.mkdtemp(prefix=f'.{a.profile}-', dir=p('models'))
    fold_of, oof_all = {}, np.zeros(N); every = np.arange(N)
    for f, (x, y) in enumerate(make_folds(tr["_cvgroup"].values, a.folds, seed=3)):
        Xa, Xb = D.X(x, x, True), D.X(x, y, False)
        for kind in use:
            ps = []
            for s in range(2):
                m, pr = fit_predict(kind, dict(params[kind]), Xa, D.y[x], D.w[x], Xb, s, D.op(x), D.op(y)); save_model(m, kind, os.path.join(out, f"fold{f}_{kind}_{s}")); ps.append(pr)
            oof_all[y] += wts[kind] * np.mean(ps, axis=0)
        fold_of.update({g: f for g in set(tr["_cvgroup"].values[y])})
    pd.DataFrame({"_group": D.grp, "_unit": D.unit, "r": D.y - oof_all, "w": D.rw}).to_parquet(os.path.join(out, "resid.parquet"))
    Xall = D.X(every, every, True)
    for kind in use:
        for s in range(a.seeds):
            m, _ = fit_predict(kind, dict(params[kind]), Xall, D.y, D.w, Xall.iloc[:1], s, D.op(every), D.op(every[:1])); save_model(m, kind, os.path.join(out, f"full_{kind}_{s}"))
        log(f"  {a.profile}: saved {a.seeds} full + {2 * a.folds} fold {kind} models")
    # 7. card
    act = np.exp(D.y); ape = np.abs(np.exp(prod_dev) - act) / act
    S = set(sm); worst = [i for i in np.argsort(-ape) if i in S and tr["_kind"].iloc[i] != "user"][:40]
    imp = lgb.LGBMRegressor(objective="l1", n_estimators=600, verbose=-1).fit(Xall, D.y, sample_weight=D.w)
    card = {"dataset_schema": SCHEMA, "dataset_fingerprint": D.fingerprint, "tuning_trials": a.trials, "dataset_quality": jload(p("dataset-quality.json"), {}), "feature_policy": "structured_only", "profile": a.profile, "chosen": chosen, "weights": wts, "use": use, "params": params, "features": D.feats, "use_op": D.use_op,
            "operators": list(tr["_opcode"].cat.categories), "k": kbest, "bands_log80": bands, "fold_of": fold_of, "holdout": holdout,
            "cv": {"candidates": {k: metrics(v, D, di) for k, v in cands.items()}, "production": metrics(prod_dev, D, di),
                   "with_building_prices": metrics(prod_dev, D, di[n_dev[di] > 0]), "new_building": metrics(prod_dev, D, di[n_dev[di] == 0]),
                   "by_basis": {b: metrics(prod_dev, D, di[basis[di] == b]) for b in ("unit", "room", "shared")}, "k_scores": {str(k): v for k, v in kscore.items()}},
            "n_train": N, "n_scored": int(D.scored.sum()), "n_history": int((tr["_kind"] == "history").sum()), "n_buildings": int(tr["_cvgroup"].nunique()),
            "worst": [{"address": tr["_addr"].iloc[i], "basis": basis[i], "beds": None if tr["beds"].iloc[i] != tr["beds"].iloc[i] else float(tr["beds"].iloc[i]),
                       "posted": round(float(np.exp(D.y[i] + tr["_off"].iloc[i]))), "predicted": round(float(np.exp(prod_dev[i] + tr["_off"].iloc[i]))),
                       "error": round(float(ape[i]), 3), "operator": tr["_operator"].iloc[i]} for i in worst],
            "importance": sorted(zip(D.feats, map(float, imp.booster_.feature_importance("gain"))), key=lambda x: -x[1])[:30],
            "trained": time.strftime("%Y-%m-%d %H:%M")}
    save(card, os.path.join(out, "card.json"))
    # Publish a completed profile only; keep the prior version recoverable.
    destination, previous = p('models', a.profile), p('models', '.previous-' + a.profile)
    if os.path.exists(previous): shutil.rmtree(previous)
    if os.path.exists(destination): os.replace(destination, previous)
    try: os.replace(out, destination)
    except Exception:
        if os.path.exists(previous): os.replace(previous, destination)
        raise
    top = jload(p("models", "card.json"), {}) or {}; top = top if "profiles" in top else {"profiles": {}}
    top["profiles"][a.profile] = {k: card[k] for k in ("chosen", "weights", "holdout", "n_train", "trained")}; save(top, p("models", "card.json"))
    write_card(); mark(f"train-{a.profile}")

def write_card():
    import html
    pct = lambda v: "–" if v is None else f"{100*v:.1f}%"
    def row(name, m): return "" if not m else f"<tr><td>{name}</td><td>{m['n']}</td><td>{m['buildings']}</td><td>{pct(m['median_ape'])}</td><td>{pct(m['mape'])}</td><td>{pct(m['within10'])}</td><td>{pct(m['within20'])}</td></tr>"
    hdr = "<tr><th></th><th>Rows</th><th>Buildings</th><th>Median error</th><th>Mean error</th><th>Within ±10%</th><th>Within ±20%</th></tr>"
    body = ""
    for prof, title in (("listing", "Listing model: unpriced listings"), ("building", "Building model: buildings with no listing")):
        c = jload(p("models", prof, "card.json"))
        if not c: continue
        h, cv = c["holdout"], c["cv"]
        extra = "".join(row(n, h.get(k)) for k, n in (("current_listings", "…current listings"), ("recent_rentcast", "…RentCast rents, last 12 months")))
        body += f"""<h2>{title}</h2><p>Trained {c['trained']} on {c['n_train']:,} rents ({c['n_history']:,} historical) from {c['n_buildings']} buildings;
{c['n_scored']:,} are scored. Chosen: <b>{c['chosen']}</b> {html.escape(json.dumps({k: round(v, 3) for k, v in c['weights'].items()}))}.
Building correction k = {c['k']}.</p>
<h3>Locked-away buildings (never used for tuning or model choice)</h3><table>{hdr}
{row('Model + other-unit correction (before comparable overrides)', h['production'])}{row('Model only', h['model_only'])}
{row('Baseline: median for same basis + beds', h['baseline'])}{row('…building has other known prices', h['with_building_prices'])}
{row('…building never seen', h['new_building'])}{extra}</table>
<p>80% range coverage on these buildings: {pct(h['band_coverage'])} (target 80%).</p>
<h3>Cross-validation on the other buildings</h3><table>{hdr}{row('Model + building correction', cv['production'])}
{''.join(row(k, m) for k, m in cv['candidates'].items())}{''.join(row('basis: ' + b, m) for b, m in cv['by_basis'].items())}</table>
<h3>Worst 40 misses in cross-validation (check for data errors)</h3><table><tr><th>Address</th><th>Basis</th><th>Beds</th><th>Posted</th><th>Model</th><th>Error</th><th>Operator</th></tr>
{''.join(f"<tr><td>{html.escape(str(w['address']))}</td><td>{w['basis']}</td><td>{w['beds']}</td><td>${w['posted']:,}</td><td>${w['predicted']:,}</td><td>{100*w['error']:.0f}%</td><td>{html.escape(str(w['operator']))}</td></tr>" for w in c['worst'])}</table>
<h3>Top features (gain)</h3><table>{''.join(f"<tr><td>{html.escape(f)}</td><td>{v:,.0f}</td></tr>" for f, v in c['importance'])}</table>"""
    os.makedirs(os.path.join(p(), "..", "..", "reports"), exist_ok=True)
    open(os.path.join(p(), "..", "..", "reports", "model_card.html"), "w").write(f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Rent Model Card</title>
<style>body{{font:14px -apple-system,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;background:#fff;color:#111}}table{{border-collapse:collapse;width:100%;margin:8px 0 20px}}td,th{{border-bottom:1px solid #ddd;padding:6px;text-align:left}}</style>
<h1>Rent model card</h1><p>The model-only row measures buildings held out of fitting. Corrected results also use other observed units in those buildings; comparable overrides are not evaluated here. A building's other known prices adjust the
estimate after the model has predicted it, using residuals from models that never saw that building.</p>{body}""")

if __name__ == "__main__":
    main()
