"""Build the Densable static site.

python web/build.py OUT SITE [REGION]
  OUT     Beverly Hills run (bh_summary.json, bh_parcels.csv/geojson, stops.json)
  SITE    output folder
  REGION  region run (index.json, stops.geojson, rings.geojson, <slug>/...), default OUT/region

Writes pages, per-city data for the browser, a sharded address index for search,
and (when tippecanoe is installed) vector map tiles of every lot under SITE/tiles/.
"""
import collections, csv, gzip, html, json, math, os, re, shutil, subprocess, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else "out"
DST = sys.argv[2] if len(sys.argv) > 2 else "site"
RDIR = sys.argv[3] if len(sys.argv) > 3 else os.path.join(SRC, "region")
HERE = os.path.dirname(os.path.abspath(__file__))
E = html.escape
fmt = lambda n: f"{round(n):,}"
os.makedirs(f"{DST}/data", exist_ok=True)
TILE_IN = os.path.join(DST, "..", "_tiles_in.ndjson")
tile_fh = open(TILE_IN, "w")

# ---------- SB 79 rules (mirrors upzone/sb79.py) ----------
STD = {(1, 0): (75, 120, 3.5), (1, 1): (65, 100, 3.0), (2, 0): (65, 100, 3.0), (2, 1): (55, 80, 2.5)}
def standard(t, di, half):
    if di <= 1320: b = 0
    elif di <= 2640 and half: b = 1
    else: return None
    h, d, f = STD[(t, b)]
    return (h + 20, d + 40, f + 1.0) if di <= 200 else (h, d, f)
def homes(a, dn, fr, home=800):
    n = min(a / 43560 * dn, a * fr * .85 / home)
    return n if n >= 5 else 0

MODES = {"HR": "subway", "LR": "light rail", "CR": "commuter rail", "BRT": "bus rapid transit", "FT_BUS_LN": "bus lanes"}
MILES = 1 / 5280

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

CITIES = []            # dicts used by every page
SEARCH = collections.defaultdict(list)
STATIONS = []

def write_city(slug, name, pop, half, rows, stops_named, extra=None):
    """rows: list of dicts with id, ad, use, a, ex, yb, lv, iv, t, di, stop, el, lon, lat, geom (GeoJSON), optional ld, z."""
    for r in rows:
        st = standard(r["t"], r["di"], half) or standard(r["t"], min(r["di"], 1320), half)
        r["h"], r["dn"], r["fr"] = st
        r["s"] = homes(r["a"], r["dn"], r["fr"])
        r["lk"] = 1 if (r["yb"] or 0) < 2000 and r["iv"] < r["lv"] and r["ex"] <= 2 else 0
    rows.sort(key=lambda r: -r["s"])
    zone = [r for r in rows if r["el"]]
    tot = lambda rs: dict(lots=len(rs), acres=round(sum(r["a"] for r in rs) / 43560, 1),
                          sb79_homes=round(sum(r["s"] for r in rs)), existing=sum(r["ex"] for r in rs))
    def grp(k):
        d = collections.defaultdict(list)
        for r in zone: d[r[k]].append(r)
        return sorted(d.items(), key=lambda kv: -sum(r["s"] for r in kv[1]))
    stops = list(dict.fromkeys(r["stop"] for r in rows)); uses = list(dict.fromkeys(r["use"] for r in rows))
    zones = list(dict.fromkeys(r.get("z") or "" for r in rows))
    has_local = any(r.get("ld") is not None for r in rows)
    lons = [r["lon"] for r in zone]; lats = [r["lat"] for r in zone]
    bounds = [min(lons), min(lats), max(lons), max(lats)]
    # station positions: mean of their lots, or the stop point
    st_pos = {}
    for nm in stops:
        p = stops_named.get(nm)
        if p: st_pos[nm] = p
        else:
            rs = [r for r in rows if r["stop"] == nm]
            st_pos[nm] = (sum(r["lon"] for r in rs) / len(rs), sum(r["lat"] for r in rs) / len(rs))
    by_station = [{"station": k, **tot(v), "tier": v[0]["t"], "lon": round(st_pos[k][0], 5), "lat": round(st_pos[k][1], 5)} for k, v in grp("stop")]
    by_use = [{"use": k, **tot(v)} for k, v in grp("use")]
    summary = dict(slug=slug, name=name, population=pop, half_mile=half, totals=tot(zone),
                   excluded=tot([r for r in rows if not r["el"]]), by_station=by_station, by_use=by_use, bounds=bounds,
                   has_local=has_local, tiers=sorted({r["t"] for r in zone}))
    if has_local:
        lz = [r for r in zone if r.get("ld") is not None]
        summary["local"] = dict(lots=len(lz), local_homes=round(sum(r["a"] / 43560 * r["ld"] for r in lz)),
                                sb79_same=round(sum(r["s"] for r in lz)),
                                half_pass=sum(1 for r in lz if r["ld"] >= .5 * r["dn"]))
        summary["by_zone"] = [{"zone": k, **tot(v), "local_homes": round(sum(r["a"] / 43560 * r["ld"] for r in v if r.get("ld") is not None))} for k, v in grp("z")]
    if extra: summary.update(extra)
    od = f"{DST}/data/{slug}"; os.makedirs(od, exist_ok=True)
    cols = dict(id=[r["id"] for r in rows], lon=[round(r["lon"], 5) for r in rows], lat=[round(r["lat"], 5) for r in rows],
                a=[r["a"] for r in rows], ex=[r["ex"] for r in rows], yb=[r["yb"] or 0 for r in rows],
                lv=[round(r["lv"] / 1000) for r in rows], iv=[round(r["iv"] / 1000) for r in rows], t=[r["t"] for r in rows],
                di=[r["di"] for r in rows], st=[stops.index(r["stop"]) for r in rows], u=[uses.index(r["use"]) for r in rows],
                el=[r["el"] for r in rows])
    if has_local:
        cols["ld"] = [-1 if r.get("ld") is None else r["ld"] for r in rows]
        cols["z"] = [zones.index(r.get("z") or "") for r in rows]
    json.dump(dict(stops=stops, uses=uses, zones=zones, cols=cols), open(f"{od}/lots.json", "w"), separators=(",", ":"))
    json.dump([re.sub(r"\s+", " ", r["ad"] or "").strip().title() for r in rows], open(f"{od}/addr.json", "w"), separators=(",", ":"))
    json.dump(summary, open(f"{od}/summary.json", "w"), separators=(",", ":"))
    with open(f"{od}/lots.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        head = ["assessor_id", "address", "land_use", "lot_sq_ft", "homes_today", "year_built", "land_value", "building_value", "tier",
                "station", "feet_to_station", "sb79_height_ft", "sb79_homes_per_acre", "sb79_far", "sb79_homes_800sf", "counted"]
        if has_local: head += ["city_zone", "city_homes_per_acre", "city_homes"]
        w.writerow(head)
        for r in rows:
            row = [r["id"], r["ad"], r["use"], r["a"], r["ex"], r["yb"] or "", r["lv"], r["iv"], r["t"], r["stop"], r["di"], r["h"], r["dn"], r["fr"],
                   round(r["s"], 1), "yes" if r["el"] else "no (public or institutional)"]
            if has_local:
                row += [r.get("z") or "", "" if r.get("ld") is None else r["ld"], "" if r.get("ld") is None else round(r["a"] / 43560 * r["ld"], 1)]
            w.writerow(row)
    ci = len(CITIES)
    for r in rows:
        if r["ad"]:
            a = norm_addr(r["ad"]); SEARCH[shard_key(a)].append([a, ci, r["id"]])
        p = {"id": r["id"], "c": slug, "a": r["a"], "ex": r["ex"], "yb": r["yb"] or 0, "t": r["t"], "di": r["di"], "h": r["h"], "dn": r["dn"],
             "fr": r["fr"], "el": r["el"], "u": r["use"], "lk": r["lk"]}
        if has_local: p["ld"] = -1 if r.get("ld") is None else r["ld"]
        tile_fh.write(json.dumps({"type": "Feature", "geometry": r["geom"], "properties": p}, separators=(",", ":")) + "\n")
    for s in by_station:
        STATIONS.append([s["station"], ci, s["lon"], s["lat"]])
    CITIES.append(dict(slug=slug, name=name, population=pop, half=half, stations=len(by_station), local=has_local, **summary["totals"]))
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
SUMS = {"beverly-hills": BH}
NOTES = {
    "los-angeles": "Los Angeles adopted a phased implementation ordinance in June 2026 that pauses SB 79 on most eligible sites until about 2030. The state housing department's review is pending, so these numbers show the law's minimum as written.",
}
stop_pts = {}
if os.path.exists(f"{RDIR}/index.json"):
    for f in json.load(open(f"{RDIR}/stops.geojson"))["features"]:
        stop_pts.setdefault(f["properties"]["name"], f["geometry"]["coordinates"])
    for c in json.load(open(f"{RDIR}/index.json"))["cities"]:
        d = f"{RDIR}/{c['slug']}"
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
        sm = json.load(open(f"{d}/summary.json"))
        SUMS[c["slug"]] = write_city(c["slug"], sm["name"], sm["population"], sm["half_mile"], rows, stop_pts,
                                     extra=dict(note=NOTES.get(c["slug"], "")))
