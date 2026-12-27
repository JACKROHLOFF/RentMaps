"""Time-forward check: do older rents, adjusted by the Zillow rent index, predict today's rents?

  python ml/time_holdout.py --profile listing|building [--test-from 2026-11] [--cutoffs 2023-11,2024-11,2025-11,2026-11] [--seeds 2]

For each cutoff, fit on rows observed before it and score the scored rows observed on or after --test-from
(the newest prices). Every fit runs twice on identical rows and settings:
  indexed : labels as trained (old rents scaled to today's level by ZORI)
  nominal : the same rents as originally quoted, with no index adjustment
If the index works, indexed beats nominal, its signed bias stays near zero, and its error grows little as the
training data gets older. Earlier cutoffs also have fewer rows, so part of their extra error is less data, not age.

Uses the settings in the saved model card (no tuning here, so the newest prices never influence a choice).
Building correction is not applied: this measures the model itself. Reads train.py; changes nothing it saves."""
import argparse, json, os, sys, time, warnings
import numpy as np, pandas as pd
from common import p, log, save, load as jload
from train import Data, fit_predict
warnings.filterwarnings("ignore")


def months_before(ym, n):
    t = pd.Period(ym, "M") - n
    return str(t)


def summary(pred, y, idx):
    if not len(idx): return None
    err = pred[idx] - y[idx]; act = np.exp(y[idx]); ape = np.abs(np.exp(pred[idx]) - act) / act
    return {"n": int(len(idx)), "median_ape": float(np.median(ape)), "within10": float((ape <= .1).mean()),
            "within20": float((ape <= .2).mean()),
            # Positive: predictions run high. A stale, unadjusted market shows up as a negative bias.
            "median_bias": float(np.expm1(np.median(err)))}


def with_labels(D, t):
    """A shallow copy of D whose labels (and the operator feature built from them) use t."""
    E = object.__new__(type(D)); E.__dict__.update(D.__dict__)
    E.tr = D.tr.assign(_t=t, _y=t); E.y = t.values if hasattr(t, "values") else t
    return E


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=["listing", "building"], required=True)
    ap.add_argument("--test-from", default=None, help="YYYY-MM; default: newest month with scored rows")
    ap.add_argument("--cutoffs", default=None, help="comma-separated YYYY-MM; default: test month and 12/24/36 months earlier")
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--models", default=None, help="override the card's model families, e.g. lgb")
    ap.add_argument("--min-train", type=int, default=250)
    a = ap.parse_args()

    card = jload(p("models", a.profile, "card.json"))
    if not card: sys.exit(f"No saved {a.profile} model card; run train.py first")
    use = a.models.split(",") if a.models else card["use"]
    weights = {k: (card["weights"].get(k, 0) if not a.models else 1 / len(use)) for k in use}
    total = sum(weights.values()) or 1; weights = {k: v / total for k, v in weights.items()}

    D = Data(a.profile); tr = D.tr
    month = tr["_obs"].astype(str).str[:7].values
    test_from = a.test_from or max(month[D.scored])
    cutoffs = a.cutoffs.split(",") if a.cutoffs else [months_before(test_from, n) for n in (36, 24, 12, 0)]
    if any(c > test_from for c in cutoffs): sys.exit("Every cutoff must be on or before --test-from")
    test = np.where(D.scored & (month >= test_from))[0]
    # Index factor per row, recovered from the saved prices: log(indexed) - log(as quoted).
    logidx = np.log(tr["_rent"].astype(float)) - np.log(tr["_nominal_rent"].astype(float))
    logidx = logidx.fillna(0).values
    labels = {"indexed": D, "nominal": with_labels(D, tr["_t"] - logidx)}
    basis = tr["_basis"].astype(str).values
    source = np.where(tr["_id"].astype(str).str.startswith("rc:") | tr["_src"].astype(str).eq("rentcast"), "rentcast", "listings")
    log(f"[{a.profile}] time-forward test: {len(test)} scored rows from {test_from}; models {weights} "
        f"(card trained {card['trained']}, {card.get('tuning_trials')} trials)")

    out = {"profile": a.profile, "test_from": test_from, "test_rows": int(len(test)),
           "card_trained": card["trained"], "card_trials": card.get("tuning_trials"), "models": weights,
           "seeds": a.seeds, "run": time.strftime("%Y-%m-%d %H:%M"), "cutoffs": []}
    for cut in cutoffs:
        train = np.where(month < cut)[0]
        if len(train) < a.min_train:
            log(f"  cutoff {cut}: only {len(train)} training rows; skipped"); continue
        seen = set(tr["_cvgroup"].values[train])
        unseen = test[~np.isin(tr["_cvgroup"].values[test], list(seen))]
        row = {"cutoff": cut, "train_rows": int(len(train)), "train_newest": str(max(month[train])),
               "train_median_age_months": float(np.median([(pd.Period(test_from, "M") - pd.Period(m, "M")).n for m in month[train]])),
               "unseen_building_rows": int(len(unseen))}
        for name, E in labels.items():
            Xa, Xb = E.X(train, train, True), E.X(train, test, False); pred = np.zeros(len(tr))
            for kind in use:
                fits = [fit_predict(kind, dict(card["params"][kind]), Xa, E.y[train], E.w[train], Xb, s, E.op(train), E.op(test))[1]
                        for s in range(a.seeds)]
                pred[test] += weights[kind] * np.mean(fits, axis=0)
            # Baseline: median of older rents for the same price basis and bedroom count.
            old = pd.DataFrame({"b": tr["_basis"].values[train], "k": tr["beds"].clip(upper=8).values[train], "y": E.y[train]})
            med = old.groupby(["b", "k"])["y"].median(); key = pd.MultiIndex.from_arrays([tr["_basis"].values[test], tr["beds"].clip(upper=8).values[test]])
            base = np.full(len(tr), float(np.median(E.y[train]))); got = med.reindex(key).values
            base[test] = np.where(np.isnan(got), base[test], got)
            row[name] = {"model": summary(pred, E.y, test), "model_unseen_buildings": summary(pred, E.y, unseen),
                         "baseline": summary(base, E.y, test),
                         # Older rows are mostly RentCast whole units; today's listings are mostly rooms. Compare like with like.
                         "model_by_basis": {b: summary(pred, E.y, test[basis[test] == b]) for b in sorted(set(basis[test]))},
                         "model_by_source": {s: summary(pred, E.y, test[source[test] == s]) for s in sorted(set(source[test]))},
                         "baseline_by_basis": {b: summary(base, E.y, test[basis[test] == b]) for b in sorted(set(basis[test]))}}
        row["train_basis_share"] = {b: float(np.mean(basis[train] == b)) for b in sorted(set(basis[train]))}
        out["cutoffs"].append(row)
        i, n = row["indexed"]["model_by_basis"].get("unit"), row["nominal"]["model_by_basis"].get("unit")
        if i and n:
            log(f"  before {cut}: {len(train)} rows (median {row['train_median_age_months']:.0f} mo old) | whole units, n={i['n']}: "
                f"indexed {100*i['median_ape']:.1f}% (bias {100*i['median_bias']:+.1f}%) | nominal {100*n['median_ape']:.1f}% (bias {100*n['median_bias']:+.1f}%)")
    path = p(f"time-holdout-{a.profile}.json"); save(out, path); log(f"saved {path}")


if __name__ == "__main__":
    main()
