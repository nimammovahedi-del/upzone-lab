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
OAK = "-122.28,37.79,-122.25,37.82"; SJ = "-121.90,37.32,-121.87,37.35"; SAC = "-121.50,38.57,-121.47,38.59"; SM = "-122.33,37.55,-122.30,37.58"
# stops
S = "https://services.sacog.org/hosting/rest/services/Transportation/SB_79_Transit_Oriented_Development_Stops/FeatureServer"
fields(S); fields(S + "/0"); sample(S + "/0", "-122,38,-120,39.5", 5)
say("SACSTATS", get(S + "/0/query?" + urllib.parse.urlencode(dict(where="1=1", outFields="*", returnGeometry="false", resultRecordCount=400, f="json")), 6000))
Z = "https://services.sacog.org/hosting/rest/services/Transportation/SB_79_Transit_Oriented_Development_Zones/FeatureServer"
fields(Z); fields(Z + "/0"); sample(Z + "/0", "-122,38,-120,39.5", 5)
# statewide parcels
P = "https://services.gis.ca.gov/arcgis/rest/services/Boundaries/UCD_Parcels/MapServer/0"
fields(P)
for e in (OAK, SJ, SAC, SM): count(P, e); sample(P, e, 2)
# Sacramento county
fields("https://mapservices.gis.saccounty.net/arcgis/rest/services/PARCELS/MapServer")
fields("https://mapservices.gis.saccounty.net/arcgis/rest/services/PARCELS/MapServer/0"); sample("https://mapservices.gis.saccounty.net/arcgis/rest/services/PARCELS/MapServer/0", SAC, 3)
# Bay Area
fields("https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer")
say("ACGOV", get("https://data.acgov.org/api/views/2m43-xsic.json", 3000))
say("ACGOVCAT", get("https://data.acgov.org/api/catalog/v1?q=parcel&limit=20", 4000))
say("SMCCAT", get("https://data.smcgov.org/api/catalog/v1?q=parcel&limit=20", 4000))
say("SMCREST", get("https://gis.smcgov.org/arcgis/rest/services?f=json", 3000))
say("SMCREST2", get("https://gis.smcgov.org/server/rest/services?f=json", 3000))
say("SJ", get("https://geo.sanjoseca.gov/server/rest/services/OPN/OPN_OpenDataService/MapServer?f=json", 6000))
M = "https://services3.arcgis.com/i2dkYWmb4wHvYPda/arcgis/rest/services"
say("MTC", get(M + "?f=json", 4000))
# zoning
fields("https://maps.lacity.org/lahub/rest/services/City_Planning_Department/MapServer")
fields("https://webmaps.sandiego.gov/arcgis/rest/services/DSD/Zoning_Base/MapServer")
fields("https://webmaps.sandiego.gov/arcgis/rest/services/DSD/Zoning_Base/MapServer/0")
fields("https://geo.sandag.org/server/rest/services/Hosted/Zoning_Base_SD/FeatureServer/0")
say("SFZONE", get("https://data.sfgov.org/resource/3i4a-hu95.json?$limit=3", 3000))
say("SFZONEN", get("https://data.sfgov.org/resource/3i4a-hu95.json?$select=zoning,count(*)&$group=zoning&$limit=200", 6000))
say("SFHEIGHT", get("https://data.sfgov.org/api/catalog/v1?q=height%20bulk&limit=10", 3000))
# permits
say("LAPCOLS", get("https://data.lacity.org/api/views/pi9x-tg5x/columns.json", 5000))
say("LAP", get("https://data.lacity.org/resource/pi9x-tg5x.json?$limit=2&$order=issue_date%20DESC", 4000))
say("LAPSB", get("https://data.lacity.org/resource/pi9x-tg5x.json?$where=" + urllib.parse.quote("upper(work_desc) like '%SB 79%' OR upper(work_desc) like '%SB79%'") + "&$limit=50", 8000))
say("LACAT", get("https://data.lacity.org/api/catalog/v1?q=permits%20submitted&limit=10", 3000))
say("SFP", get("https://data.sfgov.org/resource/i98e-djp9.json?$limit=2&$order=filed_date%20DESC", 4000))
say("SFPSB", get("https://data.sfgov.org/resource/i98e-djp9.json?$where=" + urllib.parse.quote("upper(description) like '%SB 79%' OR upper(description) like '%SB79%' OR upper(description) like '%SB-79%'") + "&$limit=50", 8000))
say("SDCAT", get("https://data.sandiego.gov/datasets/?q=permits", 2000))
# rent control
say("LARSO", get("https://data.lacity.org/api/catalog/v1?q=rent%20stabilization&limit=10", 5000))
say("SFRENT", get("https://data.sfgov.org/api/catalog/v1?q=rent%20board&limit=10", 4000))
os.makedirs("probe", exist_ok=True)
open("probe/sf.txt", "w").write("\n".join(OUT))