tile_fh.close()
for fn in ("rings.geojson", "stops.geojson"):
    if os.path.exists(f"{RDIR}/{fn}"): shutil.copy(f"{RDIR}/{fn}", f"{DST}/data/{fn}")
    else: json.dump({"type": "FeatureCollection", "features": []}, open(f"{DST}/data/{fn}", "w"))

# search index
os.makedirs(f"{DST}/search", exist_ok=True)
for k, v in SEARCH.items():
    json.dump(sorted(v), open(f"{DST}/search/{k}.json", "w"), separators=(",", ":"))
json.dump(dict(cities=[[c["slug"], c["name"]] for c in CITIES], stations=STATIONS), open(f"{DST}/search/index.json", "w"), separators=(",", ":"))

# static assets
for fn in ("style.css", "app.js", "home.js", "search.js"):
    shutil.copy(f"{HERE}/{fn}", f"{DST}/{fn}")
shutil.copytree(f"{HERE}/vendor", f"{DST}/vendor", dirs_exist_ok=True)

open(f"{DST}/_headers", "w").write("/tiles/*\n  Cache-Control: public, max-age=86400\n  Content-Type: application/x-protobuf\n/data/*\n  Cache-Control: public, max-age=3600\n/search/*\n  Cache-Control: public, max-age=3600\n/vendor/*\n  Cache-Control: public, max-age=604800\n")
# map tiles
if shutil.which("tippecanoe"):
    shutil.rmtree(f"{DST}/tiles", ignore_errors=True)
    subprocess.run(["tippecanoe", "-q", "-e", f"{DST}/tiles", "-l", "lots", "-Z", "12", "-z", "15", "--no-tile-compression",
                    "--drop-densest-as-needed", "--extend-zooms-if-still-dropping", "--detect-shared-borders",
                    "--simplification=4", "-P", TILE_IN], check=True)
    os.remove(f"{DST}/tiles/metadata.json") if os.path.exists(f"{DST}/tiles/metadata.json") else None
    print("tiles", sum(len(f) for _, _, f in os.walk(f"{DST}/tiles")), "files")
else:
    print("tippecanoe not installed: no tiles")
os.remove(TILE_IN)

# ---------- page shell ----------
CITIES.sort(key=lambda c: -c["sb79_homes"])
TOT = dict(sb=sum(c["sb79_homes"] for c in CITIES), ex=sum(c["existing"] for c in CITIES), lots=sum(c["lots"] for c in CITIES),
           n=len(CITIES), st=sum(c["stations"] for c in CITIES))
