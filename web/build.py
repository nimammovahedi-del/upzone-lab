"""Build the Densable static site from a pipeline run (out/ by default) into site/."""
import csv, html, json, math, os, shutil, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else "out"
DST = sys.argv[2] if len(sys.argv) > 2 else "site"
HERE = os.path.dirname(os.path.abspath(__file__))
E = html.escape
S = json.load(open(f"{SRC}/bh_summary.json"))
P = json.load(open(f"{SRC}/bh_parcels.geojson"))["features"]
STOPS = json.load(open(f"{SRC}/stops.json"))
rows = {r["ain"]: r for r in csv.DictReader(open(f"{SRC}/bh_parcels.csv"))}
T = S["totals"]; REF = S["city_reference"]["sb79_baseline_units"]
fmt = lambda n: f"{round(n):,}"

# ---------- map projection (generic) ----------
def rings(g):
    return [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
num = lambda v, t=float: None if v in (None, "", "None") else t(float(v))
FT_LAT = 364000

def city_map(features, rowmap, stops, ref=None, zone_key="zone"):
    el = [f for f in features if f["properties"]["eligible"] and f["geometry"] and f["properties"]["ain"] in rowmap]
    xs = [c[0] for f in el for poly in rings(f["geometry"]) for c in poly[0]]
    ys = [c[1] for f in el for poly in rings(f["geometry"]) for c in poly[0]]
    lon0, lon1, lat0, lat1 = min(xs) - .0025, max(xs) + .0025, min(ys) - .0025, max(ys) + .0025
    k = math.cos(math.radians((lat0 + lat1) / 2)); W = 1000; H = max(300, round(W * (lat1 - lat0) / ((lon1 - lon0) * k)))
    if W * (lat1 - lat0) / ((lon1 - lon0) * k) < 300:   # very wide city: pad latitude so the map is not a sliver
        mid = (lat0 + lat1) / 2; half = 300 * (lon1 - lon0) * k / W / 2; lat0, lat1 = mid - half, mid + half
    pt = lambda lon, lat: ((lon - lon0) / (lon1 - lon0) * W, (lat1 - lat) / (lat1 - lat0) * H)
    prec = 1 if len(el) < 3000 else 0
    def path(g):
        out = []
        for poly in rings(g):
            for ring in poly:
                out.append("M" + "L".join(f"{x:.{prec}f},{y:.{prec}f}" for x, y in (pt(*c[:2]) for c in ring)) + "Z")
        return "".join(out)
    inside = lambda f: any(lon0 < c[0] < lon1 and lat0 < c[1] < lat1 for poly in rings(f["geometry"]) for c in poly[0][:1])
    ctx = "".join(path(f["geometry"]) for f in features if f["geometry"] and not f["properties"]["eligible"] and inside(f))
    lots = []
    for f in el:
        r = rowmap[f["properties"]["ain"]]
        lots.append(dict(id=r["ain"], d=path(f["geometry"]), z=r.get(zone_key) or "Unknown", a=num(r.get("lot_sf")),
                         ex=int(float(r.get("existing_units") or 0)), dn=num(r.get("sb79_density")), fr=num(r.get("sb79_far")),
                         di=num(r.get("dist_ft")), ld=num(r.get("local_density")), yb=num(r.get("year_built"), int),
                         lv=num(r.get("land_value")), iv=num(r.get("imp_value")), ad=(r.get("address") or "").title()))
    stations, seen = [], set()
    for st in stops:
        nm = st["name"].split(" - ")[0].replace(" Station", "")
        if nm in seen or not (lon0 < st["lon"] < lon1 and lat0 < st["lat"] < lat1): continue
        seen.add(nm); x, y = pt(st["lon"], st["lat"])
        stations.append(dict(name=nm, x=round(x, 1), y=round(y, 1), r=round(1320 / FT_LAT / (lat1 - lat0) * H, 1)))
    return dict(w=W, h=H, ctx=ctx, lots=lots, stations=stations, ref=ref, local=any(l["ld"] is not None for l in lots))

def sb_homes(l):
    n = min(l["a"] / 43560 * l["dn"], l["a"] * l["fr"] * .85 / 800)
    return n if n >= 5 else 0

BH = city_map(P, rows, STOPS, REF)
CDIR = sys.argv[3] if len(sys.argv) > 3 else os.path.join(SRC, "cities")
OTHERS = []
if os.path.exists(f"{CDIR}/index.json"):
    for c in json.load(open(f"{CDIR}/index.json")):
        d = f"{CDIR}/{c['slug']}"
        cs = json.load(open(f"{d}/summary.json"))
        crow = {r["ain"]: r for r in csv.DictReader(open(f"{d}/parcels.csv"))}
        cs["_stops"] = json.load(open(f"{d}/stops.json"))
        cm = city_map(json.load(open(f"{d}/parcels.geojson"))["features"], crow, cs["_stops"], zone_key="use")
        cs["totals"]["sb79_homes"] = round(sum(sb_homes(l) for l in cm["lots"]))
        OTHERS.append((c["slug"], cs, cm, f"{d}/parcels.csv"))
lots, W, H, stations, ctx = BH["lots"], BH["w"], BH["h"], BH["stations"], BH["ctx"]
T["sb79_homes"] = round(sum(sb_homes(l) for l in lots))
T["sb79_homes_same_lots"] = round(sum(sb_homes(l) for l in lots if l["ld"] is not None))
T["local_homes"] = round(sum(l["a"] / 43560 * l["ld"] for l in lots if l["ld"] is not None))
os.makedirs(f"{DST}/data", exist_ok=True)
shutil.copy(f"{SRC}/bh_parcels.csv", f"{DST}/data/beverly-hills-lots.csv")
json.dump(BH, open(f"{DST}/data/beverly-hills.json", "w"), separators=(",", ":"))
for fn in ("style.css", "city.js"): shutil.copy(f"{HERE}/{fn}", f"{DST}/{fn}")
# static hero map (dark, for the home page showcase)
RAMP = ["#22306b", "#2a3f95", "#3259E8", "#4E7BFF", "#739CFE", "#9EBCFF"]
def dark_fill(l):
    sb = min(l["a"] / 43560 * l["dn"], l["a"] * l["fr"] * .85 / 800); lo = 0 if l["ld"] is None else l["a"] / 43560 * l["ld"]
    g = sb - lo; i = sum(g >= t for t in (5, 15, 30, 60, 120)); return RAMP[i]
hero_svg = (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Map of Beverly Hills lots inside SB 79 zones">'
            f'<path d="{ctx}" fill="#1a1c25"/>' + "".join(f'<path d="{l["d"]}" fill="{dark_fill(l)}"/>' for l in lots) +
            "".join(f'<circle cx="{s["x"]}" cy="{s["y"]}" r="{s["r"]}" fill="none" stroke="#6F8DFF" stroke-dasharray="4 4"/>'
                    f'<circle cx="{s["x"]}" cy="{s["y"]}" r="6" fill="#fff"/>' for s in stations) + "</svg>")

# ---------- shell ----------
FAV = "data:image/svg+xml," + "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 20'%3E%3Crect width='20' height='20' rx='5' fill='%23C3C9D0'/%3E%3Cpath d='M0 0h20L0 20z' fill='%233259E8'/%3E%3C/svg%3E"
def page(title, desc, body, nav_on="", light=False, depth=0):
    up = "../" * depth
    links = "".join(f'<a href="{up}{href}" class="keep{" on" if nav_on == key else ""}">{label}</a>'
                    for key, href, label in [("cities", "cities/", "Cities"), ("method", "method/", "Method")])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}"><meta name="robots" content="noindex">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><link rel="icon" href="{FAV}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700&family=Roboto+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{up}style.css"></head><body>
