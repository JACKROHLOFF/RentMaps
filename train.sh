#!/bin/bash
# One command to (re)build the rent model on this Mac. Resumable; safe to Ctrl-C and rerun.
#   ./train.sh            full run (200 Optuna trials/model + 10-seed bags,
#                         for both the listing model and the building model)
#   ./train.sh --quick    smoke run (~5 min)
#   ./train.sh --data-only rebuild cleaned observations from local data without collection or training
#   ./train.sh --fresh    forget cached stages and the Optuna study, start over
set -e
cd "$(dirname "$0")"
TRIALS=${TRIALS:-200}; SEEDS=${SEEDS:-10}; TAG=structured-v3
[ "$1" = "--quick" ] && { TRIALS=8; SEEDS=2; TAG=quick; }   # separate Optuna studies, so a smoke run never seeds the real one
[ "$1" = "--fresh" ] && rm -f data/ml/.done-* data/ml/optuna.db
UV=$(command -v uv || echo ~/.local/bin/uv)
if [ ! -x .venv/bin/python ]; then
  echo "== creating .venv (Python 3.12)"; "$UV" venv --python 3.12 .venv -q
  "$UV" pip install --python .venv/bin/python -q lightgbm catboost xgboost scikit-learn optuna pandas pyarrow scipy
fi
# LightGBM/XGBoost wheels expect Homebrew libomp; reuse the copy scikit-learn bundles
SP=$(.venv/bin/python -c "import site;print(site.getsitepackages()[0])")
for lib in "$SP/lightgbm/lib/lib_lightgbm.dylib" "$SP/xgboost/lib/libxgboost.dylib"; do
  d=$(dirname "$lib"); if [ -f "$lib" ] && [ ! -f "$d/libomp.dylib" ]; then
    cp "$SP/sklearn/.dylibs/libomp.dylib" "$d/"; install_name_tool -add_rpath @loader_path "$lib" 2>/dev/null || true; codesign -f -s - "$lib" 2>/dev/null; fi
done
PY="$(pwd)/.venv/bin/python"
cd ml
if [ "$1" = "--data-only" ]; then
  exec "$PY" build_dataset.py
fi
[ -f ../data/ml/.done-enrich ]  || $PY enrich.py
$PY rent_index.py
# Optional dated rents: put RENTCAST_API_KEY in .env, then run ml/rentcast.py yourself first.
$PY build_dataset.py
$PY train.py --profile listing  --trials "$TRIALS" --seeds "$SEEDS" --tag "$TAG"
$PY train.py --profile building --trials "$TRIALS" --seeds "$SEEDS" --tag "$TAG"
$PY predict.py
# Check only, after the app data is published: can older, index-adjusted rents predict the newest ones?
# A failure here warns instead of stopping the run.
for prof in listing building; do
  $PY time_holdout.py --profile "$prof" || echo "== warning: time-forward check failed for $prof"
done
echo "== done. Model card: reports/model_card.html · time-forward check: data/ml/time-holdout-{listing,building}.json"
if [ -t 1 ]; then open ../reports/model_card.html 2>/dev/null || true; fi