FAV = "data:image/svg+xml," + "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 20'%3E%3Crect width='20' height='20' rx='5' fill='%23C3C9D0'/%3E%3Cpath d='M0 0h20L0 20z' fill='%233259E8'/%3E%3C/svg%3E"
def page(title, desc, body, nav_on="", light=False, depth=0, head=""):
    up = "../" * depth
    links = "".join(f'<a href="{up}{href}" class="keep{" on" if nav_on == key else ""}"{" aria-current=page" if nav_on == key else ""}>{label}</a>'
                    for key, href, label in [("cities", "cities/", "Cities"), ("method", "method/", "Method")])
    top = "".join(f'<a href="{up}cities/{c["slug"]}/">{E(c["name"])}</a>' for c in CITIES[:4])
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
<footer><div class="wrap"><div class="fcols"><div><a class="brand" href="{up or './'}"><span class="mark" aria-hidden="true"></span>Densable</a><p class="fnote" style="margin-top:14px">What California's transit housing law really allows, lot by lot.</p></div>
<div><h2 class="fh">Cities</h2><a href="{up}cities/">All {len(CITIES)} cities</a>{top}</div>
<div><h2 class="fh">Method</h2><a href="{up}method/">How it works</a><a href="{up}method/#sources">Data sources</a><a href="{up}method/#limits">Limits</a><a href="{up}method/#reuse">Use the data</a></div>
<div><h2 class="fh">Law</h2><a href="https://leginfo.legislature.ca.gov/faces/billNavClient.xhtml?bill_id=202520260SB79">SB 79 text</a><a href="https://scag.ca.gov/sb79">SCAG stop map</a><a href="https://www.hcd.ca.gov/planning-and-research/sb79-tod">State guidance</a></div></div>
<p class="fnote">Sources: SCAG SB 79 transit-oriented development map, Los Angeles County Assessor parcels, 2020 Census, City of Beverly Hills zoning and Housing Element, and letters from the California Department of Housing and Community Development. Map data © OpenStreetMap contributors, tiles by OpenFreeMap. Not legal advice.</p></div></footer></body></html>"""

SEARCH_BOX = lambda sid, ph, extra="": f"""<div class="search" data-search role="search"{extra}><form class="box" autocomplete="off"><svg class="ico" viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 13l5 5" stroke="currentColor" stroke-width="2"/></svg>
<label class="sr" for="{sid}">Search an address, station or city</label><input id="{sid}" type="search" placeholder="{E(ph)}" role="combobox" aria-expanded="false" aria-controls="{sid}-list" aria-autocomplete="list"><button class="go" type="submit">Search</button></form>
<ul class="results" id="{sid}-list" role="listbox" hidden></ul><p class="sr" aria-live="polite" data-live></p></div>"""

# ---------- home ----------
bh = BH; bl = bh["local"]
pct_local = bl["local_homes"] / bl["sb79_same"] * 100 if bl["sb79_same"] else 0
top_city = CITIES[0]
eg = [c for c in CITIES if c["slug"] != "beverly-hills"][:2]
home_data = json.dumps(dict(cities=[dict(slug=c["slug"], name=c["name"], sb=c["sb79_homes"], ex=c["existing"], acres=c["acres"], lots=c["lots"]) for c in CITIES]))
home = f"""<div class="dark"><div class="wrap"><div class="hero2"><span class="pill">SB 79 · in force since July 1, 2026</span>
<h1 class="h-hero">What can be built near your station?</h1>
<p class="lead">California's SB 79 lets taller, denser housing go up near busy transit. Densable shows what it allows on every lot near a station in Los Angeles County, how that compares with today, and whether cities are following the law.</p>
{SEARCH_BOX("q-home", "Try an address, like 5900 Wilshire Blvd, or a station")}
<div class="tries" aria-label="Examples"><span>Try</span><button type="button" data-try="Wilshire / La Cienega">Wilshire / La Cienega</button><button type="button" data-try="{E(eg[0]['name'])}">{E(eg[0]['name'])}</button><button type="button" data-try="Beverly Hills">Beverly Hills</button></div>
<div class="stats"><div><b data-count="{TOT['sb']}">{fmt(TOT['sb'])}</b><span>homes SB 79 requires cities to allow</span></div><div><b data-count="{TOT['ex']}">{fmt(TOT['ex'])}</b><span>homes on those lots today</span></div><div><b data-count="{TOT['lots']}">{fmt(TOT['lots'])}</b><span>lots near qualifying stations</span></div><div><b data-count="{TOT['n']}">{TOT['n']}</b><span>cities in Los Angeles County</span></div></div>
</div></div></div>

<section class="chapter" id="law"><div class="wrap split reveal">
<div class="txt"><span class="chap-k">1 · The rule</span><h2 class="h2">Closer to the station, taller and denser</h2><p>SB 79 sets a floor, not a ceiling. Within a quarter mile of a busy station, cities must allow buildings of at least 65 to 75 feet. Bigger cities get a second ring out to half a mile. Right next to an entrance, there's a bonus.</p><p>Move the lot and switch the station type to see the minimums change.</p></div>
<div class="panel" id="ringdemo"><div class="ctrl-row"><div class="seg" role="group" aria-label="Station type"><button type="button" aria-pressed="true" data-tier="1">Subway or busy rail</button><button type="button" aria-pressed="false" data-tier="2">Light rail or rapid bus</button></div>
<div class="seg" role="group" aria-label="City size"><button type="button" aria-pressed="true" data-big="1">City of 35,000+</button><button type="button" aria-pressed="false" data-big="0">Smaller city</button></div></div>
<div class="ringfig"><svg viewBox="0 0 400 230" aria-hidden="true" id="ringsvg"></svg><svg viewBox="0 0 200 230" aria-hidden="true" id="bldsvg"></svg></div>
<div class="ctl" style="margin-top:12px"><label for="r-dist">Distance from the station entrance <output id="o-dist" for="r-dist">600 ft</output></label><input id="r-dist" type="range" min="0" max="3200" step="20" value="600"></div>
<div class="readout"><div><b id="o-h">75 ft</b><span>minimum height</span></div><div><b id="o-d">120</b><span>homes per acre</span></div><div><b id="o-f">3.5</b><span>floor area ratio</span></div></div>
<p class="say" id="o-say" aria-live="polite"></p></div></div></section>

