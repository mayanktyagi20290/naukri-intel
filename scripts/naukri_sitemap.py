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
    return {"slug": slug, "words": toks, "co": "", "city": (city or "other").replace("-", " ").title(), "lo": lo,
            "hi": int(m["hi"]) if m["hi"] is not None else None, "date": d.isoformat()}

COMPANY_INDEX = "https://www.naukri.com/sitemap/company-pages.xml"
NOISE = {"jobs", "job", "careers", "career", "vacancies", "in", "at", "by", "company", "companies"}

def company_slug(loc):
    seg = loc.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    toks = [t for t in seg.split("-") if t and not t.isdigit() and t not in NOISE]
    return "-".join(toks)

def load_companies():
    out = set()
    idx = fetch(COMPANY_INDEX)
    if not idx: return out
    for u in locs(idx):
        if "jobByCompany" not in u and "PSU" not in u: continue
        d = fetch(u)
        if not d: continue
        for loc in locs(d):
            sl = company_slug(loc)
            if sl and "/" not in sl: out.add(sl)
        print("company sitemap", u.rsplit("/", 1)[-1], len(out)); time.sleep(2)
    return out

GENERIC = set("""solutions solution technologies technology consultancy consultants consultant consulting services service systems system group india indian private limited pvt ltd
enterprises enterprise industries industry infotech software global international placement placements recruitment recruiters hr human resources manpower staffing agency associates
and the co corp corporation company inc llp lab labs digital tech info infosystems network networks education institute school college hospital bank finance financial foundation trust""".split())

def split_company(words, comps):
    for k in range(min(8, len(words) - 1), 0, -1):
        parts = words[-k:]
        if all(t in GENERIC for t in parts) or (k == 1 and len(parts[0]) < 4): continue
        if "-".join(parts) in comps: return words[:-k], " ".join(parts)
    return words, ""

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

def phrases_of(r):
    w = [t for t in r["words"] if not any(ch.isdigit() for ch in t) and t not in STOP and len(t) > 1]
    out = set()
    for n in (2, 3):
        for i in range(len(w) - n + 1): out.add(" ".join(w[i:i + n]))
    return out

def aggregate(rows, today=None):
    if today is None:
        lim = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        ds = [r["date"] for r in rows if r["date"] <= lim]
        today = datetime.date.fromisoformat(max(ds)) if ds else datetime.date.today()
    cut = (today - datetime.timedelta(days=WINDOW_DAYS - 1)).isoformat()
    rows = [r for r in rows if cut <= r["date"] <= today.isoformat()]
    days = [(today - datetime.timedelta(days=WINDOW_DAYS - 1 - i)).isoformat() for i in range(WINDOW_DAYS)]
    di = {d: i for i, d in enumerate(days)}
    cities = collections.Counter(r["city"] for r in rows); exp = collections.Counter(band(r["lo"]) for r in rows)
    daily = collections.Counter(r["date"] for r in rows)
    pc = collections.Counter(); pt = collections.Counter()
    for r in rows:
        for ph in phrases_of(r): pt[ph] += 1; pc[(ph, r["city"])] += 1
    topc = [c for c, _ in cities.most_common(40)]; topp = [p for p, _ in pt.most_common(300)]; tp = set(topp)
    sc = {c: [0] * WINDOW_DAYS for c in topc}; sp = {p: [0] * WINDOW_DAYS for p in topp}
    bands = ["0-1 yrs", "1-3 yrs", "3-5 yrs", "5-8 yrs", "8+ yrs", "Not stated"]; se = {b: [0] * WINDOW_DAYS for b in bands}
    for r in rows:
        k = di[r["date"]]
        if r["city"] in sc: sc[r["city"]][k] += 1
        se[band(r["lo"])][k] += 1
        for ph in phrases_of(r) & tp: sp[ph][k] += 1
    extra = {}
    if any(r["co"] for r in rows):
        cc = collections.Counter(r["co"] for r in rows if r["co"]); topco = [c for c, _ in cc.most_common(300)]
        sco = {c: [0] * WINDOW_DAYS for c in topco}
        first = {}; info = {}
        for r in rows:
            c = r["co"]
            if not c: continue
            if c in sco: sco[c][di[r["date"]]] += 1
            if c not in first or r["date"] < first[c]: first[c] = r["date"]
            i = info.setdefault(c, [collections.Counter(), collections.Counter()]); i[0][r["city"]] += 1; i[1][" ".join(r["words"][:4])] += 1
        lead_cut = days[0]
        leads = sorted(([c, cc[c], " | ".join(k for k, _ in info[c][0].most_common(3)), " | ".join(k for k, _ in info[c][1].most_common(3)), first[c]] for c in first), key=lambda x: -x[1])
        extra = {"companies": [[c, n] for c, n in cc.most_common(60)], "leads": [l for l in leads if l[4] > lead_cut][:20000]}
        extra["series_company"] = sco
    srt = sorted(rows, key=lambda r: r["date"], reverse=True); pool = {r["slug"]: r for r in srt[:3000]}
    cc2 = collections.Counter(); co2 = collections.Counter(); pp2 = collections.Counter(); sco = extra.get("series_company", {})
    for r in srt:
        if r["city"] in sc and cc2[r["city"]] < 60: cc2[r["city"]] += 1; pool[r["slug"]] = r
        if r["co"] in sco and co2[r["co"]] < 30: co2[r["co"]] += 1; pool[r["slug"]] = r
        for ph in phrases_of(r) & tp:
            if pp2[ph] < 15: pp2[ph] += 1; pool[r["slug"]] = r
    latest = sorted(pool.values(), key=lambda r: r["date"], reverse=True)[:20000]
    return {**extra, "latest_date": today.isoformat(), "total": len(rows), "window_days": WINDOW_DAYS, "days": days,
            "series": {"city": sc, "kw": sp, "exp": se, **({"company": extra["series_company"]} if extra else {})},
            "cities": cities.most_common(60), "exp": [[k, exp[k]] for k in bands],
            "daily": [[d, daily.get(d, 0)] for d in days],
            "phrases": [[p, c, n] for (p, c), n in pc.most_common(8000) if n >= 3],
            "phrase_totals": [[p, n] for p, n in pt.most_common(3000) if n >= 5],
            "latest": [{"t": " ".join(r["words"]), "co": r["co"], "c": r["city"], "e": ("" if r["lo"] is None else f'{r["lo"]}-{r["hi"]}'), "d": r["date"], "s": r["slug"]} for r in latest]}

