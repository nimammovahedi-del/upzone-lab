"""SB 79 room for homes in Sacramento County, in the same output format as pipeline/sd.py. Room only.

Stations: SACOG's SB 79 stop map (existing and planned TOD stops; no names or tiers), named from SacRT's light rail
station layer (nearest within 800 ft). Every Sacramento stop is light rail or bus, so all are treated as Tier 2.
Lots: Sacramento County parcels (county GIS, with land use and jurisdiction). Homes today are not published per lot.

Writes out/sac/: index.json, stops.geojson, rings.geojson, <slug>/{summary.json,lots.json,addr.json,lots.csv,lots.ndjson.gz}
"""
import collections, csv, gzip, json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
from shapely.geometry import shape, mapping, box
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT, QUARTER_MI_FT, MIN_CITY_POP_FOR_HALF

STOPS = "https://services.sacog.org/hosting/rest/services/Transportation/SB_79_Transit_Oriented_Development_Stops/FeatureServer/0"
SACRT = "https://services5.arcgis.com/XEP9VsTqaoaBCLbL/arcgis/rest/services/SacRT201910/FeatureServer/5"
PARCELS = "https://services1.arcgis.com/5NARefyPVtAeuJPU/arcgis/rest/services/Parcels/FeatureServer/0"
OUT = "out/sac"
CELL_FT = 5000
COUNTY = "Sacramento"
POP = {"Sacramento": 524943, "Elk Grove": 176124, "Citrus Heights": 87583, "Folsom": 80454, "Rancho Cordova": 79332, "Galt": 25383, "Isleton": 784}
UNINC_POP = 600000       # about 0.6 million people live in unincorporated Sacramento County (2020)
to_ft = Transformer.from_crs(4326, 2226, always_xy=True).transform     # California zone 2, US feet
to_ll = Transformer.from_crs(2226, 4326, always_xy=True).transform
A = Assumptions()
os.makedirs(OUT, exist_ok=True)
slugify = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

names = []
try:
    for f in features(SACRT, out_fields="StationName,lines"):
        if f.get("geometry") and f["properties"].get("StationName"):
            names.append((transform(to_ft, shape(f["geometry"])), f["properties"]["StationName"].strip(), f["properties"].get("lines") or ""))
except Exception as e:
    print("SacRT station names not used:", e, flush=True)
ntree = STRtree([g for g, _, _ in names]) if names else None
stops = []
for f in features(STOPS, out_fields="sb79_type"):
    if not f.get("geometry"): continue
    g = transform(to_ft, shape(f["geometry"])); typ = f["properties"].get("sb79_type") or ""
    nm, line = "", ""
    if ntree is not None:
        best = min(((g.distance(names[i][0]), i) for i in ntree.query(g, predicate="dwithin", distance=800)), default=None)
        if best: nm, line = names[best[1]][1], names[best[1]][2]
    planned = typ.lower().startswith("planned")
    stops.append(dict(tier=2, g=g, name=(nm or "Unnamed stop") + (" (planned)" if planned else ""), line=line.split(" (")[0], mode="Light rail" if nm else ("Planned" if planned else "Transit")))
if not stops: raise SystemExit("no SACOG stops")
print("stops", len(stops), collections.Counter(s["name"].endswith("(planned)") for s in stops), sum(1 for s in stops if s["name"].startswith("Unnamed")), "unnamed", flush=True)
tree = STRtree([s["g"] for s in stops])
reach_all = unary_union([s["g"].buffer(HALF_MI_FT + 50) for s in stops])

pts, seen = [], set()
for s in stops:
    ll = transform(to_ll, s["g"].centroid); k = (s["name"], round(ll.x, 4), round(ll.y, 4))
    if k in seen: continue
    seen.add(k)
    pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(ll.x, 6), round(ll.y, 6)]},
                "properties": {"name": s["name"], "tier": s["tier"], "line": s["line"], "mode": s["mode"]}})
json.dump({"type": "FeatureCollection", "features": pts}, open(f"{OUT}/stops.geojson", "w"), separators=(",", ":"))
rings = []
for tier in (1, 2):
    gs = [s["g"] for s in stops if s["tier"] == tier]
    if not gs: continue
    for band, r in (("quarter", QUARTER_MI_FT), ("half", HALF_MI_FT)):
        u = unary_union([g.buffer(r, 16) for g in gs]).intersection(reach_all).simplify(25)
        rings.append({"type": "Feature", "geometry": mapping(transform(to_ll, u)), "properties": {"tier": tier, "band": band}})