<section class="chapter band" id="lot"><div class="wrap split reveal">
<div class="panel calc" id="calc"><div class="ctl"><label for="c-lot">Lot size <output id="o-lot" for="c-lot">7,500 sq ft</output></label><input id="c-lot" type="range" min="2500" max="40000" step="500" value="7500"></div>
<div class="ctl"><label for="c-home">Average home size <output id="o-home" for="c-home">800 sq ft</output></label><input id="c-home" type="range" min="500" max="1750" step="50" value="800"></div>
<div class="seg" role="group" aria-label="Ring" style="margin-bottom:16px"><button type="button" aria-pressed="true" data-ring="0">Quarter mile, subway</button><button type="button" aria-pressed="false" data-ring="1">Half mile, light rail</button></div>
<div class="bar" id="b-d"><span>By homes per acre</span><i></i><b></b></div><div class="bar" id="b-f"><span>By floor area</span><i></i><b></b></div><div class="bar" id="b-r"><span>One-house zoning</span><i class="g"></i><b>1</b></div>
<p class="say" id="c-say" aria-live="polite"></p></div>
<div class="txt"><span class="chap-k">2 · From rules to homes</span><h2 class="h2">How many homes fit on one lot</h2><p>Two limits apply: homes per acre, and total floor space as a multiple of the lot. Densable counts the smaller of the two, so a lot is never credited with more homes than both rules allow.</p><p>Bigger homes mean fewer fit. SB 79 projects need at least five homes, so very small lots count only if combined with a neighbour.</p></div></div></section>

<section class="chapter" id="gap"><div class="wrap"><div class="reveal" style="max-width:860px"><span class="chap-k">3 · The gap</span><h2 class="h2">Some cities are pushing back. Densable checks the numbers.</h2><p class="lead" style="margin-top:14px">A city can delay SB 79 on lots where its own zoning already allows at least half the law's density. Beverly Hills tried an alternative plan. The state said no.</p></div>
<div class="gap reveal"><div class="gapc"><span class="label">SB 79 requires</span><div class="big blue">{fmt(bl['sb79_same'])}</div><p>homes on the {bl['lots']} Beverly Hills lots with a city zone on record</p></div>
<div class="gapc"><span class="label">City zoning allows</span><div class="big">{fmt(bl['local_homes'])}</div><p>about {pct_local:.0f}% of the law's minimum on the same lots</p></div>
<div class="gapc"><span class="label">Half-density test</span><div class="big">{bl['half_pass']} <small style="font-size:20px;color:var(--mute-d)">of {bl['lots']}</small></div><p>lots already allow half of SB 79's density. The rest can't be paused that way.</p></div></div>
<div class="tl reveal" aria-label="Beverly Hills timeline"><div class="t"><span class="mono">Oct 10, 2025</span><b>SB 79 signed</b>Statewide transit upzoning</div><div class="t"><span class="mono">May 8, 2026</span><b>State flags plan</b>Capacity and rent-stabilized sites</div><div class="t"><span class="mono">Jul 1, 2026</span><b>SB 79 in force</b>Minimums apply</div><div class="t"><span class="mono">Sep 3, 2026</span><b>Not compliant</b>Existing homes not subtracted</div><div class="t on"><span class="mono">Oct 20, 2026</span><b>Repeal began</b>Council moved to withdraw its plan</div></div>
<div style="margin-top:32px" class="reveal"><a class="btn blue" href="cities/beverly-hills/">Explore Beverly Hills lot by lot</a></div></div></section>

<section class="chapter band" id="region"><div class="wrap"><div class="split reveal" style="align-items:start">
<div class="txt"><span class="chap-k">4 · Across the region</span><h2 class="h2">{TOT['n']} cities, one set of rules</h2><p>Every city uses the same official station map and county parcel records, so the numbers line up. Rank them by total homes, by growth over today, or by homes per acre of land near transit.</p><p><a class="btn out" href="cities/" style="margin-top:10px">Open all cities</a></p></div>
<div class="panel"><div class="seg" role="group" aria-label="Rank cities by" id="rankby"><button type="button" aria-pressed="true" data-k="sb">Homes required</button><button type="button" aria-pressed="false" data-k="x">Times today</button><button type="button" aria-pressed="false" data-k="pa">Per acre</button></div>
<div class="rank" id="rank" aria-live="polite"></div><button class="more" type="button" id="rankmore" aria-expanded="false">Show all cities</button></div></div></div></section>

