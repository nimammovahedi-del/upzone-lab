"""SB 79 room for homes in Alameda, Santa Clara and San Mateo counties, in the same output format as pipeline/sd.py.

Room only: these counties publish parcel shapes but not the number of homes on each lot, so homes today are not counted.
Stations: MTC's SB 79 map (access points with tiers, station names), as in pipeline/sf.py.
Lots:
  Alameda      county parcel layer with the assessor's use code and land/improvement values
  Santa Clara  county parcel layer (shapes, APN, situs address)
  San Mateo    county daily GeoJSON of active parcels (shapes, APN, situs address)
City: Census TIGERweb incorporated places (point in polygon), else unincorporated county.
Public land: Alameda by use code; Santa Clara and San Mateo lots with no street address are treated as public land and left out.

Writes out/bay/: index.json, stops.geojson, rings.geojson, <slug>/{summary.json,lots.json,addr.json,lots.csv,lots.ndjson.gz}
"""
import collections, csv, gzip, io, json, os, re, sys, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from shapely.geometry import shape, mapping, box, Point
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT, QUARTER_MI_FT, MIN_CITY_POP_FOR_HALF

MTC = "https://services3.arcgis.com/i2dkYWmb4wHvYPda/arcgis/rest/services/"
AC = "https://services5.arcgis.com/ROBnTHSNjoZ2Wm1P/arcgis/rest/services/Parcels/FeatureServer/0"
SCC = "https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer/116"
SMZ = "https://gis-data-downloads.s3-us-west-1.amazonaws.com/SAN_MATEO_COUNTY_ACTIVE_PARCELS_GEOJSON.zip"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Places_CouSub_ConCity_SubMCD/MapServer"
OUT = "out/bay"
CELL_FT = 5000
COUNTIES = {  # name: (bbox lon/lat, unincorporated population 2020, approximate)
    "Alameda": ((-122.35, 37.45, -121.47, 37.91), 150000),
    "Santa Clara": ((-122.21, 36.89, -121.20, 37.49), 90000),
    "San Mateo": ((-122.53, 37.10, -122.08, 37.71), 65000),
}
# 2020 Census populations of cities that can have SB 79 stations (only the 35,000 line matters)
POP = {
    "Oakland": 440646, "Berkeley": 124321, "Fremont": 230504, "Hayward": 162954, "San Leandro": 91008, "Alameda": 78280,
    "Union City": 70143, "Pleasanton": 79871, "Dublin": 72589, "Emeryville": 12905, "Albany": 20271, "Livermore": 87955,
    "Newark": 47529, "Piedmont": 11270,
    "San Jose": 1013240, "Santa Clara": 127647, "Sunnyvale": 155805, "Mountain View": 82376, "Palo Alto": 68572, "Milpitas": 80273,
    "Campbell": 43959, "Los Gatos": 33529, "Cupertino": 60381, "Gilroy": 59520, "Morgan Hill": 45483, "Los Altos": 31625,
    "Daly City": 104901, "San Mateo": 105661, "Redwood City": 84292, "South San Francisco": 66105, "San Bruno": 43908,
    "Millbrae": 23216, "Burlingame": 31386, "Belmont": 28335, "San Carlos": 30722, "Menlo Park": 33780, "East Palo Alto": 30034,
    "Colma": 1507, "Brisbane": 4851, "Atherton": 7188, "Foster City": 33805, "Pacifica": 38640, "Hillsborough": 11387,
}
to_ft = Transformer.from_crs(4326, 2227, always_xy=True).transform     # California zone 3, US feet
to_ll = Transformer.from_crs(2227, 4326, always_xy=True).transform
A = Assumptions()
os.makedirs(OUT, exist_ok=True)
slugify = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ---------- stations (MTC) ----------
def layer_url(lay):
    svc = get(MTC + lay + "/FeatureServer?f=json")
    ids = [l["id"] for l in svc.get("layers", [])] or [0]
    return f"{MTC}{lay}/FeatureServer/{ids[0]}"


def pick(fields, *cands):
    low = {f.lower(): f for f in fields}
    for c in cands:
        for k, f in low.items():
            if c in k: return f
    return None


