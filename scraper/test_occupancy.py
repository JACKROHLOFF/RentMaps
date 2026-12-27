import sys, os; sys.path.insert(0, os.path.dirname(__file__))
from occupancy import analyze
CASES = [
  ("2 bd marketed for 2, double rooms -> 4", {"beds": 2, "unitSpecs": "2 bd, 1 ba", "description": "Very spacious, 2 huge double rooms, gated parking", "rent": 3600}, dict(max=4, conf="stated")),
  ("explicit max", {"beds": 4, "unitSpecs": "4 bd, 2 ba", "description": "MAX OCCUPANCY: 6\nNO PETS", "rent": 3780}, dict(max=6, conf="stated")),
  ("occupance limit", {"beds": 3, "description": "Occupance limit = 4 persons.", "rent": 4480}, dict(max=4)),
  ("2x4 student config", {"beds": 2, "unitSpecs": "2 bd / 2 ba", "description": "2 bed / 4 person apartments", "rent": 5000}, dict(max=4, adv=4)),
  ("1 bed fits 2 via floor plan", {"beds": 1, "unitSpecs": "1 bd", "rent": 2100}, dict(max=2, conf="floorplan", rooms=[{"label": "Bedroom", "sqft": 156}])),
  ("2 bed small rooms stays 2", {"beds": 2, "unitSpecs": "2 bd", "rent": 2600}, dict(max=2, conf="floorplan", rooms=[{"label": "Bedroom 1", "sqft": 100}, {"label": "Bedroom 2", "sqft": 95}])),
  ("private room", {"beds": 3, "isRoom": True, "unitSpecs": "Room in 3 bd / 3 ba", "rent": 1200}, dict(pp=1200)),
  ("per-person tiers", {"beds": 1, "description": "1 Person: Rent = $1,800. 2 Person: Rent = $2,200", "rent": 1800}, dict(max=2, ppmax=1100)),
  ("range max", {"beds": 2, "description": "MAX OCCUPANCY: 1-4", "rent": 2400}, dict(max=4)),
  ("word number accommodating", {"beds": 5, "description": "5 bedrooms and 3 bathrooms, accommodating up to 8 people", "rent": 9000}, dict(max=8)),
  ("all doubles", {"beds": 3, "description": 'THIS IS A LARGE THREE BEDROOM WITH 3 "DOUBLE" BEDROOMS', "rent": 5100}, dict(max=6)),
]
bad = 0
for name, rec, exp in CASES:
    r = analyze(rec, exp.get("rooms"))
    ok = True
    if "max" in exp and r["real"]["max"] != exp["max"]: ok = False
    if "conf" in exp and r["confidence"] != exp["conf"]: ok = False
    if "adv" in exp and r["advertisedPeople"] != exp["adv"]: ok = False
    if "ppmax" in exp and r["pricePerPerson"]["atMax"] != exp["ppmax"]: ok = False
    if "pp" in exp and r["pricePerPerson"]["atMin"] != exp["pp"]: ok = False
    bad += not ok
    print(("PASS " if ok else "FAIL ") + name, "->", r["real"], r["confidence"], r["pricePerPerson"], r["conflicts"] or "")
print("failures:", bad); sys.exit(1 if bad else 0)
