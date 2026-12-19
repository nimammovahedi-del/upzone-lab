"""Build the Densable static site.

python web/build.py OUT SITE [REGION ...]
  OUT     Beverly Hills run (bh_summary.json, bh_parcels.csv/geojson, stops.json)
  SITE    output folder
  REGION  region runs (index.json, stops.geojson, rings.geojson, <slug>/...), default OUT/region;
          LA County first, then others (San Francisco)

Writes pages, per-city summaries and downloads, a county-wide address index for search,
and (when tippecanoe is installed) two vector tilesets: every lot (z13-15, complete, carrying
everything the lot explainer needs) and a clustered overview (z7-13).
"""
import collections, csv, datetime, gzip, html, json, math, os, re, shutil, subprocess, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else "out"
DST = sys.argv[2] if len(sys.argv) > 2 else "site"
RDIRS = [d for d in sys.argv[3:] if os.path.exists(f"{d}/index.json")] or [os.path.join(SRC, "region")]
HERE = os.path.dirname(os.path.abspath(__file__))
E = html.escape
fmt = lambda n: f"{round(n):,}"
os.makedirs(f"{DST}/data", exist_ok=True)
TMP = os.path.abspath(os.path.join(DST, ".."))
LOTS_IN, SUM_IN = f"{TMP}/_lots_in.ndjson", f"{TMP}/_sum_in.ndjson"
lots_fh, sum_fh = open(LOTS_IN, "w"), open(SUM_IN, "w")

# ---------- SB 79 rules (mirrors upzone/sb79.py and app.js) ----------
STD = {(1, 0): (75, 120, 3.5), (1, 1): (65, 100, 3.0), (2, 0): (65, 100, 3.0), (2, 1): (55, 80, 2.5)}
def standard(t, di, half=True):
    b = 1 if di > 1320 else 0
    h, d, f = STD[(t, b)]
    return (h + 20, d + 40, f + 1.0) if di <= 200 else (h, d, f)
def homes(a, dn, fr, home=800, far_only=False):
    by_f = a * fr * .85 / home
    n = by_f if far_only else min(a / 43560 * dn, by_f)
    return n if n >= 5 else 0
BIG_LOT = 435600   # 10 acres: flag as "check before quoting"

# ---------- address normalisation (mirrors search.js) ----------
DIRS = {"N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST"}
def norm_addr(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", (s or "").upper())).strip()
def shard_key(addr):
    toks = addr.split(" ")
    i = 1 if toks and toks[0].isdigit() else 0
    while i < len(toks) - 1 and toks[i] in DIRS: i += 1
    w = toks[i] if i < len(toks) else ""
    return re.sub(r"[^A-Z0-9]", "", w)[:2].lower() or "_"
clean = lambda s: re.sub(r"\s+", " ", s or "").strip().title()

CITIES, SUMS, STPAGES = [], {}, []
SEARCH = collections.defaultdict(list)
USES, ZONES, STATIONS = [], [""], []        # global lists, indexed from tile properties
ST_IDX = {}
def gidx(lst, v):
    if v not in lst: lst.append(v)
    return lst.index(v)

# Local rent control, by rule: buildings of 2+ homes built before the year shown (cutoff dates rounded to the year).
# slug: (first year NOT covered, ordinance, link)
RENT = {
    "los-angeles": (1979, "Rent Stabilization Ordinance (built by October 1978)", "https://housing.lacity.gov/residents/rso-overview"),
    "san-francisco": (1980, "Rent Ordinance (built before June 1979)", "https://www.sf.gov/information--rent-control-overview"),
    "santa-monica": (1980, "Rent Control Charter Amendment (built before April 1979)", "https://www.santamonica.gov/rent-control"),
    "west-hollywood": (1980, "Rent Stabilization Ordinance (built before July 1979)", "https://www.weho.org/city-government/rent-stabilization"),
    "beverly-hills": (1995, "Rent Stabilization Ordinance (certificate of occupancy before February 1995)", "https://www.beverlyhills.org/1098/Rent-Stabilization-Ordinance"),
    "culver-city": (1995, "Rent Control Ordinance (built before February 1995)", "https://www.culvercity.org/Live/Housing-and-Human-Services/Rent-Control-Tenant-Protections"),
    "pasadena": (1995, "Measure H rent stabilization (built before February 1995)", "https://www.cityofpasadena.net/rental-housing-board/"),
    "unincorporated-la-county": (1995, "County Rent Stabilization Ordinance (built before February 1995)", "https://dcba.lacounty.gov/rentstabilizationprogram/"),
}


def write_city(slug, name, pop, half, rows, stops_named, extra=None, county="Los Angeles", today=True):
    """rows: dicts with id, ad, use, a, ex, yb, lv, iv, t, di, stop, el, lon, lat, geom (GeoJSON), optional ld, z."""
    ci = len(CITIES)
    for r in rows:
        r["h"], r["dn"], r["fr"] = standard(r["t"], r["di"])
        r["s"] = homes(r["a"], r["dn"], r["fr"])
        r["lk"] = 1 if (r["yb"] or 0) < 2000 and r["iv"] < r["lv"] and r["ex"] <= 2 else 0
        r["rc"] = 1 if slug in RENT and r["ex"] >= 2 and r["yb"] and r["yb"] < RENT[slug][0] else 0
    rows.sort(key=lambda r: -r["s"])
    zone = [r for r in rows if r["el"]]
    def tot(rs):
        return dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1), sb79_homes=round(sum(r["s"] for r in rs)),
                    existing=sum(r["ex"] for r in rs), extra=round(sum(max(0, r["s"] - r["ex"]) for r in rs)),
                    big=sum(1 for r in rs if r["a"] >= BIG_LOT))
    def grp(k):
        d = collections.defaultdict(list)
        for r in zone: d[r[k]].append(r)
        return sorted(d.items(), key=lambda kv: -sum(max(0, r["s"] - r["ex"]) for r in kv[1]))
    has_local = any(r.get("ld") is not None for r in rows)
    lons = [r["lon"] for r in zone]; lats = [r["lat"] for r in zone]
    bounds = [round(min(lons), 5), round(min(lats), 5), round(max(lons), 5), round(max(lats), 5)]
    st_pos = {}
    for nm in {r["stop"] for r in rows}:
        p = stops_named.get(nm)
        if p: st_pos[nm] = p
        else:
            rs = [r for r in rows if r["stop"] == nm and r["di"] < 700] or [r for r in rows if r["stop"] == nm]
            st_pos[nm] = (sum(r["lon"] for r in rs) / len(rs), sum(r["lat"] for r in rs) / len(rs))
        if (nm, ci) not in ST_IDX:
            ST_IDX[(nm, ci)] = len(STATIONS); STATIONS.append([nm, ci, round(st_pos[nm][0], 5), round(st_pos[nm][1], 5)])
    by_station = [{"station": k, **tot(v), "tier": v[0]["t"], "lon": round(st_pos[k][0], 5), "lat": round(st_pos[k][1], 5)} for k, v in grp("stop")]
    by_use = [{"use": k, **tot(v)} for k, v in grp("use")]
    hist = [dict(lo=b * 200, **tot([r for r in zone if b * 200 < r["di"] <= (b + 1) * 200 or (b == 0 and r["di"] == 0)])) for b in range(14)]
    rng = [[h, round(sum(homes(r["a"], r["dn"], r["fr"], h) for r in zone))] for h in range(500, 1751, 125)]
    far_only = round(sum(homes(r["a"], r["dn"], r["fr"], 800, True) for r in zone))
    summary = dict(slug=slug, name=name, population=pop, half_mile=half, today=today, totals=tot(zone), excluded=tot([r for r in rows if not r["el"]]),
                   by_station=by_station, by_use=by_use, hist=hist, range=rng, far_only_800=far_only, bounds=bounds,
                   has_local=has_local, tiers=sorted({r["t"] for r in zone}), likely=tot([r for r in zone if r["lk"]]), rent=tot([r for r in zone if r["rc"]]) if slug in RENT else None)
    if has_local:
        lz = [r for r in zone if r.get("ld") is not None]
        summary["local"] = dict(lots=len(lz), local_homes=round(sum(r["a"] / 43560 * r["ld"] for r in lz)),
                                sb79_same=round(sum(r["s"] for r in lz)), half_pass=sum(1 for r in lz if r["ld"] >= .5 * r["dn"]),
                                no_zone=len(zone) - len(lz))
        summary["by_zone"] = [{"zone": k or "No zone", **tot(v), "local_homes": round(sum(r["a"] / 43560 * r["ld"] for r in v if r.get("ld") is not None)),
                               "half_pass": sum(1 for r in v if r.get("ld") is not None and r["ld"] >= .5 * r["dn"])} for k, v in grp("z")]
    if extra: summary.update(extra)
    od = f"{DST}/data/{slug}"; os.makedirs(od, exist_ok=True)
    # compact columns: used only for whole-city filtered counts and old share links
    cols = dict(id=[r["id"] for r in rows], lon=[round(r["lon"], 5) for r in rows], lat=[round(r["lat"], 5) for r in rows],
                a=[r["a"] for r in rows], ex=[r["ex"] for r in rows], yb=[r["yb"] or 0 for r in rows],
                lv=[round(r["lv"] / 1000) for r in rows], iv=[round(r["iv"] / 1000) for r in rows], t=[r["t"] for r in rows],
                di=[r["di"] for r in rows], u=[gidx(USES, r["use"]) for r in rows], el=[r["el"] for r in rows])
    if has_local: cols["ld"] = [-1 if r.get("ld") is None else r["ld"] for r in rows]
    json.dump(dict(cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
    json.dump(summary, open(f"{od}/summary.json", "w"), separators=(",", ":"))
    with open(f"{od}/lots.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        head = ["assessor_id", "address", "land_use", "lot_sq_ft", "homes_today", "year_built", "land_value", "building_value", "tier",
                "station", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes_800sf", "extra_homes", "counted", "longitude", "latitude"]
        if has_local: head += ["city_zone", "city_homes_per_acre", "city_homes"]
        w.writerow(head)
        for r in rows:
            row = [r["id"], clean(r["ad"]), r["use"], r["a"], r["ex"], r["yb"] or "", r["lv"], r["iv"], r["t"], r["stop"], r["di"], r["h"], r["dn"], r["fr"],
                   round(r["s"], 1), round(max(0, r["s"] - r["ex"]), 1), "yes" if r["el"] else "no (public or institutional)", round(r["lon"], 6), round(r["lat"], 6)]
            if has_local:
                row += [r.get("z") or "", "" if r.get("ld") is None else r["ld"], "" if r.get("ld") is None else round(r["a"] / 43560 * r["ld"], 1)]
            w.writerow(row)
    for r in rows:
        ad = clean(r["ad"])
        if ad:
            a = norm_addr(ad); SEARCH[shard_key(a)].append([a, ci, r["id"], round(r["lon"], 5), round(r["lat"], 5)])
        p = {"id": r["id"], "c": ci, "a": r["a"], "ex": r["ex"], "yb": r["yb"] or 0, "t": r["t"], "di": r["di"], "el": r["el"],
             "u": gidx(USES, r["use"]), "lk": r["lk"], "st": ST_IDX[(r["stop"], ci)], "lv": round(r["lv"] / 1000), "iv": round(r["iv"] / 1000)}
        if ad: p["ad"] = ad
        if has_local:
            p["ld"] = -1 if r.get("ld") is None else r["ld"]; p["z"] = gidx(ZONES, r.get("z") or "")
        lots_fh.write(json.dumps({"type": "Feature", "geometry": r["geom"], "properties": p}, separators=(",", ":")) + "\n")
        if r["el"]:
            sum_fh.write(json.dumps({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(r["lon"], 5), round(r["lat"], 5)]},
                                     "properties": {"s": round(r["s"]), "ex": r["ex"], "g": round(max(0, r["s"] - r["ex"])), "n": 1}}, separators=(",", ":")) + "\n")
    top = sorted(zone, key=lambda r: -(r["s"] - r["ex"]))[:12]
    summary["top"] = [dict(id=r["id"], ad=clean(r["ad"]) or f"Parcel {r['id']}", use=r["use"], a=r["a"], ex=r["ex"], s=round(r["s"]), g=round(r["s"] - r["ex"]), st=r["stop"], lon=round(r["lon"], 5), lat=round(r["lat"], 5)) for r in top if r["s"] - r["ex"] > 0]
    for bs in by_station:
        rs = [r for r in zone if r["stop"] == bs["station"]]
        STPAGES.append(dict(slug=re.sub(r"[^a-z0-9]+", "-", f"{slug}-{bs['station']}".lower()).strip("-"), city=name, cslug=slug, ci=ci, half=half, **bs,
                            hist=[dict(lo=k * 200, extra=round(sum(max(0, r["s"] - r["ex"]) for r in rs if k * 200 < r["di"] <= (k + 1) * 200 or (k == 0 and r["di"] == 0)))) for k in range(14)],
                            top=[dict(id=r["id"], ad=clean(r["ad"]) or f"Parcel {r['id']}", use=r["use"], a=r["a"], ex=r["ex"], s=round(r["s"]), g=round(r["s"] - r["ex"]), di=r["di"], lon=round(r["lon"], 5), lat=round(r["lat"], 5))
                                 for r in sorted(rs, key=lambda r: -(r["s"] - r["ex"]))[:15] if r["s"] - r["ex"] > 0],
                            uses=collections.Counter(r["use"] for r in rs).most_common(4)))
    CITIES.append(dict(slug=slug, name=name, population=pop, half=half, today=today, stations=len(by_station), local=has_local, bounds=bounds, county=county, **summary["totals"]))
    json.dump(summary, open(f"{od}/summary.json", "w"), separators=(",", ":"))
    SUMS[slug] = summary
    return summary

# ---------- Beverly Hills (zoning encoded) ----------
BHS = json.load(open(f"{SRC}/bh_summary.json"))
REF = BHS["city_reference"]["sb79_baseline_units"]; REF_EX = BHS["city_reference"]["existing_units"]
geo = {f["properties"]["ain"]: f for f in json.load(open(f"{SRC}/bh_parcels.geojson"))["features"]}
num = lambda v: None if v in (None, "", "None") else float(v)
def centroid(g):
    ring = (g["coordinates"][0] if g["type"] == "Polygon" else g["coordinates"][0][0])
    return sum(c[0] for c in ring) / len(ring), sum(c[1] for c in ring) / len(ring)
bh_rows = []
for r in csv.DictReader(open(f"{SRC}/bh_parcels.csv")):
    f = geo.get(r["ain"])
    if not f or not f.get("geometry") or not r.get("tier"): continue
    lon, lat = centroid(f["geometry"])
    yb = num(r.get("year_built"))
    bh_rows.append(dict(id=r["ain"], ad=r["address"], use=r.get("use") or "Unknown", a=round(float(r["lot_sf"])), ex=int(float(r["existing_units"] or 0)),
                        yb=int(yb) if yb and yb > 1800 else None, lv=num(r.get("land_value")) or 0, iv=num(r.get("imp_value")) or 0,
                        t=int(r["tier"]), di=round(float(r["dist_ft"])), stop=r["stop"].split(" - ")[0].strip(),
                        el=1 if f["properties"]["eligible"] else 0, lon=lon, lat=lat, geom=f["geometry"],
                        ld=num(r.get("local_density")), z=r.get("zone") or ""))
BH = write_city("beverly-hills", "Beverly Hills", 32701, False, bh_rows, {},
                extra=dict(reference=dict(sb79=REF, existing=REF_EX)))

# ---------- region cities ----------
COUNTY_NOTES = {
    "Sacramento": "Stations here come from SACOG's SB 79 map, which marks existing and planned stops but gives no names or tiers. Names come from SacRT's light rail stations, and every stop is treated as Tier 2 (light rail and bus). Sacramento County doesn't publish homes per lot, so only room is shown.",
    "San Diego": "Stations here come from SANDAG's draft SB 79 stop map; the final map may differ. Housing groups sued SANDAG in September 2026 over how it counted trains at the Oceanside and Solana Beach stations. Year built is not shown: the county's parcel data does not carry a reliable one.",
}
NOTES = {
    "san-diego": "San Diego adopted rules in 2026 that exempt some areas near transit from SB 79. Housing groups sued the city in August 2026, arguing it misreads the law. Stations come from SANDAG's draft stop map, which is also being challenged in court. These numbers show the law's minimum as written.",
    "san-francisco": "San Francisco adopted an Alternative Plan in May 2026 that the state housing department certified. It holds off SB 79's default standards on every parcel until January 2032, permanently excludes three industrial areas (Bayshore, Bayview and SoMa), and in the meantime allows at least half of SB 79's density and 40 feet on many lots near stations. YIMBY Law and two other groups sued in July 2026; a hearing is expected in June 2027. These numbers show the law's minimum as written, for when the delay ends or if the court strikes the plan.",
    "santa-monica": "Santa Monica delays SB 79 until about 2030 in all seven of its station areas, under an exclusion ordinance and an upzoning of 89 single-family lots that the state approved in November and December 2026. These numbers show the law's minimum as written.",
    "pasadena": "The state housing department found Pasadena's SB 79 rules not compliant in September 2026, over the city's exclusion of some non-residential zones. These numbers show the law's minimum as written.",
    "oceanside": "The state housing department questioned Oceanside's SB 79 rules in October 2026, including its exclusion of the Oceanside Transit Center, and housing groups have sued over the station's walking area. These numbers show the law's minimum as written.",
    "los-angeles": "Los Angeles adopted a phased implementation ordinance in June 2026 that pauses SB 79 on most eligible sites until about 2030. The state housing department's review is pending, so these numbers show the law's minimum as written.",
}
stop_pts = {}
# cities whose only "lots" are assessor tax-area mislabels far from the city (Agoura Hills: one Boyle Heights parcel)
STRAY = {"agoura-hills"}
ROOM_ONLY_OK = True
for RDIR in RDIRS:
    if not os.path.exists(f"{RDIR}/index.json"): continue
    for c in json.load(open(f"{RDIR}/index.json"))["cities"]:
        if c["slug"] in STRAY: continue
        d = f"{RDIR}/{c['slug']}"
        if json.load(open(f"{d}/summary.json")).get("today") is False and not ROOM_ONLY_OK: continue   # room-only regions: shown once the pages support them
        L = json.load(open(f"{d}/lots.json")); A = json.load(open(f"{d}/addr.json")); C = L["cols"]
        geoms = {}
        with gzip.open(f"{d}/lots.ndjson.gz", "rt") as fh:
            for line in fh:
                ft = json.loads(line); geoms[ft["properties"]["id"]] = ft["geometry"]
        rows = []
        for i, aid in enumerate(C["id"]):
            if aid not in geoms: continue
            rows.append(dict(id=aid, ad=A[i], use=L["uses"][C["u"][i]], a=C["a"][i], ex=C["ex"][i], yb=C["yb"][i], lv=C["lv"][i], iv=C["iv"][i],
                             t=C["t"][i], di=C["di"][i], stop=L["stops"][C["st"][i]], el=C["el"][i], lon=C["lon"][i], lat=C["lat"][i], geom=geoms[aid]))
            if "ld" in C:
                rows[-1]["ld"] = None if C["ld"][i] < 0 else C["ld"][i]; rows[-1]["z"] = L["zones"][C["z"][i]]
        sm = json.load(open(f"{d}/summary.json"))
        write_city(c["slug"], sm["name"], sm["population"], sm["half_mile"], rows, stop_pts, extra=dict(note=NOTES.get(c["slug"]) or COUNTY_NOTES.get(sm.get("county"), "")),
                   county=sm.get("county") or "Los Angeles", today=sm.get("today", True))
lots_fh.close(); sum_fh.close()

# rings: round coordinates (they load on every map page)
def rnd(o):
    if isinstance(o, float): return round(o, 5)
    if isinstance(o, list): return [rnd(x) for x in o]
    if isinstance(o, dict): return {k: rnd(v) for k, v in o.items()}
    return o
ring_fs = [f for RDIR in RDIRS if os.path.exists(f"{RDIR}/rings.geojson") for f in json.load(open(f"{RDIR}/rings.geojson"))["features"]]
json.dump(rnd({"type": "FeatureCollection", "features": ring_fs}), open(f"{DST}/data/rings.geojson", "w"), separators=(",", ":"))
# which areas are covered, in words ("Los Angeles County and San Francisco")
COUNTIES = list(dict.fromkeys(c["county"] for c in CITIES))
AREA = (lambda ns: ", ".join(ns[:-1]) + " and " + ns[-1] if len(ns) > 1 else ns[0])([{"Los Angeles": "Los Angeles County", "San Diego": "San Diego County", "Alameda": "Alameda County", "Santa Clara": "Santa Clara County", "San Mateo": "San Mateo County", "Sacramento": "Sacramento County"}.get(k, k) for k in COUNTIES])
AREA_ALL = AREA
AREA = (lambda ns: ", ".join(ns[:-1]) + " and " + ns[-1] if len(ns) > 1 else ns[0])([{"Los Angeles": "Los Angeles County", "San Diego": "San Diego County"}.get(k, k) for k in dict.fromkeys(c["county"] for c in CITIES if c["today"])])   # where homes today are counted
# stations with their totals, for the overview and labels
by_name = {(s["station"], ci): s for ci, c in enumerate(CITIES) for s in SUMS[c["slug"]]["by_station"]}
json.dump({"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
     "properties": {"i": i, "name": nm, "c": ci, "sb": by_name.get((nm, ci), {}).get("sb79_homes", 0), "g": by_name.get((nm, ci), {}).get("extra", 0)}}
    for i, (nm, ci, lon, lat) in enumerate(STATIONS)]}, open(f"{DST}/data/stations.geojson", "w"), separators=(",", ":"))