tier_of = lambda v: (lambda m: int(m.group(1)) if m else None)(re.search(r"([12])", str(v or "")))
ST = {}
try:
    surl = layer_url("mtc_sb79_tod_stations"); sf_ = [f["name"] for f in get(surl + "?f=json").get("fields", [])]
    kf = pick(sf_, "station_id"); snf = pick(sf_, "station_name", "stop_name", "stn_name", "name"); slf = pick(sf_, "route", "line", "agency"); smf = pick(sf_, "mode")
    for f in features(surl):
        a = f["properties"]
        if kf and a.get(kf) is not None: ST[a[kf]] = (str(a.get(snf) or "").strip(), str(a.get(slf) or ""), str(a.get(smf) or ""))
except Exception as e:
    print("stations layer not used:", e, flush=True)
stops = []
for lay in ("mtc_sb79_tod_access_points", "mtc_sb79_tod_stops"):
    url = layer_url(lay); flds = [f["name"] for f in get(url + "?f=json").get("fields", [])]
    tf = pick(flds, "tier")
    if not tf: continue
    nf = pick(flds, "stop_name", "station_name", "stn_name", "name"); lf = pick(flds, "route", "line", "agency"); mf = pick(flds, "mode"); idf = pick(flds, "station_id")
    for f in features(url):
        a = f["properties"]; t = tier_of(a.get(tf))
        if t and f.get("geometry"):
            sn, sl, sm = ST.get(a.get(idf), ("", "", "")) if idf else ("", "", "")
            stops.append(dict(tier=t, g=transform(to_ft, shape(f["geometry"])), name=sn or str(a.get(nf) or "").split(" - ")[0].strip() or "Unnamed stop",
                              line=sl or str(a.get(lf) or ""), mode=sm or str(a.get(mf) or "")))
    if stops: break
if not stops: raise SystemExit("no MTC stops with a tier")
BOXES = {k: transform(to_ft, box(*b)) for k, (b, _) in COUNTIES.items()}
reach_all = unary_union(list(BOXES.values()))
stops = [s for s in stops if s["g"].distance(reach_all) <= HALF_MI_FT]
print("stops near the three counties", len(stops), collections.Counter(s["tier"] for s in stops), flush=True)
tree = STRtree([s["g"] for s in stops])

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
reach = unary_union([s["g"].buffer(HALF_MI_FT + 50) for s in stops])

# ---------- cities (Census incorporated places) ----------
PLACES = []
try:
    svc = get(TIGER + "?f=json")
    lid = next(l["id"] for l in svc["layers"] if "incorporated places" in l["name"].lower())
    for cname, (bb, _) in COUNTIES.items():
        for f in features(f"{TIGER}/{lid}", envelope=bb, out_fields="NAME,BASENAME"):
            nm = (f["properties"].get("BASENAME") or f["properties"].get("NAME") or "").strip()
            if f.get("geometry") and nm: PLACES.append((transform(to_ft, shape(f["geometry"])), nm))
    print("places", len(PLACES), sorted({n for _, n in PLACES})[:80], flush=True)
except Exception as e:
    print("TIGERweb places not used:", e, flush=True)
ptree = STRtree([g for g, _ in PLACES]) if PLACES else None


def city_of(g, county, situs=""):
    if ptree is not None:
        pt = g.representative_point()
        for i in ptree.query(pt, predicate="intersects"):
            return PLACES[i][1]
        return None                                   # outside every city: unincorporated
    s = (situs or "").strip().title()
    return s if s in POP else None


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


def in_county(cell, county):
    b = COUNTIES[county][0]
    return not (cell[2] < b[0] or cell[0] > b[2] or cell[3] < b[1] or cell[1] > b[3])


def fetch(args):
    url, env, fields = args
    for _ in range(3):
        try: return features(url, envelope=env, out_fields=fields)
        except Exception as e: print("cell retry", url[-30:], env, e, flush=True)
    return []


# Alameda use codes (first digit, with exceptions): see propinfo.acgov.org/UseCodeList
def ac_use(code):
    c = str(code or "").strip().zfill(4)
    if c[0] == "0": return "Residential" if c[:2] in ("06", "07", "08", "09") else "Government"   # 0300 public agency, 0400-0500 utilities
    if c[0] in "127": return "Residential"
    if c[0] in "389": return "Commercial" if c not in ("9900", "9910") else "Recreational"
    if c[0] == "4": return "Industrial"
    if c[0] == "5": return "Rural"
    if c[0] == "6": return "Government" if c in ("6001", "6100") else "Recreational" if c == "6300" else "Institutional"
    return "Unknown"


