"""Probe the free data sources for SB 79 work and print what each one offers.
Runs in GitHub Actions (the build workspace cannot reach these hosts)."""
import json, sys, urllib.parse, urllib.request
UA = {"User-Agent": "upzone-lab-probe/0.1"}
def get(url, **params):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())
out = {}
def step(name):
    def wrap(fn):
        try:
            out[name] = fn()
        except Exception as e:  # keep probing other sources
            out[name] = {"error": repr(e)[:400]}
        print(f"## {name}\n{json.dumps(out[name], indent=1)[:4000]}\n", flush=True)
    return wrap

def layer_summary(url, where="1=1"):
    meta = get(url, f="json")
    cnt = get(url + "/query", where=where, returnCountOnly="true", f="json")
    sample = get(url + "/query", where=where, outFields="*", resultRecordCount=2, returnGeometry="false", f="json")
    return {"url": url, "name": meta.get("name"), "geometry": meta.get("geometryType"),
            "fields": [f["name"] for f in meta.get("fields", [])], "count": cnt.get("count"),
            "sample": [f.get("attributes") for f in sample.get("features", [])]}

def item_layers(item_id):
    it = get(f"https://www.arcgis.com/sharing/rest/content/items/{item_id}", f="json")
    base = it.get("url")
    svc = get(base, f="json")
    return base, [(l["id"], l["name"]) for l in svc.get("layers", [])]

for key, item in {"scag_tod_zones": "975d625cde984281bc2a08ebaee5a52b",
                  "scag_tod_stops": "c976b6aa41ce48e6a35869d1912cbace"}.items():
    @step(key)
    def _(item=item):
        base, layers = item_layers(item)
        return {"service": base, "layers": layers,
                "summaries": [layer_summary(f"{base}/{lid}") for lid, _ in layers[:4]]}

@step("la_county_parcels_gis")
def _():
    return layer_summary("https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0",
                         where="SitusCity like 'BEVERLY HILLS%'")

@step("la_county_assessor_roll_socrata")
def _():
    rows = get("https://data.lacounty.gov/resource/9trm-uz8i.json", **{"$limit": 2})
    return {"fields": sorted(rows[0].keys()) if rows else [], "sample": rows}

@step("arcgis_search_beverly_hills_zoning")
def _():
    r = get("https://www.arcgis.com/sharing/rest/search", q='"Beverly Hills" zoning', num=10, f="json")
    return [(x["title"], x["type"], x.get("owner"), x.get("url")) for x in r.get("results", [])]

@step("arcgis_search_la_city_zoning")
def _():
    r = get("https://www.arcgis.com/sharing/rest/search", q='Los Angeles City zoning owner:LACityPlanning OR title:"Zoning" "City of Los Angeles"', num=10, f="json")
    return [(x["title"], x["type"], x.get("owner"), x.get("url")) for x in r.get("results", [])]

json.dump(out, open("probe_results.json", "w"), indent=1)
