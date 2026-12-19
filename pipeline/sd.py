"""SB 79 capacity for San Diego County, in the same output format as pipeline/region.py.

Stations: SANDAG's draft SB 79 stop map (Tier field). Lots: SanGIS parcels with Assessor fields
(UNITQTY homes, ASR land/improvement values, use code, effective year), served by the City of San Diego.
Parcels are fetched by map cell around every stop and grouped by city (SITUS_JURIS).

Writes out/sd/: index.json, stops.geojson, rings.geojson, <slug>/{summary.json,lots.json,addr.json,lots.csv,lots.ndjson.gz}
"""
import collections, csv, gzip, json, os, re, sys
from concurrent.futures import ThreadPoolExecutor
from shapely.geometry import shape, mapping, box
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from pipeline import zoning
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT, QUARTER_MI_FT, MIN_CITY_POP_FOR_HALF

STOPS = "https://services1.arcgis.com/HG80xaIVT1z1OdO5/arcgis/rest/services/SB79_DRAFT/FeatureServer/0"
ZONING = "https://webmaps.sandiego.gov/arcgis/rest/services/DSD/Zoning_Base/MapServer/0"   # City of San Diego base zones
PARCELS = "https://webmaps.sandiego.gov/arcgis/rest/services/GeocoderMerged/MapServer/1"
FIELDS = ("APN,SITUS_JURIS,SITUS_COMMUNITY,SITUS_ADDRESS,SITUS_PRE_DIR,SITUS_STREET,SITUS_SUFFIX,ASR_LAND,ASR_IMPR,ASR_LANDUSE,"
          "NUCLEUS_USE_CD,UNITQTY,YEAR_EFFECTIVE,TAXSTAT")
COUNTY = "San Diego"
OUT = "out/sd"
CELL_FT = 5000
# SanGIS jurisdiction codes -> (name, 2020 Census population)
JURIS = {
    "SD": ("San Diego", 1386932), "CV": ("Chula Vista", 275487), "OC": ("Oceanside", 174068), "ES": ("Escondido", 151038),
    "CB": ("Carlsbad", 114746), "EC": ("El Cajon", 106215), "VS": ("Vista", 98381), "SM": ("San Marcos", 94833),
    "EN": ("Encinitas", 62007), "LM": ("La Mesa", 61121), "ST": ("Santee", 60037), "NC": ("National City", 56173),
    "PW": ("Poway", 48841), "LG": ("Lemon Grove", 27627), "IB": ("Imperial Beach", 26137), "CO": ("Coronado", 20192),
    "SO": ("Solana Beach", 12941), "DM": ("Del Mar", 3954),
    "CN": ("Unincorporated San Diego County", 500000),   # about 0.5 million people live outside the 18 cities (2020)
}
to_ft = Transformer.from_crs(4326, 2230, always_xy=True).transform     # California zone 6, US feet
to_ll = Transformer.from_crs(2230, 4326, always_xy=True).transform
A = Assumptions()
os.makedirs(OUT, exist_ok=True)
slugify = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

# ---------- stations ----------
stops = []
for f in features(STOPS):
    a = f["properties"]
    try: tier = int(a.get("Tier"))
    except (TypeError, ValueError): continue
    if tier in (1, 2) and f.get("geometry"):
        stops.append(dict(tier=tier, g=transform(to_ft, shape(f["geometry"])), name=(a.get("stop_name") or "Unnamed stop").strip(),
                          line="", mode=a.get("service_type") or ""))
print("stops", len(stops), collections.Counter(s["tier"] for s in stops), flush=True)
tree = STRtree([s["g"] for s in stops])
pts, seen = [], set()
for s in stops:
    ll = transform(to_ll, s["g"].centroid); k = (s["name"], round(ll.x, 4), round(ll.y, 4))
    if k in seen: continue
    seen.add(k)
    pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(ll.x, 6), round(ll.y, 6)]},
                "properties": {"name": s["name"], "tier": s["tier"], "line": "", "mode": s["mode"]}})
json.dump({"type": "FeatureCollection", "features": pts}, open(f"{OUT}/stops.geojson", "w"), separators=(",", ":"))
rings = []
for tier in (1, 2):
    gs = [s["g"] for s in stops if s["tier"] == tier]
    if not gs: continue
    for band, r in (("quarter", QUARTER_MI_FT), ("half", HALF_MI_FT)):
        u = unary_union([g.buffer(r, 16) for g in gs]).simplify(25)
        rings.append({"type": "Feature", "geometry": mapping(transform(to_ll, u)), "properties": {"tier": tier, "band": band}})
json.dump({"type": "FeatureCollection", "features": rings}, open(f"{OUT}/rings.geojson", "w"), separators=(",", ":"))

# ---------- parcels by map cell ----------
reach = unary_union([s["g"].buffer(HALF_MI_FT + 50, 8) for s in stops])
x0, y0, x1, y1 = reach.bounds
cells, y = [], y0
while y < y1:
    x = x0
    while x < x1:
        if box(x, y, x + CELL_FT, y + CELL_FT).intersects(reach):
            a, b = to_ll(x, y), to_ll(x + CELL_FT, y + CELL_FT); cells.append((a[0], a[1], b[0], b[1]))
        x += CELL_FT
    y += CELL_FT