<header class="nav{' light' if light else ''}"><div class="wrap"><a class="brand" href="{up or './'}"><span class="mark"></span>Densable</a><nav class="links">{links}</nav></div></header>
{body}
<script>(()=>{{const n=document.querySelector('.nav');const f=()=>n.classList.toggle('scrolled',scrollY>8);addEventListener('scroll',f,{{passive:true}});f()}})()</script>
<footer><div class="wrap"><div class="fcols"><div><a class="brand" href="{up or './'}"><span class="mark"></span>Densable</a><p class="fnote" style="margin-top:14px">What California's transit housing law really allows, lot by lot.</p></div>
<div><h4>Cities</h4><a href="{up}cities/">All cities</a><a href="{up}cities/beverly-hills/">Beverly Hills</a></div>
<div><h4>Method</h4><a href="{up}method/">How it works</a><a href="{up}method/#sources">Data sources</a><a href="{up}method/#limits">Limits</a></div>
<div><h4>Law</h4><a href="https://leginfo.legislature.ca.gov/faces/billNavClient.xhtml?bill_id=202520260SB79">SB 79 text</a><a href="https://scag.ca.gov/sb79">SCAG stop map</a></div></div>
<p class="fnote">Sources: SCAG SB 79 transit-oriented development map, Los Angeles County Assessor parcels, City of Beverly Hills zoning and Housing Element, and letters from the California Department of Housing and Community Development. Not legal advice.</p></div></footer></body></html>"""

pct = T["local_homes"] / T["sb79_homes_same_lots"] * 100
ALL = [("beverly-hills", "Beverly Hills", T["sb79_homes"], T["existing"], T["lots"], len(stations), True, "Zoning encoded")] + \
      [(slug, cs["name"], cs["totals"]["sb79_homes"], cs["totals"]["existing"], cs["totals"]["lots"], len(cm["stations"]), False, f"{len(cm['stations'])} stations") for slug, cs, cm, _ in OTHERS]
ALL.sort(key=lambda c: -c[2])
def city_cards(n, base):
    out = []
    for slug, name, sb, ex, nl, ns, live, note in sorted(ALL, key=lambda c: (not c[6], -c[2]))[:n]:
        out.append(f'''<a class="city{' live' if live else ''}" href="{base}{slug}/"><span class="tag" style="align-self:flex-start">{"Zoning compared" if live else "SB 79 minimum"}</span><h3>{E(name)}</h3><p>{ns} station{"s" if ns != 1 else ""} · {fmt(nl)} lots</p><div class="num">{fmt(sb)}<small>homes SB 79 requires · {fmt(ex)} today</small></div><span class="go">Open city</span></a>''')
    return f'<div class="cities">{"".join(out)}</div>'
# ---------- home ----------
home = f"""<div class="dark"><div class="wrap">
<div class="hero"><span class="pill">SB 79 · in force since July 1, 2026</span>
<h1 class="h-hero">How many homes does California's transit law really allow?</h1>
<p class="lead">Densable applies SB 79 to every lot near a qualifying station, compares it with what each city's zoning allows today, and checks the city's response against the law's own tests.</p>
<div class="cta"><a class="btn blue" href="cities/beverly-hills/">Explore Beverly Hills</a><a class="btn dark" href="method/">How it works</a></div>
<div class="showcase">{hero_svg}<div class="cap">Beverly Hills · lots inside SB 79 zones <span><i style="background:#22306b"></i>fewer</span><span><i style="background:#9EBCFF"></i>more homes added</span></div></div></div>
<div class="bento">
<div class="bx c5"><span class="label" style="color:var(--mute-d)">Beverly Hills, first city</span><div class="big blue" style="margin:18px 0 8px">{fmt(T['sb79_homes'])}</div><p>homes SB 79 requires the city to allow on {T['lots']} lots near its two subway stations.</p><a class="foot" href="cities/beverly-hills/" style="color:#9EBCFF;font-weight:600;text-decoration:none">Open the city →</a></div>
<div class="bx c7"><div class="flow"><span class="st">Lot</span><span class="ar">→</span><span class="st">SB 79 minimum</span><span class="ar">→</span><span class="st hi">vs city zoning</span></div>
<h3>Three numbers for every lot</h3><p>What the law requires, what the city allows today, and how many homes are there now. Totals add up by zone, station and city.</p></div>
<div class="bx c7"><h3>The rules, as written</h3><table class="tiers"><tr><th>Tier</th><th>Distance</th><th style="text-align:right">Height</th><th style="text-align:right">Homes/acre</th><th style="text-align:right"><abbr title="Floor-area ratio: total floor space allowed divided by lot size">FAR</abbr></th></tr>
<tr><td>1 · heavy rail</td><td>¼ mile</td><td class="n">75 ft</td><td class="n">120</td><td class="n">3.5</td></tr><tr><td>1</td><td>¼–½ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr>
<tr><td>2 · light rail, BRT</td><td>¼ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr><tr><td>2</td><td>¼–½ mile</td><td class="n">55 ft</td><td class="n">80</td><td class="n">2.5</td></tr></table></div>
<div class="bx c5"><span class="label" style="color:var(--mute-d)">Checked against the city</span><div class="big" style="margin:18px 0 8px">±{abs(round((T['sb79_homes'] / REF - 1) * 100))}%</div><p>Densable's total versus Beverly Hills' own SB 79 count of {fmt(REF)} homes.</p><div class="foot" style="display:flex;gap:8px;flex-wrap:wrap"><span class="tag">SCAG stop map</span><span class="tag">County parcels</span><span class="tag">City zoning</span></div></div>
</div></div></div>
<section><div class="wrap"><div class="sec-head"><span class="tag">Inside</span><h2 class="h2">From a state law to a number for every lot</h2><p class="lead">SB 79 sets minimum heights, densities and floor area near rail and bus rapid transit. Cities can pause or reshape it, but only within limits the state checks.</p></div>
<div class="row2"><div class="txt"><h3 class="h3">What SB 79 requires</h3><p>Every lot within a quarter mile of a qualifying station entrance gets the law's minimum density and floor area, plus a bonus within 200 feet. Cities of 35,000 or more also get a half-mile ring.</p><ul class="checks"><li>Official station map</li><li>Edge-of-lot distance</li><li>Tier 1 and Tier 2</li><li>200-ft bonus</li></ul></div>
<div class="frame"><table class="mtable"><tr><th>Beverly Hills</th><th style="text-align:right">Lots</th><th style="text-align:right">Homes</th></tr><tr><td>Inside SB 79 zones</td><td class="n">{T['lots']}</td><td class="n">{fmt(T['sb79_homes'])}</td></tr><tr><td>There today</td><td class="n"></td><td class="n">{fmt(T['existing'])}</td></tr><tr><td>City zoning allows*</td><td class="n">{T['lots_with_local_rule']}</td><td class="n">{fmt(T['local_homes'])}</td></tr></table><p class="src" style="margin:12px 0 0">*On lots whose zone rules are encoded.</p></div></div>
<div class="row2"><div class="frame"><div class="zr"><span class="z">SB 79</span><div class="bars"><i style="width:100%;background:var(--blue)"></i></div><span class="n">{fmt(T['sb79_homes_same_lots'])}</span></div><div class="zr"><span class="z">City</span><div class="bars"><i style="width:{pct:.0f}%;background:var(--g1)"></i></div><span class="n">{fmt(T['local_homes'])}</span></div><p class="src" style="margin-top:10px">On the {fmt(sum(1 for l in lots if l["ld"] is not None))} lots with a city zone on record.</p></div>
<div class="txt"><h3 class="h3">What the city allows today</h3><p>Each lot's current zone is turned into homes per acre from the city's own code and housing plan, so the two numbers can be compared lot by lot. In Beverly Hills, today's zoning allows about {pct:.0f}% of what SB 79 requires on the same lots.</p></div></div>
<div class="row2"><div class="txt"><h3 class="h3">Does the city's response pass?</h3><p>A city can pause SB 79 on lots that already allow half of its density and floor area. Densable runs that test on every lot and shows the result next to the state's letters.</p><ul class="checks"><li>Half-density test</li><li>Zone totals</li><li>State letters</li><li>Timeline</li></ul></div>
<div class="frame" style="background:var(--card-d);color:#fff;border:0"><span class="label" style="color:var(--mute-d)">Beverly Hills</span><div style="font-size:22px;font-weight:600;margin:10px 0 12px">{T['lots_meeting_half_density']} of {T['lots_with_local_rule']} lots already allow half of SB 79's density</div><span class="badge am">State: city plan not compliant</span></div></div>
</div></section>
<section class="band" id="cities"><div class="wrap"><div class="sec-head"><span class="tag">Cities</span><h2 class="h2">{len(OTHERS) + 1} cities near rail, one engine</h2><p class="lead">Every city in the Los Angeles region shares the same official station map and county parcel data. Beverly Hills also has its current zoning encoded; the others show SB 79's minimum for now.</p></div>
{city_cards(3, "cities/")}<div style="margin-top:28px"><a class="btn out" href="cities/">See all cities</a></div></div></section>"""
os.makedirs(DST, exist_ok=True)
open(f"{DST}/index.html", "w").write(page("Densable · What California's SB 79 really allows", "Lot-by-lot housing capacity under California's SB 79 transit law, compared with city zoning.", home))

# ---------- city page ----------
city = f"""<div class="wrap"><div class="crumbs"><a href="../../">Densable</a> / <a href="../">Cities</a> / Beverly Hills</div>
<div class="chead"><span class="tag">Tier 1 heavy rail · D Line</span><h1>SB 79 requires Beverly Hills to allow at least <b id="h-sb">{fmt(T['sb79_homes'])}</b> homes near its subway. Today's zoning allows <b id="h-lo">{fmt(T['local_homes'])}</b>.</h1>
<p class="lead">Every lot within a quarter mile of the Wilshire/La Cienega and Wilshire/Beverly Drive station entrances. Move the assumptions and the numbers update.</p>
<div class="chips"><span class="tag" id="c-lots">{T['lots']} lots · {T['acres']:.0f} acres</span><span class="tag">2 stations</span><span class="tag">Quarter-mile rule (city under 35,000 people)</span></div></div>
<div class="guide"><div><b>1 · The law's minimum</b>SB 79 sets how many homes each lot near a station must be allowed to hold.</div><div><b>2 · Today's zoning</b>The city's current rules for the same lot, turned into homes.</div><div><b>3 · The gap</b>The difference, lot by lot, and whether the city meets the law's tests.</div></div>
<div class="metrics"><div class="card met"><div class="l">SB 79 requires</div><div class="v" id="m-sb">{fmt(T['sb79_homes'])}</div><div class="d"><span class="dot up">↑</span><span id="m-x"></span></div></div>
<div class="card met"><div class="l">City zoning allows</div><div class="v" id="m-lo">{fmt(T['local_homes'])}</div><div class="d"><span class="dot warn">!</span><span id="m-pct"></span></div></div>
<div class="card met"><div class="l">Homes there today</div><div class="v" id="m-ex">{fmt(T['existing'])}</div><div class="d">From the 2026 county assessor roll</div></div>
<div class="card met"><div class="l">City's own SB 79 count</div><div class="v">{fmt(REF)}</div><div class="d"><span class="dot up">✓</span><span id="m-ref"></span></div></div></div>
<div class="lab" id="lab" data-src="../../data/beverly-hills.json">
<div class="card mapcard"><div class="mapbar"><span class="label">Lots inside SB 79 zones</span><div class="seg" role="group" aria-label="Map view"><button class="on" aria-pressed="true" data-v="gap" data-hint="Darker blue means SB 79 adds more homes beyond what the city allows today.">Homes added</button><button aria-pressed="false" data-v="zone" data-hint="Grey lots already allow at least half of SB 79's homes per acre, which is one way a city can pause the law there.">Half-density test</button></div></div>
<p class="modehint" id="modehint">Darker blue means SB 79 adds more homes beyond what the city allows today. Hover or tap a lot for details.</p><svg id="map" role="img" aria-label="Map of lots near Beverly Hills subway stations"></svg>
<div class="legend" id="legend-gap"><span>Homes SB 79 adds beyond city zoning: fewer</span><span class="ramp"><i style="background:#CCDDFF"></i><i style="background:#9EBCFF"></i><i style="background:#739CFE"></i><i style="background:#4E7BFF"></i><i style="background:#3259E8"></i><i style="background:#213FC0"></i></span><span>more</span><span class="sw" style="background:#A2ABB8;margin-left:10px"></span><span>already allows half</span></div>
<div class="legend" id="legend-zone" hidden><span class="sw" style="background:#739CFE"></span><span>below half of SB 79</span><span class="sw" style="background:#A2ABB8;margin-left:10px"></span><span>allows half or more</span><span class="sw" style="background:#C3C9D0;margin-left:10px"></span><span>zone not encoded</span></div></div>
<div class="side"><div class="card check pad"><span class="label">Densable check</span><div class="hd">Most lots allow less than half of SB 79's density</div>
<div class="r">Lots at half or more<b id="c-half"></b></div><div class="r">City zoning vs SB 79<b id="c-share"></b></div>
<div class="r">City's alternative plan<b><span class="badge no">State: not compliant</span></b></div><div class="r">What applies now<b>SB 79 as written</b></div></div>
<div class="card pad"><span class="label">Assumptions</span>
<div class="ctl"><div class="t">Average home size<span id="v-home"></span></div><small style="display:block;color:var(--mute);font-size:12.5px;margin:-4px 0 6px">Bigger homes mean fewer fit on a lot.</small><input id="s-home" type="range" min="500" max="1750" step="50" value="800" aria-label="Average home size"></div>
<label class="tog"><span>Only lots likely to be rebuilt<small>Built before 2000, building worth less than the land, 2 homes or fewer</small></span><span class="sw2"><input id="s-rebuild" type="checkbox"><span></span></span></label>
<label class="tog"><span>Use floor area only<small>Count homes by building size alone, ignoring the homes-per-acre limit</small></span><span class="sw2"><input id="s-far" type="checkbox"><span></span></span></label>
<button class="reset" id="reset">Reset to defaults</button></div>
<div class="card pad lotcard" id="lot" hidden tabindex="-1" aria-live="polite"></div></div></div>
<div class="card blk"><h2>By zone</h2><p class="lead">SB 79 <span class="sw" style="background:var(--blue)"></span> versus city zoning <span class="sw" style="background:var(--g1)"></span>, in homes.</p><div id="zones"></div></div>
<div class="card blk"><h2>Biggest gaps</h2><p class="lead">Lots where SB 79 adds the most homes beyond city zoning. Select a row to see it on the map.</p><a class="dl" href="../../data/beverly-hills-lots.csv" download>Download all lots (CSV)</a>
<div style="overflow-x:auto"><table class="lots"><thead><tr><th>Address</th><th>Zone</th><th>Lot sq ft</th><th>Today</th><th>City</th><th>SB 79</th></tr></thead><tbody id="lots"></tbody></table></div></div>
<div class="card blk"><h2>The city and the state</h2><p class="lead">Beverly Hills adopted its own alternative to SB 79. The state housing department found it out of compliance, so SB 79 applies as written while the city works on a replacement.</p><p class="asof">Status as of December 2026</p>
<div class="tl"><div class="t"><span class="mono">Oct 10, 2025</span><b>SB 79 signed</b>Statewide transit upzoning</div><div class="t"><span class="mono">May 8, 2026</span><b>State flags plan</b>Capacity and rent-stabilized sites</div>
<div class="t"><span class="mono">Jul 1, 2026</span><b>SB 79 in force</b>Baseline applies</div><div class="t"><span class="mono">Sep 3, 2026</span><b>Not compliant</b>Existing homes not subtracted</div><div class="t on"><span class="mono">Oct 20, 2026</span><b>Repeal begins</b>Council moves to withdraw its plan</div></div></div>
<p class="src" style="margin:24px 0 80px">Sources: <a href="https://scag.ca.gov/sb79">SCAG SB 79 map</a> · <a href="https://beverlyhills.org/DocumentCenter/View/15917/HCD---SB-79-Comment-Letter">HCD letter, May 8, 2026</a> · <a href="https://beverlyhills.org/DocumentCenter/View/16113/Amended-TODAP-Sites-Inventory_6-3-2026">City sites inventory</a> · LA County Assessor parcels · City zoning layer. See the <a href="../../method/">method</a>.</p></div>
<div class="tip" id="tip"></div><script src="../../city.js" defer></script>"""
os.makedirs(f"{DST}/cities/beverly-hills", exist_ok=True)
open(f"{DST}/cities/beverly-hills/index.html", "w").write(page("Beverly Hills · Densable", "What SB 79 requires near Beverly Hills' subway stations, lot by lot, versus city zoning.", city, "cities", light=True, depth=2))

# ---------- cities index ----------
mx = max(c[2] for c in ALL)
rows_html = "".join(f'''<a class="cityrow" href="{slug}/"><span class="cn">{E(name)}{' <span class="tag">zoning compared</span>' if live else ''}</span><span class="cb"><i style="width:{sb / mx * 100:.1f}%"></i><i class="g" style="width:{ex / mx * 100:.1f}%"></i></span><span class="cv">{fmt(sb)}<em>{fmt(ex)} today</em></span><span class="cs">{ns}</span><span class="cl">{fmt(nl)}</span></a>''' for slug, name, sb, ex, nl, ns, live, note in ALL)
total_sb = sum(c[2] for c in ALL); total_ex = sum(c[3] for c in ALL)
cities_idx = f"""<div class="dark"><div class="wrap"><div class="hero" style="padding-bottom:80px"><span class="pill">Cities · Los Angeles County</span><h1 class="h-hero">{fmt(total_sb)} homes near rail, across {len(ALL)} cities</h1><p class="lead">The minimum SB 79 requires these cities to allow on lots near qualifying stations. About {fmt(total_ex)} homes stand on those lots today.</p></div></div></div>
<section><div class="wrap"><div class="sec-head"><span class="tag">All cities</span><h2 class="h2">Ranked by homes SB 79 requires</h2><p class="lead">Blue is SB 79's minimum, grey is homes there today. Open a city for its map, stations and lots.</p></div>
<div class="card citylist"><div class="cityrow head"><span>City</span><span class="cb"></span><span class="cv">SB 79 homes</span><span class="cs">Stations</span><span class="cl">Lots</span></div>{rows_html}</div>
<p class="src" style="margin-top:18px">Cities with 35,000 people or more get SB 79's half-mile ring; smaller cities get the quarter-mile ring only. Population: 2020 Census. Lots owned by government or used for parks and institutions are not counted.</p></div></section>"""
os.makedirs(f"{DST}/cities", exist_ok=True)
open(f"{DST}/cities/index.html", "w").write(page("Cities · Densable", "SB 79 housing capacity near rail across Los Angeles County cities.", cities_idx, "cities", depth=1))

