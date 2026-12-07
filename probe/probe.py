"""One-off connectivity probe: which sources can GitHub's runners reach?

Writes probe/results.json with status code, size and the first bytes of each
response. Safe to delete once the tracker is running.
"""
import json
import time
import urllib.error
import urllib.request

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

GN = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="

URLS = {
    # implied rates
    "rp_fed": "https://rateprobability.com/api/latest",
    "rp_ecb": "https://rateprobability.com/api/ecb/latest",
    "rp_boe": "https://rateprobability.com/api/boe/latest",
    "cbwatch": "https://centralbank.watch/",
    # Fed
    "fed_fomc": "https://www.federalreserve.gov/monetarypolicy/fomc.htm",
    "fed_cal": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "fed_board": "https://www.federalreserve.gov/aboutthefed/bios/board/default.htm",
    "fed_atl": "https://www.federalreserve.gov/aboutthefed/federal-reserve-system-atlanta.htm",
    "fed_press_mon": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    "fed_speeches": "https://www.federalreserve.gov/feeds/speeches.xml",
    "fed_sep": "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260916.htm",
    # ECB
    "ecb_govc": "https://www.ecb.europa.eu/ecb/decisions/govc/html/index.en.html",
    "ecb_voting": "https://www.ecb.europa.eu/ecb/decisions/govc/html/votingrights.en.html",
    "ecb_press_rss": "https://www.ecb.europa.eu/rss/press.html",
    "ecb_blog_rss": "https://www.ecb.europa.eu/rss/blog.html",
    "ecb_mopo_inc": "https://www.ecb.europa.eu/press/govcdec/mopo/2026/html/index_include.en.html",
    "ecb_proj": "https://www.ecb.europa.eu/press/projections/html/index.en.html",
    "ecb_cal": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
    # BoE
    "boe_mpc": "https://www.bankofengland.co.uk/about/people/monetary-policy-committee",
    "boe_news": "https://www.bankofengland.co.uk/rss/news",
    "boe_speeches": "https://www.bankofengland.co.uk/rss/speeches",
    "boe_pubs": "https://www.bankofengland.co.uk/rss/publications",
    "boe_votes_xlsx": "https://www.bankofengland.co.uk/-/media/boe/files/monetary-policy-summary-and-minutes/mpcvoting.xlsx",
    "boe_mps": "https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/2026/november-2026",
    "boe_mpr": "https://www.bankofengland.co.uk/monetary-policy-report/2026/november-2026",
    "boe_dates": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates",
    "boe_bio": "https://www.bankofengland.co.uk/about/people/megan-greene/biography",
    # News
    "gn_fed": GN + "%22Federal+Reserve%22+OR+FOMC+when:1d",
    "gn_ecb_reuters": GN + "ECB+site:reuters.com+when:2d",
    "gn_boe_bbg": GN + "%22Bank+of+England%22+site:bloomberg.com+when:2d",
    "il_cb": "https://investinglive.com/feed/centralbank",
    "il_all": "https://investinglive.com/feed/",
    "fxstreet": "https://www.fxstreet.com/rss/news",
    "cnbc_econ": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
    "mw_top": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "wsj_markets": "https://feeds.a.dj.com/rss/RSSMarketsMain.xml",
    "cbanking": "https://www.centralbanking.com/feeds/rss/category/central-banks",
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
