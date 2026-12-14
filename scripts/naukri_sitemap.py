#!/usr/bin/env python3
"""Naukri job sitemaps -> data/naukri.json (aggregates + latest listings). Sitemap only, no page fetches."""
import gzip, json, re, sys, time, datetime, collections
import xml.etree.ElementTree as ET
import requests

INDEX = "https://www.naukri.com/sitemap/sitemap.xml"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "application/xml,text/xml,*/*"}
WINDOW_DAYS = 30
CITIES = set("""navi-mumbai greater-noida new-delhi gurgaon gurugram noida delhi mumbai pune bangalore bengaluru hyderabad chennai kolkata ahmedabad
jaipur lucknow chandigarh indore bhopal nagpur coimbatore kochi surat vadodara faridabad ghaziabad thane visakhapatnam patna ludhiana kanpur nashik
mysore mangalore thiruvananthapuram bhubaneswar ranchi dehradun raipur guwahati vijayawada madurai jodhpur udaipur agra amritsar vapi rajkot
pimpri-chinchwad kolhapur aurangabad jamshedpur goa panaji chhatrapati-sambhajinagar nanded ahmednagar durgapur howrah haldia alibag dombivli vasai virar kalyan hosur salem trichy tiruchirappalli secunderabad remote hybrid work-from-home""".split())
ENDONLY = {"remote", "hybrid", "work-from-home"}
ALIAS = {"bangalore": "bengaluru", "gurgaon": "gurugram", "new-delhi": "delhi", "secunderabad": "hyderabad", "navi-mumbai": "mumbai", "pimpri-chinchwad": "pune"}
STOP = set("in for the and of with to at hiring urgent opening openings required vacancy upto k hand lpa mnc top a an or on by from job jobs pvt ltd private limited llp inc corp co india".split())
TAIL = re.compile(r"^(?P<body>.+?)(?:-(?P<lo>\d{1,2})-to-(?P<hi>\d{1,2})-years?)?-(?P<dd>\d{2})(?P<mm>\d{2})(?P<yy>\d{2})(?P<id>\d{3,})$")

def parse(url):
    if "/job-listings-" not in url: return None
    slug = url.split("/job-listings-", 1)[1]
    m = TAIL.match(slug)
    if not m: return None
    dd, mm, yy = int(m["dd"]), int(m["mm"]), int(m["yy"])
    if not (1 <= dd <= 31 and 1 <= mm <= 12): return None
    try: d = datetime.date(2000 + yy, mm, dd)
    except ValueError: return None
    toks = m["body"].split("-"); city = None; first = None
    while toks and toks[-1] in ("all", "areas", "area", "india"): toks.pop()
    n = len(toks)
    for i in range(max(0, n - 8), n):
        for k in (2, 1):
            j = "-".join(toks[i:i + k])
            if len(toks[i:i + k]) == k and j in CITIES and (j not in ENDONLY or i + k == n):
                city = j; first = i if first is None else first; break
    if first is not None: toks = toks[:first]
    if city: city = ALIAS.get(city, city)
    lo = int(m["lo"]) if m["lo"] is not None else None
    return {"slug": slug, "words": toks, "city": (city or "other").replace("-", " ").title(), "lo": lo,
            "hi": int(m["hi"]) if m["hi"] is not None else None, "date": d.isoformat()}

def fetch(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=120); r.raise_for_status()
            b = r.content
            return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b
        except Exception as e:
            print("retry", url, e, file=sys.stderr); time.sleep(3 * (i + 1))
    return None

def locs(data):
    return [e.text.strip() for e in ET.fromstring(data).iter() if e.tag.split("}")[-1] == "loc" and e.text]

def band(lo):
    if lo is None: return "Not stated"
    return "0-1 yrs" if lo < 1 else "1-3 yrs" if lo < 3 else "3-5 yrs" if lo < 5 else "5-8 yrs" if lo < 8 else "8+ yrs"

def aggregate(rows, today=None):
    today = today or datetime.date.today()
    cut = (today - datetime.timedelta(days=WINDOW_DAYS)).isoformat()
    rows = [r for r in rows if r["date"] >= cut]
    cities = collections.Counter(r["city"] for r in rows); exp = collections.Counter(band(r["lo"]) for r in rows)
    daily = collections.Counter(r["date"] for r in rows)
    pc = collections.Counter(); pt = collections.Counter()
    for r in rows:
        w = [t for t in r["words"] if not any(ch.isdigit() for ch in t) and t not in STOP and len(t) > 1]
        seen = set()
        for n in (2, 3):
            for i in range(len(w) - n + 1):
                ph = " ".join(w[i:i + n])
                if ph in seen: continue
                seen.add(ph); pt[ph] += 1; pc[(ph, r["city"])] += 1
    latest = sorted(rows, key=lambda r: r["date"], reverse=True)[:3000]
    return {"total": len(rows), "window_days": WINDOW_DAYS,
            "cities": cities.most_common(60), "exp": [[k, exp[k]] for k in ["0-1 yrs", "1-3 yrs", "3-5 yrs", "5-8 yrs", "8+ yrs", "Not stated"]],
            "daily": sorted(daily.items()),
            "phrases": [[p, c, n] for (p, c), n in pc.most_common(8000) if n >= 3],
            "phrase_totals": [[p, n] for p, n in pt.most_common(3000) if n >= 5],
            "latest": [{"t": " ".join(r["words"]), "c": r["city"], "e": ("" if r["lo"] is None else f'{r["lo"]}-{r["hi"]}'), "d": r["date"], "s": r["slug"]} for r in latest]}

def main():
    idx = fetch(INDEX)
    if not idx: sys.exit("could not fetch sitemap index (blocked?)")
    maps = [u for u in locs(idx) if "jobDescPages" in u or "incremental-jd-pages" in u]
    print(len(maps), "job sitemaps"); rows = []; seen = set()
    for u in maps:
        d = fetch(u)
        if not d: continue
        n = 0
        for loc in locs(d):
            r = parse(loc)
            if r and r["slug"] not in seen: seen.add(r["slug"]); rows.append(r); n += 1
        print(u.rsplit("/", 1)[-1], n); time.sleep(2)
    out = aggregate(rows); out["generated"] = datetime.datetime.utcnow().isoformat() + "Z"; out["all_urls"] = len(rows)
    with open("data/naukri.json", "w", encoding="utf-8") as f: json.dump(out, f, separators=(",", ":"))
    print("saved", out["total"], "of", len(rows))

if __name__ == "__main__":
    main()
