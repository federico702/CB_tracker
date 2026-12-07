"""Federal Reserve: FOMC composition and rotation, meetings, statements and
votes, Summary of Economic Projections, official speeches. All from
federalreserve.gov."""
from __future__ import annotations

import re
from datetime import date

import feedparser
from bs4 import BeautifulSoup

from .common import Http, clean, frac_to_float, iso, parse_day, parse_dt

BASE = "https://www.federalreserve.gov"
FOMC = BASE + "/monetarypolicy/fomc.htm"
CAL = BASE + "/monetarypolicy/fomccalendars.htm"
BOARD = BASE + "/aboutthefed/bios/board/default.htm"
FEEDS = {
    "speech": BASE + "/feeds/speeches.xml",
    "testimony": BASE + "/feeds/testimony.xml",
}
PRESS_ALL = BASE + "/feeds/press_all.xml"
DISTRICTS = {
    "Boston": "boston", "New York": "new-york", "Philadelphia": "philadelphia",
    "Cleveland": "cleveland", "Richmond": "richmond", "Atlanta": "atlanta",
    "Chicago": "chicago", "St. Louis": "st-louis", "Minneapolis": "minneapolis",
    "Kansas City": "kansas-city", "Dallas": "dallas", "San Francisco": "san-francisco",
}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
MON3 = {k[:3]: v for k, v in MONTHS.items()}

_DATE = r"([A-Z][a-z]+ \d{1,2}, \d{4})"


def _abs(href: str) -> str:
    return href if href.startswith("http") else BASE + href


# ----------------------------------------------------------------- composition
def composition(http: Http, with_bios: bool = True) -> dict:
    soup = BeautifulSoup(http.text(FOMC), "lxml")
    out = {"source": FOMC, "fetched": iso(parse_dt("now")), "year": None, "members": [], "alternates": [], "rotation": {}}
    h_members = soup.find("h4", string=re.compile(r"\d{4} Committee Members"))
    if h_members:
        out["year"] = int(re.search(r"\d{4}", h_members.get_text()).group())
        for li in h_members.find_next("ul").find_all("li"):
            out["members"].append(_fomc_li(li))
    h_alt = soup.find("h4", string=re.compile(r"Alternate Members"))
    if h_alt:
        for li in h_alt.find_next("ul").find_all("li"):
            out["alternates"].append(_fomc_li(li))
    h_rot = soup.find("h4", string=re.compile(r"Rotation"))
    if h_rot:
        table = h_rot.find_next("table")
        rows = table.find_all("tr")
        years = [c.get_text(strip=True) for c in rows[0].find_all(["th", "td"])][1:]
        for tr in rows[1:]:
            cells = tr.find_all(["th", "td"])
            label = cells[0].get_text(" ", strip=True).lower()
            key = "alternates" if "alternate" in label else "members"
            for y, cell in zip(years, cells[1:]):
                banks = [b.strip(" †") for b in cell.get_text("|", strip=True).split("|")]
                banks = [b for b in banks if b and b != "†"]
                out["rotation"].setdefault(y, {})[key] = banks
    # Board of Governors with titles
    board = BeautifulSoup(http.text(BOARD), "lxml")
    out["board"] = []
    for a in board.select("#t4_nav a.list-group-item"):
        txt = clean(a.get_text())
        if "1914" in txt:
            continue
        name, _, title = txt.partition(",")
        entry = {"name": name.strip(), "title": title.strip() or "Governor", "url": _abs(a["href"])}
        if with_bios:
            try:
                entry.update(_board_bio(http, entry["url"]))
            except Exception as e:  # noqa: BLE001
                entry["bio_error"] = str(e)[:120]
        out["board"].append(entry)
    # Reserve Bank presidents
    out["presidents"] = []
    if with_bios:
        for bank, slug_ in DISTRICTS.items():
            url = f"{BASE}/aboutthefed/federal-reserve-system-{slug_}.htm"
            try:
                out["presidents"].append({"bank": bank, "url": url, **_district(http, url)})
            except Exception as e:  # noqa: BLE001
                out["presidents"].append({"bank": bank, "url": url, "error": str(e)[:120]})
    return out