_sps = {(sp["station"], sp["ci"]): sp["slug"] for sp in STPAGES}
META = dict(cities=[[c["slug"], c["name"], c["half"], c["local"], c["bounds"], 1 if c["today"] else 0] for c in CITIES], uses=USES, zones=ZONES, rc=[RENT.get(c["slug"], (0,))[0] for c in CITIES], stations=STATIONS, stpages=[_sps.get((nm, ci), "") for nm, ci, _, _ in STATIONS])
json.dump(META, open(f"{DST}/data/meta.json", "w"), separators=(",", ":"))

# search index (county-wide)
os.makedirs(f"{DST}/search", exist_ok=True)
for k, v in SEARCH.items():
    json.dump(sorted(v), open(f"{DST}/search/{k}.json", "w"), separators=(",", ":"))
json.dump(dict(cities=[[c["slug"], c["name"], c["bounds"]] for c in CITIES], stations=STATIONS), open(f"{DST}/search/index.json", "w"), separators=(",", ":"))

# static assets
for fn in ("style.css", "app.js", "home.js", "search.js", "logo.svg"):
    shutil.copy(f"{HERE}/{fn}", f"{DST}/{fn}")
shutil.copytree(f"{HERE}/vendor", f"{DST}/vendor", dirs_exist_ok=True)
shutil.copytree(f"{HERE}/img", f"{DST}/img", dirs_exist_ok=True)
open(f"{DST}/_headers", "w").write("/tiles/*\n  Cache-Control: public, max-age=86400\n  Content-Type: application/x-protobuf\n/tiles-sum/*\n  Cache-Control: public, max-age=86400\n  Content-Type: application/x-protobuf\n/data/*\n  Cache-Control: public, max-age=3600\n/search/*\n  Cache-Control: public, max-age=3600\n/vendor/*\n  Cache-Control: public, max-age=604800\n/*.js\n  Cache-Control: public, max-age=3600\n/*.css\n  Cache-Control: public, max-age=3600\n")

# map tiles
if shutil.which("tippecanoe"):
    for d in ("tiles", "tiles-sum"): shutil.rmtree(f"{DST}/{d}", ignore_errors=True)
    shutil.rmtree(f"{TMP}/_t13", ignore_errors=True)
    # z13 tiles carry only what colouring, filters and counts need (they are the heaviest); z14-15 carry everything
    common = ["--no-tile-compression", "--no-feature-limit", "--no-tile-size-limit", "--detect-shared-borders", "-P"]
    slim = sum((["-y", k] for k in ("id", "c", "a", "ex", "yb", "t", "di", "el", "u", "lk", "st", "ld")), [])
    subprocess.run(["tippecanoe", "-q", "-e", f"{TMP}/_t13", "-l", "lots", "-Z", "13", "-z", "13", "--simplification=6", *slim, *common, LOTS_IN], check=True)
    subprocess.run(["tippecanoe", "-q", "-e", f"{DST}/tiles", "-l", "lots", "-Z", "14", "-z", "15", "--simplification=4", *common, LOTS_IN], check=True)
    shutil.copytree(f"{TMP}/_t13/13", f"{DST}/tiles/13"); shutil.rmtree(f"{TMP}/_t13")
    subprocess.run(["tippecanoe", "-q", "-e", f"{DST}/tiles-sum", "-l", "sum", "-Z", "7", "-z", "13", "-r1", "--no-tile-compression",
                    "--cluster-distance=30", "--cluster-maxzoom=12", "--accumulate-attribute=s:sum", "--accumulate-attribute=ex:sum",
                    "--accumulate-attribute=g:sum", "--accumulate-attribute=n:sum", SUM_IN], check=True)
    for d in ("tiles", "tiles-sum"):
        if os.path.exists(f"{DST}/{d}/metadata.json"): os.remove(f"{DST}/{d}/metadata.json")
    print("tiles", sum(len(f) for _, _, f in os.walk(f"{DST}/tiles")), "+", sum(len(f) for _, _, f in os.walk(f"{DST}/tiles-sum")), "files")
else:
    print("tippecanoe not installed: no tiles")
os.remove(LOTS_IN); os.remove(SUM_IN)

# ---------- page shell ----------
CITIES.sort(key=lambda c: (not c["today"], -c["extra"]))
KNOWN = [c for c in CITIES if c["today"]]          # cities whose county publishes homes today; room-only regions are shown apart
ROOMO = [c for c in CITIES if not c["today"]]
TOT = dict(sb=sum(c["sb79_homes"] for c in KNOWN), ex=sum(c["existing"] for c in KNOWN), lots=sum(c["lots"] for c in KNOWN),
           g=sum(c["extra"] for c in KNOWN), n=len(KNOWN), st=sum(c["stations"] for c in KNOWN))
