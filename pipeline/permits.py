"""New-housing building permits since SB 79 took effect (July 1, 2026), from city open data.

Los Angeles: LADBS permits issued (pi9x-tg5x) and submitted (gwh9-jnip), new apartment buildings.
  The data has no unit count, so units are read from the work description where it says ("40 UNIT").
San Francisco: DBI permits (i98e-djp9) that add 5 or more homes (proposed minus existing units).
These are any new housing, not only projects that use SB 79: the open data doesn't say which law a project uses.
Station matching happens in web/build.py. Writes out/permits/permits.json.
"""
import json, os, re, sys, time, urllib.parse, urllib.request

SINCE = "2026-07-01"
OUT = "out/permits"
os.makedirs(OUT, exist_ok=True)


def soda(host, ds, where, select=None, page=50000):
    rows, off = [], 0
    while True:
        q = {"$where": where, "$limit": page, "$offset": off, "$order": ":id"}
        if select: q["$select"] = select
        url = f"https://{host}/resource/{ds}.json?" + urllib.parse.urlencode(q)
        for i in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "densable-permits"}), timeout=120) as r:
                    b = json.load(r); break
            except Exception as e:
                print("retry", ds, e, flush=True); time.sleep(5 * (i + 1))
        else:
            raise SystemExit(f"{ds} failed")
        rows += b
        if len(b) < page: return rows
        off += page


UNITS = re.compile(r"(?<![A-Za-z\d])(\d{1,4})\s*[- ]?\s*(?:NEW\s+)?(?:RESIDENTIAL\s+|DWELLING\s+|APARTMENT\s+|APT\.?\s+|AFFORDABLE\s+|RENTAL\s+)?(?:UNITS?|DU'?S?|D\.U\.|DWELLINGS?|APARTMENTS)\b", re.I)


def la_units(desc):
    best = 0
    for m in UNITS.finditer(desc or ""):
        n = int(m.group(1))
        if n < 2000: best = max(best, n)
    return best or None


out = []
for ds, status, dfield in (("pi9x-tg5x", "issued", "issue_date"), ("gwh9-jnip", "filed", "submitted_date")):
    try:
        rows = soda("data.lacity.org", ds, f"permit_type='Bldg-New' AND use_desc in('Apartment','Duplex') AND {dfield} >= '{SINCE}'")
    except SystemExit as e:
        print(e, flush=True); continue
    print("LA", ds, len(rows), flush=True)
    for r in rows:
        try: lat, lon = float(r["lat"]), float(r["lon"])
        except (KeyError, TypeError, ValueError): continue
        n = la_units(r.get("work_desc"))
        m = re.search(r"\b1\s*-\s*(\d{1,4})$", (r.get("primary_address") or "").strip())
        if not n and m and int(m.group(1)) >= 2: n = int(m.group(1))   # address carries the unit range, "1-98"
        if r.get("use_desc") == "Duplex": n = n or 2
        out.append(dict(src="la", id=r.get("permit_nbr"), status=status, date=(r.get(dfield) or "")[:10], ad=(r.get("primary_address") or "").strip(),
                        units=n, lat=round(lat, 6), lon=round(lon, 6), desc=(r.get("work_desc") or "")[:240], zone=r.get("zone") or "",
                        sb79=1 if re.search(r"SB[ -]?79\b|65912\.1[5-6]", r.get("work_desc") or "", re.I) else 0))

try:
    rows = soda("data.sfgov.org", "i98e-djp9", f"permit_creation_date >= '{SINCE}' AND proposed_units IS NOT NULL")
    print("SF", len(rows), flush=True)
except SystemExit as e:
    rows = []; print(e, flush=True)
for r in rows:
    try: pu = int(float(r.get("proposed_units") or 0)); eu = int(float(r.get("existing_units") or 0))
    except ValueError: continue
    if pu - eu < 5: continue
    loc = r.get("location") or {}
    c = loc.get("coordinates") if isinstance(loc, dict) else None
    if not c:
        try: c = [float(loc["longitude"]), float(loc["latitude"])]
        except Exception: continue
    st = (r.get("status") or "").lower()
    status = "issued" if st in ("issued", "complete", "completed") or r.get("issued_date") else "filed"
    ad = " ".join(x for x in (r.get("street_number"), r.get("street_name"), r.get("street_suffix")) if x).upper()
    out.append(dict(src="sf", id=r.get("permit_number"), status=status, date=(r.get("issued_date") if status == "issued" else r.get("permit_creation_date") or "")[:10],
                    ad=ad, units=pu - eu, lat=round(float(c[1]), 6), lon=round(float(c[0]), 6), desc=(r.get("description") or "")[:240], zone="",
                    sb79=1 if re.search(r"SB[ -]?79\b|65912\.1[5-6]", r.get("description") or "", re.I) else 0))

# one record per permit number: keep the issued one
seen = {}
for p in out:
    k = (p["src"], p["id"])
    if k not in seen or p["status"] == "issued": seen[k] = p
out = sorted(seen.values(), key=lambda p: p["date"], reverse=True)
json.dump(dict(since=SINCE, built=time.strftime("%Y-%m-%d"), permits=out), open(f"{OUT}/permits.json", "w"), separators=(",", ":"))
print("permits", len(out), "with units", sum(1 for p in out if p["units"]), "units", sum(p["units"] or 0 for p in out), flush=True)