<section class="chapter" id="use"><div class="wrap"><div class="reveal" style="max-width:860px"><span class="chap-k">5 · For reporters and advocates</span><h2 class="h2">Built to be checked, cited and shared</h2><p class="lead" style="margin-top:14px">Every number traces back to a public record and a rule you can read.</p></div>
<div class="tools reveal"><div class="tool"><h3>Share a lot</h3><p>Every lot has its own link. Send it, and the map opens on that lot with a plain-language explanation.</p><a class="act linkbtn" href="cities/{top_city['slug']}/">Find a lot</a></div>
<div class="tool"><h3>Cite a number</h3><p class="cite" id="cite">Densable analysis of SB 79, Dec. 2026: Los Angeles County cities must allow at least {fmt(TOT['sb'])} homes on {fmt(TOT['lots'])} lots near qualifying stations, versus {fmt(TOT['ex'])} there today.</p><div class="act"><button class="copy" type="button" data-copy="#cite">Copy citation</button></div></div>
<div class="tool"><h3>Download the data</h3><p>Every lot in every city as a spreadsheet, with the rule that applies and why.</p><a class="act linkbtn" href="method/#reuse">Get the files</a></div>
<div class="tool"><h3>Check the method</h3><p>Sources, formulas, a check against Beverly Hills' own count, and what Densable doesn't do yet.</p><a class="act linkbtn" href="method/">Read the method</a></div></div></div></section>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script id="homedata" type="application/json">{home_data}</script><script type="module" src="home.js"></script>"""
open(f"{DST}/index.html", "w").write(page("Densable · What SB 79 allows near transit, lot by lot",
     "See what California's SB 79 allows on every lot near a station in Los Angeles County, compared with today and with city zoning.", home))

# ---------- cities index ----------
mx = max(c["sb79_homes"] for c in CITIES)
crow = "".join(f'''<tr data-name="{E(c['name'].lower())}"><td><a href="{c['slug']}/">{E(c['name'])}</a>{' <span class="stat on">zoning compared</span>' if c['local'] else ''}<span class="bar" style="width:{c['sb79_homes'] / mx * 100:.1f}%" aria-hidden="true"></span></td>
<td data-v="{c['sb79_homes']}">{fmt(c['sb79_homes'])}</td><td data-v="{c['existing']}">{fmt(c['existing'])}</td><td data-v="{c['sb79_homes'] / c['existing'] if c['existing'] >= 100 else -1:.2f}" class="hide-s">{f"{c['sb79_homes'] / c['existing']:.1f}×" if c['existing'] >= 100 else "—"}</td>
<td data-v="{c['lots']}" class="hide-s">{fmt(c['lots'])}</td><td data-v="{c['stations']}" class="hide-s">{c['stations']}</td><td data-v="{c['population']}" class="hide-s">{fmt(c['population'])}</td></tr>''' for c in CITIES)
cities_idx = f"""<div class="dark"><div class="wrap"><div class="hero2" style="padding-bottom:72px"><span class="pill">Cities · Los Angeles County</span><h1 class="h-hero">{fmt(TOT['sb'])} homes near transit, across {TOT['n']} cities</h1><p class="lead">The minimum SB 79 requires these cities to allow on lots near qualifying stations. About {fmt(TOT['ex'])} homes stand on those lots today.</p>
{SEARCH_BOX("q-cities", "Search an address, station or city")}</div></div></div>
<section><div class="wrap"><div class="filter"><label for="cf" class="sr">Filter cities</label><input id="cf" type="search" placeholder="Filter cities"><span class="src" id="cf-n" aria-live="polite">{TOT['n']} cities</span></div>
<div class="card" style="overflow-x:auto;padding:4px 18px"><table class="ctable" id="ctable"><caption class="sr">Cities ranked by homes SB 79 requires. Select a column header to sort.</caption><thead><tr>
<th scope="col"><button type="button" data-k="0">City</button></th><th scope="col" aria-sort="descending"><button type="button" data-k="1">SB 79 homes</button></th><th scope="col"><button type="button" data-k="2">Today</button></th><th scope="col" class="hide-s"><button type="button" data-k="3">Times today</button></th><th scope="col" class="hide-s"><button type="button" data-k="4">Lots</button></th><th scope="col" class="hide-s"><button type="button" data-k="5">Stations</button></th><th scope="col" class="hide-s"><button type="button" data-k="6">Population</button></th></tr></thead><tbody>{crow}</tbody></table></div>
<p class="src" style="margin-top:18px">Cities with 35,000 people or more get SB 79's half-mile ring; smaller cities get the quarter-mile ring only. Population: 2020 Census. Lots used for government, parks and institutions are not counted. Unincorporated county areas are not covered yet. “Times today” is left blank where fewer than 100 homes stand today.</p></div></section>
<script type="module">import {{initSearch}} from '../search.js';document.querySelectorAll('[data-search]').forEach(el=>initSearch(el));
const tb=document.querySelector('#ctable tbody'),ths=[...document.querySelectorAll('#ctable th')];let sk=1,sd=-1;
ths.forEach((th,i)=>th.querySelector('button').addEventListener('click',()=>{{sd=sk===i?-sd:(i===0?1:-1);sk=i;ths.forEach(t=>t.removeAttribute('aria-sort'));th.setAttribute('aria-sort',sd>0?'ascending':'descending');
[...tb.rows].sort((a,b)=>{{const x=a.cells[i],y=b.cells[i];return i===0?sd*x.textContent.localeCompare(y.textContent):sd*(+x.dataset.v-+y.dataset.v)}}).forEach(r=>tb.appendChild(r))}}));
const cf=document.getElementById('cf');cf.addEventListener('input',()=>{{const q=cf.value.trim().toLowerCase();let n=0;[...tb.rows].forEach(r=>{{const s=!q||r.dataset.name.includes(q);r.hidden=!s;n+=s}});document.getElementById('cf-n').textContent=n+' cities'}});</script>"""
os.makedirs(f"{DST}/cities", exist_ok=True)
open(f"{DST}/cities/index.html", "w").write(page("Cities · Densable", "SB 79 housing capacity near transit across Los Angeles County cities.", cities_idx, "cities", depth=1))

# ---------- city pages ----------
for c in CITIES:
    slug = c["slug"]; sm = SUMS[slug]; ct = sm["totals"]; nm = sm["name"]; local = sm["has_local"]
    ring = "Half-mile and quarter-mile rings" if sm["half_mile"] else "Quarter-mile ring only (under 35,000 people)"
    tiers = " and ".join(f"Tier {t}" for t in sm["tiers"])
    smx = max([s["sb79_homes"] for s in sm["by_station"]] + [1])
    st_rows = "".join(f'<div class="zr"><span class="z">{E(s["station"])}</span><div class="bars" aria-hidden="true"><i style="width:{s["sb79_homes"] / smx * 100:.1f}%;background:var(--blue)"></i><i style="width:{s["existing"] / smx * 100:.1f}%;background:var(--g1)"></i></div><span class="n">{fmt(s["sb79_homes"])}<em>{fmt(s["existing"])}</em></span></div>' for s in sm["by_station"][:15])
    umx = max([u["sb79_homes"] for u in sm["by_use"]] + [1])
    use_rows = "".join(f'<div class="zr"><span class="z">{E(u["use"])}</span><div class="bars" aria-hidden="true"><i style="width:{u["sb79_homes"] / umx * 100:.1f}%;background:var(--blue)"></i><i style="width:{u["existing"] / umx * 100:.1f}%;background:var(--g1)"></i></div><span class="n">{fmt(u["sb79_homes"])}<em>{fmt(u["existing"])}</em></span></div>' for u in sm["by_use"])
    more_st = f'<p class="src">Showing the top 15 of {len(sm["by_station"])} stations. The full list is in the download.</p>' if len(sm["by_station"]) > 15 else ""
    if local:
        lc = sm["local"]
        m4 = f'<div class="card met"><div class="l">City zoning allows</div><div class="v">{fmt(lc["local_homes"])}</div><div class="d">{lc["local_homes"] / lc["sb79_same"] * 100:.0f}% of SB 79 on the same {lc["lots"]} lots</div></div>'
        zmx = max([z["sb79_homes"] for z in sm["by_zone"]] + [1])
        zone_rows = "".join(f'<div class="zr"><span class="z">{E(z["zone"] or "No zone")}</span><div class="bars" aria-hidden="true"><i style="width:{z["sb79_homes"] / zmx * 100:.1f}%;background:var(--blue)"></i><i style="width:{z["local_homes"] / zmx * 100:.1f}%;background:var(--g1)"></i></div><span class="n">{fmt(z["sb79_homes"])}<em>{fmt(z["local_homes"])}</em></span></div>' for z in sm["by_zone"])
        third = f'<div class="card blk"><h2>By city zone</h2><p class="lead">SB 79 <span class="sw" style="background:var(--blue)"></span> versus what the city\'s zoning allows <span class="sw" style="background:var(--g1)"></span>, in homes.</p><div class="zr head" aria-hidden="true"><span>Zone</span><span></span><span style="text-align:right">SB 79 · city</span></div>{zone_rows}</div>'
        status = f"""<div class="card blk status"><span class="label">Status, December 2026</span><h2 style="margin-top:8px">The state rejected the city's alternative. SB 79 applies as written.</h2>
