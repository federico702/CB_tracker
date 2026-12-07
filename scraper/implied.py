"""Market-implied policy paths.

Source: centralbank.watch bank pages (data licensed CC BY 4.0; robots.txt allows
these pages). Each page lists, meeting by meeting, the move priced for that
meeting, the implied policy-rate level and the cumulative probability of the rate
being higher/same/lower than today. ECB and BoE pages also embed the implied path
today, one week ago and four weeks ago with an uncertainty band.

We keep our own daily snapshots (history) so that the Fed page, which has no
embedded past paths, still gets 1-week / 4-week comparison curves over time.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from bs4 import BeautifulSoup

from .common import DATA, Http, clean, iso, load_json, now_utc, parse_day, pct, save_json

PAGES = {
    "fed": "https://centralbank.watch/federal-reserve/",
    "ecb": "https://centralbank.watch/european-central-bank/",
    "boe": "https://centralbank.watch/bank-of-england/",
}
RATEPROB = {
    "fed": "https://rateprobability.com/fed",
    "ecb": "https://rateprobability.com/ecb",
    "boe": "https://rateprobability.com/boe",
}

_OBJ = re.compile(r"\{([^{}]*)\}")
_KV = re.compile(r'(\w+):("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:e-?\d+)?|true|false|null)')


def _js_objects(arr_src: str) -> list[dict]:
    out = []
    for m in _OBJ.finditer(arr_src):
        obj = {}
        for k, v in _KV.findall(m.group(1)):
            if v.startswith('"'):
                obj[k] = v[1:-1]
            elif v in ("true", "false"):
                obj[k] = v == "true"
            elif v == "null":
                obj[k] = None
            else:
                obj[k] = float(v)
        out.append(obj)
    return out


def _embedded_paths(html: str) -> dict:
    """Pull todayPath / oneWeekPath / fourWeekPath arrays out of inline JS."""
    paths = {}
    for key, name in (("todayPath", "today"), ("oneWeekPath", "one_week"), ("fourWeekPath", "four_week")):
        m = re.search(key + r":\[(.*?)\]", html, re.S)
        if not m:
            continue
        pts = []
        for o in _js_objects(m.group(1)):
            if "date" not in o or o.get("rate") is None:
                continue
            pts.append({
                "date": o["date"],
                "rate": round(o["rate"], 4),
                "lower": round(o["rateLower"], 4) if o.get("rateLower") is not None else None,
                "upper": round(o["rateUpper"], 4) if o.get("rateUpper") is not None else None,
                "mean_change_bp": o.get("meanChangeBps"),
                "modal_change_bp": o.get("modalChangeBps"),
                "modal_prob": o.get("modalProbability"),
            })
        if pts:
            paths[name] = pts
    m = re.search(r"currentRate:(-?\d+(?:\.\d+)?)", html)
    if m:
        paths["_current"] = float(m.group(1))
    return paths


def parse_page(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for row in soup.select(".cbw-row"):
        d = row.select_one(".cbw-row-date")
        if not d:
            continue
        day = parse_day(clean(d.get_text()))
        move_pct = row.select_one(".cbw-move-pct")
        move_step = row.select_one(".cbw-move-step")
        level = row.select_one(".cbw-exp-big")
        chips = {}
        for chip in row.select(".cbw-chip"):
            txt = clean(chip.get_text()).lower()
            for k in ("higher", "same", "lower"):
                if txt.startswith(k):
                    chips[k] = pct(txt)
        step_txt = clean(move_step.get_text()) if move_step else ""
        step = pct(step_txt)
        rows.append({
            "date": day,
            "move_prob": pct(move_pct.get_text()) if move_pct else None,
            "move_bp": step,
            "direction": "hike" if (step or 0) > 0.5 else "cut" if (step or 0) < -0.5 else "hold",
            "level": pct(level.get_text()) if level else None,
            "p_higher": chips.get("higher"),
            "p_same": chips.get("same"),
            "p_lower": chips.get("lower"),
        })
    headline = soup.select_one(".cbw-headline-main")
    asof = soup.select_one(".data-as-of-label")
    head_txt = clean(headline.get_text()) if headline else ""
    total = re.search(r"([-\d.]+)\s*bp of (tightening|easing)", head_txt)
    total_bp = None
    if total:
        total_bp = float(total.group(1)) * (1 if total.group(2) == "tightening" else -1)
    return {
        "as_of": parse_day(clean(asof.get_text())) if asof else None,
        "headline": head_txt,
        "total_bp": total_bp,
        "meetings": [r for r in rows if r["date"]],
        "paths": _embedded_paths(html),
    }


def _history_path(bank):
    return DATA / "history" / f"implied_{bank}.json"


def _closest(history: list[dict], target: date, max_gap_days: int = 4):
    best, gap = None, None
    for snap in history:
        try:
            d = date.fromisoformat(snap["as_of"])
        except (KeyError, ValueError, TypeError):
            continue
        g = abs((d - target).days)
        if g <= max_gap_days and (gap is None or g < gap):
            best, gap = snap, g
    return best


def run(http: Http, policy_rates: dict[str, float | None]) -> dict:
    """Fetch all three pages. policy_rates: official current rate per bank (Fed:
    midpoint of target range) used for the relative (bp vs current) path."""
    out = {}
    for bank, url in PAGES.items():
        html = http.text(url)
        parsed = parse_page(html)
        if not parsed["meetings"]:
            raise ValueError(f"no meetings parsed for {bank}")
        current = policy_rates.get(bank)
        if current is None:
            current = parsed["paths"].get("_current")
        for m in parsed["meetings"]:
            m["vs_current_bp"] = round((m["level"] - current) * 100, 1) if (current is not None and m["level"] is not None) else None
        paths = {k: v for k, v in parsed["paths"].items() if not k.startswith("_")}
        # ---- our own history (one snapshot per as_of date)
        hist = load_json(_history_path(bank), [])
        snap = {"as_of": parsed["as_of"] or now_utc().date().isoformat(), "fetched": iso(now_utc()),
                "current": current, "path": [{"date": m["date"], "level": m["level"], "move_prob": m["move_prob"], "move_bp": m["move_bp"]} for m in parsed["meetings"]]}
        hist = [h for h in hist if h.get("as_of") != snap["as_of"]] + [snap]
        hist = sorted(hist, key=lambda h: h["as_of"])[-200:]
        save_json(_history_path(bank), hist, indent=None)
        # derive comparison paths from our history when the page has none
        asof = date.fromisoformat(snap["as_of"])
        for name, days in (("one_week", 7), ("four_week", 28)):
            if name in paths:
                continue
            past = _closest(hist, asof - timedelta(days=days))
            if past and past["as_of"] != snap["as_of"]:
                paths[name] = [{"date": p["date"], "rate": p["level"]} for p in past["path"] if p.get("level") is not None]
                paths[name + "_as_of"] = past["as_of"]
        if "today" not in paths:
            paths["today"] = [{"date": m["date"], "rate": m["level"]} for m in parsed["meetings"] if m["level"] is not None]
        # next-meeting pricing history for a sparkline (last 90 snapshots)
        spark = []
        for h in hist[-120:]:
            nxt = next((p for p in h["path"] if p["date"] and p["date"] >= h["as_of"]), None)
            if nxt and nxt.get("move_bp") is not None:
                spark.append({"as_of": h["as_of"], "meeting": nxt["date"], "move_bp": nxt["move_bp"], "level": nxt["level"]})
        out[bank] = {
            "source": "centralbank.watch",
            "source_url": url,
            "license": "CC BY 4.0",
            "compare_url": RATEPROB[bank],
            "as_of": parsed["as_of"],
            "fetched": iso(now_utc()),
            "current": current,
            "headline": parsed["headline"],
            "total_bp": parsed["total_bp"],
            "meetings": parsed["meetings"],
            "paths": paths,
            "next_meeting_history": spark,
        }
    return out
