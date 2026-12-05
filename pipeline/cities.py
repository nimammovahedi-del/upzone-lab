"""SB 79 capacity for LA County cities on the SCAG stop map (no city zoning yet).

For each city: every assessor parcel, its edge distance to the nearest SB 79 entrance,
the SB 79 minimum standard that applies, homes allowed, homes there today.
Writes out/cities/<slug>/{summary.json,parcels.csv,parcels.geojson,stops.json}.
"""
import csv, json, os, sys, collections
from shapely.geometry import shape, mapping
from shapely.ops import transform
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT

SCAG_STOPS = "https://rdp.scag.ca.gov/mapping/rest/services/SB79/SB79/MapServer/0"
PARCELS = "https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0"
# slug: (name, assessor TaxRateCity, 2020 Census population)
CITIES = {
    "santa-monica": ("Santa Monica", "SANTA MONICA", 93076),
    "west-hollywood": ("West Hollywood", "WEST HOLLYWOOD", 35757),
    "culver-city": ("Culver City", "CULVER CITY", 40779),
    "pasadena": ("Pasadena", "PASADENA", 138699),
    "south-pasadena": ("South Pasadena", "SOUTH PASADENA", 26943),
    "inglewood": ("Inglewood", "INGLEWOOD", 107762),
    "burbank": ("Burbank", "BURBANK", 107337),
    "glendale": ("Glendale", "GLENDALE", 196543),
    "long-beach": ("Long Beach", "LONG BEACH", 466742),
}
NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional"}   # proxy until city zoning is encoded
only = set(sys.argv[1:])
to_ft = Transformer.from_crs(4326, 2229, always_xy=True).transform
to_ll = Transformer.from_crs(2229, 4326, always_xy=True).transform

stops = []
for f in features(SCAG_STOPS):
    a = f["properties"]; tier = {"T1": 1, "T2": 2}.get((a.get("SB79_TIER") or "").strip())
    if tier and f.get("geometry"):
        stops.append(dict(tier=tier, g=transform(to_ft, shape(f["geometry"])), name=a.get("STOP_NAME") or "",
                          line=a.get("TRN_LINE") or "", mode=a.get("TRN_MODE") or "", city=a.get("CITY") or ""))
tree = STRtree([s["g"] for s in stops])
print("stops", len(stops), flush=True)
A = Assumptions()
index = []
for slug, (name, tax_city, pop) in CITIES.items():
    if only and slug not in only:
        continue
    reach = HALF_MI_FT if pop >= 35000 else 1320
    parcels = features(PARCELS, where=f"TaxRateCity = '{tax_city}'",
                       out_fields="AIN,SitusAddress,UseType,UseDescription,YearBuilt1,Units1,Units2,Units3,Units4,Units5,Roll_LandValue,Roll_ImpValue")
    merged = {}
    for p in parcels:
        if not p.get("geometry"):
            continue
        g = transform(to_ft, shape(p["geometry"])); pr = p["properties"]
        key = (round(g.centroid.x), round(g.centroid.y), round(g.area))
        units = sum(int(pr.get(f"Units{i}") or 0) for i in range(1, 6))
        if key in merged:
            merged[key]["existing_units"] += units; continue
        best = None
        for i in tree.query(g, predicate="dwithin", distance=reach + 1500):
            s = stops[i]; d = g.distance(s["g"]); std = standard(s["tier"], d, pop)
            if std and (best is None or std[1] > best[1][1] or (std[1] == best[1][1] and d < best[0])):
                best = (d, std, s)
        ctx_near = len(tree.query(g, predicate="dwithin", distance=reach + 1200)) > 0
        if not best and not ctx_near:
            continue
        r = dict(ain=pr["AIN"], address=(pr.get("SitusAddress") or "").strip(), use=pr.get("UseType"), use_desc=pr.get("UseDescription"),
                 lot_sf=round(g.area), existing_units=units, year_built=pr.get("YearBuilt1"),
                 land_value=pr.get("Roll_LandValue"), imp_value=pr.get("Roll_ImpValue"),
                 _geom=transform(to_ll, g).simplify(0.00001))
        if best:
            d, (h, dens, far), s = best
            r.update(tier=s["tier"], stop=s["name"].split(" - ")[0], line=s["line"], dist_ft=round(d),
                     sb79_height=h, sb79_density=dens, sb79_far=far, sb79_homes=round(homes_allowed(g.area, dens, far, A), 1))
        merged[key] = r
    rows = list(merged.values())
    zone = [r for r in rows if r.get("tier") and r["use"] not in NOT_ELIGIBLE_USE]
    excl = [r for r in rows if r.get("tier") and r["use"] in NOT_ELIGIBLE_USE]
    if not zone:
        print(slug, "no SB 79 zones", flush=True); continue
    tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["lot_sf"] for r in rs) / 43560, 1),
                          sb79_homes=round(sum(r["sb79_homes"] for r in rs)), existing=sum(r["existing_units"] for r in rs))
    by_stop = collections.defaultdict(list)
    for r in zone: by_stop[r["stop"]].append(r)
    by_use = collections.defaultdict(list)
    for r in zone: by_use[r["use"] or "Unknown"].append(r)
    city_stops = {}
    for r in zone:
        city_stops.setdefault(r["stop"], None)
    stop_pts = []
    seen = set()
    for s in stops:
        nm = s["name"].split(" - ")[0]
        if nm in city_stops and nm not in seen:
            seen.add(nm); ll = transform(to_ll, s["g"])
            stop_pts.append(dict(name=nm, tier=s["tier"], line=s["line"], mode=s["mode"], lon=round(ll.x, 6), lat=round(ll.y, 6)))
    summary = dict(slug=slug, name=name, population=pop, half_mile=pop >= 35000, totals=tot(zone),
                   excluded=tot(excl) if excl else None,
                   by_station=sorted(({"station": k, **tot(v), "tier": v[0]["tier"], "line": v[0]["line"]} for k, v in by_stop.items()), key=lambda x: -x["sb79_homes"]),
                   by_use=sorted(({"use": k, **tot(v)} for k, v in by_use.items()), key=lambda x: -x["sb79_homes"]),
                   tiers=dict(collections.Counter(f"T{r['tier']}" for r in zone)))
    od = f"out/cities/{slug}"; os.makedirs(od, exist_ok=True)
    json.dump(summary, open(f"{od}/summary.json", "w"), indent=1)
    json.dump(stop_pts, open(f"{od}/stops.json", "w"))
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(r["_geom"]),
         "properties": {"ain": r["ain"], "eligible": bool(r.get("tier")) and r["use"] not in NOT_ELIGIBLE_USE}} for r in rows]}
    json.dump(fc, open(f"{od}/parcels.geojson", "w"), separators=(",", ":"))
    with open(f"{od}/parcels.csv", "w", newline="") as fh:
        keys = ["ain", "address", "use", "use_desc", "lot_sf", "existing_units", "year_built", "land_value", "imp_value",
                "tier", "stop", "line", "dist_ft", "sb79_height", "sb79_density", "sb79_far", "sb79_homes"]
        w = csv.DictWriter(fh, keys, extrasaction="ignore"); w.writeheader(); w.writerows(r for r in rows if r.get("tier"))
    index.append(dict(slug=slug, name=name, population=pop, **summary["totals"], stations=len(stop_pts)))
    print(slug, summary["totals"], len(rows), "rows", flush=True)
os.makedirs("out/cities", exist_ok=True)
json.dump(sorted(index, key=lambda x: -x["sb79_homes"]), open("out/cities/index.json", "w"), indent=1)