def main():
    idx = fetch(INDEX)
    if not idx: sys.exit("could not fetch sitemap index (blocked?)")
    comps = load_companies(); print("company slugs:", len(comps))
    queue = [u for u in locs(idx) if "jobDescPages" in u or "incremental-jd-pages" in u]
    print(len(queue), "job sitemaps"); rows = []; seen = set(); done = set()
    while queue:
        u = queue.pop(0)
        if u in done: continue
        done.add(u); d = fetch(u)
        if not d: continue
        root = ET.fromstring(d)
        ls = [e.text.strip() for e in root.iter() if e.tag.split("}")[-1] == "loc" and e.text]
        if root.tag.split("}")[-1] == "sitemapindex":
            queue += [x for x in ls if x not in done]; print("index", u.rsplit("/", 1)[-1], len(ls)); continue
        n = 0
        for loc in ls:
            r = parse(loc)
            if r and r["slug"] not in seen:
                seen.add(r["slug"])
                if comps: r["words"], r["co"] = split_company(r["words"], comps)
                rows.append(r); n += 1
        print(u.rsplit("/", 1)[-1], n); time.sleep(2)
    total_all = len(rows)
    rows = [r for r in rows if r["lo"] is not None and r["lo"] < 3]  # keep only 0-1 and 1-3 yrs
    print("kept 0-3 yrs:", len(rows), "of", total_all)
    import os, csv
    os.makedirs("out", exist_ok=True)
    with gzip.open("out/naukri_all_listings.csv.gz", "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["posted", "city", "company", "title", "experience", "url"])
        for r in rows: w.writerow([r["date"], r["city"], r["co"], " ".join(r["words"]), "" if r["lo"] is None else f'{r["lo"]}-{r["hi"]}', "https://www.naukri.com/job-listings-" + r["slug"]])
    out = aggregate(rows); out["generated"] = datetime.datetime.utcnow().isoformat() + "Z"; out["all_urls"] = len(rows); out["matched_companies"] = sum(1 for r in rows if r["co"])
    with open("data/naukri.json", "w", encoding="utf-8") as f: json.dump(out, f, separators=(",", ":"))
    print("saved", out["total"], "of", len(rows))

if __name__ == "__main__":
    main()