RO = dict(sb=sum(c["sb79_homes"] for c in ROOMO), n=len(ROOMO), counties=list(dict.fromkeys(c["county"] for c in ROOMO)))
RO_TXT = (f" Plus room for about {RO['sb'] / 1e6:.2f} million homes in {RO['n']} more cities and areas of " + (", ".join(RO["counties"][:-1]) + (", and " if len(RO["counties"]) > 2 else " and ") + RO["counties"][-1] if len(RO["counties"]) > 1 else RO["counties"][0]) + " counties, where homes today aren't in public records.") if ROOMO else ""
FAV = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'%3E%3Cpath d='M4 18 16 12l16 6 12-6v24l-12 6-16-6-12 6Z' fill='%23A894FF'/%3E%3Cpath d='M16 12v24M32 18v24' stroke='%23F3F1FB' stroke-width='1.5'/%3E%3Crect x='18.5' y='3' width='11' height='23' fill='%235B3DF5'/%3E%3C/svg%3E"
def page(title, desc, body, nav_on="", light=False, depth=0, head="", footer=True):
    up = "../" * depth
    links = "".join(f'<a href="{up}{href}" class="keep{" on" if nav_on == key else ""}"{" aria-current=page" if nav_on == key else ""}>{label}</a>'
                    for key, href, label in [("map", "map/", "Map"), ("cities", "cities/", "Cities"), ("stations", "stations/", "Stations"), ("method", "method/", "Method")])
    top = "".join(f'<a href="{up}cities/{c["slug"]}/">{E(c["name"])}</a>' for c in CITIES[:4])
    foot = f"""<footer><div class="wrap"><div class="fcols"><div><a class="brand" href="{up or './'}"><span class="mark" aria-hidden="true"></span>Densable</a><p class="fnote" style="margin-top:14px">What California's transit housing law really allows, lot by lot.</p></div>
<div><h2 class="fh">Explore</h2><a href="{up}map/">Map</a><a href="{up}cities/">All {len(CITIES)} cities</a><a href="{up}stations/">All stations</a>{top}</div>
<div><h2 class="fh">Method</h2><a href="{up}method/">How it works</a><a href="{up}method/#sources">Data sources</a><a href="{up}method/#limits">Limits</a><a href="{up}method/#reuse">Use the data</a><a href="mailto:contactunvault@gmail.com">Corrections: contactunvault@gmail.com</a></div>
<div><h2 class="fh">Law</h2><a href="{up}status/">Where each city stands</a><a href="https://leginfo.legislature.ca.gov/faces/billNavClient.xhtml?bill_id=202520260SB79">SB 79 text</a><a href="https://scag.ca.gov/sb79">SCAG stop map</a><a href="https://mtc.ca.gov/planning/land-use/senate-bill-79-regional-map">MTC stop map</a><a href="https://www.sandag.org/draftsb79todmap">SANDAG draft map</a><a href="https://www.sacog.org/">SACOG stop map</a><a href="https://www.hcd.ca.gov/planning-and-research/sb79-tod">State guidance</a></div></div>
<p class="fnote">Sources: SCAG, MTC and SANDAG (draft) SB 79 transit-oriented development maps, Los Angeles County Assessor parcels, Alameda, Santa Clara, San Mateo and Sacramento county parcels, SACOG's SB 79 stop map, San Francisco parcels and assessor roll (DataSF), SanGIS parcels with San Diego County Assessor data, 2020 Census, City of Beverly Hills zoning and Housing Element, and letters from the California Department of Housing and Community Development. Map data © OpenStreetMap contributors, tiles by OpenFreeMap. Not legal advice.</p></div></footer>""" if footer else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}"><meta name="robots" content="noindex">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><link rel="icon" href="{FAV}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700&family=Roboto+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{up}style.css">{head}<script>document.documentElement.classList.add('js')</script></head><body data-base="{up or './'}">
<a class="skip" href="#main">Skip to content</a>
<header class="nav{' light' if light else ''}"><div class="wrap"><a class="brand" href="{up or './'}" aria-label="Densable home"><span class="mark" aria-hidden="true"></span>Densable</a><nav class="links" aria-label="Main">{links}</nav></div></header>
<main id="main">{body}</main>
<script>(()=>{{const n=document.querySelector('.nav');const f=()=>n.classList.toggle('scrolled',scrollY>8);addEventListener('scroll',f,{{passive:true}});f();const io=new IntersectionObserver(es=>es.forEach(e=>{{if(e.isIntersecting){{e.target.classList.add('in');io.unobserve(e.target)}}}}),{{rootMargin:'0px 0px -8% 0px'}});document.querySelectorAll('.reveal').forEach(el=>io.observe(el))}})()</script>
{foot}</body></html>"""

SEARCH_BOX = lambda sid, ph, extra="": f"""<div class="search" data-search role="search"{extra}><form class="box" autocomplete="off"><svg class="ico" viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 13l5 5" stroke="currentColor" stroke-width="2"/></svg>
<label class="sr" for="{sid}">Search an address, station or city</label><input id="{sid}" type="search" placeholder="{E(ph)}" role="combobox" aria-expanded="false" aria-controls="{sid}-list" aria-autocomplete="list"><button class="go" type="submit">Search</button></form>
<ul class="results" id="{sid}-list" role="listbox" hidden></ul><p class="sr" aria-live="polite" data-live></p></div>"""

def times(sb, ex):
    return f"{sb / ex:.1f} times the homes there today" if ex >= 100 else "few homes there today"

# ---------- small figures (server-rendered SVG, readable without scripts) ----------
def spark(rng, far_only):
    """Total homes against assumed home size."""
    W, H, P = 300, 74, 4
    xs = [h for h, _ in rng]; ys = [n for _, n in rng]; mx = max(ys + [1])
    X = lambda h: P + (h - xs[0]) / (xs[-1] - xs[0]) * (W - 2 * P); Y = lambda n: H - 16 - n / mx * (H - 26)
    pts = " ".join(f"{X(h):.1f},{Y(n):.1f}" for h, n in rng)
    at = dict(rng).get(800) or rng[min(range(len(rng)), key=lambda i: abs(rng[i][0] - 800))][1]
    return f"""<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="Homes fall from {fmt(ys[0])} at 500 square feet per home to {fmt(ys[-1])} at 1,750."><polyline points="{pts}" fill="none" stroke="#3259E8" stroke-width="2"/>
<circle cx="{X(800):.1f}" cy="{Y(at):.1f}" r="4" fill="#3259E8"/><text x="{X(800):.1f}" y="{Y(at) - 8:.1f}" text-anchor="middle" class="t">{fmt(at)}</text>
<text x="{P}" y="{H - 2}" class="t">500</text><text x="{X(800):.1f}" y="{H - 2}" text-anchor="middle" class="t">800</text><text x="{W - P}" y="{H - 2}" text-anchor="end" class="t">1,750 sq ft per home</text></svg>"""

def histo(hist, half):
    bins = hist if half else hist[:7]
    W, H = 300, 84; n = len(bins); bw = W / n; mx = max([b["extra"] for b in bins] + [1])
    bars = "".join(f'<rect x="{i * bw + 1:.1f}" y="{H - 18 - b["extra"] / mx * (H - 26):.1f}" width="{bw - 2:.1f}" height="{max(b["extra"] / mx * (H - 26), .5):.1f}" fill="{"#213FC0" if i == 0 else "#3259E8" if i < 7 else "#8FA6F5"}"/>' for i, b in enumerate(bins))
    ticks = f'<text x="1" y="{H - 2}" class="t">station</text><text x="{7 * bw:.1f}" y="{H - 2}" text-anchor="middle" class="t">¼ mi</text>' + (f'<text x="{W - 1}" y="{H - 2}" text-anchor="end" class="t">½ mi</text><line x1="{7 * bw:.1f}" x2="{7 * bw:.1f}" y1="4" y2="{H - 16}" stroke="#696C80" stroke-dasharray="2 3"/>' if half else f'<text x="{W - 1}" y="{H - 2}" text-anchor="end" class="t">¼ mi</text>')
    if not half: ticks = f'<text x="1" y="{H - 2}" class="t">station</text><text x="{W - 1}" y="{H - 2}" text-anchor="end" class="t">¼ mile</text>'
    q = sum(b["extra"] for b in hist[:7]); tot = sum(b["extra"] for b in hist) or 1
    top = f'<text x="{W - 1}" y="9" text-anchor="end" class="t">tallest bar {fmt(mx)} homes</text>'
    return f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="{q / tot * 100:.0f}% of the extra homes are within a quarter mile of a station.">{bars}{ticks}{top}</svg>', q / tot

def dumbbells(rows, key, label, fly=True, limit=8, sid="", lo_lab="today", hi_lab="room", v_lab="Extra"):
    vals = sorted([r["sb79_homes"] for r in rows], reverse=True) + [1, 1]
    clip = vals[0] > 2.2 * vals[1]; mx = vals[1] * 1.25 if clip else vals[0]; out = []
    for i, r in enumerate(rows):
        a, b = min(100, r["existing"] / mx * 100), min(100, r["sb79_homes"] / mx * 100)
        lo, hi = min(a, b), max(a, b)
        nm = E(r[key] or "—")
        attrs = f' data-fly="{r["lon"]},{r["lat"]}"' if fly and "lon" in r else ""
        tagn = "button type=button" if attrs else "div"
        out.append(f'<li{" data-more" if i >= limit else ""} data-name="{nm.lower()}"><{tagn} class="dr"{attrs}><span class="nm">{nm}</span>'
                   f'<span class="db{' clip' if r['sb79_homes'] > mx else ''}" aria-hidden="true"><i class="ln" style="left:{lo:.1f}%;width:{hi - lo:.1f}%"></i><i class="d0" style="left:{a:.1f}%"></i><i class="d1" style="left:{b:.1f}%"></i></span>'
                   f'<span class="v">+{fmt(r["extra"])}<span class="sr">: room for {fmt(r["sb79_homes"])} homes, {fmt(r["existing"])} today</span></span></{tagn.split()[0]}></li>')
    more = f'<button type="button" class="more" data-showmore aria-expanded="false">Show all {len(rows)}</button>' if len(rows) > limit else ""
    filt = f'<label class="sr" for="{sid}">Filter {label}</label><input class="mini" id="{sid}" type="search" placeholder="Filter {len(rows)} {label}" data-filter>' if sid and len(rows) > limit else ""
    return f'<div class="dbl">{filt}<div class="dbh" aria-hidden="true"><span></span><span><i class="d0"></i> {lo_lab} <i class="d1"></i> {hi_lab}</span><span>{v_lab}</span></div><ul>{"".join(out)}</ul>{more}{'<p class="src">The top bar is cut short so the rest stay readable.</p>' if clip else ''}</div>'

def top_html(top, title="Biggest sites"):
    if not top: return ""
    rows = "".join(f'<li><button type="button" class="tsr" data-lot="{t["id"]}" data-at="{t["lon"]},{t["lat"]}"><span class="nm">{E(t["ad"])}<small>{E(t["use"])} · {fmt(t["a"])} sq ft{" · " + E(t["st"]) if t.get("st") else ""}</small></span><span class="v">+{fmt(t["g"])}</span></button></li>' for t in top)
    return f'<div class="ob"><h2>{title}</h2><p class="src">The lots with the most extra homes. Choose one to see it on the map. Big sites may not build out fully; check before quoting.</p><ul class="tsl">{rows}</ul></div>'

def kpis(ct, n_st, today=True):
    mid = f"""<div><b>{fmt(ct['existing'])}</b><span>homes there today</span></div>
<div><b>+{fmt(ct['extra'])}</b><span>extra homes possible</span></div>""" if today else """<div><b>n/a</b><span>homes today: not in the county's public records</span></div>"""
    return f"""<div class="kpis"><div><b>{fmt(ct['sb79_homes'])}</b><span>room for, in homes</span></div>{mid}<div><b>{fmt(ct['lots'])}</b><span>lots · {ct['acres']:,.0f} acres · {n_st} stations</span></div></div>"""

# ---------- home ----------
bh = BH; bl = bh["local"]
pct_local = bl["local_homes"] / bl["sb79_same"] * 100 if bl["sb79_same"] else 0
top_city = CITIES[0]
eg = [c for c in CITIES if c["slug"] != "beverly-hills"][:2]
home_data = json.dumps(dict(cities=[dict(slug=c["slug"], name=c["name"], sb=c["sb79_homes"], ex=c["existing"], g=c["extra"], acres=c["acres"], lots=c["lots"]) for c in CITIES]))
# room for homes by where each place stands (status as of Dec 2026)
def _grp(c):
    if c["slug"] == "beverly-hills": return 4
    if c["slug"] == "los-angeles": return 1
    return {"San Diego": 2, "San Francisco": 3}.get(c["county"], 0)
SPLIT = [["In force", "Most Los Angeles County cities", "s0"], ["Phased in to about 2030", "City of Los Angeles", "s1"],
         ["Draft map, in court", "San Diego County", "s2"], ["Delayed to 2032, in court", "San Francisco", "s3"], ["Not compliant", "Beverly Hills", "s4"]]