raw = []        # (county, geometry geojson, props dict)
jobs = [(AC, env, "APN,UseCode,SitusStreetNumber,SitusStreetName,SitusCity,Land,Imps") for env in cells if in_county(env, "Alameda")]
jobs += [(SCC, env, "APN,SITUS_HOUSE_NUMBER,SITUS_STREET_NAME,SITUS_STREET_TYPE,SITUS_CITY_NAME") for env in cells if in_county(env, "Santa Clara")]
with ThreadPoolExecutor(6) as ex:
    for i, ((url, _, _), batch) in enumerate(zip(jobs, ex.map(fetch, jobs))):
        cty = "Alameda" if url == AC else "Santa Clara"
        for p in batch:
            if p.get("geometry") and p["properties"].get("APN"): raw.append((cty, p["geometry"], p["properties"]))
        if i % 25 == 0: print(f"cell {i}/{len(jobs)} parcels {len(raw)}", flush=True)
print("Alameda + Santa Clara parcels", len(raw), flush=True)
try:
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(urllib.request.Request(SMZ, headers={"User-Agent": "densable"}), timeout=600).read()))
    gj = json.load(z.open(z.namelist()[0])); n0 = len(raw)
    for f in gj["features"]:
        g = f.get("geometry"); pr = f.get("properties") or {}
        if not g or not pr.get("APN"): continue
        raw.append(("San Mateo", g, pr))                    # already in feet (EPSG:2227)
    del gj
    print("San Mateo parcels", len(raw) - n0, flush=True)
except Exception as e:
    print("San Mateo parcels failed:", e, flush=True)


def strip_z(c):
    return [strip_z(x) for x in c] if isinstance(c[0], list) else c[:2]


NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional", "Unknown, very large"}
by_city = collections.defaultdict(dict)
for cty, geom, pr in raw:
    try:
        if cty == "San Mateo":
            g = shape({"type": geom["type"], "coordinates": strip_z(geom["coordinates"])})
        else:
            g = transform(to_ft, shape(geom))
    except Exception:
        continue
    if g.is_empty or g.area < 50 or not g.intersects(reach): continue
    if cty == "Alameda":
        n, st, situs = str(pr.get("SitusStreetNumber") or "").strip(), str(pr.get("SitusStreetName") or "").strip(), pr.get("SitusCity")
        use, ud = ac_use(pr.get("UseCode")), str(pr.get("UseCode") or ""); lv, iv = int(pr.get("Land") or 0), int(pr.get("Imps") or 0)
    elif cty == "Santa Clara":
        n, st, situs = str(pr.get("SITUS_HOUSE_NUMBER") or "").strip(), " ".join(str(pr.get(k) or "").strip() for k in ("SITUS_STREET_NAME", "SITUS_STREET_TYPE")).strip(), pr.get("SITUS_CITY_NAME")
        use, ud, lv, iv = None, "", 0, 0
    else:
        n, st, situs = str(pr.get("SITUS_NO1") or "").strip(), " ".join(str(pr.get(k) or "").strip() for k in ("SITUS_STREET", "SITUS_TYPE")).strip(), pr.get("SITUS_CITY")
        use, ud, lv, iv = None, "", 0, 0
    ad = f"{n} {st}".strip().upper() if n and n != "0" and st else ""
    if use is None: use = "Unknown" if ad else "Government"      # no street address: usually public land, streets or common areas
    city = city_of(g, cty, situs) or f"Unincorporated {cty} County"
    key = (round(g.centroid.x), round(g.centroid.y), round(g.area))
    lots = by_city[city]
    if key in lots:                                               # stacked condo parcels share one footprint
        m = lots[key]; m["lv"] += lv; m["iv"] += iv
        if not m["ad"] and ad: m["ad"] = ad
        if m["use"] == "Government" and use != "Government": m["use"] = use
        continue
    if cty != "Alameda" and g.area >= 20 * 43560: use = "Unknown, very large"   # campuses, airfields, rail yards: use not published
    lots[key] = dict(id=str(pr["APN"]), ad=ad, use=use, ud=ud, g=g, lv=lv, iv=iv, cty=cty)
print("cities", len(by_city), flush=True)

index = []
for name, lots in sorted(by_city.items(), key=lambda kv: -len(kv[1])):
    cty = collections.Counter(L["cty"] for L in lots.values()).most_common(1)[0][0]
    pop = POP.get(name) or (COUNTIES[cty][1] if name.startswith("Unincorporated") else 0)
    if not pop:
        print("no population for", name, "- assuming under 35,000", flush=True); pop = 20000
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
