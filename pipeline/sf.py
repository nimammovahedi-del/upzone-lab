"""SB 79 capacity for San Francisco, in the same output format as pipeline/region.py.

Stations: MTC's official SB 79 layers (Bay Area). Distances are measured from station access points
(entrances) when MTC publishes a tier for them, otherwise from the stop points.
Lots: DataSF active parcels (shapes), joined to the 2025 assessor roll (homes, year built, values, use).
Condo buildings are one map lot (mapblklot) holding many roll records; they are merged.

Writes out/sf/: index.json, stops.geojson, rings.geojson, san-francisco/{summary.json,lots.json,addr.json,lots.csv,lots.ndjson.gz}
"""
import collections, csv, gzip, json, os, re, sys, time, urllib.parse, urllib.request
from shapely.geometry import shape, mapping
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from pipeline import zoning
from upzone.sb79 import standard, homes_allowed, Assumptions, HALF_MI_FT, QUARTER_MI_FT, MIN_CITY_POP_FOR_HALF

MTC = "https://services3.arcgis.com/i2dkYWmb4wHvYPda/arcgis/rest/services/"
SODA = "https://data.sfgov.org/resource/"
POP = 873_965          # 2020 Census, City and County of San Francisco
SLUG, NAME, COUNTY = "san-francisco", "San Francisco", "San Francisco"
ROLL_YEAR = os.environ.get("SF_ROLL_YEAR", "2025")
OUT = "out/sf"
to_ft = Transformer.from_crs(4326, 2227, always_xy=True).transform     # California zone 3, US feet
to_ll = Transformer.from_crs(2227, 4326, always_xy=True).transform
A = Assumptions()
os.makedirs(OUT, exist_ok=True)