for i, x in enumerate(SPLIT): x.append(sum(c["sb79_homes"] for c in KNOWN if _grp(c) == i))
SPLIT = [x for x in SPLIT if x[3]]
open_share = SPLIT[0][3] / TOT["sb"] * 100 if SPLIT[0][0] == "In force" else 0
_lab = lambda v: f"{v / TOT['sb'] * 100:.0f}%" if v / TOT["sb"] >= .08 else ""
stack = "".join(f'<i class="{k}" style="width:{v / TOT["sb"] * 100:.2f}%" title="{E(n)}">{_lab(v)}</i>' for n, w, k, v in SPLIT)
_pc = lambda v: f"{v / TOT['sb'] * 100:.0f}%" if v / TOT["sb"] >= .01 else "under 1%"
stack_sum = ", ".join(f"{_pc(v)} {n[0].lower() + n[1:]} ({w})" for n, w, k, v in SPLIT)
legend = "".join(f'<li><i class="{k}" aria-hidden="true"></i><span><b>{E(n)}</b> <small>· {E(w)}</small></span><span class="mono">{v / 1e6:.2f}M</span></li>' for n, w, k, v in SPLIT)
REGS = []
for k in COUNTIES:
    cs = [c for c in CITIES if c["county"] == k]
    nm = {"Los Angeles": "Los Angeles County", "San Diego": "San Diego County", "Alameda": "Alameda County", "Santa Clara": "Santa Clara County", "San Mateo": "San Mateo County", "Sacramento": "Sacramento County"}.get(k, k)
    st = {"Los Angeles": "In force; Los Angeles phasing to 2030", "San Francisco": "Delayed to 2032, in court", "San Diego": "Draft map, in court"}.get(k, "Room only: homes today not published")
    REGS.append((nm, len(cs), sum(c["sb79_homes"] for c in cs), st, cs))
def _rhref(n, cs):
    b = [min(c["bounds"][0] for c in cs), min(c["bounds"][1] for c in cs), max(c["bounds"][2] for c in cs), max(c["bounds"][3] for c in cs)]
    z = 9.6 if b[2] - b[0] > .6 else 11.6
    return f"cities/{cs[0]['slug']}/" if n == 1 else f"map/#m={z}/{(b[1] + b[3]) / 2:.4f}/{(b[0] + b[2]) / 2:.4f}"
def _rcard(nm, n, sb, st, cs):
    href = _rhref(n, cs)
    cnt = f"{n} cities and areas · " if n > 1 else ""
    return f'<a class="rcard" href="{href}"><span><b>{E(nm)}</b><small>{cnt}room for {sb / 1e6:.2f}M homes</small><em>{E(st)}</em></span><span aria-hidden="true">→</span></a>'
rcards = "".join(_rcard(*r) for r in REGS)
x_times = TOT["sb"] / TOT["ex"]
N_COUNTIES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"][len(COUNTIES)] if len(COUNTIES) < 10 else len(COUNTIES)
home = f"""<div class="hero4"><div class="wrap"><div class="h4grid"><div>
<span class="kick">A lot-by-lot map of California's SB 79</span>
<h1 class="h-hero">See what you can build on any lot near transit.</h1>
<p class="lead">Since July 2026, SB 79 lets taller, denser housing go up near busy train and bus stops. Densable checks every lot near a qualifying stop in {N_COUNTIES} counties and tells you:</p>
<ul class="h4uses"><li><b>What one lot allows.</b> Its height, its number of homes, and what stands there now.</li><li><b>Where the room is.</b> Totals for each city and station, and the biggest sites.</li><li><b>Whether it applies yet.</b> Which cities have delayed it, and who is building nearby.</li><li><b>Numbers you can use.</b> Citations to copy, downloads, share images and embeds.</li></ul>
{SEARCH_BOX("q-home", "Address, station or city")}
</div><div class="h4vis"><div class="ba" id="ba"><img src="img/street-3d.webp" alt="3D view of lots around Wilshire / La Cienega in Los Angeles, with SB 79's minimum heights in violet" width="1018" height="530"><div class="ba-old" aria-hidden="true"><img src="img/street-3d.webp" alt="" width="1018" height="530"></div>
<div class="ba-line" aria-hidden="true"><span>⇆</span></div><span class="chip l">Today</span><span class="chip r">Under SB 79</span>
<span class="pin" style="left:22%;top:30%">1</span><span class="pin" style="left:66%;top:38%">2</span><span class="pin" style="left:84%;top:70%">3</span>
<label class="sr" for="ba-r">Compare today with SB 79</label><input type="range" id="ba-r" min="0" max="100" value="50"></div>
<p class="h4cap"><b>Wilshire / La Cienega, Los Angeles.</b> Drag to compare. Grey is what stands today; each violet band is a storey SB 79 now allows. Parks and public land stay flat. <a href="cities/los-angeles/?at=-118.3766,34.0623&z=16&v=3sb">Open this street in 3D</a></p></div></div></div></div>

<section class="st-law"><div class="wrap"><div class="step-k"><span>1 / 4</span>The law in 30 seconds</div><div class="law3">
<div class="lcard"><h2>Distance sets the height</h2><p>The closer a lot is to a station entrance, the taller and denser the city must let it be.</p>
<svg viewBox="0 0 260 170" role="img" aria-label="Rings around a station: within 200 feet add 20 feet; within a quarter mile 65 to 75 feet; within half a mile 55 to 65 feet"><circle cx="90" cy="88" r="78" fill="#EFEBFF" stroke="#A894FF" stroke-dasharray="4 3"/><circle cx="90" cy="88" r="46" fill="#DCD3FF" stroke="#7A5CFA"/><circle cx="90" cy="88" r="16" fill="#A894FF" stroke="#5B3DF5"/><circle cx="90" cy="88" r="5" fill="#14112A"/><g font-family="Roboto Mono,monospace" font-size="12" fill="#14112A"><text x="176" y="30">½ mile</text><text x="176" y="44" fill="#55526A">55–65 ft</text><text x="176" y="78">¼ mile</text><text x="176" y="92" fill="#55526A">65–75 ft</text><text x="176" y="126">200 ft</text><text x="176" y="140" fill="#55526A">+20 ft</text></g><path d="M168 36H150M168 84H128M168 132H100" stroke="#A894FF"/></svg></div>
<div class="lcard"><h2>The line sets the tier</h2><p>Busier rail gets more than light rail or rapid bus. The state's stop maps list every qualifying stop.</p>
<div class="tiers2"><div><b>Tier 1</b><small>Subway, BART, busy commuter rail</small><span>up to 75 ft</span></div><div><b>Tier 2</b><small>Light rail, Muni Metro, rapid bus</small><span>up to 65 ft</span></div></div>
<p class="fine">The half-mile ring applies only in cities of 35,000 people or more.</p></div>
<div class="lcard"><h2>A floor, not a forecast</h2><p>Cities must allow at least this much. Owners decide whether to build, and most lots will not change soon.</p>
<svg viewBox="0 0 260 120" role="img" aria-label="A house today, the building the city must allow, and a taller dashed outline the city may allow"><path d="M10 104h240" stroke="#14112A" stroke-width="2"/><rect x="30" y="74" width="40" height="30" fill="#C9C5D6"/><path d="M26 76l24-18 24 18" fill="#C9C5D6"/><rect x="110" y="30" width="56" height="74" fill="#5B3DF5"/><rect x="190" y="12" width="44" height="92" fill="none" stroke="#5B3DF5" stroke-dasharray="4 3" stroke-width="1.5"/><g font-family="Roboto Mono,monospace" font-size="12" fill="#55526A"><text x="24" y="118">today</text><text x="104" y="118">must allow</text><text x="190" y="118">may allow</text></g></svg></div>
</div></div></section>

<section class="chapter white" id="law"><div class="wrap"><div class="step-k"><span>2 / 4</span>Try it on one lot</div><h2 class="h2">A lot zoned for one house can now hold 21 homes.</h2><p class="lead sub">Take a 7,500 sq ft lot 600 feet from a subway entrance. Move it, resize it, or change the home size, and the numbers follow.</p>
<div class="grid2">
<div class="panel" id="ringdemo"><h3 class="ph">1 · What the city must allow</h3><div class="ctrl-row"><div class="seg" role="group" aria-label="Station type"><button type="button" aria-pressed="true" data-tier="1">Subway or busy rail</button><button type="button" aria-pressed="false" data-tier="2">Light rail or rapid bus</button></div>
<div class="seg" role="group" aria-label="City size"><button type="button" aria-pressed="true" data-big="1">35,000+ people</button><button type="button" aria-pressed="false" data-big="0">Smaller city</button></div></div>
<div class="ringfig"><svg viewBox="0 0 400 230" aria-hidden="true" id="ringsvg"></svg><svg viewBox="0 0 200 230" aria-hidden="true" id="bldsvg"></svg></div>
<div class="ctl" style="margin-top:8px"><label for="r-dist">How far the lot is from a station entrance <output id="o-dist" for="r-dist">600 ft</output></label><input id="r-dist" type="range" min="0" max="3200" step="20" value="600" list="r-marks"><datalist id="r-marks"><option value="200"></option><option value="1320"></option><option value="2640"></option></datalist><div class="marks" aria-hidden="true"><span style="left:6.25%">200 ft</span><span style="left:41.25%">¼ mile</span><span style="left:82.5%">½ mile</span></div></div>
<div class="readout"><div><b id="o-h">75 ft</b><span>at least this tall</span></div><div><b id="o-d">120</b><span>homes per acre, at least</span></div><div><b id="o-f">3.5</b><span>floor space per lot area</span></div></div>
<p class="say" id="o-say" aria-live="polite"></p></div>
<div class="panel calc" id="calc"><h3 class="ph">2 · How many homes fit on one lot</h3><div class="ctl"><label for="c-lot">Lot size <output id="o-lot" for="c-lot">7,500 sq ft</output></label><input id="c-lot" type="range" min="2500" max="40000" step="500" value="7500"></div>
<div class="ctl"><label for="c-home">Average home size <output id="o-home" for="c-home">800 sq ft</output></label><input id="c-home" type="range" min="500" max="1750" step="50" value="800"></div>
<div class="seg" role="group" aria-label="Where the lot is" style="margin-bottom:14px"><button type="button" aria-pressed="true" data-ring="0">Within ¼ mile of a subway</button><button type="button" aria-pressed="false" data-ring="1">¼ to ½ mile from light rail</button></div>
<div class="bar" id="b-d"><span>Homes-per-acre limit</span><i></i><b></b></div><div class="bar" id="b-f"><span>Floor-space limit</span><i></i><b></b></div><div class="bar" id="b-r"><span>Zoned for one house</span><i class="g"></i><b>1</b></div>
<p class="say" id="c-say" aria-live="polite"></p><p class="src">Densable counts the smaller of the two limits. Projects need at least 5 homes, so smaller results count as zero.</p></div>
</div></div></section>

<section class="chapter band" id="total"><div class="wrap"><div class="step-k"><span>3 / 4</span>Add up every lot</div><div class="tot2"><div>
<h2 class="h2">{x_times:.1f} times the homes that stand there today.</h2>
<p class="lead">Across {fmt(TOT['lots'])} lots near {TOT['st']} stations in {TOT['n']} cities, SB 79's minimums make room for about <b>{TOT['sb'] / 1e6:.2f} million</b> homes at 800 sq ft each. About {TOT['ex'] / 1e6:.2f} million stand there now.{E(RO_TXT)}</p>
<div class="cmp"><div><p><b>Homes on these lots today</b><span class="mono" data-count="{TOT['ex']}">{fmt(TOT['ex'])}</span></p><i class="g" style="width:{TOT['ex'] / TOT['sb'] * 100:.1f}%"></i></div>
<div><p><b>Room for, under SB 79's minimums</b><span class="mono" data-count="{TOT['sb']}">{fmt(TOT['sb'])}</span></p><i style="width:100%"></i></div></div></div>
<dl class="defs"><div><dt>Room for</dt><dd>Homes SB 79's minimums allow on every lot near a station, at 800 sq ft each.</dd></div><div><dt>Today</dt><dd>Homes on those same lots now, from the county assessor.</dd></div><div><dt>Extra homes</dt><dd>Room minus today, lot by lot, never below zero: about {fmt(TOT['g'])} in all.</dd></div></dl>
</div></div></section>

<section class="chapter white" id="status"><div class="wrap"><div class="step-k"><span>4 / 4</span>But not all of it is open yet</div>
<h2 class="h2">Only {open_share:.0f}% of that room is in force today.</h2><p class="lead sub">Cities can delay SB 79 with local plans, and several have. Here is the room for homes by where each place stands, as of December 2026.</p>
<div class="stack" role="img" aria-label="Room for homes by status: {', '.join(f'{n} {v / 1e6:.2f} million' for n, w, k, v in SPLIT)}">{stack}</div><p class="stack-sum">{E(stack_sum)}.</p><ul class="slegend">{legend}</ul><p class="src"><a href="status/">Where each city stands, with sources →</a></p>
<p class="fine"><a href="cities/los-angeles/">Los Angeles</a> · <a href="cities/san-francisco/">San Francisco</a> · <a href="cities/beverly-hills/">Beverly Hills</a> · each city page explains its status, with sources.</p></div></section>



<section class="chapter white" id="use"><div class="wrap"><span class="chap-k">Start here</span><h2 class="h2">Search an address, or open a region's map.</h2>
<div class="rcards">{rcards}</div>
<div class="find2"><div><span class="chap-k">How Densable counts</span><ol class="how4"><li><b>Find the stations</b>The state's official stop maps mark every qualifying stop and its tier.</li><li><b>Apply the law to each lot</b>Each lot's distance to the nearest entrance sets what SB 79 requires.</li><li><b>Compare with today</b>Homes that fit at 800 sq ft each, minus the homes already there.</li><li><b>Track the pushback</b>Delays, exemptions and lawsuits, city by city.</li></ol>
<p class="fine">Checked against Beverly Hills, the one city that published its own count: within {abs(round((BH['totals']['sb79_homes'] / REF - 1) * 100))}%. <a href="method/">Method and limits</a> · <a href="method/#reuse">Download every lot</a></p></div>
<div class="quote"><span class="chap-k">Quote this · checked Dec 2026</span><p class="cite" id="cite">Densable analysis of SB 79, Dec. 2026: lots near qualifying stations in {TOT['n']} cities in {AREA} have room for about {fmt(TOT['sb'])} homes at 800 sq ft each, versus {fmt(TOT['ex'])} there today.</p><button class="copy" type="button" data-copy="#cite">Copy citation</button> <a href="method/">Method and limits →</a></div></div>
</div></section>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script id="homedata" type="application/json">{home_data}</script><script type="module" src="home.js"></script>"""
SITE_URL = "https://densable.pages.dev/"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ogcard
OG = lambda rel: f'<meta property="og:image" content="{SITE_URL}{rel}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">'
COUNTY_NAME = {"Los Angeles": "Los Angeles County", "San Diego": "San Diego County", "San Francisco": "San Francisco", "Alameda": "Alameda County", "Santa Clara": "Santa Clara County", "San Mateo": "San Mateo County", "Sacramento": "Sacramento County"}
EMBED_CSS = "body{margin:0;font:15px/1.45 Manrope,system-ui,sans-serif;color:#14112A;background:#F3F1FB}a{color:#5B3DF5}.e{padding:16px 18px;max-width:640px}.k{font:500 12px 'Roboto Mono',monospace;text-transform:uppercase;letter-spacing:.06em;color:#585B6E}h1{font-size:22px;margin:4px 0 2px}.n{font-size:40px;font-weight:700;color:#D9481E;line-height:1.1}.n small{font-size:16px;color:#14112A;font-weight:600}.bar{height:16px;background:#DCD3FF;border-radius:4px;margin:12px 0 6px;overflow:hidden}.bar i{display:block;height:100%;background:#9A94B8}.row{display:flex;justify-content:space-between;gap:12px;font-size:13px;color:#585B6E;flex-wrap:wrap}.src{font-size:12px;color:#585B6E;margin-top:10px}"

