"""SB 79 capacity for every city on the SCAG stop map (Los Angeles County).

Cities are found automatically: every assessor parcel within half a mile of a qualifying
station entrance is fetched (by map cell, not by city), then grouped by its tax-rate city.
Adding a county later means adding its stop map and parcel layer, not a list of cities.

Writes to out/region/:
  index.json                      every city with totals
  stops.geojson, rings.geojson    stations and their quarter / half mile rings
  <slug>/summary.json             totals, by station, by land use
  <slug>/lots.json                one row per lot, columns (no geometry) for the browser
  <slug>/addr.json                addresses, same order as lots.json
  <slug>/lots.csv                 download for readers
  <slug>/lots.ndjson.gz           lot shapes + numbers, input for the map tiles
"""
import collections, csv, gzip, json, os, re, sys, unicodedata
from concurrent.futures import ThreadPoolExecutor
from shapely.geometry import shape, mapping, box
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from pipeline import zoning
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT, QUARTER_MI_FT, MIN_CITY_POP_FOR_HALF

SCAG_STOPS = "https://rdp.scag.ca.gov/mapping/rest/services/SB79/SB79/MapServer/0"
ZONING = "https://maps.scag.ca.gov/scaggis/rest/services/LDX/Zoning_poly_LA/MapServer/0"   # SCAG 2024 zoning, one row per parcel
PARCELS = "https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0"
CENSUS = "https://api.census.gov/data/2020/dec/pl?get=NAME,P1_001N&for=place:*&in=state:06"
SKIP = {"BEVERLY HILLS"}            # has its own pipeline with city zoning encoded
NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional"}   # proxy until city zoning is encoded
CELL_FT = 5000
OUT = "out/region"
FIELDS = "AIN,SitusAddress,UseType,UseDescription,YearBuilt1,Units1,Units2,Units3,Units4,Units5,Roll_LandValue,Roll_ImpValue,TaxRateCity"
only = {a.upper() for a in sys.argv[1:]}
to_ft = Transformer.from_crs(4326, 2229, always_xy=True).transform
to_ll = Transformer.from_crs(2229, 4326, always_xy=True).transform
A = Assumptions()


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z ]", "", s.upper()).strip()


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def populations():
    """2020 Census populations: the county's city list in pipeline/data, then the Census API for anything missing."""
    pops = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for r in csv.DictReader(open(os.path.join(here, "data", "la_county_population_2020.csv"))):
        pops[norm(r["city"])] = (int(r["population_2020"]), r["city"])
    try:
        rows = get(CENSUS)
        for name, pop, *_ in rows[1:]:
            n = re.sub(r" (city|town|CDP)$", "", name.split(",")[0])
            pops.setdefault(norm(n), (int(pop), n))
    except Exception as e:
        print("census API not used:", e, flush=True)
    return pops


# --- stations ---
stops = []
for f in features(SCAG_STOPS):
    a = f["properties"]; tier = {"T1": 1, "T2": 2}.get((a.get("SB79_TIER") or "").strip())
    if tier and f.get("geometry"):
        stops.append(dict(tier=tier, g=transform(to_ft, shape(f["geometry"])), name=(a.get("STOP_NAME") or "").split(" - ")[0].strip(),
                          line=a.get("TRN_LINE") or "", mode=a.get("TRN_MODE") or ""))
tree = STRtree([s["g"] for s in stops])
print("stops", len(stops), flush=True)
os.makedirs(OUT, exist_ok=True)

# stations and rings for the map
pts, seen = [], set()
for s in stops:
    ll = transform(to_ll, s["g"].centroid); k = (s["name"], round(ll.x, 4), round(ll.y, 4))
    if k in seen:
        continue
    seen.add(k)
    pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(ll.x, 6), round(ll.y, 6)]},
                "properties": {"name": s["name"], "tier": s["tier"], "line": s["line"], "mode": s["mode"]}})
json.dump({"type": "FeatureCollection", "features": pts}, open(f"{OUT}/stops.geojson", "w"), separators=(",", ":"))
rings = []
for tier in (1, 2):
    gs = [s["g"] for s in stops if s["tier"] == tier]
    if not gs:
        continue
    for band, r in (("quarter", QUARTER_MI_FT), ("half", HALF_MI_FT)):
        u = unary_union([g.buffer(r, 16) for g in gs]).simplify(25)
        rings.append({"type": "Feature", "geometry": mapping(transform(to_ll, u)), "properties": {"tier": tier, "band": band}})
json.dump({"type": "FeatureCollection", "features": rings}, open(f"{OUT}/rings.geojson", "w"), separators=(",", ":"))