json.dump({"type": "FeatureCollection", "features": rings}, open(f"{OUT}/rings.geojson", "w"), separators=(",", ":"))
reach = reach_all


# ---------- parcels ----------
cells = []
minx, miny, maxx, maxy = reach.bounds
y = miny
while y < maxy:
    x = minx
    while x < maxx:
        if box(x, y, x + CELL_FT, y + CELL_FT).intersects(reach):
            a, b = to_ll(x, y), to_ll(x + CELL_FT, y + CELL_FT); cells.append((a[0], a[1], b[0], b[1]))
        x += CELL_FT
    y += CELL_FT
print("cells", len(cells), flush=True)


def fetch(env):
    for _ in range(3):
        try: return features(PARCELS, envelope=env, out_fields="APN,JURISDICTION,STREET_NBR,STREET_NAM,LU_GENERAL,LU_SPECIF,LU_DETAIL")
        except Exception as e: print("cell retry", env, e, flush=True)
    return []


def use_of(pr):
    g = " ".join(str(pr.get(k) or "") for k in ("LU_GENERAL", "LU_SPECIF")).lower()
    if any(w in g for w in ("public", "government", "school", "church", "religio", "hospital", "cemetery", "exempt", "institution", "utility", "right of way", "right-of-way")): return "Institutional"
    if any(w in g for w in ("park", "recreation", "golf", "open space")): return "Recreational"
    if "resid" in g or "apartment" in g or "condo" in g or "family" in g or "duplex" in g or "mobile" in g: return "Residential"
    if "indust" in g: return "Industrial"
    if any(w in g for w in ("commerc", "office", "retail", "store", "hotel", "restaurant", "service", "shopping")): return "Commercial"
    if "vacant" in g: return "Vacant"
    if "agri" in g or "rural" in g or "farm" in g: return "Rural"
    return "Unknown"


raw = {}
with ThreadPoolExecutor(6) as ex:
    for i, batch in enumerate(ex.map(fetch, cells)):
        for p in batch:
            if p.get("geometry") and p["properties"].get("APN"): raw[p["properties"]["APN"]] = p
        if i % 25 == 0: print(f"cell {i}/{len(cells)} parcels {len(raw)}", flush=True)
print("parcels", len(raw), flush=True)
print("land use", collections.Counter((p["properties"].get("LU_GENERAL") or "").strip() for p in raw.values()).most_common(40), flush=True)
print("jurisdictions", collections.Counter((p["properties"].get("JURISDICTION") or "").strip() for p in raw.values()).most_common(), flush=True)

NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional"}
by_city = collections.defaultdict(dict)
for p in raw.values():
    pr = p["properties"]
    try: g = transform(to_ft, shape(p["geometry"]))
    except Exception: continue
    if g.is_empty or g.area < 50 or not g.intersects(reach): continue
    j = (pr.get("JURISDICTION") or "").strip().title()
    city = j if j in POP else "Unincorporated Sacramento County"
    n, st = str(pr.get("STREET_NBR") or "").strip(), str(pr.get("STREET_NAM") or "").strip()
    ad = f"{n} {st}".upper() if n and n != "0" and st else ""
    key = (round(g.centroid.x), round(g.centroid.y), round(g.area))
    lots = by_city[city]
    if key in lots:
        if not lots[key]["ad"] and ad: lots[key]["ad"] = ad
        continue
    lots[key] = dict(id=str(pr["APN"]), ad=ad, use=use_of(pr), ud=" / ".join(x for x in (str(pr.get("LU_GENERAL") or "").strip(), str(pr.get("LU_SPECIF") or "").strip()) if x), g=g, lv=0, iv=0)