print("cells", len(cells), flush=True)


def fetch(env):
    for _ in range(3):
        try: return features(PARCELS, envelope=env, out_fields=FIELDS)
        except Exception as e: print("cell retry", env, e, flush=True)
    return []


raw = {}
with ThreadPoolExecutor(6) as ex:
    for i, batch in enumerate(ex.map(fetch, cells)):
        for p in batch:
            if p.get("geometry") and p["properties"].get("APN"):
                raw[p["properties"]["APN"]] = p
        if i % 25 == 0: print(f"cell {i}/{len(cells)} parcels {len(raw)}", flush=True)
print("parcels fetched", len(raw), flush=True)
print("juris codes", collections.Counter(p["properties"].get("SITUS_JURIS") for p in raw.values()).most_common(30), flush=True)
print("use codes", collections.Counter(str(p["properties"].get("NUCLEUS_USE_CD") or "")[:1] for p in raw.values()).most_common(), flush=True)
print("taxstat", collections.Counter(p["properties"].get("TAXSTAT") for p in raw.values()).most_common(), flush=True)


def num(v):
    try: return float(v)
    except (TypeError, ValueError): return 0.0


def year(v):
    s = str(v or "").strip()
    if not s.isdigit(): return None
    y = int(s)
    if y < 100: y += 1900 if y > 30 else 2000
    return y if 1800 < y <= 2026 else None


# NUCLEUS_USE_CD groups (SanGIS parcel metadata): 000 unknown, 06x-07x info, 09x manufactured homes, 1xx residential
# and condos, 2xx-3xx commercial, 4xx industrial, 5xx irrigated farm, 6xx rural, 7xx institutional,
# 8xx recreational / government / non-taxable, 9xx government-owned taxable
USE1 = {"1": "Residential", "2": "Commercial", "3": "Commercial", "4": "Industrial", "5": "Irrigated Farm", "6": "Miscellaneous",
        "7": "Institutional", "8": "Government", "9": "Government"}


def use_of(pr):
    c = str(pr.get("NUCLEUS_USE_CD") or "").strip().zfill(3)
    units = num(pr.get("UNITQTY"))
    if c[0] == "0":
        if c[:2] == "09" or units > 0: return "Residential"
        return "Government" if (pr.get("TAXSTAT") or "").strip().upper() == "N" else "Unknown"
    u = USE1.get(c[0], "Unknown")
    if u == "Government" and units > 0: return "Residential"      # non-taxable housing (for example public housing)
    return u


# City of San Diego base zones, fetched over the city's map cells and matched to lot centroids
def fetch_zones(env):
    for _ in range(3):
        try: return features(ZONING, envelope=env, out_fields="ZONE_NAME")
        except Exception as e: print("zone cell retry", env, e, flush=True)
    return []


def _pt(geom):
    c = geom["coordinates"]
    while isinstance(c[0], list): c = c[0]
    return c
sd_pts = [_pt(p["geometry"]) for p in raw.values() if (p["properties"].get("SITUS_JURIS") or "").strip().upper() == "SD"]
sd_cells = [c for c in cells if any(c[0] <= x <= c[2] and c[1] <= y <= c[3] for x, y in sd_pts[::25])]
print("San Diego zoning cells", len(sd_cells), "of", len(cells), flush=True)
zpolys = {}
with ThreadPoolExecutor(6) as ex:
    for batch in ex.map(fetch_zones, sd_cells):
        for f in batch:
            if not f.get("geometry"): continue
            try: g = transform(to_ft, shape(f["geometry"]))
            except Exception: continue
            k = (round(g.centroid.x), round(g.centroid.y), round(g.area))
            zpolys[k] = (g, (f["properties"].get("ZONE_NAME") or "").strip())
ZG = list(zpolys.values()); ztree = STRtree([g for g, _ in ZG])
print("zone polygons", len(ZG), collections.Counter(z for _, z in ZG).most_common(15), flush=True)


def sd_zone(g):
    """(zone label, homes per acre or None) for a lot in the City of San Diego, by its centroid."""
    pt = g.representative_point()
    for i in ztree.query(pt, predicate="intersects"):
        z = ZG[i][1]; r = zoning.sd(z)
        return z, (zoning.per_acre(r, g.area) if r else None)
    return "", None


NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional"}
by_city = collections.defaultdict(list)
for p in raw.values():
    by_city[(p["properties"].get("SITUS_JURIS") or "").strip().upper()].append(p)