def soda(ds, where, select, fmt="json", page=50000):
    out, off = [], 0
    while True:
        q = urllib.parse.urlencode({"$where": where, "$select": select, "$limit": page, "$offset": off, "$order": ":id"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{SODA}{ds}.{fmt}?{q}", headers={"User-Agent": "densable/0.1 (public data research)"}), timeout=300) as r:
                    d = json.loads(r.read()); break
            except Exception as e:
                print("soda retry", ds, off, e, flush=True); time.sleep(5 * (attempt + 1))
        else:
            raise SystemExit(f"DataSF {ds} failed at offset {off}")
        rows = d["features"] if fmt == "geojson" else d
        out += rows
        print(ds, len(out), flush=True)
        if len(rows) < page:
            return out
        off += page


# ---------- stations ----------
def layer_url(lay):
    """The service's first layer (its id is not always 0)."""
    svc = get(MTC + lay + "/FeatureServer?f=json")
    ids = [l["id"] for l in svc.get("layers", [])] or [0]
    print(lay, "layers", [(l.get("id"), l.get("name")) for l in svc.get("layers", [])], str(svc)[:300] if not svc.get("layers") else "", flush=True)
    return f"{MTC}{lay}/FeatureServer/{ids[0]}"


def layer_fields(url):
    d = get(url + "?f=json")
    if not d.get("fields"): print("layer info", str(d)[:500], flush=True)
    return [f["name"] for f in d.get("fields", [])]


def pick(fields, *cands):
    low = {f.lower(): f for f in fields}
    for c in cands:
        for k, f in low.items():
            if c in k:
                return f
    return None


def tier_of(v):
    m = re.search(r"([12])", str(v or ""))
    return int(m.group(1)) if m else None


# station names, lines and modes, keyed by station_id (access points carry only an entrance name)
ST = {}
try:
    surl = layer_url("mtc_sb79_tod_stations"); sf_ = layer_fields(surl); print("stations layer", sf_, flush=True)
    kf = pick(sf_, "station_id"); snf = pick(sf_, "station_name", "stop_name", "stn_name", "name")
    slf = pick(sf_, "route", "line", "agency"); smf = pick(sf_, "mode")
    for f in features(surl):
        a = f["properties"]
        if kf and a.get(kf) is not None:
            ST[a[kf]] = (str(a.get(snf) or "").strip(), str(a.get(slf) or ""), str(a.get(smf) or ""))
    print("station names", len(ST), list(ST.values())[:8], flush=True)
except Exception as e:
    print("stations layer not used:", e, flush=True)

stops = []
for lay in ("mtc_sb79_tod_access_points", "mtc_sb79_tod_stops"):
    url = layer_url(lay)
    flds = layer_fields(url)
    print(lay, flds, flush=True)
    tf = pick(flds, "tier")
    if not tf:
        continue
    nf = pick(flds, "stop_name", "station_name", "stn_name", "name")
    lf = pick(flds, "route", "line", "agency")
    mf = pick(flds, "mode"); idf = pick(flds, "station_id")
    for f in features(url):
        a = f["properties"]; t = tier_of(a.get(tf))
        if t and f.get("geometry"):
            sn, sl, sm = ST.get(a.get(idf), ("", "", "")) if idf else ("", "", "")
            nm = sn or str(a.get(nf) or "").split(" - ")[0].strip() or "Unnamed stop"
            stops.append(dict(tier=t, g=transform(to_ft, shape(f["geometry"])), name=nm, line=sl or str(a.get(lf) or ""), mode=sm or str(a.get(mf) or "")))
    if stops:
        print("stations from", lay, len(stops), collections.Counter(s["tier"] for s in stops), flush=True)
        break
if not stops:
    raise SystemExit("no MTC stops with a tier")

# keep stops that can reach San Francisco (city limits roughly; the half-mile test below is exact)
SF_BOX = transform(to_ft, shape({"type": "Polygon", "coordinates": [[[-122.53, 37.69], [-122.35, 37.69], [-122.35, 37.84], [-122.53, 37.84], [-122.53, 37.69]]]}))
stops = [s for s in stops if s["g"].distance(SF_BOX) <= HALF_MI_FT]
print("stops near SF", len(stops), flush=True)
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
        u = unary_union([g.buffer(r, 16) for g in gs]).intersection(SF_BOX.buffer(200)).simplify(25)
        rings.append({"type": "Feature", "geometry": mapping(transform(to_ll, u)), "properties": {"tier": tier, "band": band}})
json.dump({"type": "FeatureCollection", "features": rings}, open(f"{OUT}/rings.geojson", "w"), separators=(",", ":"))

# ---------- assessor roll ----------
roll = soda("wv5m-vpq2", f"closed_roll_year='{ROLL_YEAR}'",
            "parcel_number,property_location,use_code,use_definition,property_class_code_definition,year_property_built,"
            "number_of_units,assessed_land_value,assessed_improvement_value")
R = {}
for r in roll:
    R[r.get("parcel_number")] = r
print("roll records", len(R), flush=True)


def num(v):
    try: return float(v)
    except (TypeError, ValueError): return 0.0


def use_of(r):
    """The assessor's use, in the county categories the site already uses."""
    if not r: return "Government"          # not on the secured roll: public land
    u = (r.get("use_definition") or "").lower(); c = (r.get("use_code") or "").upper()
    if "resid" in u or c in ("SRES", "MRES"): return "Residential"
    if "indust" in u or c == "IND": return "Industrial"
    if "gov" in u or c == "GOVT": return "Government"
    if "commerc" in u or c.startswith("COM"): return "Commercial"
    if "misc" in u or c == "MISC": return "Miscellaneous"
    return "Unknown"


# ---------- parcels ----------
parcels = soda("acdm-wktn", "active=true",
               "mapblklot,blklot,from_address_num,street_name,street_type,zoning_code,in_asr_secured_roll,shape", fmt="geojson", page=20000)
lots = {}
for p in parcels:
    pr = p["properties"]; g = p.get("geometry")
    if not g: continue
    key = pr.get("mapblklot") or pr.get("blklot")
    L = lots.get(key)
    if L is None:
        L = lots[key] = dict(id=key, geom=g, roll=[], zone=pr.get("zoning_code") or "", ad="")
    if pr.get("blklot") == key or not L["ad"]:
        n, s, t = (pr.get("from_address_num") or "").strip(), (pr.get("street_name") or "").strip(), (pr.get("street_type") or "").strip()
        if n and s and n != "0": L["ad"] = f"{n} {s} {t}".strip().upper()
    rr = R.get(pr.get("blklot"))
    if rr: L["roll"].append(rr)
print("map lots", len(lots), flush=True)

rows = []
for L in lots.values():
    try:
        g = transform(to_ft, shape(L["geom"]))
    except Exception:
        continue
    if g.is_empty or g.area < 50: continue
    best = None
    for i in tree.query(g, predicate="dwithin", distance=HALF_MI_FT):
        s = stops[i]; d = g.distance(s["g"]); std = standard(s["tier"], d, POP)
        if std and (best is None or std[1] > best[1][1] or (std[1] == best[1][1] and d < best[0])):
            best = (d, std, s)
    if not best: continue
    d, (h, dens, far), s = best
    rs = L["roll"]
    units = int(sum(num(r.get("number_of_units")) for r in rs))
    yrs = [int(num(r.get("year_property_built"))) for r in rs if 1800 < num(r.get("year_property_built")) < 2030]
    lv = int(sum(num(r.get("assessed_land_value")) for r in rs)); iv = int(sum(num(r.get("assessed_improvement_value")) for r in rs))
    main = max(rs, key=lambda r: num(r.get("assessed_land_value")) + num(r.get("assessed_improvement_value"))) if rs else None
    use = use_of(main)
    zone = L["zone"]
    if zone.upper().startswith("P") and not zone.upper().startswith("PDR"):
        use = "Government"                  # P = public use district
    c = transform(to_ll, g.centroid)
    zr = zoning.sf(zone)
    rows.append(dict(id=L["id"], ad=L["ad"], use=use, ud=(main or {}).get("use_definition") or "", z=zone, ld=zoning.per_acre(zr, g.area), a=round(g.area), ex=units,
                     yb=min(yrs) if yrs else None, lv=lv, iv=iv, t=s["tier"], stop=s["name"], line=s["line"], di=round(d), h=h, dn=dens, fr=far,
                     s=round(homes_allowed(g.area, dens, far, A), 1), lon=round(c.x, 6), lat=round(c.y, 6),
                     geom=transform(to_ll, g).simplify(0.000008)))
rows.sort(key=lambda r: -r["s"])
NOT_ELIGIBLE_USE = {"Government", "Recreational", "Institutional"}
for r in rows:
    r["el"] = 0 if r["use"] in NOT_ELIGIBLE_USE else 1
zone_rows = [r for r in rows if r["el"]]
print("lots in zone", len(rows), "counted", len(zone_rows), flush=True)

tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1),
                      sb79_homes=round(sum(r["s"] for r in rs)), existing=sum(r["ex"] for r in rs))