# --- parcels: every map cell that touches a half-mile ring ---
reach_all = unary_union([s["g"].buffer(HALF_MI_FT + 50, 8) for s in stops])
x0, y0, x1, y1 = reach_all.bounds
cells = []
y = y0
while y < y1:
    x = x0
    while x < x1:
        c = box(x, y, x + CELL_FT, y + CELL_FT)
        if c.intersects(reach_all):
            a, b = to_ll(x, y), to_ll(x + CELL_FT, y + CELL_FT)
            cells.append((a[0], a[1], b[0], b[1]))
        x += CELL_FT
    y += CELL_FT
print("cells", len(cells), flush=True)


def fetch(env):
    for attempt in range(3):
        try:
            return features(PARCELS, envelope=env, out_fields=FIELDS)
        except Exception as e:
            print("cell retry", env, e, flush=True)
    return []


raw = {}
with ThreadPoolExecutor(6) as ex:
    for i, batch in enumerate(ex.map(fetch, cells)):
        for p in batch:
            pr = p["properties"]
            if p.get("geometry") and pr.get("AIN"):
                raw[pr["AIN"]] = p
        if i % 25 == 0:
            print(f"cell {i}/{len(cells)} parcels {len(raw)}", flush=True)
print("parcels fetched", len(raw), flush=True)


def fetch_zones(env):
    """SCAG zoning rows (no shapes) in one map cell: APN -> (city zone, SCAG code, full zone string)."""
    out, off = {}, 0
    for attempt in range(3):
        try:
            while True:
                j = get(ZONING + "/query", where="1=1", outFields="APN24,CITY,ZN24_CITY,ZN24_SCAG,NOTES", returnGeometry="false", f="json",
                        geometry=",".join(map(str, env)), geometryType="esriGeometryEnvelope", inSR=4326, spatialRel="esriSpatialRelIntersects",
                        resultOffset=off, resultRecordCount=2000)
                fs = j.get("features", [])
                for f in fs:
                    a = f["attributes"]
                    if a.get("APN24"): out[a["APN24"]] = (a.get("CITY") or "", a.get("ZN24_CITY") or "", a.get("ZN24_SCAG") or "", a.get("NOTES") or "")
                if len(fs) < 2000 and not j.get("exceededTransferLimit"): return out
                off += len(fs)
        except Exception as e:
            print("zone cell retry", env, e, flush=True); off = 0
    return out


ZONES = {}
try:
    with ThreadPoolExecutor(6) as ex:
        for i, z in enumerate(ex.map(fetch_zones, cells)):
            ZONES.update(z)
            if i % 50 == 0: print(f"zone cell {i}/{len(cells)} rows {len(ZONES)}", flush=True)
except Exception as e:
    print("zoning fetch failed, continuing without", e, flush=True)
print("zoning rows", len(ZONES), flush=True)


def city_zone(ain, lot_sf):
    """(zone label, homes per acre or None) from SCAG's parcel zoning; the City of Los Angeles uses its own zone string."""
    z = ZONES.get(ain)
    if not z: return "", None
    city, zc, code, notes = z
    r = zoning.la_city(notes or zc) if city == "Los Angeles" else zoning.scag(code, zc)
    if r is None: return (zc or notes or "").strip(), None
    return r[0], zoning.per_acre(r, lot_sf)

pops = populations()
# unincorporated areas are governed by the county: about 1 million people (2020), so the half-mile ring applies
pops.setdefault("UNINCORPORATED", (1_000_000, "Unincorporated LA County"))
by_city = collections.defaultdict(list)
for p in raw.values():
    c = norm(p["properties"].get("TaxRateCity") or "")
    if c and c not in SKIP and (not only or c in only):
        by_city[c].append(p)