for slug, cs, cm, csvp in OTHERS:
    ct = cs["totals"]; nm = cs["name"]; cs_stops = cs["_stops"]
    os.makedirs(f"{DST}/cities/{slug}", exist_ok=True)
    json.dump(cm, open(f"{DST}/data/{slug}.json", "w"), separators=(",", ":"))
    shutil.copy(csvp, f"{DST}/data/{slug}-lots.csv")
    MODES = {"HR": "subway", "LR": "light rail", "CR": "commuter rail", "BRT": "bus rapid transit", "FT_BUS_LN": "bus lanes"}
    tiers = sorted({s_["tier"] for s_ in cs_stops if s_.get("tier")}); modes = []
    for s_ in cs_stops:
        m_ = MODES.get(s_.get("mode"), s_.get("mode") or "transit")
        if m_ not in modes: modes.append(m_)
    pill = " · ".join(["Tier " + " and ".join(str(t) for t in tiers)] if tiers else []) + (" · " if tiers else "") + ", ".join(sorted(modes, key=list(MODES.values()).index if all(m in MODES.values() for m in modes) else str))
    smx = max(st["sb79_homes"] for st in cs["by_station"]) or 1
    st_rows = "".join(f'<div class="zr"><span class="z">{E(st["station"].replace("Hwy Stat", "Hwy Station")[:30])}</span><div class="bars"><i style="width:{st["sb79_homes"] / smx * 100:.1f}%;background:var(--blue)"></i><i style="width:{st["existing"] / smx * 100:.1f}%;background:var(--g1)"></i></div><span class="n">{fmt(st["sb79_homes"])}<em>{fmt(st["existing"])}</em></span></div>' for st in cs["by_station"][:12])
    ring = "Half-mile and quarter-mile rings (35,000+ people)" if cs["half_mile"] else "Quarter-mile ring only (under 35,000 people)"
    body = f"""<div class="wrap"><div class="crumbs"><a href="../../">Densable</a> / <a href="../">Cities</a> / {E(nm)}</div>
<div class="chead"><span class="tag">{E(pill)}</span><h1>SB 79 requires {E(nm)} to allow at least <b id="h-sb">{fmt(ct['sb79_homes'])}</b> homes near its stations. About <b>{fmt(ct['existing'])}</b> are there today.</h1>
<p class="lead">Every lot within reach of a qualifying station entrance on the official SCAG map. City zoning is not encoded here yet, so this page shows the law's minimum and today's homes.</p>
<div class="chips"><span class="tag" id="c-lots">{fmt(ct['lots'])} lots · {ct['acres']:.0f} acres</span><span class="tag">{len(cm['stations'])} stations</span><span class="tag">{ring}</span></div></div>
<div class="metrics"><div class="card met"><div class="l">SB 79 requires</div><div class="v" id="m-sb">{fmt(ct['sb79_homes'])}</div><div class="d"><span class="dot up">↑</span><span id="m-x"></span></div></div>
<div class="card met"><div class="l">Homes there today</div><div class="v" id="m-ex">{fmt(ct['existing'])}</div><div class="d">From the 2026 county assessor roll</div></div>
<div class="card met"><div class="l">Lots in SB 79 zones</div><div class="v">{fmt(ct['lots'])}</div><div class="d">{ct['acres']:.0f} acres of land</div></div>
<div class="card met"><div class="l">City zoning</div><div class="v" style="color:var(--mute)">Not yet</div><div class="d">Not yet encoded for {E(nm)}</div></div></div>
<div class="lab" id="lab" data-src="../../data/{slug}.json">
<div class="card mapcard"><div class="mapbar"><span class="label">Lots inside SB 79 zones</span><span class="mono" style="font-size:12.5px;color:var(--mute)">Zoom with + and − or pinch · drag to pan</span></div>
<p class="modehint" id="modehint">Darker blue means SB 79 allows more homes on the lot. Hover or tap a lot for details.</p><svg id="map" role="img" aria-label="Map of lots near {E(nm)} stations"></svg>
<div class="legend"><span>Homes SB 79 allows: fewer</span><span class="ramp"><i style="background:#CCDDFF"></i><i style="background:#9EBCFF"></i><i style="background:#739CFE"></i><i style="background:#4E7BFF"></i><i style="background:#3259E8"></i><i style="background:#213FC0"></i></span><span>more</span></div></div>
<div class="side"><div class="card check pad"><span class="label">Status</span><div class="hd">SB 79's minimum, before any city changes</div>
<div class="r">Ring rule<b>{"½ mile" if cs["half_mile"] else "¼ mile"}</b></div><div class="r">Population (2020)<b>{fmt(cs['population'])}</b></div><div class="r">City zoning compared<b><span class="badge am">Not yet</span></b></div></div>
<div class="card pad"><span class="label">Assumptions</span>
<div class="ctl"><div class="t">Average home size<span id="v-home"></span></div><small style="display:block;color:var(--mute);font-size:12.5px;margin:-4px 0 6px">Bigger homes mean fewer fit on a lot.</small><input id="s-home" type="range" min="500" max="1750" step="50" value="800" aria-label="Average home size"></div>
<label class="tog"><span>Only lots likely to be rebuilt<small>Built before 2000, building worth less than the land, 2 homes or fewer</small></span><span class="sw2"><input id="s-rebuild" type="checkbox"><span></span></span></label>
<label class="tog"><span>Use floor area only<small>Count homes by building size alone, ignoring the homes-per-acre limit</small></span><span class="sw2"><input id="s-far" type="checkbox"><span></span></span></label>
<button class="reset" id="reset">Reset to defaults</button></div>
<div class="card pad lotcard" id="lot" hidden tabindex="-1" aria-live="polite"></div></div></div>
<div class="card blk"><h2>By station</h2><p class="lead">SB 79 <span class="sw" style="background:var(--blue)"></span> versus homes today <span class="sw" style="background:var(--g1)"></span>. Each lot counts toward its strongest station.</p>{st_rows}</div>
<div class="card blk"><h2>By land use today</h2><p class="lead">What stands on these lots now, from the assessor roll.</p><div id="zones"></div></div>
<div class="card blk"><h2>Biggest lots by SB 79 homes</h2><p class="lead">Select a row to see it on the map.</p><a class="dl" href="../../data/{slug}-lots.csv" download>Download all lots (CSV)</a>
<div style="overflow-x:auto"><table class="lots"><thead><tr><th>Address</th><th>Use</th><th>Lot sq ft</th><th>Today</th><th>City</th><th>SB 79</th></tr></thead><tbody id="lots"></tbody></table></div></div>
<p class="src" style="margin:24px 0 80px">Sources: <a href="https://scag.ca.gov/sb79">SCAG SB 79 map</a> · LA County Assessor parcels (2026 roll). See the <a href="../../method/">method</a>.</p></div>
<div class="tip" id="tip"></div><script src="../../city.js" defer></script>"""
    open(f"{DST}/cities/{slug}/index.html", "w").write(page(f"{nm} · Densable", f"What SB 79 requires near {nm}'s rail stations, lot by lot.", body, "cities", light=True, depth=2))