<p>Beverly Hills adopted its own plan instead of SB 79's standards. The state housing department found it out of compliance on May 8 and again on September 3, 2026, and the council began repealing it on October 20. Densable's total is within {abs(round((ct['sb79_homes'] / sm['reference']['sb79'] - 1) * 100))}% of the city's own count of {fmt(sm['reference']['sb79'])} homes.</p>
<p style="margin-top:14px"><a style="color:#9EBCFF" href="https://beverlyhills.org/DocumentCenter/View/15917/HCD---SB-79-Comment-Letter">State letter, May 8, 2026</a> · <a style="color:#9EBCFF" href="https://beverlyhills.org/DocumentCenter/View/16113/Amended-TODAP-Sites-Inventory_6-3-2026">City sites inventory</a></p></div>"""
        lead = f"Every lot within a quarter mile of a qualifying station entrance, with SB 79's minimum, the city's current zoning and the homes there today."
        h1 = f'SB 79 requires {E(nm)} to allow at least <b>{fmt(ct["sb79_homes"])}</b> homes near its subway. Its zoning allows <b>{fmt(lc["local_homes"])}</b>.'
    else:
        m4 = f'<div class="card met"><div class="l">City zoning</div><div class="v" style="color:#585B6E">Not compared</div><div class="d">Not yet encoded for {E(nm)}</div></div>'
        third = ""
        note = sm.get("note") or f"{nm}'s own zoning is not yet compared on Densable, so this page shows SB 79's minimum and the homes there today."
        status = f'<div class="card blk status"><span class="label">Status, December 2026</span><h2 style="margin-top:8px">SB 79\'s minimum, before any city changes</h2><p>{E(note)}</p></div>'
        lead = "Every lot within reach of a qualifying station entrance on the official SCAG map, with SB 79's minimum and the homes there today."
        h1 = f'SB 79 requires {E(nm)} to allow at least <b>{fmt(ct["sb79_homes"])}</b> homes near its stations. About <b>{fmt(ct["existing"])}</b> are there today.'
    cfg = json.dumps(dict(slug=slug, name=nm, half=sm["half_mile"], local=local, bounds=sm["bounds"], uses=[u["use"] for u in sm["by_use"]]))
    body = f"""<div class="wrap"><nav class="crumbs" aria-label="Breadcrumb"><a href="../../">Densable</a> / <a href="../">Cities</a> / <span aria-current="page">{E(nm)}</span></nav>