index, missing_pop = [], []
for city, parcels in sorted(by_city.items()):
    if city not in pops:
        missing_pop.append(city); continue
    pop, name = pops[city]
    slug = slugify(name if city == "UNINCORPORATED" else city)
    merged = {}
    for p in parcels:
        g = transform(to_ft, shape(p["geometry"])); pr = p["properties"]
        if g.is_empty:
            continue
        key = (round(g.centroid.x), round(g.centroid.y), round(g.area))
        units = sum(int(pr.get(f"Units{i}") or 0) for i in range(1, 6))
        if key in merged:
            merged[key]["ex"] += units; continue
        best = None
        for i in tree.query(g, predicate="dwithin", distance=HALF_MI_FT):
            s = stops[i]; d = g.distance(s["g"]); std = standard(s["tier"], d, pop)
            if std and (best is None or std[1] > best[1][1] or (std[1] == best[1][1] and d < best[0])):
                best = (d, std, s)
        if not best:
            continue
        d, (h, dens, far), s = best
        c = transform(to_ll, g.centroid)
        merged[key] = dict(id=pr["AIN"], ad=(pr.get("SitusAddress") or "").strip(), use=pr.get("UseType") or "Unknown",
                           ud=pr.get("UseDescription") or "", a=round(g.area), ex=units,
                           yb=int(pr["YearBuilt1"]) if str(pr.get("YearBuilt1") or "").isdigit() and int(pr["YearBuilt1"]) > 1800 else None,
                           lv=int(pr.get("Roll_LandValue") or 0), iv=int(pr.get("Roll_ImpValue") or 0),
                           t=s["tier"], stop=s["name"], line=s["line"], di=round(d), h=h, dn=dens, fr=far,
                           s=round(homes_allowed(g.area, dens, far, A), 1), lon=round(c.x, 6), lat=round(c.y, 6),
                           geom=transform(to_ll, g).simplify(0.000008))
    rows = sorted(merged.values(), key=lambda r: -r["s"])
    for r in rows:
        r["el"] = 0 if r["use"] in NOT_ELIGIBLE_USE else 1
        r["z"], r["ld"] = city_zone(r["id"], r["a"])
    zone = [r for r in rows if r["el"]]
    if not zone:
        continue
    tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1),
                          sb79_homes=round(sum(r["s"] for r in rs)), existing=sum(r["ex"] for r in rs))
    grp = lambda k: collections.OrderedDict(sorted(((v, [r for r in zone if r[k] == v]) for v in {r[k] for r in zone}),
                                                   key=lambda kv: -sum(r["s"] for r in kv[1])))
    st_rows = []
    for nm, rs in grp("stop").items():
        st_rows.append({"station": nm, **tot(rs), "tier": rs[0]["t"], "line": rs[0]["line"]})
    summary = dict(slug=slug, name=name, county="Los Angeles", population=pop, half_mile=pop >= MIN_CITY_POP_FOR_HALF,
                   totals=tot(zone), excluded=tot([r for r in rows if not r["el"]]) if len(zone) < len(rows) else None,
                   by_station=st_rows, by_use=[{"use": u, **tot(rs)} for u, rs in grp("use").items()],
                   tiers=dict(collections.Counter(f"T{r['t']}" for r in zone)))
    od = f"{OUT}/{slug}"; os.makedirs(od, exist_ok=True)
    json.dump(summary, open(f"{od}/summary.json", "w"), indent=1)
    stop_names = list(dict.fromkeys(r["stop"] for r in rows)); uses = list(dict.fromkeys(r["use"] for r in rows))
    cols = dict(id=[r["id"] for r in rows], lon=[r["lon"] for r in rows], lat=[r["lat"] for r in rows],
                a=[r["a"] for r in rows], ex=[r["ex"] for r in rows], yb=[r["yb"] for r in rows],
                lv=[r["lv"] for r in rows], iv=[r["iv"] for r in rows], t=[r["t"] for r in rows],
                di=[r["di"] for r in rows], h=[r["h"] for r in rows], dn=[r["dn"] for r in rows], fr=[r["fr"] for r in rows],
                st=[stop_names.index(r["stop"]) for r in rows], u=[uses.index(r["use"]) for r in rows], el=[r["el"] for r in rows])
    zones = list(dict.fromkeys(r["z"] for r in rows))
    if any(r["ld"] is not None for r in rows):
        cols["ld"] = [-1 if r["ld"] is None else r["ld"] for r in rows]; cols["z"] = [zones.index(r["z"]) for r in rows]
    json.dump(dict(stops=stop_names, uses=uses, zones=zones, cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
    json.dump([r["ad"] for r in rows], open(f"{od}/addr.json", "w"), separators=(",", ":"))
    with open(f"{od}/lots.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["assessor_id", "address", "land_use", "use_detail", "lot_sq_ft", "homes_today", "year_built", "land_value", "building_value",
                    "tier", "station", "line", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes", "counted"])
        for r in rows:
            w.writerow([r["id"], r["ad"], r["use"], r["ud"], r["a"], r["ex"], r["yb"] or "", r["lv"], r["iv"], r["t"], r["stop"], r["line"],
                        r["di"], r["h"], r["dn"], r["fr"], r["s"], "yes" if r["el"] else "no (public or institutional use)"])
    with gzip.open(f"{od}/lots.ndjson.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps({"type": "Feature", "geometry": mapping(r["geom"]),
                                 "properties": {"id": r["id"], "c": slug, "a": r["a"], "ex": r["ex"], "yb": r["yb"] or 0,
                                                "t": r["t"], "h": r["h"], "dn": r["dn"], "fr": r["fr"], "s": r["s"], "el": r["el"],
                                                "u": r["use"], "lk": 1 if (r["yb"] or 0) < 2000 and r["iv"] < r["lv"] and r["ex"] <= 2 else 0}},
                                separators=(",", ":")) + "\n")
    index.append(dict(slug=slug, name=name, population=pop, **summary["totals"], stations=len(st_rows)))
    print(slug, summary["totals"], flush=True)

json.dump(dict(cities=sorted(index, key=lambda x: -x["sb79_homes"]), missing_population=missing_pop),
          open(f"{OUT}/index.json", "w"), indent=1)
print("cities", len(index), "missing population", missing_pop, flush=True)
