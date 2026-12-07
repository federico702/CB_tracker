"""Cross-source news aggregator for Fed / ECB / BoE.

Pulls official central-bank feeds, outlet RSS feeds and Bing News searches,
tags each headline to a bank and to individual policymakers, clusters headlines
that describe the same story, and flags:
  * scoop     - "sources say" / "exclusive" / "people familiar" style reporting
  * single    - so far carried by only one monitored outlet
  * wide      - carried by 3+ outlets
  * official  - a central-bank release is part of the story
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse, urlunparse

import feedparser

from .common import DATA, Http, clean, iso, load_json, norm, now_utc, parse_dt, save_json
from .tone import score as tone_score

BING = ("https://www.bing.com/news/search?format=rss&setmkt=en-US&setlang=en-US"
        "&qft=sortbydate%3d%221%22&q=")

# (name, url, source label or None to take it from the item, banks hint, kind)
FEEDS = [
    # official
    ("fed_press", "https://www.federalreserve.gov/feeds/press_monetary.xml", "Federal Reserve", ("fed",), "official"),
    ("fed_speeches", "https://www.federalreserve.gov/feeds/speeches.xml", "Federal Reserve", ("fed",), "official"),
    ("fed_testimony", "https://www.federalreserve.gov/feeds/testimony.xml", "Federal Reserve", ("fed",), "official"),
    ("ecb_press", "https://www.ecb.europa.eu/rss/press.html", "ECB", ("ecb",), "official"),
    ("ecb_blog", "https://www.ecb.europa.eu/rss/blog.html", "ECB", ("ecb",), "official"),
    ("boe_news", "https://www.bankofengland.co.uk/rss/news", "Bank of England", ("boe",), "official"),
    ("boe_speeches", "https://www.bankofengland.co.uk/rss/speeches", "Bank of England", ("boe",), "official"),
    # outlets with public RSS
    ("ft_cb", "https://www.ft.com/central-banks?format=rss", "Financial Times", (), "feed"),
    ("ft_econ", "https://www.ft.com/global-economy?format=rss", "Financial Times", (), "feed"),
    ("wsj_markets", "https://feeds.a.dj.com/rss/RSSMarketsMain.xml", "WSJ", (), "feed"),
    ("wsj_world", "https://feeds.a.dj.com/rss/RSSWorldNews.xml", "WSJ", (), "feed"),
    ("wsj_econ", "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml", "WSJ", (), "feed"),
    ("mw_pulse", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse", "MarketWatch", (), "feed"),
    ("mw_top", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "MarketWatch", (), "feed"),
    ("cnbc_econ", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258", "CNBC", (), "feed"),
    ("cnbc_fin", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664", "CNBC", (), "feed"),
    ("investinglive", "https://investinglive.com/feed/centralbank", "investingLive", (), "feed"),
    ("guardian_econ", "https://www.theguardian.com/business/economics/rss", "The Guardian", (), "feed"),
    ("bbc_business", "https://feeds.bbci.co.uk/news/business/rss.xml", "BBC", (), "feed"),
    ("nyt_econ", "https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml", "New York Times", (), "feed"),
    ("politico_eu", "https://www.politico.eu/section/economy/feed/", "Politico Europe", (), "feed"),
    ("euronews_biz", "https://www.euronews.com/rss?level=vertical&name=business", "Euronews", (), "feed"),
    ("centralbanking", "https://www.centralbanking.com/feeds/rss/category/central-banks", "Central Banking", (), "feed"),
    ("sky_business", "https://feeds.skynews.com/feeds/rss/business.xml", "Sky News", (), "feed"),
]

BING_QUERIES = [
    ("fed", '"Federal Reserve" OR FOMC OR "Fed officials"'),
    ("fed", "Fed site:reuters.com"),
    ("fed", '"Federal Reserve" site:bloomberg.com'),
    ("fed", 'Fed "people familiar" OR "sources say" OR exclusive'),
    ("ecb", '"European Central Bank" OR ECB'),
    ("ecb", "ECB site:reuters.com"),
    ("ecb", "ECB site:bloomberg.com"),
    ("ecb", 'ECB "sources say" OR "people familiar" OR exclusive OR policymakers'),
    ("boe", '"Bank of England" OR BoE'),
    ("boe", '"Bank of England" site:reuters.com'),
    ("boe", '"Bank of England" site:bloomberg.com'),
    ("fed", 'Fed "interest rates" OR "rate hike" OR "rate cut"'),
    ("ecb", 'ECB "interest rates" OR "rate hike" OR "rate cut"'),
    ("boe", '"Bank of England" "interest rates" OR "rate hike" OR "rate cut"'),
]

OUTLETS = {
    "reuters.com": "Reuters", "bloomberg.com": "Bloomberg", "ft.com": "Financial Times", "wsj.com": "WSJ",
    "marketwatch.com": "MarketWatch", "cnbc.com": "CNBC", "investinglive.com": "investingLive",
    "fxstreet.com": "FXStreet", "theguardian.com": "The Guardian", "bbc.co.uk": "BBC", "bbc.com": "BBC",
    "nytimes.com": "New York Times", "politico.eu": "Politico Europe", "politico.com": "Politico",
    "euronews.com": "Euronews", "centralbanking.com": "Central Banking", "marketnews.com": "MNI",
    "mnimarkets.com": "MNI", "apnews.com": "AP", "axios.com": "Axios", "barrons.com": "Barron's",
    "economist.com": "The Economist", "handelsblatt.com": "Handelsblatt", "lesechos.fr": "Les Echos",
    "ilsole24ore.com": "Il Sole 24 Ore", "businessinsider.com": "Business Insider", "cnn.com": "CNN",
    "washingtonpost.com": "Washington Post", "forexlive.com": "investingLive", "bruegel.org": "Bruegel",
    "federalreserve.gov": "Federal Reserve", "ecb.europa.eu": "ECB", "bankofengland.co.uk": "Bank of England",
    "kitco.com": "Kitco", "fortune.com": "Fortune", "foxbusiness.com": "Fox Business", "thehill.com": "The Hill",
    "cityam.com": "City AM", "telegraph.co.uk": "The Telegraph", "thetimes.com": "The Times",
    "thetimes.co.uk": "The Times", "independent.co.uk": "The Independent", "irishtimes.com": "The Irish Times",
    "rte.ie": "RTE", "dw.com": "DW", "lemonde.fr": "Le Monde", "elpais.com": "El País",
    "investing.com": "Investing.com", "finance.yahoo.com": "Yahoo Finance", "yahoo.com": "Yahoo Finance",
    "news.sky.com": "Sky News", "nbcnews.com": "NBC News", "usatoday.com": "USA TODAY", "cbsnews.com": "CBS News",
}
MAJOR = {"Reuters", "Bloomberg", "Financial Times", "WSJ", "MNI", "CNBC", "MarketWatch", "AP",
         "New York Times", "The Guardian", "BBC", "Politico Europe", "The Economist", "Handelsblatt",
         "Les Echos", "Il Sole 24 Ore", "Barron's", "Washington Post", "Axios", "Politico", "NBC News", "CBS News",
         "ABC News", "CNN", "USA TODAY", "Fox Business", "The Times", "The Telegraph", "Nikkei Asia"}
OFFICIAL = {"Federal Reserve", "ECB", "Bank of England"}

SCOOP = re.compile(
    r"\b(?:sources? (?:say|said|says|tell|told)|sources?:|according to (?:people|sources)|"
    r"people (?:familiar|with (?:direct )?knowledge|close to)|exclusive|insiders? (?:say|said)|"
    r"MNI (?:BRIEF|SOURCES|EXCLUSIVE)|-\s?sources\b|scoop)", re.I)
# market wraps: the asset is the subject and the central bank is context
MARKET_RX = re.compile(
    r"\b(?:stocks?|shares|equities|futures|gold|silver|oil|crude|dollar|greenback|yen|euro(?! ?zone| area)|sterling|pound|"
    r"ringgit|rupee|yuan|won|peso|lira|franc|bitcoin|crypto\w*|ether(?:eum)?|treasur(?:y|ies)|bonds?|yields?|gilts?|bunds?|"
    r"nasdaq|dow|s&p|ftse|dax|stoxx|nikkei|hang seng|wall st(?:reet)?|nvidia|broadcom|tesla|coinbase|circle|"
    r"mortgage rates?|house prices|housing market)\b", re.I)
NON_LATIN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
FOREIGN_WORDS = re.compile(r"\b(?:der|die|das|und|für|mit|auf|nicht|zinsen?|el|los|las|por|para|del|una|les|des|pour|sur|"
                           r"avec|taux|il|della|degli|nella|tassi|per|che|na|nie|och|för|het|een|van de)\b", re.I)
ENGLISH_WORDS = re.compile(r"\b(?:the|to|of|and|in|on|for|as|at|with|is|are|says|said|will|after|over|from|by|rate|rates)\b", re.I)

BANK_RX = {
    "fed": re.compile(r"\b(?:Fed|FOMC|Federal Reserve|Powell|Warsh|Fed's|Fed’s|Beige Book|dot plot|fed funds|"
                      r"(?:New York|Atlanta|Boston|Chicago|Cleveland|Dallas|Kansas City|Minneapolis|Philadelphia|Richmond|"
                      r"San Francisco|St\.? Louis) Fed)\b"),
    "ecb": re.compile(r"\b(?:ECB|European Central Bank|Lagarde|Bundesbank|Banque de France|Bank of Italy|Banca d['’]Italia|"
                      r"Bank of Spain|Banco de Espa[nñ]a|De Nederlandsche Bank|Governing Council|euro ?zone (?:rate|interest)|"
                      r"deposit rate|Eurosystem)\b"),
    "boe": re.compile(r"\b(?:Bank of England|BoE|BOE|Threadneedle|Andrew Bailey|Bank Rate|Monetary Policy Committee)\b"),
}
UK_CONTEXT = re.compile(r"\b(?:UK|U\.K\.|Britain|British|sterling|gilts?|pound)\b")
OFFICIAL_NOISE = re.compile(
    r"Statistical Notice|Weekly Report|approval of application|enforcement action|Decision Maker Panel|"
    r"working paper|Macro Technical Paper|discount rate meetings|Payments systems Memorandum|Bank Sepah|"
    r"Bank Underground|procurement|consultation paper|CBEST|Prudential Regulation", re.I)
FALSE_POS = re.compile(r"\b(?:fed up|well[- ]fed|Fed Cup|federal reserve bank of india|RBI)\b", re.I)

STOP = set("""a an the of to in on for and or as at by with is are was were be been being will would could should
may might can says said say after amid over from new its it that this than more most us u s than into about
up down out not no yes but if so what why how who when where which while also just still yet again its their his
her they he she we you i your our has have had do does did week today year years month months day
""".split())


def _canon_url(u: str) -> str:
    try:
        p = urlparse(u)
    except ValueError:
        return u
    q = "" if any(h in p.netloc for h in ("reuters", "bloomberg", "ft.com", "wsj", "cnbc", "marketwatch")) else p.query
    return urlunparse((p.scheme or "https", p.netloc.lower().replace("www.", ""), p.path.rstrip("/"), "", q, ""))


def _bing_target(link: str) -> str:
    try:
        p = urlparse(link)
        if "bing.com" in p.netloc:
            u = parse_qs(p.query).get("url", [None])[0]
            if u:
                return u
    except ValueError:
        pass
    return link


def _outlet(url: str, fallback: str | None) -> str:
    host = urlparse(url).netloc.lower().replace("www.", "")
    for dom, name in OUTLETS.items():
        if host == dom or host.endswith("." + dom):
            return name
    if fallback:
        f = re.sub(r"\s+on MSN$", "", fallback).strip()
        f = re.sub(r"\.com$", "", f) if f.lower() in ("bloomberg.com", "reuters.com") else f
        return f
    return host


def _english(title: str) -> bool:
    if NON_LATIN.search(title) or len(_tokens(title)) < 2:
        return False
    if re.search(r"[äöüßÄÖÜ]", title) and not ENGLISH_WORDS.search(title):
        return False
    foreign = len(FOREIGN_WORDS.findall(title))
    return not (foreign >= 2 and foreign > len(ENGLISH_WORDS.findall(title)))


_URL_DATE = re.compile(r"/(20\d\d)[/-]?(0[1-9]|1[0-2])[/-]?(0[1-9]|[12]\d|3[01])(?:/|-|$)")


def _url_date(url: str):
    """Publication date written into the link, if any. Search engines sometimes
    resurface old articles with a fresh date; the URL tells the truth."""
    m = _URL_DATE.search(urlparse(url).path or "")
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, tzinfo=timezone.utc)
    except ValueError:
        return None


def _iid(url: str, title: str) -> str:
    return hashlib.sha1((_canon_url(url) or norm(title)).encode()).hexdigest()[:12]


def _parse_feed(content: bytes, name: str, label: str | None, banks_hint, kind: str, via: str) -> list[dict]:
    feed = feedparser.parse(content)
    out = []
    for e in feed.entries:
        title = clean(e.get("title"))
        if not title:
            continue
        link = _bing_target(e.get("link") or "")
        src = label
        if via == "bing":
            src = _outlet(link, e.get("news_source"))
        elif label is None:
            src = _outlet(link, None)
        dt = parse_dt(e.get("published") or e.get("updated"))
        summary = clean(re.sub(r"<[^>]+>", " ", e.get("summary") or ""))[:400]
        out.append({
            "title": title, "url": link, "source": src, "via": name, "kind": kind,
            "published": iso(dt), "summary": summary, "banks_hint": list(banks_hint),
        })
    return out


MEMBER_QUERIES_PER_RUN = 9
BANK_WORD = {"fed": "Fed", "ecb": "ECB", "boe": '"Bank of England"'}


def member_queries(members_by_bank: dict, state: dict) -> list[tuple[str, str]]:
    """Round-robin Bing searches for individual policymakers, so that every
    member's latest remarks are picked up every few hours (official feeds only
    cover Fed governors, ECB Executive Board and BoE speeches)."""
    people = []
    for bank, ms in members_by_bank.items():
        for m in ms:
            parts = [p for p in m["name"].split() if not re.fullmatch(r"[A-Z]\.?", p)]
            simple = " ".join(parts)
            people.append((bank, f'"{simple}" {BANK_WORD[bank]}'))
    if not people:
        return []
    start = state.get("member_cursor", 0) % len(people)
    picked = [people[(start + i) % len(people)] for i in range(min(MEMBER_QUERIES_PER_RUN, len(people)))]
    state["member_cursor"] = (start + len(picked)) % len(people)
    return picked


def fetch_all(http: Http, extra_queries: list[tuple[str, str]] | None = None) -> tuple[list[dict], dict]:
    items, status = [], {}
    for name, url, label, banks, kind in FEEDS:
        try:
            got = _parse_feed(http.content(url), name, label, banks, kind, "feed")
            items += got
            status[name] = len(got)
        except Exception as e:  # noqa: BLE001
            status[name] = f"error: {str(e)[:80]}"
    for i, (bank, q) in enumerate(BING_QUERIES + (extra_queries or [])):
        name = f"bing_{bank}_{i}"
        try:
            url = BING + _q(q)
            got = _parse_feed(http.content(url), name, None, (bank,), "search", "bing")
            items += got
            status[name] = len(got)
        except Exception as e:  # noqa: BLE001
            status[name] = f"error: {str(e)[:80]}"
    return items, status


def _q(q: str) -> str:
    from urllib.parse import quote_plus
    return quote_plus(q)


# --------------------------------------------------------------------------- tagging
def build_member_index(members_by_bank: dict[str, list[dict]]) -> list[dict]:
    """members_by_bank: {bank: [{'id','name','aliases':[...], 'ambiguous': bool}]}"""
    idx = []
    for bank, members in members_by_bank.items():
        for m in members:
            names = {norm(m["name"])} | {norm(a) for a in m.get("aliases", []) if a}
            surname = norm(m.get("surname") or m["name"].split()[-1])
            idx.append({"bank": bank, "id": m["id"], "full": [n for n in names if " " in n], "surname": surname,
                        "unique": not m.get("ambiguous", False)})
    return idx


def tag(item: dict, member_idx: list[dict]) -> None:
    text = item["title"]
    blob = text + " " + (item.get("summary") or "")[:200]
    banks = set()
    if item["kind"] == "official":
        banks.update(item["banks_hint"])
    for b, rx in BANK_RX.items():
        if rx.search(text):
            if b == "fed" and FALSE_POS.search(text):
                continue
            banks.add(b)
    if "boe" not in banks and re.search(r"\b(?:MPC|Bailey)\b", text) and UK_CONTEXT.search(blob):
        banks.add("boe")
    ntext = " " + norm(text) + " "
    members = []
    for m in member_idx:
        hit = any(f" {f} " in ntext for f in m["full"])
        if not hit and f" {m['surname']} " in ntext:
            hit = m["unique"] or m["bank"] in banks
        if hit:
            members.append(m["id"])
            banks.add(m["bank"])
    item["banks"] = sorted(banks)
    item["members"] = sorted(set(members))
    item["scoop"] = bool(SCOOP.search(text))
    mk = MARKET_RX.search(text)
    first_bank = min((m.start() for rx in BANK_RX.values() for m in [rx.search(text)] if m), default=len(text))
    item["market"] = bool(mk) and mk.start() < first_bank and not members and item["kind"] != "official"
    t = tone_score(text)
    item["tone"] = t if t["score"] is not None else None


# --------------------------------------------------------------------------- clustering
# words that only say which bank a story is about: every story of that bank shares them
BANKWORDS = set("fed federal reserve fomc ecb european central bank boe england governing council mpc".split())
STOP |= set("sees see seen set sets ahead next last first another back top per vs via against despite".split())
# headline paraphrases collapse onto one token
SYN = {}
for _canon, _words in {
    "HIKE": "hike hikes hiking hiked raise raises raising raised rise rises increase increases tighten tightening lift lifts",
    "CUT": "cut cuts cutting lower lowers lowering reduce ease easing",
    "RATE": "rate rates interest",
    "JOBS": "jobs job payrolls payroll employment hiring labor labour",
    "INFL": "inflation prices cpi pce",
    "CHAIR": "chair chairman chairwoman president governor head",
    "CALL": "call called calls phone reached spoke",
    "DECISION": "decision meeting",
    "PRAISE": "praise praised laud lauds hails",
    "DEMAND": "demands demand urges urge presses wants",
    "ECONOMISTS": "economists economist",
    "POLL": "poll survey",
    "BIG": "giant huge big",
}.items():
    for _w in _words.split():
        SYN[_w] = _canon


def _stem(t: str) -> str:
    if t in SYN:
        return SYN[t]
    if len(t) > 4 and t.endswith("ies"):
        t = t[:-3] + "y"
    elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    return SYN.get(t, t)


def _tokens(text: str) -> list[str]:
    s = re.sub(r"(\d),(\d{3})", r"\1\2", text or "")
    s = norm(s).replace("%", " pct ")
    toks = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", s)
    return [_stem(t) for t in toks if t not in STOP and len(t) > 1 and t not in BANKWORDS]


def cluster(items: list[dict], names: set[str] | None = None, corpus: list[dict] | None = None,
            threshold: float = 0.28, window_h: float = 36.0, follow_h: float = 96.0, follow_sim: float = 0.5,
            summary_weight: float = 0.45) -> list[list[int]]:
    """Group headlines about the same story. Cosine similarity on IDF-weighted
    title words (plus a lighter dose of the summary), with paraphrases folded
    together. Two headlines join when they are close in time, share a bank and
    share at least one informative word that is not just a person's name; a
    shared figure (6,000 jobs) or two rare shared words lower the bar, and a very
    close match can join a story days later (report, then confirmation)."""
    names = names or set()
    docs = [_tokens(i["title"]) for i in items]
    sdocs = [_tokens((i.get("summary") or "")[:240]) for i in items]
    # word rarity is judged against the whole archive, so that the words of a big
    # story do not become "common" just because everyone ran it this week
    df = Counter()
    for i in (corpus or items):
        df.update(set(_tokens(i["title"])) | set(_tokens((i.get("summary") or "")[:240])))
    n = max(len(corpus or items), 1)
    idf = {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}
    vecs = []
    for d, s in zip(docs, sdocs):
        v = {t: (1 + math.log(c)) * idf[t] for t, c in Counter(d).items()}
        for t, c in Counter(s).items():
            v[t] = v.get(t, 0.0) + summary_weight * (1 + math.log(c)) * idf[t]
        nn = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / nn for t, x in v.items()})
    times = [parse_dt(i.get("published")) or now_utc() for i in items]
    rare_cut, strong_cut = max(2, n // 5), max(2, n // 10)
    inv = defaultdict(set)
    for k, d in enumerate(docs):
        for t in d:
            if df[t] <= rare_cut:
                inv[t].add(k)
    pairs = []
    m = len(items)
    for a in range(m):
        cand = set()
        for t in docs[a]:
            cand |= inv.get(t, set())
        for b in cand:
            if b <= a:
                continue
            gap = abs((times[a] - times[b]).total_seconds()) / 3600
            if gap > follow_h or not set(items[a]["banks"]) & set(items[b]["banks"]):
                continue
            off_a, off_b = items[a].get("kind") == "official", items[b].get("kind") == "official"
            if off_a and off_b:
                continue  # each official release is its own document
            shared = set(docs[a]) & set(docs[b])
            anchors = [t for t in shared if df[t] <= rare_cut and t not in names]
            if len(shared) < 2 or not anchors:
                continue
            strong = [t for t in anchors if df[t] <= strong_cut]
            nums = [t for t in anchors if t.isdigit() and len(t) >= 3 and not (len(t) == 4 and t[:2] in ("19", "20"))]
            need = threshold if gap <= window_h else follow_sim
            if gap <= window_h and (len(strong) >= 2 or nums):
                need = min(need, 0.18 if nums else 0.22)
            if off_a or off_b:
                need = max(need, 0.35)
            sim = sum(x * vecs[b].get(t, 0.0) for t, x in vecs[a].items())
            if sim >= need:
                pairs.append((sim, a, b))
    parent = list(range(m))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, a, b in sorted(pairs, reverse=True):
        parent[find(b)] = find(a)
    groups = defaultdict(list)
    for k in range(m):
        groups[find(k)].append(k)
    return list(groups.values())


# --------------------------------------------------------------------------- pipeline
OFFICIAL_BANK = {"Federal Reserve": "fed", "ECB": "ecb", "Bank of England": "boe"}


def _keep(it: dict) -> bool:
    if not _english(it["title"]):
        return False
    if it["kind"] == "official" and OFFICIAL_NOISE.search(it["title"]):
        return False
    return True


TIER1 = {"Reuters", "Bloomberg", "Financial Times", "WSJ", "AP", "MNI"}
KNOWN = set(OUTLETS.values()) | {"NBC News", "CBS News", "ABC News", "USA TODAY", "Newsweek", "Fox News", "Bloomberg Law",
                                  "Seeking Alpha", "Morningstar", "Kiplinger", "The Atlantic", "Time", "NPR", "Nikkei Asia"}


def _lead(members: list[dict]) -> dict:
    """The headline that best sums up a story: the one sharing most words with the
    rest of the group, with wires and major papers preferred."""
    if len(members) == 1:
        return members[0]
    toks = [set(_tokens(it["title"])) for it in members]
    freq = Counter(t for s in toks for t in s)

    def score(k):
        s = toks[k]
        central = sum(freq[t] - 1 for t in s) / (len(s) or 1) / (len(members) - 1)
        src = members[k]["source"]
        bonus = 0.35 if src in TIER1 else 0.2 if src in MAJOR else 0.1 if src in KNOWN else 0.0
        fact_check = 0.2 if re.match(r"(?i)(fact focus|fact check|explainer|analysis|view)\b", members[k]["title"]) else 0.0
        return 0.5 * central + bonus - fact_check

    return members[max(range(len(members)), key=score)]


def run(http: Http, member_idx: list[dict], keep_days: int = 21, show_days: int = 5,
        members_by_bank: dict | None = None) -> dict:
    now = now_utc()
    archive_path = DATA / "state" / "news_archive.json"
    archive = load_json(archive_path, {"items": {}})
    extra = member_queries(members_by_bank or {}, archive)
    raw, status = fetch_all(http, extra)
    new_ids = []
    for it in raw:
        if not _keep(it):
            continue
        iid = _iid(it["url"], it["title"])
        if iid in archive["items"]:
            continue
        it["id"] = iid
        it["first_seen"] = iso(now)
        it["published"] = it["published"] or it["first_seen"]
        pub = parse_dt(it["published"])
        # a feed date far in the future is clamped to first-seen; an old article
        # resurfaced with a fresh date keeps the date in its link
        if pub and pub > now + timedelta(hours=2):
            it["published"] = it["first_seen"]
        ud = _url_date(it["url"])
        if ud and pub and (pub - ud) > timedelta(days=3):
            it["published"] = iso(ud)
        archive["items"][iid] = it
        new_ids.append(iid)
    # re-tag everything with the current rules and roster (tags are never stale),
    # then drop old items, untagged items and exact duplicates
    cutoff = now - timedelta(days=keep_days)
    seen_keys, kept = set(), {}
    for iid, it in sorted(archive["items"].items(), key=lambda kv: kv[1].get("published") or ""):
        if (parse_dt(it.get("published")) or now) < cutoff or not _keep(it):
            continue
        if it["kind"] == "official" and not it.get("banks_hint"):
            it["banks_hint"] = [OFFICIAL_BANK[it["source"]]] if it["source"] in OFFICIAL_BANK else []
        it.setdefault("banks_hint", [])
        tag(it, member_idx)
        if not it["banks"]:
            continue
        key = (it["source"], norm(it["title"]))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        kept[iid] = it
    new_ids = [i for i in new_ids if i in kept]
    archive["items"] = kept
    save_json(archive_path, archive, indent=None)

    show_cut = now - timedelta(days=show_days)
    items = [it for it in kept.values() if (parse_dt(it.get("published")) or now) >= show_cut]
    items.sort(key=lambda it: it.get("published") or "", reverse=True)
    items = items[:900]
    names = {"trump"}
    for m in member_idx:
        names.add(m["surname"])
        for f in m["full"]:
            names.update(f.split())
    groups = cluster(items, names, corpus=list(kept.values()))
    clusters = []
    for g in groups:
        members = sorted((items[k] for k in g), key=lambda it: it.get("published") or "")
        outlets = []
        for it in members:
            if it["source"] not in outlets:
                outlets.append(it["source"])
        media_outlets = [o for o in outlets if o not in OFFICIAL]
        official = any(it["source"] in OFFICIAL for it in members)
        lead = next((it for it in members if it["source"] in OFFICIAL), None) or _lead(members)
        first = members[0]
        age_h = (now - (parse_dt(first.get("published")) or now)).total_seconds() / 3600
        banks = sorted({b for it in members for b in it["banks"]})
        cid = hashlib.sha1("|".join(sorted(it["id"] for it in members)).encode()).hexdigest()[:10]
        # "only one outlet so far" is news when that outlet is a major one; for
        # small sites it is the norm and would flag almost everything
        single = len(media_outlets) == 1 and media_outlets[0] in MAJOR and not official and 2 <= age_h <= 36
        flags = {
            "official": official,
            "scoop": any(it["scoop"] for it in members),
            "single": single,
            "wide": len(set(media_outlets)) >= 3,
            "market": all(it.get("market") for it in members),
        }
        clusters.append({
            "id": cid, "banks": banks, "lead": lead["id"], "items": [it["id"] for it in members],
            "outlets": outlets, "n_outlets": len(set(media_outlets)), "first_outlet": first["source"],
            "first_published": first.get("published"), "latest": members[-1].get("published"),
            "members": sorted({m for it in members for m in it["members"]}), "flags": flags,
            "major_single": single,
        })
    clusters.sort(key=lambda c: c["latest"] or "", reverse=True)
    # each policymaker's latest headlines come from the whole archive (three weeks),
    # since most of them are not in the news every day
    by_member = defaultdict(list)
    for it in sorted(kept.values(), key=lambda it: it.get("published") or "", reverse=True):
        for m in it.get("members") or []:
            if len(by_member[m]) < 8:
                by_member[m].append(it["id"])
    fields = ("id", "title", "url", "source", "published", "banks", "members", "scoop", "tone", "kind", "market")
    shown = {it["id"] for it in items}
    pub_items = {iid: {k: kept[iid].get(k) for k in fields}
                 for iid in shown | {i for ids in by_member.values() for i in ids}}
    return {
        "generated": iso(now),
        "sources": status,
        "items": pub_items,
        "clusters": clusters,
        "by_member": dict(by_member),
        "new_ids": new_ids,
    }
