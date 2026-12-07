"""Bank of England: MPC composition and terms, the official MPC voting history
spreadsheet, Monetary Policy Summaries, Monetary Policy Report projections, MPC
dates and speeches. All from bankofengland.co.uk."""
from __future__ import annotations

import io
import re
from datetime import date

import feedparser
from bs4 import BeautifulSoup

from .common import Http, clean, excel_serial_to_date, iso, now_utc, parse_day, parse_dt

BASE = "https://www.bankofengland.co.uk"
MPC = BASE + "/about/people/monetary-policy-committee"
VOTES_XLSX = BASE + "/-/media/boe/files/monetary-policy-summary-and-minutes/mpcvoting.xlsx"
DATES = BASE + "/monetary-policy/upcoming-mpc-dates"
MPS = BASE + "/monetary-policy-summary-and-minutes/{year}/{month}-{year}"
MPR = BASE + "/monetary-policy-report/{year}/{month}-{year}"
FEEDS = {"speech": BASE + "/rss/speeches", "news": BASE + "/rss/news"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
_D = r"(\d{1,2} [A-Z][a-z]+ \d{4})"


def composition(http: Http, with_bios: bool = True) -> dict:
    soup = BeautifulSoup(http.text(MPC), "lxml")
    members = []
    for a in soup.select("a.person-cta"):
        h3, p = a.find("h3"), a.find("p")
        if not h3:
            continue
        name = re.sub(r"^(Dr|Professor|Prof\.?|Sir|Dame|Ms|Mr)\s+", "", clean(h3.get_text()))
        url = BASE + a["href"] if a["href"].startswith("/") else a["href"]
        m = {"name": name, "display_name": clean(h3.get_text()), "role": clean(p.get_text()) if p else "", "url": url}
        if with_bios:
            try:
                m.update(_bio(http, url))
            except Exception as e:  # noqa: BLE001
                m["bio_error"] = str(e)[:120]
        members.append(m)
    return {"source": MPC, "members": members}


def _bio(http: Http, url: str) -> dict:
    text = clean(BeautifulSoup(http.text(url), "lxml").get_text(" "))
    m = re.search(r"Term of appointment:?\s*" + _D + r"\s*(?:-|–|to)\s*" + _D, text)
    if not m:
        return {}
    return {"term_start": parse_day(m.group(1)), "term_end": parse_day(m.group(2))}


def votes(http: Http, keep: int = 24) -> dict:
    """Parse the official MPC voting history spreadsheet (one column per member,
    one row per meeting, cell = Bank Rate the member voted for)."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(http.content(VOTES_XLSX)), read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    header_idx = next(i for i, r in enumerate(rows) if any(isinstance(c, str) and c.strip() == "Current members" for c in r))
    header = rows[header_idx]
    names = {}
    for j, c in enumerate(header):
        if isinstance(c, str) and c.strip() and c.strip() not in ("Current members", "Past members"):
            names[j] = clean(c.replace("\r", " ").replace("\n", " "))
    current = []
    j0 = header.index(next(c for c in header if isinstance(c, str) and c.strip() == "Current members"))
    for j in range(j0 + 1, len(header)):
        c = header[j]
        if isinstance(c, str) and c.strip() == "Past members":
            break
        if j in names:
            current.append(names[j])
    meetings = []
    prev_rate = None
    for r in rows[header_idx + 1:]:
        d, rate = (r[1] if len(r) > 1 else None), (r[2] if len(r) > 2 else None)
        day = None
        if isinstance(d, (int, float)):
            day = excel_serial_to_date(d)
        elif hasattr(d, "year"):
            day = d.date().isoformat() if hasattr(d, "date") else d.isoformat()
        if not day or not isinstance(rate, (int, float)):
            if isinstance(rate, (int, float)):
                prev_rate = rate
            continue
        mv = {}
        for j, nm in names.items():
            v = r[j] if j < len(r) else None
            if isinstance(v, (int, float)):
                mv[nm] = round(v * 100, 3)
            elif isinstance(v, str) and v.strip():
                mv[nm] = v.strip()
        rate_pct = round(rate * 100, 3)
        action = "hold"
        if prev_rate is not None:
            action = "hike" if rate > prev_rate + 1e-9 else "cut" if rate < prev_rate - 1e-9 else "hold"
        meetings.append({"date": day, "rate": rate_pct, "prev_rate": round(prev_rate * 100, 3) if prev_rate is not None else None,
                         "action": action, "votes": mv})
        prev_rate = rate
    for m in meetings:
        n_for = sum(1 for v in m["votes"].values() if isinstance(v, float) and abs(v - m["rate"]) < 1e-6)
        m["tally"] = f"{n_for}–{len(m['votes']) - n_for}"
        for nm, v in m["votes"].items():
            pass
    return {"source": VOTES_XLSX, "current_members": current, "meetings": meetings[-keep:]}


def vote_direction(member_rate, decided: float) -> str:
    if isinstance(member_rate, str):
        return {"decrease": "dove", "increase": "hawk"}.get(member_rate.lower(), "other")
    if member_rate is None:
        return "absent"
    if abs(member_rate - decided) < 1e-6:
        return "for"
    return "hawk" if member_rate > decided else "dove"


def mpc_dates(http: Http) -> list[dict]:
    text = clean(BeautifulSoup(http.text(DATES), "lxml").get_text(" "))
    out = []
    parts = re.split(r"(\d{4}) (?:confirmed|provisional) dates", text)
    # parts = [pre, year, body, year, body, ...]
    for i in range(1, len(parts) - 1, 2):
        year = int(parts[i])
        body = parts[i + 1]
        for m in re.finditer(r"(?:Monday|Tuesday|Wednesday|Thursday|Friday)\s+(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|November|December)\b", body):
            mon = MONTHS.index(m.group(2).lower()) + 1
            try:
                d = date(year, mon, int(m.group(1))).isoformat()
            except ValueError:
                continue
            seg = body[m.end(): m.end() + 120]
            out.append({"date": d, "mpr": "Monetary Policy Report" in seg.split("Thursday")[0]})
    uniq = {}
    for d in out:
        uniq.setdefault(d["date"], d)
    return sorted(uniq.values(), key=lambda x: x["date"])


def mps(http: Http, day: str) -> dict | None:
    """Monetary Policy Summary for the announcement date `day` (YYYY-MM-DD)."""
    y, m, _ = day.split("-")
    url = MPS.format(year=y, month=MONTHS[int(m) - 1])
    r = http.get(url)
    if getattr(r, "status_code", 500) >= 400:
        return None
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = "utf-8"
    soup = BeautifulSoup(r.text, "lxml")
    main = soup.find("main") or soup
    start = next((h for h in main.find_all("h2") if clean(h.get_text()).startswith("Monetary Policy Summary")), None)
    if not start:
        return None
    paras, votes_txt = [], None
    for el in start.find_all_next(["p", "h2"]):
        if el.name == "h2":
            break
        t = clean(el.get_text(" "))
        if t:
            paras.append(t)
    for p in main.find_all("p"):
        t = clean(p.get_text(" "))
        if re.search(r"voted in favour of the proposition", t):
            votes_txt = re.sub(r"^\d+:\s*", "", t)
    return {"url": url, "date": day, "title": clean(start.get_text()), "paragraphs": paras, "vote_detail": votes_txt}


def mpr(http: Http, today: date | None = None) -> dict | None:
    """Find the latest Monetary Policy Report and parse the central projection table."""
    today = today or now_utc().date()
    y, mth = today.year, today.month
    for _ in range(14):
        url = MPR.format(year=y, month=MONTHS[mth - 1])
        r = http.get(url)
        if getattr(r, "status_code", 500) < 400 and "Monetary Policy Report" in r.text[:200000]:
            parsed = _mpr_table(r.text)
            if parsed:
                parsed.update({"url": url, "date": f"{y}-{mth:02d}", "title": f"Monetary Policy Report – {MONTHS[mth - 1].title()} {y}"})
                return parsed
        mth -= 1
        if mth == 0:
            y, mth = y - 1, 12
    return None


def _mpr_table(html: str) -> dict | None:
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all("table"):
        txt = clean(t.get_text(" "))
        if "CPI inflation" in txt and "Bank Rate" in txt and re.search(r"20\d\d Q\d", txt):
            trs = t.find_all("tr")
            head = [clean(c.get_text(" ")) for c in trs[0].find_all(["th", "td"])]
            cols = [h for h in head if re.match(r"20\d\d Q\d", h)]
            rows, section = [], None
            caption = ""
            cap_el = t.find_previous(string=re.compile(r"^Table [\w.]+:"))
            if cap_el:
                caption = clean(cap_el)
            for tr in trs[1:]:
                cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
                if len(cells) == 1:
                    section = cells[0]
                    continue
                if section and "central" not in section.lower():
                    continue
                name = re.sub(r"\s*\(\s*[a-z]\s*\)$", "", cells[0])
                vals, prev = [], []
                for c in cells[1:1 + len(cols)]:
                    m = re.match(r"(-?[\d.]+)(?:\s*\((-?[\d.]+)\))?", c)
                    vals.append(float(m.group(1)) if m else None)
                    prev.append(float(m.group(2)) if m and m.group(2) else None)
                rows.append({"variable": name, "values": vals, "previous": prev})
            return {"caption": caption, "columns": cols, "rows": rows}
    return None


def speeches(http: Http) -> list[dict]:
    items = []
    feed = feedparser.parse(http.content(FEEDS["speech"]))
    for e in feed.entries:
        title = clean(e.get("title"))
        m = re.match(r"^(.*?)\s*[-–−]\s*(speech|remarks|panel remarks|lecture)\s+by\s+(.+)$", title, re.I)
        speaker, topic = (m.group(3), m.group(1)) if m else (None, title)
        items.append({"bank": "boe", "kind": "speech", "speaker": speaker, "title": topic,
                      "url": e.get("link"), "date": iso(parse_dt(e.get("published") or e.get("updated"))),
                      "venue": clean(e.get("summary"))[:200]})
    return items


def speech_text(http: Http, url: str) -> str:
    soup = BeautifulSoup(http.text(url), "lxml")
    main = soup.find("main") or soup
    return clean(" ".join(p.get_text(" ") for p in main.find_all("p")))[:60000]