# ---------- method ----------
method = f"""<div class="dark"><div class="wrap"><div class="hero" style="padding-bottom:90px"><span class="pill">Method</span><h1 class="h-hero">How Densable counts homes</h1><p class="lead">Four steps, all from public records, rerun automatically whenever the data changes.</p></div></div></div>
<section><div class="wrap"><div class="steps">
<div class="step"><span class="k">01</span><h3>Find the stations</h3><p>The regional planning agency's official SB 79 map gives each qualifying entrance and its tier.</p></div>
<div class="step"><span class="k">02</span><h3>Measure every lot</h3><p>County parcel shapes are measured from their nearest edge to the nearest entrance, in feet.</p></div>
<div class="step"><span class="k">03</span><h3>Apply both rulebooks</h3><p>SB 79's minimums and the city's current zone rules each turn the lot into a number of homes.</p></div>
<div class="step"><span class="k">04</span><h3>Check and add up</h3><p>Lots are totalled by zone and station, tested against the half-density rule, and compared with the city's own count.</p></div></div></div></section>
<section class="band"><div class="wrap"><div class="sec-head"><span class="tag">Rules</span><h2 class="h2">SB 79's minimum standards</h2><p class="lead">Within 200 feet of an entrance, add 20 feet, 40 homes per acre and 1.0 FAR. The outer ring applies only in cities of 35,000 people or more. Projects need at least 5 homes.</p></div>
<div class="frame"><table class="mtable"><tr><th>Tier</th><th>Distance</th><th style="text-align:right">Min height</th><th style="text-align:right">Min homes/acre</th><th style="text-align:right">Min FAR</th></tr>
<tr><td>1 · heavy rail, busy commuter rail</td><td>up to ¼ mile</td><td class="n">75 ft</td><td class="n">120</td><td class="n">3.5</td></tr><tr><td>1</td><td>¼ to ½ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr>
<tr><td>2 · light rail, bus rapid transit</td><td>up to ¼ mile</td><td class="n">65 ft</td><td class="n">100</td><td class="n">3.0</td></tr><tr><td>2</td><td>¼ to ½ mile</td><td class="n">55 ft</td><td class="n">80</td><td class="n">2.5</td></tr></table></div></div></section>
<section><div class="wrap"><div class="row2"><div class="txt"><span class="tag">Homes per lot</span><h3 class="h3" style="margin-top:14px">The smaller of two limits</h3><p>Homes = the lower of (acres × homes per acre) and (lot area × FAR × 85% ÷ average home size). FAR, the floor-area ratio, is the total floor space allowed divided by the lot's size, so FAR 3.5 on a 10,000 sq ft lot allows 35,000 sq ft of building. The default home size is 800 square feet; the city page lets you change it. Lots that would hold fewer than 5 homes count as zero.</p></div>
<div class="frame"><table class="mtable"><tr><th>Check</th><th style="text-align:right">Densable</th><th style="text-align:right">City's own count</th></tr><tr><td>SB 79 homes, Beverly Hills</td><td class="n">{fmt(T['sb79_homes'])}</td><td class="n">{fmt(REF)}</td></tr><tr><td>Lots in zones</td><td class="n">{T['lots']}</td><td class="n">—</td></tr><tr><td>Homes there today</td><td class="n">{fmt(T['existing'])}</td><td class="n">2,935</td></tr><tr><td colspan="3" class="src">The city counts existing homes only on sites it treats as eligible, so its figure is lower. Densable is checking the difference.</td></tr></table></div></div>
<div class="row2" id="sources"><div class="txt"><span class="tag">Sources</span><h3 class="h3" style="margin-top:14px">Public records only</h3><ul class="checks" style="grid-template-columns:1fr"><li>SCAG SB 79 stops and tiers (2026)</li><li>Los Angeles County Assessor parcels (2026 roll)</li><li>City of Beverly Hills zoning layer</li><li>Beverly Hills 2021–2029 Housing Element, Appendix B</li><li>State housing department (HCD) letters</li></ul></div>
<div class="txt" id="limits"><span class="tag">Limits</span><h3 class="h3" style="margin-top:14px">What this does not do yet</h3><ul class="checks" style="grid-template-columns:1fr"><li>City zone densities are a first pass</li><li>The floor-area half test needs city FAR data</li><li>State density bonus is not added</li><li>Condo buildings are merged into one lot</li><li>Not legal advice</li></ul></div></div></div></section>"""
os.makedirs(f"{DST}/method", exist_ok=True)
open(f"{DST}/method/index.html", "w").write(page("Method · Densable", "How Densable turns SB 79 and city zoning into homes per lot.", method, "method", depth=1))
open(f"{DST}/404.html", "w").write(page("Not found · Densable", "Page not found.", '<div class="dark"><div class="wrap"><div class="hero"><h1 class="h-hero">Page not found</h1><div class="cta"><a class="btn blue" href="/">Go home</a></div></div></div></div>'))
print("built", DST, len(lots), "lots", W, H)
