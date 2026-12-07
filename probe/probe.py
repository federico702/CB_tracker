"""One-off connectivity probe: which sources can GitHub's runners reach?

Writes probe/results.json with status code, size and the first bytes of each
response. Safe to delete once the tracker is running.
"""
import json
import time
import urllib.error
import urllib.request

UA = "CB-Tracker/0.1 (+https://github.com/federico702/CB_tracker)"

GN = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="

URLS = {
    # implied-rate source (CC BY 4.0, robots.txt allows these pages)
    "cbw_fed": "https://centralbank.watch/federal-reserve/",
    "cbw_ecb": "https://centralbank.watch/european-central-bank/",
    "cbw_boe": "https://centralbank.watch/bank-of-england/",
    # news candidates
    "bing_ecb": "https://www.bing.com/news/search?q=%22European+Central+Bank%22&format=rss",
    "bing_fed": "https://www.bing.com/news/search?q=%22Federal+Reserve%22+rates&format=rss",
    "gdelt_ecb": "https://api.gdeltproject.org/api/v2/doc/doc?query=%22European%20Central%20Bank%22&mode=artlist&format=json&maxrecords=25&timespan=1d&sort=datedesc",
    "yahoo_fin": "https://finance.yahoo.com/news/rssindex",
    "bbc_business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "guardian_econ": "https://www.theguardian.com/business/economics/rss",
    "nyt_econ": "https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml",
    "politico_eu": "https://www.politico.eu/section/economy/feed/",
    "euronews_biz": "https://www.euronews.com/rss?level=vertical&name=business",
    "ft_cb": "https://www.ft.com/central-banks?format=rss",
    "ft_econ": "https://www.ft.com/global-economy?format=rss",
    "mw_pulse": "https://feeds.content.dowjones.io/public/rss/mw_marketpulse",
    "wsj_world": "https://feeds.a.dj.com/rss/RSSWorldNews.xml",
    "wsj_econ": "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml",
    "cnbc_fin": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
    "bruegel": "https://www.bruegel.org/rss.xml",
}


def fetch(url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-GB,en;q=0.9",
        },
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read()
            return {
                "status": r.status,
                "final_url": r.geturl(),
                "bytes": len(body),
                "ctype": r.headers.get("content-type"),
                "head": body[:240].decode("utf-8", "replace"),
                "ms": int((time.time() - t0) * 1000),
            }
    except urllib.error.HTTPError as e:
        return {"status": e.code, "err": str(e), "head": e.read()[:240].decode("utf-8", "replace")}
    except Exception as e:  # noqa: BLE001
        return {"status": None, "err": repr(e)[:300]}


def main():
    out = {"run_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "results": {}}
    for name, url in URLS.items():
        res = fetch(url)
        res["url"] = url
        out["results"][name] = res
        print(f"{name:16s} {res.get('status')} {res.get('bytes', '')} {res.get('err', '')[:80]}")
        time.sleep(0.5)
    with open("probe/results.json", "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