<div class="chead"><span class="tag">{tiers} · {ring}</span><h1>{h1}</h1><p class="lead">{lead}</p>{f'<p class="callout"><b>Status:</b> {E(sm["note"])}</p>' if sm.get("note") else ""}</div>
<div class="metrics"><div class="card met"><div class="l">SB 79 requires</div><div class="v">{fmt(ct['sb79_homes'])}</div><div class="d">{f"{ct['sb79_homes'] / ct['existing']:.1f}× the homes there today" if ct['existing'] >= 100 else "Few homes there today"}</div></div>
<div class="card met"><div class="l">Homes there today</div><div class="v">{fmt(ct['existing'])}</div><div class="d">2026 county assessor roll</div></div>
<div class="card met"><div class="l">Lots near stations</div><div class="v">{fmt(ct['lots'])}</div><div class="d">{ct['acres']:,.0f} acres · {len(sm['by_station'])} stations</div></div>{m4}</div></div>
<div class="app" id="app"><div class="mapwrap"><div id="map" role="region" aria-label="Map of lots near {E(nm)} stations. Use the lot list below the map for a keyboard-friendly version."></div>
<div class="mapnote"><div class="chipbox" id="tot" aria-live="polite">Loading lots…</div></div>
<div class="legend2" id="legend"></div><div class="zoomhint" id="zoomhint" hidden>Zoom in to see each lot</div></div>
<div class="side2"><div class="sec">{SEARCH_BOX("q-city", "Address, station or place in " + nm)}</div>
<div class="tabs" role="tablist" aria-label="Panel"><button role="tab" id="t-lot" aria-selected="true" aria-controls="p-lot">Lot</button><button role="tab" id="t-flt" aria-selected="false" aria-controls="p-flt" tabindex="-1">Filters <span id="fcount"></span></button><button role="tab" id="t-view" aria-selected="false" aria-controls="p-view" tabindex="-1">Map colours</button></div>
<div class="sec" role="tabpanel" id="p-lot" aria-labelledby="t-lot" tabindex="-1"><div class="lotx" id="lotx"><p class="empty"><b>Pick a lot on the map</b>, or search an address, to see what SB 79 allows there and what it means.</p></div></div>
<div class="sec" role="tabpanel" id="p-flt" aria-labelledby="t-flt" hidden>
<fieldset class="fset"><legend>Land use today</legend><div class="checks2" id="f-use"></div></fieldset>
<div class="frow"><div><label for="f-lot">Lot size at least</label><select id="f-lot"><option value="0">Any size</option><option value="5000">5,000 sq ft</option><option value="10000">10,000 sq ft</option><option value="20000">20,000 sq ft</option><option value="43560">1 acre</option></select></div>
<div><label for="f-ex">Homes there today</label><select id="f-ex"><option value="-1">Any number</option><option value="0">None</option><option value="2">2 or fewer</option><option value="10">10 or fewer</option></select></div>
<div><label for="f-yb">Built before</label><select id="f-yb"><option value="0">Any year</option><option value="1950">1950</option><option value="1970">1970</option><option value="2000">2000</option></select></div>
<div><label for="f-ring">Distance</label><select id="f-ring"><option value="2640">Whole zone</option><option value="1320">Quarter mile</option><option value="200">Next to a station</option></select></div></div>
<label class="tog"><span>Only lots likely to be rebuilt<small>Older than 2000, building worth less than the land, 2 homes or fewer</small></span><input type="checkbox" id="f-lk"></label>
<button class="linkbtn" type="button" id="f-reset">Clear filters</button></div>
<div class="sec" role="tabpanel" id="p-view" aria-labelledby="t-view" hidden>
<fieldset class="fset"><legend>Colour lots by</legend><div class="seg" role="group" id="v-mode" style="flex-wrap:wrap"><button type="button" aria-pressed="true" data-m="gap">Homes added</button><button type="button" aria-pressed="false" data-m="sb">Homes allowed</button>{'<button type="button" aria-pressed="false" data-m="city">Vs city zoning</button>' if local else ''}</div></fieldset>
<div class="ctl"><label for="v-home">Average home size <output id="o-vhome" for="v-home">800 sq ft</output></label><input id="v-home" type="range" min="500" max="1750" step="50" value="800"><small style="color:#585B6E;font-size:12.5px">Bigger homes mean fewer fit on a lot.</small></div>
<label class="tog"><span>Use floor area only<small>Ignore the homes-per-acre limit and count by building size</small></span><input type="checkbox" id="v-far"></label>
<label class="tog"><span>Show station rings<small>Quarter-mile and half-mile rings around entrances</small></span><input type="checkbox" id="v-rings" checked></label></div></div></div>
<div class="wrap">
<div class="card blk" id="list"><h2>Lots in view</h2><p class="lead">Every lot that matches your filters. Choose a lot to see it on the map. Net change is SB 79's homes minus today's; below zero means more homes stand there now than the minimum. Lots with no street address on the county roll show their parcel number.</p>
<div style="overflow-x:auto"><table class="lots"><caption class="sr">Lots matching the filters. Select a column header to sort.</caption><thead><tr><th scope="col">Address</th><th scope="col">Use</th><th scope="col"><button type="button" data-k="a">Lot sq ft</button></th><th scope="col"><button type="button" data-k="ex">Today</button></th><th scope="col" aria-sort="descending"><button type="button" data-k="s">SB 79</button></th><th scope="col"><button type="button" data-k="g">Net change</button></th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="pager"><span id="pg-info" aria-live="polite"></span><span><button class="btn-s" type="button" id="pg-prev">Previous</button> <button class="btn-s" type="button" id="pg-next">Next</button></span><a class="btn-s" href="../../data/{slug}/lots.csv" download>Download all lots (CSV)</a></div></div>
<div class="two"><div class="card blk"><h2>By station</h2><p class="lead">SB 79 <span class="sw" style="background:var(--blue)"></span> versus homes today <span class="sw" style="background:var(--g1)"></span>. Each lot counts toward its strongest station.</p><div class="zr head" aria-hidden="true"><span>Station</span><span></span><span style="text-align:right">SB 79 · today</span></div>{st_rows}{more_st}</div>
<div class="card blk"><h2>By land use today</h2><p class="lead">What stands on these lots now, in the county assessor's own land-use categories.</p><div class="zr head" aria-hidden="true"><span>Use</span><span></span><span style="text-align:right">SB 79 · today</span></div>{use_rows}</div></div>
{third}{status}
<p class="src" style="margin:24px 0 80px">Sources: <a href="https://scag.ca.gov/sb79">SCAG SB 79 map</a> · LA County Assessor parcels (2026 roll) · 2020 Census. See the <a href="../../method/">method</a>. Not legal advice.</p></div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script id="cfg" type="application/json">{cfg}</script><script type="module" src="../../app.js"></script>"""
    os.makedirs(f"{DST}/cities/{slug}", exist_ok=True)
    open(f"{DST}/cities/{slug}/index.html", "w").write(page(f"{nm} · Densable", f"What SB 79 allows near {nm}'s transit stations, lot by lot.", body, "cities", light=True, depth=2,
         head='<link rel="stylesheet" href="../../vendor/maplibre-gl.css">'))

# ---------- method ----------
dl = "".join(f'<li><a href="../data/{c["slug"]}/lots.csv" download>{E(c["name"])}</a> <span class="src">· {fmt(c["lots"])} lots</span></li>' for c in sorted(CITIES, key=lambda c: c["name"]))
method = f"""<div class="dark"><div class="wrap"><div class="hero2" style="padding-bottom:90px"><span class="pill">Method</span><h1 class="h-hero">How Densable counts homes</h1><p class="lead">Four steps, all from public records, rerun every week.</p></div></div></div>
<section><div class="wrap"><div class="steps">
<div class="step"><span class="k">01</span><h2 class="h3" style="font-size:22px;margin:10px 0 8px">Find the stations</h2><p>The regional planning agency's official SB 79 map gives each qualifying entrance and its tier.</p></div>
<div class="step"><span class="k">02</span><h2 class="h3" style="font-size:22px;margin:10px 0 8px">Measure every lot</h2><p>County parcel shapes are measured from their nearest edge to the nearest entrance, in feet.</p></div>
<div class="step"><span class="k">03</span><h2 class="h3" style="font-size:22px;margin:10px 0 8px">Apply the rules</h2><p>SB 79's minimums, and where encoded the city's current zone, each turn the lot into a number of homes.</p></div>
<div class="step"><span class="k">04</span><h2 class="h3" style="font-size:22px;margin:10px 0 8px">Check and add up</h2><p>Lots are totalled by station, land use and city, tested against the half-density rule, and compared with city counts.</p></div></div></div></section>
<section class="band"><div class="wrap"><div class="sec-head"><span class="tag">Rules</span><h2 class="h2">SB 79's minimum standards</h2><p class="lead">Within 200 feet of an entrance, add 20 feet, 40 homes per acre and 1.0 FAR. The outer ring applies only in cities of 35,000 people or more. Projects need at least 5 homes.</p></div>
<div class="frame"><table class="mtable"><caption class="sr">SB 79 minimum standards by tier and distance</caption><thead><tr><th scope="col">Tier</th><th scope="col">Distance</th><th scope="col" style="text-align:right">Min height</th><th scope="col" style="text-align:right">Min homes/acre</th><th scope="col" style="text-align:right">Min FAR</th></tr></thead>
<tr><td>1 · heavy rail, busy commuter rail</td><td>up to ¼ mile</td><td class="n">75 ft</td><td class="n">120</td><td class="n">3.5</td></tr><tr><td>1</td><td>¼ to ½ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr>
<tr><td>2 · light rail, bus rapid transit</td><td>up to ¼ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr><tr><td>2</td><td>¼ to ½ mile</td><td class="n">55 ft</td><td class="n">80</td><td class="n">2.5</td></tr></table></div></div></section>
<section><div class="wrap"><div class="row2"><div class="txt"><span class="tag">Homes per lot</span><h2 class="h3" style="margin-top:14px">The smaller of two limits</h2><p>Homes = the lower of (acres × homes per acre) and (lot area × FAR × 85% ÷ average home size). FAR, the floor-area ratio, is the total floor space allowed divided by the lot's size, so FAR 3.5 on a 10,000 sq ft lot allows 35,000 sq ft of building. The default home size is 800 square feet; each city page lets you change it. Lots that would hold fewer than 5 homes count as zero.</p></div>
<div class="frame"><table class="mtable"><tr><th scope="col">Check</th><th scope="col" style="text-align:right">Densable</th><th scope="col" style="text-align:right">City's own count</th></tr><tr><td>SB 79 homes, Beverly Hills</td><td class="n">{fmt(BH['totals']['sb79_homes'])}</td><td class="n">{fmt(REF)}</td></tr><tr><td>Homes there today</td><td class="n">{fmt(BH['totals']['existing'])}</td><td class="n">{fmt(REF_EX)}</td></tr><tr><td colspan="3" class="src">The city counts existing homes only on sites it treats as eligible, so its figure is lower.</td></tr></table></div></div>
<div class="row2" id="sources"><div class="txt"><span class="tag">Sources</span><h2 class="h3" style="margin-top:14px">Public records only</h2><ul class="checks" style="grid-template-columns:1fr"><li>SCAG SB 79 stops and tiers (2026)</li><li>Los Angeles County Assessor parcels (2026 roll)</li><li>2020 Census populations</li><li>City of Beverly Hills zoning layer and Housing Element</li><li>State housing department (HCD) letters</li><li>Street map © OpenStreetMap contributors, via OpenFreeMap</li></ul></div>
<div class="txt" id="limits"><span class="tag">Limits</span><h2 class="h3" style="margin-top:14px">What this does not do yet</h2><ul class="checks" style="grid-template-columns:1fr"><li>City zoning is encoded for Beverly Hills only</li><li>Public and institutional lots are left out by land use</li><li>Unincorporated county areas are not covered</li><li>State density bonus is not added</li><li>Condo buildings are merged into one lot</li><li>Not legal advice</li></ul></div></div>
<div class="row2" id="reuse"><div class="txt"><span class="tag">Use the data</span><h2 class="h3" style="margin-top:14px">Download every lot</h2><p>Each file lists every lot near a qualifying station: assessor ID, address, land use, lot size, homes today, the station and distance, the SB 79 standard that applies, and the homes it allows at 800 sq ft per home. Free to reuse with credit to Densable.</p></div>
<div class="frame"><ul class="checks" style="grid-template-columns:1fr 1fr;margin:0">{dl}</ul></div></div></div></section>"""
os.makedirs(f"{DST}/method", exist_ok=True)
open(f"{DST}/method/index.html", "w").write(page("Method · Densable", "How Densable turns SB 79 into homes per lot.", method, "method", depth=1))
open(f"{DST}/404.html", "w").write(page("Not found · Densable", "Page not found.", f'<div class="dark"><div class="wrap"><div class="hero2"><h1 class="h-hero">Page not found</h1><p class="lead">Try searching for an address or a city instead.</p>{SEARCH_BOX("q-404", "Search an address, station or city")}</div></div></div><script type="module">import {{initSearch}} from "/search.js";document.querySelectorAll("[data-search]").forEach(el=>initSearch(el,{{base:"/"}}));</script>'))
print("built", DST, len(CITIES), "cities", TOT)