def _fomc_li(li) -> dict:
    a = li.find("a")
    txt = clean(li.get_text(" "))
    name = clean(a.get_text()) if a else txt.split(",")[0]
    rest = [p.strip() for p in txt[len(name):].split(",") if p.strip()]
    inst = rest[0] if rest else ""
    role = ", ".join(rest[1:])
    return {"name": name, "institution": inst, "role": role, "url": _abs(a["href"]) if a else None}


def _board_bio(http: Http, url: str) -> dict:
    soup = BeautifulSoup(http.text(url), "lxml")
    art = soup.select_one("#article") or soup
    text = clean(art.get_text(" "))
    ends = re.findall(r"term ending (?:on )?(January 31, \d{4})", text)
    board_end = max(ends, key=lambda s: int(s[-4:])) if ends else None
    lead = re.search(r"four-year term ending (?:on )?" + _DATE, text)
    took = re.search(r"took office as (?:a )?member of the Board[^.]*? on " + _DATE, text) or \
        re.search(r"took office[^.]*? on " + _DATE, text)
    return {
        "board_term_end": parse_day(board_end) if board_end else None,
        "leadership_term_end": parse_day(lead.group(1)) if lead else None,
        "took_office": parse_day(took.group(1)) if took else None,
    }


def _district(http: Http, url: str) -> dict:
    soup = BeautifulSoup(http.text(url), "lxml")
    sec = soup.select_one("section.bio") or soup.select_one(".bio")
    if not sec:
        raise ValueError("no bio section")
    strong = sec.find("strong")
    em = sec.find("em")
    text = clean(sec.get_text(" "))
    took = re.search(r"took office (?:as [^.]*? )?on " + _DATE, text) or re.search(r"took office on " + _DATE, text)
    return {
        "name": clean(strong.get_text()) if strong else None,
        "title": clean(em.get_text()) if em else None,
        "took_office": parse_day(took.group(1)) if took else None,
    }


# ----------------------------------------------------------------- calendar
def calendar(http: Http) -> list[dict]:
    soup = BeautifulSoup(http.text(CAL), "lxml")
    meetings = []
    for h in soup.find_all("h4"):
        m = re.match(r"(\d{4}) FOMC Meetings", clean(h.get_text()))
        if not m:
            continue
        year = int(m.group(1))
        panel = h.find_parent(class_="panel")
        if panel is None:
            continue
        for row in panel.select(".fomc-meeting"):
            mo = row.select_one(".fomc-meeting__month")
            dt = row.select_one(".fomc-meeting__date")
            if not mo or not dt:
                continue
            day = _decision_day(year, clean(mo.get_text()), clean(dt.get_text()))
            if not day:
                continue
            links = {}
            for a in row.find_all("a"):
                href = a.get("href", "")
                if re.search(r"/pressreleases/monetary\d{8}a\.htm$", href):
                    links["statement"] = _abs(href)
                elif re.search(r"fomcprojtabl\d{8}\.htm$", href):
                    links["sep"] = _abs(href)
                elif re.search(r"fomcminutes\d{8}\.htm$", href):
                    links["minutes"] = _abs(href)
                elif "pres" in href and "conf" in href:
                    links["press_conference"] = _abs(href)
            meetings.append({
                "date": day,
                "sep": "*" in dt.get_text(),
                "unscheduled": "unscheduled" in row.get_text().lower(),
                **links,
            })
    meetings.sort(key=lambda m: m["date"])
    return meetings