index = []
for name, lots in sorted(by_city.items(), key=lambda kv: -len(kv[1])):
    pop = POP.get(name, UNINC_POP); cty = COUNTY
    slug = slugify(name)
    rows = []
    for L in lots.values():
        g = L["g"]; best = None
        for i in tree.query(g, predicate="dwithin", distance=HALF_MI_FT):
            s = stops[i]; d = g.distance(s["g"]); std = standard(s["tier"], d, pop)
            if std and (best is None or std[1] > best[1][1] or (std[1] == best[1][1] and d < best[0])):
                best = (d, std, s)
        if not best: continue
        d, (h, dens, far), s = best
        c = transform(to_ll, g.centroid)
        rows.append(dict(id=L["id"], ad=L["ad"], use=L["use"], ud=L["ud"], a=round(g.area), ex=0, yb=None, lv=L["lv"], iv=L["iv"],
                         t=s["tier"], stop=s["name"], line=s["line"], di=round(d), h=h, dn=dens, fr=far,
                         s=round(homes_allowed(g.area, dens, far, A), 1), lon=round(c.x, 6), lat=round(c.y, 6),
                         geom=transform(to_ll, g).simplify(0.000008)))
    rows.sort(key=lambda r: -r["s"])
    for r in rows: r["el"] = 0 if r["use"] in NOT_ELIGIBLE_USE else 1
    zone = [r for r in rows if r["el"]]
    if not zone or sum(r["s"] for r in zone) < 5: continue
    tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1), sb79_homes=round(sum(r["s"] for r in rs)), existing=0)
    grp = lambda k: collections.OrderedDict(sorted(((v, [r for r in zone if r[k] == v]) for v in {r[k] for r in zone}), key=lambda kv: -sum(r["s"] for r in kv[1])))
    st_rows = [{"station": nm, **tot(rs), "tier": rs[0]["t"], "line": rs[0]["line"]} for nm, rs in grp("stop").items()]
    summary = dict(slug=slug, name=name, county=cty, population=pop, half_mile=pop >= MIN_CITY_POP_FOR_HALF, today=False,
                   totals=tot(zone), excluded=tot([r for r in rows if not r["el"]]),
                   by_station=st_rows, by_use=[{"use": u, **tot(rs)} for u, rs in grp("use").items()],
                   tiers=dict(collections.Counter(f"T{r['t']}" for r in zone)))
    od = f"{OUT}/{slug}"; os.makedirs(od, exist_ok=True)
    json.dump(summary, open(f"{od}/summary.json", "w"), indent=1)
    stop_names = list(dict.fromkeys(r["stop"] for r in rows)); uses = list(dict.fromkeys(r["use"] for r in rows))
    cols = dict(id=[r["id"] for r in rows], lon=[r["lon"] for r in rows], lat=[r["lat"] for r in rows],
                a=[r["a"] for r in rows], ex=[0] * len(rows), yb=[None] * len(rows),
                lv=[r["lv"] for r in rows], iv=[r["iv"] for r in rows], t=[r["t"] for r in rows],
                di=[r["di"] for r in rows], h=[r["h"] for r in rows], dn=[r["dn"] for r in rows], fr=[r["fr"] for r in rows],
                st=[stop_names.index(r["stop"]) for r in rows], u=[uses.index(r["use"]) for r in rows], el=[r["el"] for r in rows])
    json.dump(dict(stops=stop_names, uses=uses, cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
    json.dump([r["ad"] for r in rows], open(f"{od}/addr.json", "w"), separators=(",", ":"))
    with open(f"{od}/lots.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["apn", "address", "land_use", "use_code", "lot_sq_ft", "land_value", "building_value",
                    "tier", "station", "line", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes", "counted"])
        for r in rows:
            w.writerow([r["id"], r["ad"], r["use"], r["ud"], r["a"], r["lv"], r["iv"], r["t"], r["stop"], r["line"],
                        r["di"], r["h"], r["dn"], r["fr"], r["s"], "yes" if r["el"] else "no (public or institutional)"])
    with gzip.open(f"{od}/lots.ndjson.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps({"type": "Feature", "geometry": mapping(r["geom"]),
                                 "properties": {"id": r["id"], "c": slug, "a": r["a"], "ex": 0, "yb": 0, "t": r["t"],
                                                "h": r["h"], "dn": r["dn"], "fr": r["fr"], "s": r["s"], "el": r["el"], "u": r["use"]}},
                                separators=(",", ":")) + "\n")
    index.append(dict(slug=slug, name=name, county=cty, population=pop, **summary["totals"], stations=len(st_rows)))
    print(slug, cty, summary["totals"], summary["tiers"], [(b["use"], b["sb79_homes"]) for b in summary["by_use"]], flush=True)

json.dump(dict(cities=sorted(index, key=lambda x: -x["sb79_homes"]), missing_population=[]), open(f"{OUT}/index.json", "w"), indent=1)
print("cities", len(index), "room", sum(c["sb79_homes"] for c in index), flush=True)
