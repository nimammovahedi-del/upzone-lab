"""Small ArcGIS REST helpers: paginated GeoJSON queries."""
import json, time, urllib.parse, urllib.request
UA = {"User-Agent": "upzone-lab/0.1 (public data research)"}

def get(url, **params):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return json.loads(r.read())
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))

def features(layer_url, where="1=1", envelope=None, page=1000, out_fields="*"):
    """All features of a layer as GeoJSON dicts (WGS84)."""
    out, offset = [], 0
    while True:
        p = dict(where=where, outFields=out_fields, outSR=4326, f="geojson",
                 resultOffset=offset, resultRecordCount=page, returnGeometry="true")
        if envelope:
            p.update(geometry=",".join(map(str, envelope)), geometryType="esriGeometryEnvelope",
                     inSR=4326, spatialRel="esriSpatialRelIntersects")
        batch = get(layer_url + "/query", **p).get("features", [])
        out += batch
        if len(batch) < page:
            return out
        offset += page