ogcard.card(f"{DST}/img/og/home.png", "California SB 79", f"{len(CITIES)} cities near transit", TOT["sb"], TOT["ex"],
            f"Near {TOT['st']} stations in {AREA}, {times(TOT['sb'], TOT['ex'])}.")
open(f"{DST}/index.html", "w").write(page("Densable · What SB 79 allows near transit, lot by lot",
     f"Look up what California's SB 79 transit housing law allows on any lot near a station in {AREA_ALL}: height, homes, what stands there now, and whether the city has delayed it.", home, light=True,
     head=OG("img/og/home.png") if os.path.exists(f"{DST}/img/og/home.png") else ""))

# ---------- cities index ----------
mx = max(c["extra"] for c in KNOWN)
crow = "".join(f'''<tr data-name="{E(c['name'].lower())}"><td><a href="{c['slug']}/">{E(c['name'])}</a>{' <span class="stat on">zoning compared</span>' if c['local'] else ''}<span class="bar" style="width:{(c['extra'] if c['today'] else 0) / mx * 100:.1f}%" aria-hidden="true"></span></td>
<td data-v="{c['extra'] if c['today'] else -1}">{'+' + fmt(c['extra']) if c['today'] else '<span class="src">room only</span>'}</td><td data-v="{c['sb79_homes']}">{fmt(c['sb79_homes'])}</td><td data-v="{c['existing'] if c['today'] else -1}">{fmt(c['existing']) if c['today'] else '—'}</td><td data-v="{c['sb79_homes'] / c['existing'] if c['today'] and c['existing'] >= 100 else -1:.2f}" class="hide-s">{f"{c['sb79_homes'] / c['existing']:.1f}×" if c['existing'] >= 100 else "—"}</td>
<td data-v="{c['lots']}" class="hide-s">{fmt(c['lots'])}</td><td data-v="{c['stations']}" class="hide-s">{c['stations']}</td><td data-v="{c['population']}" class="hide-s">{fmt(c['population'])}</td></tr>''' for c in CITIES)
cities_idx = f"""<div class="wrap"><div class="phead"><div><span class="chap-k">Cities · {E(AREA_ALL)}</span><h1 class="h2">Room for {fmt(TOT['sb'])} homes near transit, across {TOT['n']} cities</h1>
<p class="lead">At 800 sq ft per home, under SB 79's minimum standards. About {fmt(TOT['ex'])} homes stand on those lots today, so building out every lot would add about {fmt(TOT['g'])}.{E(RO_TXT)}</p></div>
<div class="phead-r">{SEARCH_BOX("q-cities", "Search an address, station or city")}<a class="btn-s" href="../map/" style="margin-top:10px">Open the map</a></div></div>
<div class="filter"><label for="cf" class="sr">Filter cities</label><input id="cf" type="search" placeholder="Filter cities"><span class="src" id="cf-n" aria-live="polite">{TOT['n']} cities</span></div>
<div class="card" style="overflow-x:auto;padding:4px 18px"><table class="ctable" id="ctable"><caption class="sr">Cities ranked by extra homes. Select a column header to sort.</caption><thead><tr>
<th scope="col"><button type="button" data-k="0">City</button></th><th scope="col" aria-sort="descending"><button type="button" data-k="1">Extra homes</button></th><th scope="col"><button type="button" data-k="2">Room for</button></th><th scope="col"><button type="button" data-k="3">Today</button></th><th scope="col" class="hide-s"><button type="button" data-k="4">Growth</button></th><th scope="col" class="hide-s"><button type="button" data-k="5">Lots</button></th><th scope="col" class="hide-s"><button type="button" data-k="6">Stations</button></th><th scope="col" class="hide-s"><button type="button" data-k="7">Population</button></th></tr></thead><tbody>{crow}</tbody></table></div>
<p class="src" style="margin:18px 0 64px">Extra homes add up, lot by lot, how many more homes SB 79 makes room for than stand there today; lots already above the minimum add nothing. Cities with 35,000 people or more get the half-mile ring. Population: 2020 Census. Lots used for government, parks and institutions are not counted. Unincorporated county areas appear as one row. Growth is left blank where fewer than 100 homes stand today.</p></div>
<script type="module">import {{initSearch}} from '../search.js';document.querySelectorAll('[data-search]').forEach(el=>initSearch(el));
const tb=document.querySelector('#ctable tbody'),ths=[...document.querySelectorAll('#ctable th')];let sk=1,sd=-1;
ths.forEach((th,i)=>th.querySelector('button').addEventListener('click',()=>{{sd=sk===i?-sd:(i===0?1:-1);sk=i;ths.forEach(t=>t.removeAttribute('aria-sort'));th.setAttribute('aria-sort',sd>0?'ascending':'descending');
[...tb.rows].sort((a,b)=>{{const x=a.cells[i],y=b.cells[i];return i===0?sd*x.textContent.localeCompare(y.textContent):sd*(+x.dataset.v-+y.dataset.v)}}).forEach(r=>tb.appendChild(r))}}));
const cf=document.getElementById('cf');cf.addEventListener('input',()=>{{const q=cf.value.trim().toLowerCase();let n=0;[...tb.rows].forEach(r=>{{const s=!q||r.dataset.name.includes(q);r.hidden=!s;n+=s}});document.getElementById('cf-n').textContent=n+' cities'}});</script>"""
os.makedirs(f"{DST}/cities", exist_ok=True)
open(f"{DST}/cities/index.html", "w").write(page("Cities · Densable", f"SB 79 housing capacity near transit across cities in {AREA_ALL}.", cities_idx, "cities", light=True, depth=1))

# ---------- the map app (shared by city pages and the county map) ----------
TABS = [("ov", "Overview"), ("lot", "Lot"), ("flt", "Filter"), ("lst", "List"), ("view", "View")]
def app_shell(head_html, overview, cfg, depth, slug=None, uses=None):
    up = "../" * depth
    tabs = "".join(f'<button role="tab" id="t-{k}" aria-selected="{"true" if i == 0 else "false"}" aria-controls="p-{k}"{"" if i == 0 else " tabindex=-1"}>{v}{" <span id=fcount></span>" if k == "flt" else ""}</button>' for i, (k, v) in enumerate(TABS))
    use_opts = "".join(f'<label><input type="checkbox" value="{ui}" checked> {E(un)}</label>' for ui, un in uses)
    whole = f'<div class="wholec" id="whole"><button class="btn-s" type="button" id="f-whole">Count across all of {E(cfg["name"])}</button><p class="src" id="whole-o" aria-live="polite"></p></div>' if slug else ""
    return f"""<div class="shell" id="app"><div class="mapwrap"><div id="map" role="region" aria-label="Map of lots near transit stations. The List tab has a keyboard-friendly version."></div>
<div class="inview" id="inview" aria-live="polite">Loading the map…</div><div class="legend2" id="legend"></div>
<div class="mtools"><button type="button" class="mt" id="m-3d" aria-pressed="false" title="Show building heights in 3D">3D</button></div></div>
<aside class="side3" aria-label="Details"><div class="shead">{head_html}<div class="ssearch">{SEARCH_BOX("q-app", "Address, station, city or place")}</div></div>
<div class="tabs" role="tablist" aria-label="Panel">{tabs}</div>
<div class="panels">
<div class="pn" role="tabpanel" id="p-ov" aria-labelledby="t-ov" tabindex="-1">{overview}</div>
<div class="pn" role="tabpanel" id="p-lot" aria-labelledby="t-lot" tabindex="-1" hidden><div class="lotx" id="lotx"><p class="empty"><b>Pick a lot on the map</b>, or search an address, to see what SB 79 allows there and what it means.</p></div></div>
<div class="pn" role="tabpanel" id="p-flt" aria-labelledby="t-flt" tabindex="-1" hidden>
<p class="src" style="margin:0 0 12px">Lots that don't match fade on the map, and leave the counts and the list. Filters show from street level (zoom 13).</p>
<div class="frow"><div><label for="f-lot">Lot size at least</label><select id="f-lot"><option value="0">Any size</option><option value="5000">5,000 sq ft</option><option value="10000">10,000 sq ft</option><option value="20000">20,000 sq ft</option><option value="43560">1 acre</option></select></div>
<div><label for="f-ex">Homes there today</label><select id="f-ex"><option value="-1">Any number</option><option value="0">None</option><option value="2">2 or fewer</option><option value="10">10 or fewer</option></select></div>
<div><label for="f-yb">Built before</label><select id="f-yb"><option value="0">Any year</option><option value="1950">1950</option><option value="1970">1970</option><option value="2000">2000</option></select></div>
<div><label for="f-ring">Distance to station</label><select id="f-ring"><option value="2640">Whole zone</option><option value="1320">Within ¼ mile</option><option value="200">Within 200 ft</option></select></div></div>
<label class="tog"><span>Leave out industrial land<small>State guidance applies SB 79 to residential, mixed-use and commercial zones</small></span><input type="checkbox" id="f-ind"></label>
<label class="tog" id="f-rc-w"><span>Leave out rent-controlled buildings<small>Buildings of 2 or more homes old enough to fall under local rent control (Los Angeles, San Francisco, Santa Monica, West Hollywood, Beverly Hills, Culver City, Pasadena, unincorporated LA County)</small></span><input type="checkbox" id="f-rc"></label>
<label class="tog"><span>Only lots that show signs of redevelopment<small>A rough rule, not a forecast: built before 2000, building worth less than the land, 2 homes or fewer</small></span><input type="checkbox" id="f-lk"></label>
<fieldset class="fset"><legend>Land use today <button type="button" class="linkbtn" id="f-all">All</button> <button type="button" class="linkbtn" id="f-none">None</button></legend><div class="checks2" id="f-use">{use_opts}</div></fieldset>
<div class="rowx"><button class="linkbtn" type="button" id="f-reset">Clear filters</button><button class="linkbtn" type="button" data-share>Copy link with these filters</button></div>{whole}</div>
<div class="pn" role="tabpanel" id="p-lst" aria-labelledby="t-lst" tabindex="-1" hidden><p class="src" style="margin:0 0 8px" id="lst-n">Lots in the map view that match the filters.</p>
<label class="sr" for="lst-q">Filter the list by address</label><input class="mini" id="lst-q" type="search" placeholder="Filter by address or station">
<div class="tscroll"><table class="lots"><caption class="sr">Lots in view. Select a column header to sort.</caption><thead><tr><th scope="col">Address</th><th scope="col"><button type="button" data-k="ex">Today</button></th><th scope="col" aria-sort="descending"><button type="button" data-k="s">Room</button></th><th scope="col"><button type="button" data-k="g">Extra</button></th><th scope="col"><button type="button" data-k="di">Feet</button></th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="pager"><span id="pg-info" aria-live="polite"></span><span><button class="btn-s" type="button" id="pg-prev">Previous</button> <button class="btn-s" type="button" id="pg-next">Next</button></span></div>
<div class="rowx"><button class="btn-s" type="button" id="dl-view">Download these lots (CSV)</button><button class="btn-s" type="button" id="dl-img">Save map image</button>{f'<a class="btn-s" href="{up}data/{slug}/lots.csv" download>All of {E(cfg["name"])} (CSV)</a>' if slug else ''}</div></div>
<div class="pn" role="tabpanel" id="p-view" aria-labelledby="t-view" tabindex="-1" hidden>
<fieldset class="fset"><legend>Colour lots by</legend><div class="seg wrapseg" role="group" id="v-mode"><button type="button" aria-pressed="true" data-m="gap">Extra homes</button><button type="button" aria-pressed="false" data-m="sb">Room for</button><button type="button" aria-pressed="false" data-m="d">Distance</button><button type="button" aria-pressed="false" data-m="city">City zoning</button></div><p class="src" id="v-note" style="margin:8px 0 0"></p></fieldset>
<fieldset class="fset"><legend>3D heights</legend><div class="seg wrapseg" role="group" id="v-3d"><button type="button" aria-pressed="true" data-d="off">Flat map</button><button type="button" aria-pressed="false" data-d="sb">SB 79 minimum</button><button type="button" aria-pressed="false" data-d="today">Buildings today</button><button type="button" aria-pressed="false" data-d="both">Both</button></div><p class="src" id="v-3dnote" aria-live="polite" style="margin:8px 0 0">Tilt the map to compare SB 79's minimum height on each lot with the buildings there now. Hold right-click, or two fingers, and drag to turn.</p></fieldset>
<div class="ctl"><label for="v-home">Average home size <output id="o-vhome" for="v-home">800 sq ft</output></label><input id="v-home" type="range" min="500" max="1750" step="50" value="800"><small class="src">Bigger homes mean fewer fit on a lot.</small></div>
<label class="tog"><span>Use floor area only<small>Ignore the homes-per-acre limit and count by building size</small></span><input type="checkbox" id="v-far"></label>
<label class="tog"><span>Show station rings<small>Quarter-mile and half-mile rings around entrances</small></span><input type="checkbox" id="v-rings" checked></label></div>
</div></aside></div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script id="cfg" type="application/json">{json.dumps(cfg)}</script><script type="module" src="{up}app.js"></script>"""