index = []
for code, parcels in sorted(by_city.items(), key=lambda kv: -len(kv[1])):
    if code not in JURIS:
        print("skip unknown jurisdiction", code, len(parcels), flush=True); continue
    name, pop = JURIS[code]; slug = slugify(name)
    merged = {}
    for p in parcels:
        pr = p["properties"]
        try: g = transform(to_ft, shape(p["geometry"]))
        except Exception: continue
        if g.is_empty or g.area < 50: continue
        key = (round(g.centroid.x), round(g.centroid.y), round(g.area))
        units = int(num(pr.get("UNITQTY")))
        if key in merged:                       # stacked condo parcels share one footprint
            m = merged[key]; m["ex"] += units; m["lv"] += int(num(pr.get("ASR_LAND"))); m["iv"] += int(num(pr.get("ASR_IMPR"))); continue
        best = None
        for i in tree.query(g, predicate="dwithin", distance=HALF_MI_FT):
            s = stops[i]; d = g.distance(s["g"]); std = standard(s["tier"], d, pop)
            if std and (best is None or std[1] > best[1][1] or (std[1] == best[1][1] and d < best[0])):
                best = (d, std, s)
        if not best: continue
        d, (h, dens, far), s = best
        c = transform(to_ll, g.centroid)
        n = pr.get("SITUS_ADDRESS")
        ad = " ".join(str(x).strip() for x in (n if n and str(n) != "0" else "", pr.get("SITUS_PRE_DIR"), pr.get("SITUS_STREET"), pr.get("SITUS_SUFFIX")) if x and str(x).strip())
        merged[key] = dict(id=pr["APN"], ad=ad.upper() if n and str(n) != "0" else "", use=use_of(pr), ud=str(pr.get("NUCLEUS_USE_CD") or ""),
                           a=round(g.area), ex=units, yb=None, lv=int(num(pr.get("ASR_LAND"))), iv=int(num(pr.get("ASR_IMPR"))),
                           t=s["tier"], stop=s["name"], line=s["mode"], di=round(d), h=h, dn=dens, fr=far,
                           s=round(homes_allowed(g.area, dens, far, A), 1), lon=round(c.x, 6), lat=round(c.y, 6),
                           geom=transform(to_ll, g).simplify(0.000008))
        if code == "SD": merged[key]["z"], merged[key]["ld"] = sd_zone(g)
    rows = sorted(merged.values(), key=lambda r: -r["s"])
    for r in rows: r["el"] = 0 if r["use"] in NOT_ELIGIBLE_USE else 1
    zone = [r for r in rows if r["el"]]
    if not zone: continue
    tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1),
                          sb79_homes=round(sum(r["s"] for r in rs)), existing=sum(r["ex"] for r in rs))
    grp = lambda k: collections.OrderedDict(sorted(((v, [r for r in zone if r[k] == v]) for v in {r[k] for r in zone}),
                                                   key=lambda kv: -sum(r["s"] for r in kv[1])))
    st_rows = [{"station": nm, **tot(rs), "tier": rs[0]["t"], "line": rs[0]["line"]} for nm, rs in grp("stop").items()]
    summary = dict(slug=slug, name=name, county=COUNTY, population=pop, half_mile=pop >= MIN_CITY_POP_FOR_HALF,
                   totals=tot(zone), excluded=tot([r for r in rows if not r["el"]]),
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
    zones = list(dict.fromkeys(r.get("z", "") for r in rows))
    if any(r.get("ld") is not None for r in rows):
        cols["ld"] = [-1 if r.get("ld") is None else r["ld"] for r in rows]; cols["z"] = [zones.index(r.get("z", "")) for r in rows]
    json.dump(dict(stops=stop_names, uses=uses, zones=zones, cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
    json.dump([r["ad"] for r in rows], open(f"{od}/addr.json", "w"), separators=(",", ":"))
    with open(f"{od}/lots.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["apn", "address", "land_use", "use_code", "lot_sq_ft", "homes_today", "year_built_unknown", "land_value", "building_value",
                    "tier", "station", "service", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes", "counted"])
        for r in rows:
            w.writerow([r["id"], r["ad"], r["use"], r["ud"], r["a"], r["ex"], r["yb"] or "", r["lv"], r["iv"], r["t"], r["stop"], r["line"],
                        r["di"], r["h"], r["dn"], r["fr"], r["s"], "yes" if r["el"] else "no (public or institutional)"])
    with gzip.open(f"{od}/lots.ndjson.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps({"type": "Feature", "geometry": mapping(r["geom"]),
                                 "properties": {"id": r["id"], "c": slug, "a": r["a"], "ex": r["ex"], "yb": r["yb"] or 0, "t": r["t"],
                                                "h": r["h"], "dn": r["dn"], "fr": r["fr"], "s": r["s"], "el": r["el"], "u": r["use"]}},
                                separators=(",", ":")) + "\n")
    index.append(dict(slug=slug, name=name, county=COUNTY, population=pop, **summary["totals"], stations=len(st_rows)))
    print(slug, summary["totals"], summary["tiers"], [(b["use"], b["sb79_homes"]) for b in summary["by_use"]], flush=True)

json.dump(dict(cities=sorted(index, key=lambda x: -x["sb79_homes"]), missing_population=[]), open(f"{OUT}/index.json", "w"), indent=1)
print("cities", len(index), flush=True)
