"""European Central Bank: Governing Council composition, monthly voting-rights
rotation, monetary policy decisions, staff projections and official
speeches/interviews. All from ecb.europa.eu."""
from __future__ import annotations

import re

import feedparser
from bs4 import BeautifulSoup

from .common import Http, clean, iso, parse_day, parse_dt

BASE = "https://www.ecb.europa.eu"
GOVC = BASE + "/ecb/decisions/govc/html/index.en.html"
VOTING = BASE + "/ecb/decisions/govc/html/votingrights.en.html"
MOPO_INC = BASE + "/press/govcdec/mopo/{year}/html/index_include.en.html"
PROJ = BASE + "/press/projections/html/index.en.html"
CAL = BASE + "/press/calendars/mgcgc/html/index.en.html"
FEEDS = {"press": BASE + "/rss/press.html", "blog": BASE + "/rss/blog.html"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _abs(href: str) -> str:
    href = href.replace("//press", "/press")
    if href.startswith("http"):
        return re.sub(r"(?<!:)//+", "/", href)
    return BASE + href


def composition(http: Http) -> dict:
    soup = BeautifulSoup(http.text(GOVC), "lxml")
    members = []
    for box in soup.select(".cards .box"):
        t = box.select_one(".title")
        p = box.find("p")
        if not t:
            continue
        role = clean(p.get_text()) if p else ""
        members.append({
            "name": clean(t.get_text()),
            "role": role,
            "executive_board": "ECB" in role and ("President" in role or "Executive Board" in role),
            "url": _abs(box["href"]) if box.name == "a" and box.get("href") else None,
        })
    return {"source": GOVC, "members": members}


def voting_rotation(http: Http) -> dict:
    """{year: {role_label: [bool x 12]}} as published by the ECB."""
    soup = BeautifulSoup(http.text(VOTING), "lxml")
    main = soup.find("main") or soup
    out: dict[str, dict] = {}
    for t in main.find_all("table"):
        ytxt = t.find_previous(string=re.compile(r"^\s*20\d\d\s*$"))
        year = ytxt.strip() if ytxt else "unknown"
        rows = t.find_all("tr")
        for tr in rows:
            cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            if len(cells) == 13 and cells[0] and cells[0] not in MONTHS:
                out.setdefault(year, {})[cells[0]] = [c.upper() == "X" for c in cells[1:]]
    return {"source": VOTING, "years": out}


def decisions(http: Http, years: list[int]) -> list[dict]:
    out = []
    for y in years:
        try:
            html = http.text(MOPO_INC.format(year=y))
        except Exception:  # noqa: BLE001  (next year's list may not exist yet)
            continue
        soup = BeautifulSoup(html, "lxml")
        for dt in soup.find_all("dt"):
            iso_date = dt.get("isodate") or parse_day(clean(dt.get_text()))
            dd = dt.find_next_sibling("dd")
            if not dd:
                continue
            a = dd.select_one(".title a")
            if not a or "Monetary policy decisions" not in a.get_text():
                continue
            out.append({"date": iso_date, "url": _abs(a["href"])})
    seen, uniq = set(), []
    for d in sorted(out, key=lambda x: x["date"]):
        if d["url"] not in seen:
            seen.add(d["url"])
            uniq.append(d)
    return uniq


def decision_text(http: Http, url: str) -> dict:
    soup = BeautifulSoup(http.text(url), "lxml")
    main = soup.select_one("main .section") or soup.find("main") or soup
    paras = [clean(p.get_text(" ")) for p in main.find_all("p")]
    paras = [p for p in paras if p and p != "***" and not re.match(r"^\d{1,2} [A-Z][a-z]+ \d{4}$", p)
             and not p.startswith("For media queries") and "press conference starting" not in p
             and not p.startswith("Reproduction is permitted")]
    text = " ".join(paras)
    out = {"url": url, "paragraphs": paras}
    if re.search(r"decided to (raise|increase) the three key ECB interest rates", text):
        out["action"] = "hike"
    elif re.search(r"decided to (lower|reduce|cut) the three key ECB interest rates", text):
        out["action"] = "cut"
    elif re.search(r"keep the three key ECB interest rates unchanged", text):
        out["action"] = "hold"
    m = re.search(r"by (\d+) basis points", text)
    if m and out.get("action") in ("hike", "cut"):
        out["move_bp"] = int(m.group(1)) * (1 if out["action"] == "hike" else -1)
    else:
        out["move_bp"] = 0
    m = re.search(r"deposit facility, the main refinancing operations and the marginal lending facility will "
                  r"(?:remain unchanged at|be (?:increased|decreased|reduced|raised|lowered) to) "
                  r"(\d+\.\d+)%, (\d+\.\d+)% and (\d+\.\d+)%", text)
    if m:
        out["dfr"], out["mro"], out["mlf"] = (float(m.group(i)) for i in (1, 2, 3))
    return out


def projections(http: Http) -> dict | None:
    soup = BeautifulSoup(http.text(PROJ), "lxml")
    link = None
    for a in soup.find_all("a"):
        href = a.get("href") or ""
        if re.search(r"/press/projections/html/ecb\.projections\d{6}_\w+~[0-9a-f]+\.en\.html$", href):
            link = _abs(href)
            break
    if not link:
        return None
    m = re.search(r"projections(\d{4})(\d{2})_(\w+?)~", link)
    page = BeautifulSoup(http.text(link), "lxml")
    title = clean((page.find("h1") or page.find("title")).get_text()) if (page.find("h1") or page.find("title")) else ""
    table = page.find("table")
    out = {"url": link, "title": title, "date": f"{m.group(1)}-{m.group(2)}" if m else None,
           "staff": (m.group(3) if m else ""), "columns": [], "rows": []}
    if not table:
        return out
    trs = table.find_all("tr")
    head1 = [clean(c.get_text(" ")) for c in trs[0].find_all(["th", "td"])]
    head2 = [clean(c.get_text(" ")) for c in trs[1].find_all(["th", "td"])] if len(trs) > 1 else []
    # Expected layout: [blank, blank, <prev> baseline, <current> – baseline and scenarios]
    # with a second header row listing Baseline / scenarios for the current round.
    cols = []
    prev_label = next((h for h in head1 if re.search(r"baseline", h, re.I) and "scenario" not in h.lower()), None)
    if prev_label:
        cols.append(prev_label)
    cur_label = next((h for h in head1 if re.search(r"(scenario|baseline)", h, re.I) and h != prev_label), None)
    if head2 and all(not re.match(r"^\d{4}$", h) for h in head2):
        cols += [f"{(cur_label or '').split('–')[0].strip()} {h}".strip() for h in head2]
        data_rows = trs[2:]
    else:
        cols += [h for h in head1[2:] if h != prev_label]
        data_rows = trs[1:]
    out["columns"] = cols
    var = None
    for tr in data_rows:
        cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
        if not cells:
            continue
        if re.match(r"^\d{4}$", cells[0]):
            year, vals = cells[0], cells[1:]
        elif len(cells) > 1 and re.match(r"^\d{4}$", cells[1]):
            var = re.sub(r"\s*\d\)$", "", cells[0]) or var
            year, vals = cells[1], cells[2:]
        else:
            continue
        out["rows"].append({"variable": var, "year": year, "values": [_num(v) for v in vals]})
    return out


def calendar(http: Http) -> list[dict]:
    soup = BeautifulSoup(http.text(CAL), "lxml")
    main = soup.find("main") or soup
    text = clean(main.get_text(" "))
    out = []
    for m in re.finditer(r"(\d{2}/\d{2}/\d{4}) Governing Council of the ECB: monetary policy meeting[^()]*\(Day 2\)", text):
        d, mo, y = m.group(1).split("/")
        out.append({"date": f"{y}-{mo}-{d}"})
    return out


def speeches(http: Http) -> list[dict]:
    items = []
    for kind, url in FEEDS.items():
        feed = feedparser.parse(http.content(url))
        for e in feed.entries:
            title = clean(e.get("title"))
            link = _abs(e.get("link") or "")
            speaker, topic = None, title
            m = re.match(r"^([^:]{3,60}):\s*(.+)$", title)
            if m and not m.group(1).lower().startswith(("ecb", "eurosystem", "the ")):
                speaker, topic = m.group(1).strip(), m.group(2).strip()
            if "/press/key/" in link:
                k = "speech"
            elif "/press/inter/" in link:
                k = "interview"
            elif "/press/blog/" in link or kind == "blog":
                k = "blog"
            elif "/press/pr/" in link:
                k = "press release"
            else:
                k = kind
            if k == "blog" and not speaker:
                m2 = re.match(r"^([A-Z][\w\-’' ]+?):\s*(.+)$", title)
                if m2:
                    speaker, topic = m2.group(1), m2.group(2)
            items.append({"bank": "ecb", "kind": k, "speaker": speaker, "title": topic, "url": link,
                          "date": iso(parse_dt(e.get("published") or e.get("updated")))})
    return items


def speech_text(http: Http, url: str) -> str:
    if url.endswith(".pdf"):
        return ""
    soup = BeautifulSoup(http.text(url), "lxml")
    main = soup.select_one("main .section") or soup.find("main") or soup
    return clean(" ".join(p.get_text(" ") for p in main.find_all("p")))[:60000]


def _num(s: str):
    try:
        return float(s.replace("−", "-").replace("–", "-"))
    except (ValueError, AttributeError):
        return None