def copy_cite(id_, text):
    return f'<p class="cite" id="{id_}">{text}</p><button class="copy" type="button" data-copy="#{id_}">Copy citation</button>'

ZSRC = {"Los Angeles": "the base zone in SCAG's 2024 regional zoning data (the City of Los Angeles by its own zone codes, other cities by SCAG's standard zone classes)",
        "San Francisco": "San Francisco's zoning map (DataSF)", "San Diego": "the City of San Diego's official zoning map"}
# ---------- new-housing permits near stations ----------
PERMITS, PERMIT_SINCE = collections.defaultdict(list), None
for d in sys.argv[3:]:
    if not os.path.exists(f"{d}/permits.json"): continue
    pj = json.load(open(f"{d}/permits.json")); PERMIT_SINCE = pj["since"]
    # San Francisco files several permits per project (site permit, addenda): keep one per address and home count
    _dd = {}
    for pm in pj["permits"]:
        k = (pm["src"], pm["id"]) if pm["src"] != "sf" else ("sf", pm["ad"], pm["units"])
        if k not in _dd or (pm["status"] == "issued", pm["date"]) > (_dd[k]["status"] == "issued", _dd[k]["date"]): _dd[k] = pm
    pj["permits"] = list(_dd.values())
    from shapely.strtree import STRtree as _T
    from shapely.geometry import Point as _P
    _sp = [(_P(lon * 92.4, lat * 111.0), nm, ci) for nm, ci, lon, lat in STATIONS]   # km, good enough at 34-38N
    _tr = _T([q for q, _, _ in _sp])
    for pm in pj["permits"]:
        pt = _P(pm["lon"] * 92.4, pm["lat"] * 111.0); best = None
        for i in _tr.query(pt, predicate="dwithin", distance=0.805):
            dist = pt.distance(_sp[i][0])
            if best is None or dist < best[0]: best = (dist, i)
        if best is None: continue
        pm["ft"] = round(best[0] * 3281); pm["station"] = _sp[best[1]][1]
        _own = {"la": "los-angeles", "sf": "san-francisco"}.get(pm["src"])     # each dataset covers one city
        _slugs = [x[0] for x in META["cities"]]
        PERMITS[_slugs.index(_own) if _own in _slugs else _sp[best[1]][2]].append(pm)
    print("permits near stations", sum(len(v) for v in PERMITS.values()), flush=True)
