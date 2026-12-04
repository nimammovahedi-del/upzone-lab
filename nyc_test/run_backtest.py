import json, sys
from upzone.capacity import run, Assumptions
lots = [l for l in json.load(open("data/atlantic_mx.json"))
        if l["zonedist1"] in {"M1-1A/R6B", "M1-2A/R6A", "M1-3A/R7D", "M1-4A/R9A"}]
before = lambda l: "R6B" if l["zonedist1"] == "M1-1A/R6B" else "M1-1"   # assumed pre-2025 zoning
after = lambda l: l["zonedist1"]
for label, a in [("central", Assumptions()),
                 ("low", Assumptions(gsf_per_unit=1100, soft_site_ratio=0.4, use_uap=False)),
                 ("high", Assumptions(gsf_per_unit=850, soft_site_ratio=0.6, min_lot_sf=2500))]:
    tot, rows, _ = run(lots, before, after, a)
    print(label, tot)
json.dump(rows, open("data/backtest_lots.json", "w"), indent=0)
tot, rows, _ = run(lots, before, after, Assumptions())
rows.sort(key=lambda r: -r["net_new_likely"])
for r in rows[:8]: print(r["address"], r["after"], r["net_new_likely"], r["why"])
