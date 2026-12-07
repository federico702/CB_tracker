"""Download raw copies of every source page into fixtures/ so parsers can be
developed offline. Uploaded as a short-lived workflow artifact (not committed).
"""
import os
import time
import urllib.error
import urllib.request

UA = "CB-Tracker/0.1 (+https://github.com/federico702/CB_tracker)"
FED = "https://www.federalreserve.gov"
ECB = "https://www.ecb.europa.eu"
BOE = "https://www.bankofengland.co.uk"
BING = "https://www.bing.com/news/search?format=rss&setmkt=en-US&setlang=en-US&qft=sortbydate%3d%221%22&q="

URLS = {
    # implied
    "cbw_fed.html": "https://centralbank.watch/federal-reserve/",
    "cbw_ecb.html": "https://centralbank.watch/european-central-bank/",
    "cbw_boe.html": "https://centralbank.watch/bank-of-england/",
    # Fed
    "fed_fomc.html": FED + "/monetarypolicy/fomc.htm",
    "fed_cal.html": FED + "/monetarypolicy/fomccalendars.htm",
    "fed_board.html": FED + "/aboutthefed/bios/board/default.htm",
    "fed_press_all.xml": FED + "/feeds/press_all.xml",
    "fed_press_mon.xml": FED + "/feeds/press_monetary.xml",
    "fed_speeches.xml": FED + "/feeds/speeches.xml",
    "fed_testimony.xml": FED + "/feeds/testimony.xml",
    "fed_stmt_20261028.html": FED + "/newsevents/pressreleases/monetary20261028a.htm",
    "fed_stmt_20260916.html": FED + "/newsevents/pressreleases/monetary20260916a.htm",
    "fed_stmt_20260429.html": FED + "/newsevents/pressreleases/monetary20260429a.htm",
    "fed_stmt_20251210.html": FED + "/newsevents/pressreleases/monetary20251210a.htm",
    "fed_sep_20260916.html": FED + "/monetarypolicy/fomcprojtabl20260916.htm",
    # ECB
    "ecb_govc.html": ECB + "/ecb/decisions/govc/html/index.en.html",
    "ecb_voting.html": ECB + "/ecb/decisions/govc/html/votingrights.en.html",
    "ecb_press.xml": ECB + "/rss/press.html",
    "ecb_blog.xml": ECB + "/rss/blog.html",
    "ecb_mopo_2026.html": ECB + "/press/govcdec/mopo/2026/html/index_include.en.html",
    "ecb_mp_261029.html": ECB + "/press/pr/date/2026/html/ecb.mp261029~9a493adf17.en.html",
    "ecb_mp_260910.html": ECB + "/press/pr/date/2026/html/ecb.mp260910~314e508016.en.html",
    "ecb_proj_index.html": ECB + "/press/projections/html/index.en.html",
    "ecb_proj_202609.html": ECB + "/press/projections/html/ecb.projections202609_ecbstaff~8e340fc69d.en.html",
    "ecb_cal.html": ECB + "/press/calendars/mgcgc/html/index.en.html",
    # BoE
    "boe_mpc.html": BOE + "/about/people/monetary-policy-committee",
    "boe_news.xml": BOE + "/rss/news",
    "boe_speeches.xml": BOE + "/rss/speeches",
    "boe_pubs.xml": BOE + "/rss/publications",
    "boe_votes.xlsx": BOE + "/-/media/boe/files/monetary-policy-summary-and-minutes/mpcvoting.xlsx",
    "boe_mps_202611.html": BOE + "/monetary-policy-summary-and-minutes/2026/november-2026",
    "boe_mps_202609.html": BOE + "/monetary-policy-summary-and-minutes/2026/september-2026",
    "boe_mpr_202611.html": BOE + "/monetary-policy-report/2026/november-2026",
    "boe_dates.html": BOE + "/monetary-policy/upcoming-mpc-dates",
    "boe_bio_greene.html": BOE + "/about/people/megan-greene/biography",
    "boe_bio_bailey.html": BOE + "/about/people/andrew-bailey/biography",
    "boe_bio_pill.html": BOE + "/about/people/huw-pill/biography",
    # News
    "bing_fed.xml": BING + "%22Federal+Reserve%22+OR+FOMC",
    "bing_ecb_reuters.xml": BING + "ECB+site%3Areuters.com",
    "bing_boe.xml": BING + "%22Bank+of+England%22",
    "il_cb.xml": "https://investinglive.com/feed/centralbank",
    "ft_cb.xml": "https://www.ft.com/central-banks?format=rss",
    "wsj_markets.xml": "https://feeds.a.dj.com/rss/RSSMarketsMain.xml",
    "cnbc_econ.xml": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
    "mw_pulse.xml": "https://feeds.content.dowjones.io/public/rss/mw_marketpulse",
    "guardian_econ.xml": "https://www.theguardian.com/business/economics/rss",
    "cbanking.xml": "https://www.centralbanking.com/feeds/rss/category/central-banks",
}


def main():
    os.makedirs("fixtures", exist_ok=True)
    for name, url in URLS.items():
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
            with open(os.path.join("fixtures", name), "wb") as f:
                f.write(body)
            print("ok ", name, len(body))
        except urllib.error.HTTPError as e:
            print("ERR", name, e.code)
        except Exception as e:  # noqa: BLE001
            print("ERR", name, repr(e)[:120])
        time.sleep(1.0)


if __name__ == "__main__":
    main()
