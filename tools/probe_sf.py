"""One-off probe (runs in GitHub Actions): new regions, zoning, permits, rent control. Writes probe/sf.txt."""
import json, os, urllib.parse, urllib.request
OUT = []
def say(*a): OUT.append(" ".join(str(x) for x in a)); print(*a, flush=True)
def get(u, n=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "densable-probe"}), timeout=120).read().decode("utf-8", "replace")
        return r if n is None else r[:n]
    except Exception as e:
        return f"ERR {e}"
def fields(u):
    t = get(u + "?f=json")
    try:
        j = json.loads(t); say("FIELDS", u, j.get("name"), j.get("geometryType"), j.get("maxRecordCount"), [f["name"] for f in j.get("fields", [])][:80])
        if j.get("layers"): say("LAYERS", u, [(l["id"], l["name"]) for l in j["layers"]][:150])
    except Exception: say("FIELDS", u, t[:300])
def count(u, env, where="1=1"):
    q = urllib.parse.urlencode(dict(where=where, geometry=env, geometryType="esriGeometryEnvelope", inSR=4326, spatialRel="esriSpatialRelIntersects", returnCountOnly="true", f="json"))
    say("COUNT", u, env, get(u + "/query?" + q, 300))
def sample(u, env, n=3, where="1=1"):
    q = urllib.parse.urlencode(dict(where=where, geometry=env, geometryType="esriGeometryEnvelope", inSR=4326, outFields="*", returnGeometry="false", resultRecordCount=n, f="json"))
    t = get(u + "/query?" + q)
    try: say("SAMPLE", u, json.dumps([f["attributes"] for f in json.loads(t)["features"]])[:3000])
    except Exception: say("SAMPLE", u, t[:300])
OAK = "-122.28,37.79,-122.25,37.82"; SJ = "-121.90,37.32,-121.87,37.35"; SAC = "-121.50,38.57,-121.47,38.59"; SM = "-122.33,37.55,-122.30,37.58"; LAE = "-118.38,34.05,-118.35,34.08"
SACD = "-121.50,38.57,-121.47,38.59"
for u in ("https://services1.arcgis.com/5NARefyPVtAeuJPU/arcgis/rest/services/Parcels/FeatureServer",
          "https://services7.arcgis.com/iwxhJVOFEKDxO7gk/arcgis/rest/services/Sacramento_2026_Roll_Year/FeatureServer",
          "https://services5.arcgis.com/XEP9VsTqaoaBCLbL/arcgis/rest/services/SacRT201910/FeatureServer",
          "https://services.sacog.org/hosting/rest/services/Boundary/Regional_Parcel_Boundary/MapServer"):
    fields(u)
    try:
        lay = json.loads(get(u + "?f=json")).get("layers", [])
    except Exception: lay = []
    for l in lay[:8]:
        fields(f"{u}/{l['id']}"); count(f"{u}/{l['id']}", SACD); sample(f"{u}/{l['id']}", SACD, 2)
say("AGOLZ", get("https://www.arcgis.com/sharing/rest/search?" + urllib.parse.urlencode({"q": "owner:SCGISAdmin", "num": 100, "f": "json"}), 9000))
os.makedirs("probe", exist_ok=True); open("probe/sf.txt", "w").write("\n".join(OUT)); raise SystemExit
def agol(q, n=25):
    t = get("https://www.arcgis.com/sharing/rest/search?" + urllib.parse.urlencode({"q": q, "num": n, "f": "json"}))
    try: say("AGOL", q, [(r.get("title"), r.get("owner"), r.get("type"), r.get("url")) for r in json.loads(t)["results"]])
    except Exception: say("AGOL", q, t[:300])
for q in ("Sacramento parcels", "Sacramento County parcels type:Feature Service", "City of Sacramento parcels", "SacRT light rail stations",
          "Sacramento assessor parcel", "SACOG parcels", "Sacramento zoning", "Elk Grove parcels", "Rancho Cordova parcels", "Folsom parcels"):
    agol(q)
SAC2 = "https://services.sacog.org/hosting/rest/services/Transportation/SB_79_Transit_Oriented_Development_Stops/FeatureServer"
fields(SAC2); fields(SAC2 + "/0"); fields(SAC2 + "/1")
t = get(SAC2 + "/0/query?" + urllib.parse.urlencode(dict(where="1=1", outFields="*", returnGeometry="true", outSR=4326, f="json", resultRecordCount=200)))
say("SACSTOPS", t[:6000])
say("SACOGDIR", get("https://services.sacog.org/hosting/rest/services?f=json", 3000))
say("SACOGTRANS", get("https://services.sacog.org/hosting/rest/services/Transportation?f=json", 3000))
os.makedirs("probe", exist_ok=True); open("probe/sf.txt", "w").write("\n".join(OUT)); raise SystemExit
AC = "https://services5.arcgis.com/ROBnTHSNjoZ2Wm1P/arcgis/rest/services/Parcels/FeatureServer"
fields(AC); fields(AC + "/0"); count(AC + "/0", OAK); sample(AC + "/0", OAK, 4)
SCC = "https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer/116"
sample(SCC, SJ, 4, "APN IS NOT NULL")
SJO = "https://geo.sanjoseca.gov/server/rest/services/OPN/OPN_OpenDataService/MapServer"
fields(SJO + "/270"); sample(SJO + "/270", SJ, 3)
# Sacramento: hub search for parcels with land use
for q in ("Sacramento County parcels", "Sacramento parcels land use", "Sacramento assessor parcels"):
    t = get("https://hub.arcgis.com/api/v3/datasets?" + urllib.parse.urlencode({"q": q, "page[size]": 12}))
    try: say("HUB", q, [(d["attributes"].get("name"), d["attributes"].get("url")) for d in json.loads(t)["data"]])
    except Exception: say("HUB", q, t[:300])