grp = lambda k: collections.OrderedDict(sorted(((v, [r for r in zone_rows if r[k] == v]) for v in {r[k] for r in zone_rows}),
                                               key=lambda kv: -sum(r["s"] for r in kv[1])))
st_rows = [{"station": nm, **tot(rs), "tier": rs[0]["t"], "line": rs[0]["line"]} for nm, rs in grp("stop").items()]
summary = dict(slug=SLUG, name=NAME, county=COUNTY, population=POP, half_mile=POP >= MIN_CITY_POP_FOR_HALF,
               totals=tot(zone_rows), excluded=tot([r for r in rows if not r["el"]]),
               by_station=st_rows, by_use=[{"use": u, **tot(rs)} for u, rs in grp("use").items()],
               tiers=dict(collections.Counter(f"T{r['t']}" for r in zone_rows)), roll_year=ROLL_YEAR)
od = f"{OUT}/{SLUG}"; os.makedirs(od, exist_ok=True)
json.dump(summary, open(f"{od}/summary.json", "w"), indent=1)
stop_names = list(dict.fromkeys(r["stop"] for r in rows)); uses = list(dict.fromkeys(r["use"] for r in rows))
cols = dict(id=[r["id"] for r in rows], lon=[r["lon"] for r in rows], lat=[r["lat"] for r in rows],
            a=[r["a"] for r in rows], ex=[r["ex"] for r in rows], yb=[r["yb"] for r in rows],
            lv=[r["lv"] for r in rows], iv=[r["iv"] for r in rows], t=[r["t"] for r in rows],
            di=[r["di"] for r in rows], h=[r["h"] for r in rows], dn=[r["dn"] for r in rows], fr=[r["fr"] for r in rows],
            st=[stop_names.index(r["stop"]) for r in rows], u=[uses.index(r["use"]) for r in rows], el=[r["el"] for r in rows],
            )
zones = list(dict.fromkeys(r["z"] for r in rows))
cols["ld"] = [-1 if r["ld"] is None else r["ld"] for r in rows]; cols["z"] = [zones.index(r["z"]) for r in rows]
json.dump(dict(stops=stop_names, uses=uses, zones=zones, cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
json.dump([r["ad"] for r in rows], open(f"{od}/addr.json", "w"), separators=(",", ":"))
with open(f"{od}/lots.csv", "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["block_lot", "address", "land_use", "use_detail", "zoning", "lot_sq_ft", "homes_today", "year_built", "land_value", "building_value",
                "tier", "station", "line", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes", "counted"])
    for r in rows:
        w.writerow([r["id"], r["ad"], r["use"], r["ud"], r["z"], r["a"], r["ex"], r["yb"] or "", r["lv"], r["iv"], r["t"], r["stop"], r["line"],
                    r["di"], r["h"], r["dn"], r["fr"], r["s"], "yes" if r["el"] else "no (public use)"])
with gzip.open(f"{od}/lots.ndjson.gz", "wt") as fh:
    for r in rows:
        fh.write(json.dumps({"type": "Feature", "geometry": mapping(r["geom"]),
                             "properties": {"id": r["id"], "c": SLUG, "a": r["a"], "ex": r["ex"], "yb": r["yb"] or 0, "t": r["t"],
                                            "h": r["h"], "dn": r["dn"], "fr": r["fr"], "s": r["s"], "el": r["el"], "u": r["use"]}},
                            separators=(",", ":")) + "\n")
json.dump(dict(cities=[dict(slug=SLUG, name=NAME, county=COUNTY, population=POP, **summary["totals"], stations=len(st_rows))], missing_population=[]),
          open(f"{OUT}/index.json", "w"), indent=1)
print(SLUG, summary["totals"], summary["tiers"], flush=True)
print("uses", [(b["use"], b["lots"], b["sb79_homes"]) for b in summary["by_use"]], flush=True)
print("no address", sum(1 for r in rows if not r["ad"]), "no roll", sum(1 for r in rows if r["use"] == "Government"), flush=True)
