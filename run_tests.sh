#!/bin/sh
# Every check. Needs Python 3.9+ and Node 20+; no packages to install.
cd "$(dirname "$0")" || exit 1
python3 webdata.py || exit 1
fail=0
python3 -m unittest discover -s housing_configurations -t . || fail=1
for t in scraper/test_*.py tools/test_*.py; do echo "== $t"; PYTHONPATH=. python3 -W ignore::ResourceWarning "$t" || fail=1; done
for t in tools/test_*.cjs; do echo "== $t"; node "$t" || fail=1; done
exit $fail
