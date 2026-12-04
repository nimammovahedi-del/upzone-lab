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

SCAG = "https://rdp.scag.ca.gov/mapping/rest/services/SB79/SB79/MapServer"
@step("scag_sb79_service")
def _():
    svc = get(SCAG, f="json")
    return [(l["id"], l["name"]) for l in svc.get("layers", [])]

for lid in range(0, 6):
    @step(f"scag_layer_{lid}")
    def _(lid=lid):
        return layer_summary(f"{SCAG}/{lid}")

@step("scag_stops_near_beverly_hills")
def _():
    r = get(f"{SCAG}/0/query", where="1=1", outFields="*", returnGeometry="false", f="json",
            geometry="-118.43,34.05,-118.37,34.09", geometryType="esriGeometryEnvelope", inSR=4326,
            spatialRel="esriSpatialRelIntersects")
    return [f["attributes"] for f in r.get("features", [])]

@step("bh_parcels_by_tax_city")
def _():
    s = layer_summary("https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0",
                      where="TaxRateCity = 'BEVERLY HILLS'")
    s.pop("fields"); return s

@step("bh_gis_catalog")
def _():
    root = "https://gis.beverlyhills.org/arcgis/rest/services"
    cat = get(root, f="json"); found = []
    for fo in [""] + cat.get("folders", []):
        c = get(f"{root}/{fo}" if fo else root, f="json")
        for sv in c.get("services", []):
            found.append(f"{sv['name']} ({sv['type']})")
    return found

@step("arcgis_search_zoning_layers")
def _():
    res = {}
    for q in ['title:zoning "Beverly Hills"', 'title:zoning owner:cbhgisagol', 'title:zoning "City of Los Angeles"', 'title:"Zoning" LA GeoHub']:
        r = get("https://www.arcgis.com/sharing/rest/search", q=q + ' type:"Feature Service"', num=8, f="json")
        res[q] = [(x["title"], x.get("owner"), x.get("url")) for x in r.get("results", [])]
    return res

json.dump(out, open("probe_results.json", "w"), indent=1)