fields("https://mapservices.gis.saccounty.gov/arcgis/rest/services/CITY_of_SACRAMENTO/MapServer")
# San Mateo GeoJSON: first feature properties
import io, zipfile
try:
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen("https://gis-data-downloads.s3-us-west-1.amazonaws.com/SAN_MATEO_COUNTY_ACTIVE_PARCELS_GEOJSON.zip", timeout=300).read()))
    t = z.open(z.namelist()[0]).read(6000).decode("utf-8", "replace"); say("SMHEAD", t[:6000])
except Exception as e: say("SMERR", e)
os.makedirs("probe", exist_ok=True); open("probe/sf.txt", "w").write("\n".join(OUT)); raise SystemExit
G = "https://mapservices.gis.saccounty.gov/arcgis/rest/services"
say("SACDIR", get(G + "?f=json", 4000))
for svc in ("PARCELS", "ASSESSOR"):
    fields(f"{G}/{svc}/MapServer")
    t = get(f"{G}/{svc}/MapServer?f=json")
    try:
        for l in json.loads(t).get("layers", [])[:12]:
            fields(f"{G}/{svc}/MapServer/{l['id']}"); sample(f"{G}/{svc}/MapServer/{l['id']}", SAC, 2); count(f"{G}/{svc}/MapServer/{l['id']}", SAC)
    except Exception as e: say("ERRSAC", e)
Zs = "https://maps.scag.ca.gov/scaggis/rest/services/LDX/Zoning_poly_LA/MapServer"
fields(Zs); fields(Zs + "/0"); sample(Zs + "/0", LAE, 4); count(Zs + "/0", LAE)
C = "https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer/116"
fields(C); sample(C, SJ, 3); count(C, SJ)
fields("https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer/96"); sample("https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer/96", SJ, 2)
t = get("https://geo.sanjoseca.gov/server/rest/services/OPN/OPN_OpenDataService/MapServer?f=json")
try: say("SJLAYERS", [(l["id"], l["name"]) for l in json.loads(t)["layers"] if any(k in l["name"].lower() for k in ("parcel", "zon", "land use", "housing", "units", "building"))])
except Exception: say("SJLAYERS", t[:200])
for q in ("https://data.acgov.org/api/search/v1/collections/dataset/items?q=parcel&limit=10", "https://hub.arcgis.com/api/search/v1/collections/dataset/items?q=Alameda%20County%20parcels&limit=10"):
    t = get(q)
    try: say("ACHUB", [(f["properties"].get("title"), f["properties"].get("url") or f.get("links", [{}])[0].get("href")) for f in json.loads(t)["features"]])
    except Exception: say("ACHUB", t[:400])
import io, zipfile
try:
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen("https://gis-data-downloads.s3-us-west-1.amazonaws.com/SAN_MATEO_COUNTY_ACTIVE_PARCELS_GEOJSON.zip", timeout=300).read()))
    say("SMZIP", z.namelist())
    n = z.namelist()[0]; raw = z.read(n)[:200000].decode("utf-8", "replace")
    i = raw.find('"properties"'); say("SMPROPS", raw[i:i+1500])
except Exception as e: say("SMZIP", e)
say("LAGW", get("https://data.lacity.org/resource/gwh9-jnip.json?$limit=1&$order=submitted_date%20DESC", 3000))
w = urllib.parse.quote("permit_type='Bldg-New' AND issue_date >= '2026-07-01' AND permit_sub_type NOT LIKE '1 or 2%'")
say("LANEW", get("https://data.lacity.org/resource/pi9x-tg5x.json?$select=permit_sub_type,use_desc,count(*)&$group=permit_sub_type,use_desc&$where=" + w, 3000))
w = urllib.parse.quote("permit_type='Bldg-New' AND submitted_date >= '2026-07-01' AND permit_sub_type NOT LIKE '1 or 2%'")
say("LASUB", get("https://data.lacity.org/resource/gwh9-jnip.json?$select=permit_sub_type,use_desc,count(*)&$group=permit_sub_type,use_desc&$where=" + w, 3000))
say("LASUBEG", get("https://data.lacity.org/resource/gwh9-jnip.json?$limit=3&$where=" + urllib.parse.quote("permit_type='Bldg-New' AND submitted_date >= '2026-07-01' AND permit_sub_type='Apartment'"), 5000))
w = urllib.parse.quote("permit_type in('1','2','3') AND permit_creation_date >= '2026-07-01' AND proposed_units > 4")
say("SFNEW", get("https://data.sfgov.org/resource/i98e-djp9.json?$select=count(*),sum(proposed_units)&$where=" + w, 1000))
os.makedirs("probe", exist_ok=True)
open("probe/sf.txt", "w").write("\n".join(OUT))