def _decision_day(year: int, month_txt: str, day_txt: str) -> str | None:
    day_txt = day_txt.replace("*", "").strip()
    days = re.findall(r"\d+", day_txt)
    if not days:
        return None
    months = [MONTHS.get(p.lower()) or MON3.get(p.lower()[:3]) for p in re.split(r"[/\- ]", month_txt) if p]
    months = [m for m in months if m]
    if not months:
        return None
    last_day = int(days[-1])
    month = months[-1]
    if len(days) > 1 and int(days[-1]) < int(days[0]) and len(months) == 1:
        month = months[0] + 1
    try:
        return date(year, month, last_day).isoformat()
    except ValueError:
        return None


# ----------------------------------------------------------------- statements
_RANGE = re.compile(
    r"decided to (raise|lower|maintain) the target range for the federal funds rate"
    r"(?: by ([\d\-/‑]+) percentage point)?(?: to| at) ([\d\-/‑]+) to ([\d\-/‑]+) percent", re.I)
_TALLY = re.compile(r"by an? (\d+)\s*[–\-]\s*(\d+) vote")


def statement(http: Http, url: str) -> dict:
    soup = BeautifulSoup(http.text(url), "lxml")
    art = soup.select_one("#article") or soup
    paras = [clean(p.get_text(" ")) for p in art.find_all("p")]
    paras = [p for p in paras if p]
    date_txt = paras[0] if paras else ""
    body = [p for p in paras if not re.match(r"(For release at|For media inquiries|Implementation Note issued|"
                                              r"[A-Z][a-z]+ \d{1,2}, \d{4}$)", p)]
    text = " ".join(body)
    out = {"url": url, "date": parse_day(date_txt) or _date_from_url(url), "paragraphs": body}
    m = _RANGE.search(text.replace("‑", "-"))
    if m:
        verb = m.group(1).lower()
        out["action"] = {"raise": "hike", "lower": "cut", "maintain": "hold"}[verb]
        out["move_bp"] = round((frac_to_float(m.group(2)) or 0) * 100) * (1 if verb == "raise" else -1) if m.group(2) else 0
        lo, hi = frac_to_float(m.group(3)), frac_to_float(m.group(4))
        out["range"] = [lo, hi]
        out["midpoint"] = (lo + hi) / 2 if lo is not None and hi is not None else None
    t = _TALLY.search(text)
    if t:
        out["tally"] = f"{t.group(1)}–{t.group(2)}"
    vote_txt = " ".join(x for x in body if x.startswith("Voting"))
    voters_for, against = None, ""
    for part in re.split(r"(?=Voting against)", vote_txt):
        part = part.strip()
        mm = re.match(r"Voting for (?:the|this) (?:monetary policy )?action (?:were|was) (.+)$", part)
        if mm:
            voters_for = _split_names(mm.group(1).rstrip(". "))
        mm = re.match(r"Voting against (?:the|this) (?:monetary policy )?action (?:were|was) (.+)$", part)
        if mm:
            against = mm.group(1).rstrip(". ")
    out["voters_for"] = voters_for
    out["dissents"] = _dissents(against, out.get("action"))
    if voters_for is not None and "tally" not in out:
        out["tally"] = f"{len(voters_for)}–{len(out['dissents'])}"
    return out


def _date_from_url(url: str) -> str | None:
    m = re.search(r"(\d{4})(\d{2})(\d{2})", url)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _split_names(s: str) -> list[str]:
    s = re.sub(r",\s*(Chair|Chairman|Vice Chair|Vice Chairman)\b", "", s)
    parts = re.split(r";\s*(?:and\s+)?|,\s*and\s+|\s+and\s+", s)
    return [p.strip(" .;,") for p in parts if p.strip(" .;,")]


def _dissents(against: str, action: str | None) -> list[dict]:
    if not against:
        return []
    out = []
    for clause in re.split(r";\s*(?:and\s+)?", against):
        cm = re.match(r"(.+?),\s+who\s+(.+)$", clause.strip())
        if not cm:
            continue
        names = [n for n in re.split(r",\s*and\s+|,\s*|\s+and\s+", cm.group(1)) if n.strip()]
        pref = cm.group(2).strip()
        direction = _direction(pref, action)
        for n in names:
            out.append({"name": n.strip(), "preference": pref, "direction": direction})
    return out


