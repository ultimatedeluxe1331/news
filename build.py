"""Fetches company news and merges it into news.json. Run by GitHub Actions."""
import json, os, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from companies import COMPANIES

SEC_EMAIL = os.getenv("SEC_EMAIL", "").strip()
OUT = os.getenv("OUT", "news.json")
NSE_URL = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"
FORMS = {"8-K","10-K","10-Q","6-K","20-F"}
IST = timezone(timedelta(hours=5, minutes=30))
status, items = {}, {}

def get(url, ua="Mozilla/5.0 (CompanyNewsTracker)"):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=20) as r: return r.read()

def ts(s):
    s = (s or "").strip()
    for f in (parsedate_to_datetime, datetime.fromisoformat,
              lambda x: datetime.strptime(x, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)):
        try: return int(f(s).timestamp())
        except (ValueError, TypeError): pass
    return int(time.time())

def parse_rss(raw):
    for i in ET.fromstring(raw.strip()).iter("item"):
        g = lambda t: (i.findtext(t) or "").strip()
        yield g("title"), g("link"), g("description"), ts(g("pubDate"))

def add(c, source, title, url, when):
    if not title or not url.startswith(("http://", "https://")): return
    key = (c[0], url if "filing" in source else title.lower())
    items.setdefault(key, dict(url=url, company=c[0], sector=c[1], market=c[2],
        source=source, title=title, published=min(when, int(time.time()))))

def google(c, q, source):
    loc = "hl=en-IN&gl=IN&ceid=IN:en" if c[2] == "India" else "hl=en-US&gl=US&ceid=US:en"
    raw = get("https://news.google.com/rss/search?%s&q=%s" % (loc, urllib.parse.quote(q + " when:7d")))
    for title, link, _, when in parse_rss(raw): add(c, source, title, link, when)

def norm(s):
    s = re.sub(r"[^a-z0-9 ]", "", s.lower().replace("&", "and"))
    return " " + " ".join(s.split()) + " "

def nse():
    for title, link, desc, when in parse_rss(get(NSE_URL)):
        for c in COMPANIES:
            if c[2] == "India" and norm(title).startswith(norm(c[0])):
                add(c, "NSE filing", (title + ": " + desc)[:300], link, when)

ciks = {}
def sec(c):
    ua = "CompanyNewsTracker " + SEC_EMAIL
    if not ciks:
        for r in json.loads(get("https://www.sec.gov/files/company_tickers.json", ua)).values():
            ciks[r["ticker"]] = r["cik_str"]
    cik = ciks[c[4]]
    f = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua))["filings"]["recent"]
    n = 0
    for form, acc, doc, when in zip(f["form"], f["accessionNumber"], f["primaryDocument"], f["acceptanceDateTime"]):
        if form in FORMS:
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-','')}/{doc}"
            add(c, "SEC filing", f"{c[0]} filed {form}", url, ts(when.replace("Z", "+00:00")))
            n += 1
            if n >= 15: break

def attempt(name, fn, *a):
    s = status.setdefault(name, {"ok": 0, "failed": 0, "error": ""})
    try: fn(*a); s["ok"] += 1
    except Exception as e:
        s["failed"] += 1; s["error"] = f"{type(e).__name__}: {e}".replace(SEC_EMAIL or "\0", "***")[:200]

def main():
    status.clear(); items.clear()
    try:
        for i in json.load(open(OUT))["items"]:
            key = (i["company"], i["url"] if "filing" in i["source"] else i["title"].lower())
            items[key] = i
    except (FileNotFoundError, ValueError): pass
    attempt("NSE filings", nse)
    for c in COMPANIES:
        attempt("Google News", google, c, f'"{c[0]}"', "Google News")
        attempt("Company websites", google, c, f"site:{c[3]}", "Company website")
        if SEC_EMAIL and c[2] == "USA" and c[4]: attempt("SEC filings", sec, c)
        time.sleep(1.5)
    keep = sorted((i for i in items.values() if i["published"] > time.time() - 30*86400),
                  key=lambda i: -i["published"])[:4000]
    with open(OUT, "w") as f:
        json.dump({"updated": int(time.time()), "status": status, "sec": bool(SEC_EMAIL),
          "companies": sorted(c[0] for c in COMPANIES), "items": keep}, f, ensure_ascii=False, indent=0)
    print(len(keep), "stories"); print(json.dumps(status, indent=2))

if __name__ == "__main__": main()