if PERMITS:
    with open(f"{DST}/data/permits-near-stations.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["city", "station", "feet_to_station", "status", "date", "address", "net_new_homes", "permit", "mentions_sb79", "description"])
        for ci, ps in PERMITS.items():
            for pm in ps: w.writerow([META["cities"][ci][1], pm["station"], pm["ft"], pm["status"], pm["date"], pm["ad"], pm["units"] or "", pm["id"], "yes" if pm.get("sb79") else "", pm["desc"]])
PSRC = {"la": ("LADBS building permits", "https://data.lacity.org/"), "sf": ("DBI building permits", "https://data.sfgov.org/")}


def permits_html(ci, depth=2):
    ps = PERMITS.get(ci)
    if not ps: return ""
    n_home = sum(p["units"] or 0 for p in ps); iss = [p for p in ps if p["status"] == "issued"]
    unk = sum(1 for p in ps if not p["units"])
    since = datetime.date.fromisoformat(PERMIT_SINCE).strftime("%B %-d, %Y")
    top = sorted(ps, key=lambda p: -(p["units"] or 0))[:6]
    li = "".join(f'<li><b>{E(p["ad"].title())}</b> <span class="mono">{fmt(p["units"]) + " homes" if p["units"] else "homes not stated"}</span><small>{"Issued" if p["status"] == "issued" else "Filed"} {E(p["date"])} · {fmt(p["ft"])} ft from {E(p["station"])}{" · cites SB 79" if p.get("sb79") else ""}</small></li>' for p in top)
    s79 = sum(1 for p in ps if p.get("sb79"))
    src = PSRC.get(ps[0]["src"], ("city permits", ""))
    return f"""<div class="ob"><h2>New housing near stations since SB 79</h2><p class="src">Since {since}, <b>{fmt(len(ps))}</b> building permits for new housing were filed or issued within half a mile of a station here ({fmt(len(iss))} issued), adding about <b>{fmt(n_home)}</b> homes{f"; {unk} don't state a count" if unk else ""}. {"None" if not s79 else fmt(s79)} of them cite SB 79 in the permit text, so most use other programs such as density bonuses or the city's own incentives.</p><ul class="plist">{li}</ul><p class="src">From <a href="{src[1]}">{src[0]}</a>, updated weekly.{" Home counts are read from the permit description." if ps[0]["src"] == "la" else " Several permits for one project are counted once."} <a href="{'../' * depth}data/permits-near-stations.csv" download>All permits near stations (CSV)</a></p></div>"""


# ---------- city pages ----------
for ci, c in enumerate(CITIES):
    slug = c["slug"]; sm = SUMS[slug]; ct = sm["totals"]; nm = sm["name"]; local = sm["has_local"]
    today = c["today"]; tt = times(ct['sb79_homes'], ct['existing']) if today else "homes today not in public records"
    gci = [x[0] for x in META["cities"]].index(slug)
    ring = "½-mile and ¼-mile rings" if sm["half_mile"] else "¼-mile ring only (under 35,000 people)"
    tiers = " and ".join(f"Tier {t}" for t in sm["tiers"])
    hsvg, qshare = histo(sm["hist"], sm["half_mile"])
    rng = sm["range"]; lo_, hi_ = rng[-1][1], rng[0][1]
    st_html = dumbbells(sm["by_station"], "station", "stations", sid="st-f")
    use_html = dumbbells(sm["by_use"], "use", "uses", fly=False, limit=6)
    note = sm.get("note") or ""
    if slug == "beverly-hills":
        status = f"""<div class="callout"><b>Status, Dec. 2026:</b> the state rejected Beverly Hills' alternative plan (May 8 and Sep. 3, 2026) and the council began repealing it on Oct. 20, so SB 79 applies as written. Densable's total is within {abs(round((ct['sb79_homes'] / sm['reference']['sb79'] - 1) * 100))}% of the city's own count of {fmt(sm['reference']['sb79'])}. <a href="https://beverlyhills.org/DocumentCenter/View/15917/HCD---SB-79-Comment-Letter">State letter</a> · <a href="https://beverlyhills.org/DocumentCenter/View/16113/Amended-TODAP-Sites-Inventory_6-3-2026">City inventory</a></div>"""
    elif note:
        status = f'<div class="callout"><b>Status, Dec. 2026:</b> {E(note)} <a href="../../status/">All cities\' status</a></div>'
    else:
        status = ""
    rent_html = ""
    if sm.get("rent") and sm["rent"]["lots"]:
        rt, (yr, law, url) = sm["rent"], RENT[slug]
        rent_html = f"""<div class="ob"><h2>Rent-controlled buildings</h2><p class="src">About <b>{fmt(rt['lots'])}</b> lots here hold buildings of 2 or more homes built before {yr}, so they likely fall under local rent control: the {E(law)}. They hold about <b>{fmt(rt['existing'])}</b> homes today. SB 79 projects can't demolish rent-controlled homes occupied by tenants in the past 7 years, so most of the room on these lots ({fmt(rt['sb79_homes'])} homes) is hard to use. Turn on <i>Leave out rent-controlled buildings</i> in the Filter tab to see the map without them.</p><p class="src">A rule-of-thumb estimate from year built and home count, not the city's registry. <a href="{E(url)}">The ordinance</a>.</p></div>"""
    zone_html = ""
    if local:
        lc = sm["local"]
        zones = [dict(z, existing=z["local_homes"], extra=z["sb79_homes"] - z["local_homes"]) for z in sm["by_zone"] if z["zone"] != "No zone"]
        src = "the city's zoning layer" if slug == "beverly-hills" else ZSRC.get(c["county"], "")
        unread = f" {fmt(lc['no_zone'])} lots are in zones with no unit limit (height and bulk rules instead) or no zone on record, and are left out of this comparison." if lc["no_zone"] else ""
        if lc["sb79_same"]:
            zone_html = f"""<div class="ob"><h2>City zoning versus SB 79</h2><p class="src">On the {fmt(lc['lots'])} lots where the base zone sets a unit limit, today's zoning allows about <b>{fmt(lc['local_homes'])}</b> homes, {lc['local_homes'] / lc['sb79_same'] * 100:.0f}% of SB 79's {fmt(lc['sb79_same'])}. <b>{fmt(lc['half_pass'])}</b> of them already allow half of SB 79's density, the test a city must meet to keep its own rules on a lot.{unread}</p>{dumbbells(zones, "zone", "zones", fly=False, limit=6, lo_lab="city", hi_lab="SB 79", v_lab="Gap")}<p class="src">Estimated from {src}. Overlays, specific plans, height limits and density bonuses are not applied.</p></div>"""
    big = f'<p class="src">{ct["big"]} very large lots (10 acres or more) are counted. Big sites such as malls or rail yards may not build out fully; check them before quoting.</p>' if ct["big"] else ""
    og_ok = ogcard.card(f"{DST}/img/og/{slug}.png", COUNTY_NAME.get(c["county"], c["county"]), nm, ct["sb79_homes"], ct["existing"],
                        f"Near {len(sm['by_station'])} transit stations{', ' + tt if today else ''}.", known=today)
    ex_w = min(100, ct["existing"] / ct["sb79_homes"] * 100) if ct["sb79_homes"] else 0
    os.makedirs(f"{DST}/embed/{slug}", exist_ok=True)
    open(f"{DST}/embed/{slug}/index.html", "w").write(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{E(nm)} · SB 79 · Densable</title><style>{EMBED_CSS}</style></head><body><div class="e">
<div class="k">SB 79 · {E(COUNTY_NAME.get(c["county"], c["county"]))}</div><h1>{E(nm)}</h1><div class="n">{fmt(ct['sb79_homes'])} <small>homes of room near {len(sm['by_station'])} stations</small></div>
{f"""<div class="bar" role="img" aria-label="Homes today, {fmt(ct['existing'])}, against room for {fmt(ct['sb79_homes'])}"><i style="width:{ex_w:.1f}%"></i></div><div class="row"><span>Today: {fmt(ct['existing'])} homes</span><span>{tt}</span></div>""" if today else '<p class="src">Homes there today are not in the county\'s public records.</p>'}
<p class="src">Room under SB 79's minimum standards, at 800 sq ft a home. <a href="{SITE_URL}cities/{slug}/" target="_blank" rel="noopener">See every lot on Densable</a></p></div></body></html>""")
    cite = f"Densable analysis of SB 79, Dec. 2026: lots near {nm}'s qualifying transit stations have room for about {fmt(ct['sb79_homes'])} homes at 800 sq ft each under SB 79's minimum standards, versus {fmt(ct['existing'])} there today." if today else f"Densable analysis of SB 79, Dec. 2026: lots near {nm}'s qualifying transit stations have room for about {fmt(ct['sb79_homes'])} homes at 800 sq ft each under SB 79's minimum standards."
    overview = f"""{kpis(ct, len(sm['by_station']), today)}{status}
<div class="ob"><h2>How sure is that number?</h2><p class="src">It depends on home size. From about <b>{fmt(lo_)}</b> homes if they average 1,750 sq ft to <b>{fmt(hi_)}</b> at 500 sq ft.</p>{spark(rng, sm['far_only_800'])}</div>
<div class="ob"><h2>Where the room is</h2><p class="src">Extra homes by distance from a station, in 200-foot steps. {qshare * 100:.0f}% are within a quarter mile.</p>{hsvg}</div>
<div class="ob"><h2>By station</h2><p class="src">Choose a station to fly there. Each lot counts toward its strongest station.</p>{st_html}</div>
{top_html(sm.get("top", []))}
<div class="ob"><h2>By land use today</h2><p class="src">What stands on these lots now, in the county assessor's categories.</p>{use_html}</div>
{permits_html(gci)}{rent_html}{zone_html}{big}
<div class="ob"><h2>Use these numbers</h2>{copy_cite("cite", E(cite))} <a class="btn-s" href="../../data/{slug}/lots.csv" download>All lots (CSV)</a> {'<a class="btn-s" href="../../img/og/' + slug + '.png" download>Share image</a> ' if og_ok else ''}<a class="btn-s" href="../../method/">Method</a>
<details class="embed"><summary>Embed this chart</summary><p class="src">Paste this into a web page or article to show {E(nm)}'s numbers, updated weekly.</p><label class="sr" for="emb">Embed code</label><textarea id="emb" readonly rows="3">&lt;iframe src="{SITE_URL}embed/{slug}/" title="SB 79 room for homes in {E(nm)}, by Densable" width="100%" height="220" style="border:0;max-width:640px" loading="lazy"&gt;&lt;/iframe&gt;</textarea><button class="copy" type="button" data-copy-raw="#emb">Copy embed code</button></details></div>"""
    head_html = f"""<nav class="crumbs" aria-label="Breadcrumb"><a href="../../">Densable</a> / <a href="../">Cities</a> / <span aria-current="page">{E(nm)}</span></nav>
<h1 class="ch1">{E(nm)}</h1><p class="csub">Room for about <b>{fmt(ct['sb79_homes'])}</b> homes near {len(sm['by_station'])} stations, {tt}. <span class="tag">{tiers} · {ring}</span></p>"""
    us = [(USES.index(u["use"]), u["use"]) for u in sm["by_use"]]
    cfg = dict(slug=slug, name=nm, ci=gci, bounds=sm["bounds"], local=local, base="../../")
    body = app_shell(head_html, overview, cfg, 2, slug, us)
    os.makedirs(f"{DST}/cities/{slug}", exist_ok=True)
    open(f"{DST}/cities/{slug}/index.html", "w").write(page(f"{nm} · Densable", f"What SB 79 allows near {nm}'s transit stations, lot by lot.", body, "cities", light=True, depth=2,
         head='<link rel="stylesheet" href="../../vendor/maplibre-gl.css">' + (OG(f"img/og/{slug}.png") if og_ok else ""), footer=False))

# ---------- county map ----------
def cbounds(cs): return [min(c["bounds"][0] for c in cs), min(c["bounds"][1] for c in cs), max(c["bounds"][2] for c in cs), max(c["bounds"][3] for c in cs)]
REG_B = {k: cbounds([c for c in CITIES if c["county"] == k]) for k in COUNTIES}
allb = REG_B.get("Los Angeles") or cbounds(CITIES)
def _hash(b):
    z = 9.6 if b[2] - b[0] > .6 else 11.6
    return f"#m={z}/{(b[1] + b[3]) / 2:.4f}/{(b[0] + b[2]) / 2:.4f}"
JUMP = ('<p class="csub jump">Go to ' + " · ".join(f'<a href="{_hash(b)}">{E({"Los Angeles": "Los Angeles County", "San Diego": "San Diego County"}.get(k, k))}</a>' for k, b in REG_B.items()) + '</p>') if len(REG_B) > 1 else ""
city_rows = [dict(city=c["name"], sb79_homes=c["sb79_homes"], existing=c["existing"], extra=c["extra"], lon=round((c["bounds"][0] + c["bounds"][2]) / 2, 5), lat=round((c["bounds"][1] + c["bounds"][3]) / 2, 5)) for c in CITIES]
ctot = dict(sb79_homes=TOT["sb"], existing=TOT["ex"], extra=TOT["g"], lots=TOT["lots"], acres=sum(c["acres"] for c in CITIES))
ov_map = f"""{kpis(ctot, TOT['st'])}<p class="src">Across {TOT['n']} cities in {E(AREA)}, at 800 sq ft per home. Zoom in to street level to see each lot; the counts above the map follow your view.</p>
<div class="ob"><h2>Cities</h2><p class="src">Choose a city to fly there, or open its page.</p>{dumbbells(city_rows, "city", "cities", sid="ct-f")}</div>
<div class="ob"><h2>Use these numbers</h2>{copy_cite("cite", E(f"Densable analysis of SB 79, Dec. 2026: lots near qualifying stations in {TOT['n']} cities in {AREA} have room for about {fmt(TOT['sb'])} homes at 800 sq ft each, versus {fmt(TOT['ex'])} there today."))} <a class="btn-s" href="../method/#reuse">Downloads</a></div>"""
os.makedirs(f"{DST}/map", exist_ok=True)
open(f"{DST}/map/index.html", "w").write(page("Map · Densable", f"Every lot near transit in {AREA_ALL}, with what SB 79 allows.",
     app_shell(f'<h1 class="ch1">Map</h1><p class="csub">Every lot near a qualifying station in {E(AREA_ALL)}. Pan anywhere: cities load as you go.</p>{JUMP}',
               ov_map, dict(slug=None, name=AREA, ci=-1, bounds=allb, local=False, base="../"), 1, None, list(enumerate(USES))),
     "map", light=True, depth=1, head='<link rel="stylesheet" href="../vendor/maplibre-gl.css">', footer=False))

# ---------- station pages ----------
st_rows = []
for sp in STPAGES:
    hs, qs = histo([dict(extra=h["extra"]) for h in sp["hist"]], sp["half"])
    tier = "Tier 1 · subway or busy rail" if sp["tier"] == 1 else "Tier 2 · light rail or rapid bus"
    lots_tbl = "".join(f'<tr><td><a href="../../cities/{sp["cslug"]}/?lot={t["id"]}&at={t["lon"]},{t["lat"]}">{E(t["ad"])}</a></td><td class="hide-s">{E(t["use"])}</td><td>{fmt(t["ex"])}</td><td>{fmt(t["s"])}</td><td>+{fmt(t["g"])}</td><td class="hide-s">{fmt(t["di"])}</td></tr>' for t in sp["top"])
    uses = ", ".join(f"{E(u.lower())} ({n})" for u, n in sp["uses"])
    body = f"""<div class="wrap"><nav class="crumbs" aria-label="Breadcrumb"><a href="../../">Densable</a> / <a href="../">Stations</a> / <span aria-current="page">{E(sp['station'])}</span></nav>
<div class="phead"><div><span class="chap-k">{tier} · <a href="../../cities/{sp['cslug']}/">{E(sp['city'])}</a></span><h1 class="h2">{E(sp['station'])}</h1>
<p class="lead">Lots near this station have room for about <b>{fmt(sp['sb79_homes'])}</b> homes under SB 79, at 800 sq ft each. {fmt(sp['existing'])} stand there today.</p></div>
<div class="phead-r"><a class="btn blue" href="../../cities/{sp['cslug']}/?at={sp['lon']},{sp['lat']}&z=15.5">Open on the map</a><a class="btn-s" style="margin-top:10px" href="../../cities/{sp['cslug']}/?at={sp['lon']},{sp['lat']}&z=16&v=3sb">See it in 3D</a></div></div>
{kpis(sp, 1).replace(" · 1 stations", "")}
<div class="grid2 top"><div class="card pad"><h2 class="h3">Where the room is</h2><p class="src">Extra homes by distance from the station, in 200-foot steps. {qs * 100:.0f}% are within a quarter mile.</p>{hs}</div>
<div class="card pad"><h2 class="h3">What stands here now</h2><p class="src">Most common land uses on these lots: {uses}.</p><p class="src">Each lot counts toward its strongest station, so lots between two stations appear once.</p></div></div>
<div class="card pad" style="margin:24px 0 64px"><h2 class="h3">Biggest sites</h2><div style="overflow-x:auto"><table class="ctable"><thead><tr><th scope="col">Lot</th><th scope="col" class="hide-s">Use</th><th scope="col">Today</th><th scope="col">Room</th><th scope="col">Extra</th><th scope="col" class="hide-s">Feet</th></tr></thead><tbody>{lots_tbl}</tbody></table></div></div></div>"""
    os.makedirs(f"{DST}/stations/{sp['slug']}", exist_ok=True)
    open(f"{DST}/stations/{sp['slug']}/index.html", "w").write(page(f"{sp['station']} · {sp['city']} · Densable", f"What SB 79 allows near {sp['station']} in {sp['city']}.", body, "stations", light=True, depth=2))
    st_rows.append(f'<tr data-name="{E((sp["station"] + " " + sp["city"]).lower())}"><td><a href="{sp["slug"]}/">{E(sp["station"])}</a></td><td>{E(sp["city"])}</td><td data-v="{sp["extra"]}">+{fmt(sp["extra"])}</td><td data-v="{sp["sb79_homes"]}" class="hide-s">{fmt(sp["sb79_homes"])}</td><td data-v="{sp["existing"]}" class="hide-s">{fmt(sp["existing"])}</td><td data-v="{sp["tier"]}" class="hide-s">{sp["tier"]}</td></tr>')
st_idx = f"""<div class="wrap"><div class="phead"><div><span class="chap-k">Stations</span><h1 class="h2">{len(STPAGES)} stations, ranked by extra homes</h1><p class="lead">Every qualifying stop in Densable's cities. Each has its own page with its biggest sites, ready to share.</p></div>
<div class="phead-r"><label for="sf" class="sr">Filter stations</label><input class="mini" id="sf" type="search" placeholder="Filter by station or city"><span class="src" id="sf-n" aria-live="polite">{len(STPAGES)} stations</span></div></div>
<div class="card" style="overflow-x:auto;padding:4px 18px"><table class="ctable" id="stable"><caption class="sr">Stations ranked by extra homes</caption><thead><tr><th scope="col">Station</th><th scope="col">City</th><th scope="col">Extra homes</th><th scope="col" class="hide-s">Room for</th><th scope="col" class="hide-s">Today</th><th scope="col" class="hide-s">Tier</th></tr></thead><tbody>{"".join(sorted(st_rows, key=lambda r: -int(re.search(r'data-v="(-?\d+)"', r).group(1))))}</tbody></table></div></div>
<div class="pager" style="justify-content:center;margin:16px 0 64px"><button type="button" class="more" id="sf-more" hidden>Show 50 more</button></div>
<script>(()=>{{const f=document.getElementById('sf'),m=document.getElementById('sf-more'),out=document.getElementById('sf-n'),rows=[...document.querySelectorAll('#stable tbody tr')];let lim=50;
const draw=()=>{{const q=f.value.trim().toLowerCase();let n=0,shown=0;rows.forEach(r=>{{const s=!q||r.dataset.name.includes(q);if(s)n++;const v=s&&n<=lim;r.hidden=!v;shown+=v}});
out.textContent=shown<n?`Showing ${{shown}} of ${{n}} stations`:n+' stations';m.hidden=shown>=n;m.textContent=`Show ${{Math.min(50,n-shown)}} more`}};
f.addEventListener('input',()=>{{lim=50;draw()}});m.addEventListener('click',()=>{{const i=lim;lim+=50;draw();const nx=rows.filter(r=>!r.hidden)[i];if(nx)nx.querySelector('a')?.focus()}});draw()}})()</script>"""
os.makedirs(f"{DST}/stations", exist_ok=True)
open(f"{DST}/stations/index.html", "w").write(page("Stations · Densable", "Every SB 79 station in Densable, ranked by extra homes.", st_idx, "stations", light=True, depth=1))
STSLUG = {(sp["station"], sp["ci"]): sp["slug"] for sp in STPAGES}

# ---------- method ----------
dl = "".join(f'<li data-name="{E(c["name"].lower())}"><a href="../data/{c["slug"]}/lots.csv" download>{E(c["name"])}</a> <span class="src">{fmt(c["lots"])} lots</span></li>' for c in sorted(CITIES, key=lambda c: c["name"]))
method = f"""<div class="wrap"><div class="phead"><div><span class="chap-k">Method</span><h1 class="h2">How Densable counts homes</h1><p class="lead">Four steps, all from public records, rerun every week. The result is checked against the one city that published its own count.</p></div>
<div class="card check"><span class="label">Check · Beverly Hills</span><table class="mtable"><tr><th scope="col"><span class="sr">Measure</span></th><th scope="col" style="text-align:right">Densable</th><th scope="col" style="text-align:right">City's count</th></tr><tr><td>SB 79 homes</td><td class="n">{fmt(BH['totals']['sb79_homes'])}</td><td class="n">{fmt(REF)}</td></tr><tr><td>Homes today</td><td class="n">{fmt(BH['totals']['existing'])}</td><td class="n">{fmt(REF_EX)}</td></tr></table><p class="src">Within {abs(round((BH['totals']['sb79_homes'] / REF - 1) * 100))}%. The city counts existing homes only on sites it treats as eligible, so its figure is lower.</p></div></div>
<ol class="steps2"><li><b>Find the stations.</b> The regional planning agency's official SB 79 map gives each qualifying entrance and its tier.</li><li><b>Measure every lot.</b> County parcel shapes are measured from their nearest edge to the nearest entrance, in feet.</li><li><b>Apply the rules.</b> SB 79's minimums, and where encoded the city's current zone, turn each lot into a number of homes.</li><li><b>Add up and check.</b> Lots are totalled by station, land use and city, tested against the half-density rule, and compared with city counts.</li></ol>
<div class="grid2 top">
<div class="card pad"><h2 class="h3">SB 79's minimum standards</h2><table class="mtable"><caption class="sr">SB 79 minimum standards by tier and distance</caption><thead><tr><th scope="col">Tier</th><th scope="col">Distance</th><th scope="col" style="text-align:right">Height</th><th scope="col" style="text-align:right">Homes/acre</th><th scope="col" style="text-align:right">FAR</th></tr></thead>
<tr><td>1 · subway, busy rail</td><td>to ¼ mile</td><td class="n">75 ft</td><td class="n">120</td><td class="n">3.5</td></tr><tr><td>1</td><td>¼ to ½ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr>
<tr><td>2 · light rail, rapid bus</td><td>to ¼ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr><tr><td>2</td><td>¼ to ½ mile</td><td class="n">55 ft</td><td class="n">80</td><td class="n">2.5</td></tr></table>
<p class="src">Within 200 feet of an entrance, add 20 feet, 40 homes per acre and 1.0 FAR. The outer ring applies only in cities of 35,000 people or more. Projects need at least 5 homes; projects of 11 or more must include some affordable homes, and rent-controlled homes occupied in the past 7 years can't be torn down.</p></div>
<div class="card pad"><h2 class="h3">Homes per lot: the smaller of two limits</h2><p class="formula">homes = min( acres × homes per acre , lot sq ft × FAR × 0.85 ÷ home size )</p><p class="src">FAR, the floor-area ratio, is the total floor space allowed divided by the lot's size, so FAR 3.5 on a 10,000 sq ft lot allows 35,000 sq ft of building; 85% of it is counted as homes. The default home size is 800 sq ft, and every map lets you change it. Lots that would hold fewer than 5 homes count as zero. <b>Extra homes</b> are room minus homes today, lot by lot, never below zero.</p></div>
<div class="card pad" id="sources"><h2 class="h3">Sources</h2><ul class="dash"><li>SCAG SB 79 stops and tiers (2026), Los Angeles County</li><li>MTC SB 79 stops, entrances and tiers (2026), Bay Area</li><li>SANDAG draft SB 79 stops and tiers (2026), San Diego County</li><li>Los Angeles County Assessor parcels (2026 roll)</li><li>San Francisco parcels and Assessor-Recorder secured roll (2025), via DataSF</li><li>SanGIS parcels with San Diego County Assessor fields (homes, values, use), via the City of San Diego</li><li>Alameda County parcels with assessor use codes; Santa Clara County parcels; San Mateo County active parcels (room only: these counties don't publish homes per lot)</li><li>Census TIGERweb city boundaries (Bay Area)</li><li>SACOG SB 79 stops, SacRT light rail stations and Sacramento County parcels with land use (room only)</li><li>Zoning: SCAG 2024 regional zoning (Los Angeles County), DataSF zoning, City of San Diego zoning</li><li>New-housing building permits: LADBS and San Francisco DBI open data</li><li>2020 Census populations</li><li>City of Beverly Hills zoning layer and Housing Element</li><li>State housing department (HCD) letters</li><li>Street map and buildings © OpenStreetMap contributors, via OpenFreeMap</li></ul></div>
<div class="card pad" id="limits"><h2 class="h3">Limits</h2><ul class="dash"><li>City zoning is a base-zone estimate: overlays, specific plans and height limits are not applied, and zones with no unit limit are left out</li><li>Public and institutional lots are left out by land use</li><li>Unincorporated county areas are shown as one area, with the county's 2020 population of about 1 million</li><li>The state density bonus is not added</li><li>San Francisco lots with no secured-roll record, or in a public (P) zone, are treated as public land</li><li>Industrial lots are counted; state guidance applies SB 79 to residential, mixed-use and commercial zones, so untick Industrial in a map's Filter tab to leave them out</li><li>Rent-controlled buildings are estimated from year built and home count, not from city registries, and are still counted unless you filter them out</li><li>Condo buildings are merged into one lot</li><li>3D heights show SB 79's minimum, not a design</li><li>Not legal advice</li></ul></div></div>
<div class="card pad" id="reuse" style="margin:24px 0 64px"><div class="rowx" style="justify-content:space-between"><div><h2 class="h3">Download every lot</h2><p class="src">Assessor ID, address, land use, lot size, homes today, station and distance, the SB 79 standard, room for homes at 800 sq ft and extra homes. Free to reuse with credit to Densable. On any map, the List tab also downloads just the lots in view.</p></div>
<div><label for="dlf" class="sr">Filter cities</label><input class="mini" id="dlf" type="search" placeholder="Filter cities"></div></div><ul class="dlgrid" id="dlg">{dl}</ul></div></div>
<script>const f=document.getElementById('dlf');f.addEventListener('input',()=>{{const q=f.value.trim().toLowerCase();document.querySelectorAll('#dlg li').forEach(li=>li.hidden=q&&!li.dataset.name.includes(q))}});</script>"""
os.makedirs(f"{DST}/method", exist_ok=True)
open(f"{DST}/method/index.html", "w").write(page("Method · Densable", "How Densable turns SB 79 into homes per lot.", method, "method", light=True, depth=1))

# ---------- where each city stands ----------
# Hand-kept from city pages, state (HCD) letters and court filings. Update when news changes; AS_OF is shown on the page.
STATUS_AS_OF = "December 19, 2026"
STATUS_KIND = {  # key: (label, css class on the status bar scale, short meaning)
    "delay-ok": ("Delayed, state approved", "s3", "The city's local rules hold off SB 79 on some or all sites, and the state housing department has said they comply."),
    "phased": ("Phased, state review pending", "s1", "The city adopted rules that hold off SB 79 on many sites; the state has not yet ruled on them."),
    "not-compliant": ("State found not compliant", "s4", "The state housing department wrote that the city's SB 79 rules break the law. The city must fix them or face enforcement."),
    "in-court": ("In court", "s2", "Housing groups have sued over how the city or its region applies SB 79."),
}
STATUS = [  # (slug or None, place, kind, what happened, [(source label, url)])
    ("san-francisco", "San Francisco", "delay-ok", "Alternative Plan adopted May 2026 and certified by the state. Default SB 79 standards wait until January 2032; Bayshore, Bayview and SoMa industrial areas are excluded for good. YIMBY Law and two other groups sued in July 2026; a hearing is expected in June 2027.",
     [("CP&DR, Nov 2026", "https://www.cp-dr.com/post/cities-tussle-with-hcd-over-sb-79-implementation")]),
    ("santa-monica", "Santa Monica", "delay-ok", "An exclusion ordinance (July 2026) and an upzoning of 89 single-family lots near Expo/Bundy (September 2026) delay SB 79 until about 2030 in all seven station areas. The state confirmed both, on November 4 and December 16, 2026.",
     [("City of Santa Monica", "https://www.santamonica.gov/sb79-transit-oriented-development")]),
    ("los-angeles", "Los Angeles", "phased", "A phased implementation ordinance (June 2026) pauses SB 79 on most eligible sites until about 2030, paired with a low-rise ordinance. The state's review is pending.",
     [("LA City Planning fact sheet", "https://planning.lacity.gov/odocument/70d6b5d9-3b32-4f47-a6c3-7d119e643922/SB_79_Fact_Sheet.pdf")]),
    ("beverly-hills", "Beverly Hills", "not-compliant", "The city's alternative plan was found not compliant in state letters of May 8 and September 3, 2026, over its capacity count and a ban on density bonuses. The council began repealing it on October 20, 2026.",
     [("CP&DR, Nov 2026", "https://www.cp-dr.com/post/cities-tussle-with-hcd-over-sb-79-implementation"), ("HCD letters", "https://www.hcd.ca.gov/hau/enforcement-letters")]),
    ("pasadena", "Pasadena", "not-compliant", "The state's September 25, 2026 letter rejected the city's exclusion of some non-residential zones, including an open-space zone by Sierra Madre Villa station that allows some commercial uses.",
     [("CP&DR, Nov 2026", "https://www.cp-dr.com/post/cities-tussle-with-hcd-over-sb-79-implementation"), ("HCD letters", "https://www.hcd.ca.gov/hau/enforcement-letters")]),
    ("oceanside", "Oceanside", "not-compliant", "The state's October 15, 2026 letter questioned the city's exclusion of the Oceanside Transit Center as a low-resource area, along with its counts of existing homes and its park and institutional zones. Housing groups have also sued over how the station's walking area was drawn.",
     [("CP&DR, Nov 2026", "https://www.cp-dr.com/post/cities-tussle-with-hcd-over-sb-79-implementation"), ("HCD letters", "https://www.hcd.ca.gov/hau/enforcement-letters")]),
    ("san-diego", "San Diego", "in-court", "Rules adopted in 2026 exempt some areas near transit. Housing groups sued in August 2026, arguing the city misreads the law.",
     [("CP&DR: the SB 79 litigation wars", "https://www.cp-dr.com/post/the-sb-79-litigation-wars-have-begun")]),
    (None, "SANDAG stop map (San Diego County)", "in-court", "Housing groups sued SANDAG in September 2026 over how it counted trains at the Oceanside and Solana Beach stations. Densable uses SANDAG's draft map, so San Diego County stations may change.",
     [("CP&DR: the SB 79 litigation wars", "https://www.cp-dr.com/post/the-sb-79-litigation-wars-have-begun")]),
]
_cby = {c["slug"]: c for c in CITIES}
_known = {sl for sl, *_ in STATUS if sl}
_rows = []
for sl, nm, k, what, srcs in STATUS:
    lab, cls, _ = STATUS_KIND[k]; c = _cby.get(sl)
    name = f'<a href="../cities/{sl}/">{E(nm)}</a>' if c else E(nm)
    room = f'<span class="mono">{fmt(c["sb79_homes"])}</span> homes of room' if c else ""
    src = " · ".join(f'<a href="{E(u)}">{E(t)}</a>' for t, u in srcs)
    _rows.append(f'<li class="stat-row"><div class="stat-h"><span class="pill {cls}">{E(lab)}</span><h3>{name}</h3>{room}</div><p>{E(what)}</p><p class="src">Sources: {src}</p></li>')
_kinds = "".join(f'<li><span class="pill {cls}">{E(lab)}</span> {E(m)}</li>' for lab, cls, m in STATUS_KIND.values())
_rest = sorted((c for c in CITIES if c["slug"] not in _known), key=lambda c: -c["sb79_homes"])
_rest_room = sum(c["sb79_homes"] for c in _rest)
_rest_html = "".join(f'<li data-name="{E(c["name"].lower())}"><a href="../cities/{c["slug"]}/">{E(c["name"])}</a> <span class="src">{fmt(c["sb79_homes"])}</span></li>' for c in _rest)
_perm = ""
if PERMITS:
    _pr = "".join(f'<li><a href="../cities/{META["cities"][ci][0]}/">{E(META["cities"][ci][1])}</a> <span class="src">{fmt(len(ps))} permits, about {fmt(sum(p["units"] or 0 for p in ps))} homes{", " + str(sum(1 for p in ps if p.get("sb79"))) + " cite SB 79" if any(p.get("sb79") for p in ps) else ""}</span></li>' for ci, ps in sorted(PERMITS.items(), key=lambda kv: -sum(p["units"] or 0 for p in kv[1])))
    _perm = f"""<div class="card pad top"><h2 class="h3">Is anyone building?</h2><p class="src">New-housing building permits filed or issued within half a mile of a station since {datetime.date.fromisoformat(PERMIT_SINCE).strftime("%B %-d, %Y")}, from city open data (Los Angeles and San Francisco so far). Few cite SB 79 by name: most projects use density bonuses or local incentives, and SB 79 is delayed in both cities.</p><ul class="dlgrid">{_pr}</ul><p class="src"><a href="../data/permits-near-stations.csv" download>All permits near stations (CSV)</a></p></div>"""
status = f"""<div class="wrap"><div class="phead"><div><span class="chap-k">Status</span><h1 class="h2">Where each city stands</h1><p class="lead">SB 79 took effect on July 1, 2026, but cities can delay it on some sites, swap in their own plan, or be challenged in court. This page tracks the cities that have, as of {STATUS_AS_OF}.</p></div>
<div class="card check"><span class="label">What cities can do</span><ul class="dash"><li><b>Exclude sites for a while</b>, until about a year after their next housing plan (about 2030), where zoning already allows half of SB 79, or for historic, fire or sea-level-rise areas</li><li><b>Adopt an alternative plan</b> that moves density around, as long as every lot keeps 50% to 200% of SB 79</li><li>The state housing department reviews both</li></ul></div></div>
<ul class="stat-kinds">{_kinds}</ul>
<ol class="stat-list">{''.join(_rows)}</ol>
{_perm}<div class="card pad top"><h2 class="h3">No local action on record here</h2><p class="src">For the other {len(_rest)} areas Densable covers, with room for {fmt(_rest_room)} homes, we have found no SB 79 delay, alternative plan, state finding or lawsuit. SB 79's standards apply as written there. If that's wrong, write to <a href="mailto:contactunvault@gmail.com">contactunvault@gmail.com</a>.</p>
<ul class="dlgrid">{_rest_html}</ul></div></div>"""
os.makedirs(f"{DST}/status", exist_ok=True)
open(f"{DST}/status/index.html", "w").write(page("Where each city stands · Densable", "Which California cities have delayed, replaced or been challenged on SB 79, with sources.", status, "status", light=True, depth=1,
     head=OG("img/og/home.png") if os.path.exists(f"{DST}/img/og/home.png") else ""))
open(f"{DST}/404.html", "w").write(page("Not found · Densable", "Page not found.", f'<div class="dark"><div class="wrap"><div class="hero2"><h1 class="h-hero">Page not found</h1><p class="lead">Try searching for an address or a city instead.</p>{SEARCH_BOX("q-404", "Search an address, station or city")}</div></div></div><script type="module">import {{initSearch}} from "/search.js";document.querySelectorAll("[data-search]").forEach(el=>initSearch(el,{{base:"/"}}));</script>'))
print("built", DST, len(CITIES), "cities", TOT)