def _direction(pref: str, action: str | None) -> str:
    p = pref.lower()
    if re.search(r"(raise|increase)", p):
        return "hawk"
    if re.search(r"(lower|reduce|cut)", p) and "easing bias" not in p:
        return "dove"
    if "easing bias" in p and ("not support" in p or "against" in p):
        return "hawk"
    if "no change" in p or "maintain" in p:
        return {"cut": "hawk", "hike": "dove"}.get(action or "", "other")
    return "other"


# ----------------------------------------------------------------- SEP
def sep(http: Http, url: str) -> dict:
    soup = BeautifulSoup(http.text(url), "lxml")
    tables = soup.find_all("table")
    out = {"url": url, "date": _date_from_url(url), "years": [], "median": {}, "prev_median": {},
           "central_tendency": {}, "range": {}, "dots": None}
    if tables:
        rows = [[clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])] for tr in tables[0].find_all("tr")]
        if len(rows) > 2:
            years = rows[1][:5] if len(rows[1]) >= 5 else rows[1]
            out["years"] = years
            n = len(years)
            last_var = None
            for r in rows[2:]:
                if not r or len(r) < 2:
                    continue
                label = re.sub(r"\d+$", "", r[0]).strip()
                vals = r[1:]
                if label.lower().endswith("projection") and last_var:
                    out["prev_median"][last_var] = [_num(v) for v in vals[:n]]
                    out["prev_label"] = label
                    continue
                if label.lower().startswith("memo"):
                    continue
                key = _sep_key(label)
                if not key:
                    continue
                last_var = key
                out["median"][key] = [_num(v) for v in vals[:n]]
                out["central_tendency"][key] = vals[n:2 * n]
                out["range"][key] = vals[2 * n:3 * n]
    for t in tables:
        first = t.find("tr")
        if not first:
            continue
        head = [clean(c.get_text(" ")) for c in first.find_all(["th", "td"])]
        if head and head[0].lower().startswith("midpoint of target range"):
            years = head[1:]
            levels = []
            for tr in t.find_all("tr")[1:]:
                cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
                if not cells or _num(cells[0]) is None:
                    continue
                counts = [int(c) if c.isdigit() else 0 for c in cells[1:1 + len(years)]]
                if any(counts):
                    levels.append({"level": _num(cells[0]), "counts": counts})
            out["dots"] = {"years": years, "levels": levels}
            break
    return out


def _sep_key(label: str) -> str | None:
    l = label.lower()
    if "real gdp" in l:
        return "gdp"
    if "unemployment" in l:
        return "unemployment"
    if l.startswith("core pce"):
        return "core_pce"
    if l.startswith("pce"):
        return "pce"
    if "federal funds" in l:
        return "fed_funds"
    return None


def _num(s: str):
    try:
        return float(s.replace("–", "-").strip())
    except (ValueError, AttributeError):
        return None


# ----------------------------------------------------------------- speeches
def speeches(http: Http) -> list[dict]:
    items = []
    for kind, url in FEEDS.items():
        feed = feedparser.parse(http.content(url))
        for e in feed.entries:
            title = clean(e.get("title"))
            speaker, _, topic = title.partition(",")
            dt = parse_dt(e.get("published") or e.get("updated"))
            items.append({
                "bank": "fed", "kind": kind, "speaker": speaker.strip(), "title": topic.strip() or title,
                "url": e.get("link"), "date": iso(dt), "venue": clean(e.get("summary"))[:200],
            })
    return items


def speech_text(http: Http, url: str) -> str:
    soup = BeautifulSoup(http.text(url), "lxml")
    art = soup.select_one("#article") or soup
    return clean(" ".join(p.get_text(" ") for p in art.find_all("p")))[:60000]
