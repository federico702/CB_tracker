"""Assemble the per-bank JSON consumed by the site: official composition merged
with researched profiles, votes, speeches with tone, news mentions, decisions,
statement redline, projections and upcoming changes."""
from __future__ import annotations

from datetime import date, timedelta

from . import boe, ecb, fed, tone
from .common import CURATED, DATA, Http, iso, load_json, norm, now_utc, parse_dt, save_json
from .diff import redline

NAMES = {"fed": "Federal Reserve", "ecb": "European Central Bank", "boe": "Bank of England"}
STANCE_LABELS = [(-1.25, "Dove"), (-0.5, "Leans dove"), (0.5, "Centrist"), (1.25, "Leans hawk"), (99, "Hawk")]


def stance_label(s):
    if s is None:
        return "Not placed"
    for cut, lab in STANCE_LABELS:
        if s < cut:
            return lab
    return "Hawk"


def _state(bank):
    return load_json(DATA / "state" / f"{bank}.json", {})


def _save_state(bank, st):
    save_json(DATA / "state" / f"{bank}.json", st, indent=None)


def _due(st, key, minutes, force):
    if force:
        return True
    last = parse_dt((st.get("_last") or {}).get(key))
    return last is None or now_utc() - last >= timedelta(minutes=minutes)


def _mark(st, key):
    st.setdefault("_last", {})[key] = iso(now_utc())


def _fl(name: str) -> tuple[str, str]:
    parts = norm(name).split()
    return (parts[0], parts[-1]) if parts else ("", "")


def _match(name: str, pool: list[dict]) -> dict | None:
    n = norm(name)
    for p in pool:
        if norm(p["name"]) == n or n in {norm(a) for a in p.get("aliases", [])}:
            return p
    sur = n.split()[-1] if n else ""
    cands = [p for p in pool if norm(p.get("surname") or p["name"].split()[-1]) == sur]
    if len(cands) == 1:
        return cands[0]
    # middle initials: "Jerome H. Powell" vs "Jerome Powell"
    first = n.split()[0] if n else ""
    cands = [p for p in pool if norm(p["name"]).split()[0] == first and norm(p["name"]).split()[-1] == sur]
    return cands[0] if cands else None


def _speech_items(http, st, items, members, text_fn, max_new=8):
    """Attach speeches to members and score their full text (new ones only)."""
    st.pop("speech_tone", None)  # v1 cache scored off-topic speeches; drop it
    cache = st.setdefault("speech_tone_v2", {})
    out = []
    new = 0
    for it in sorted(items, key=lambda x: x.get("date") or "", reverse=True):
        if not it.get("speaker"):
            continue
        m = _match(it["speaker"], members)
        if not m:
            continue
        url = it.get("url")
        if url not in cache and new < max_new and url:
            try:
                txt = text_fn(http, url)
            except Exception:  # noqa: BLE001
                txt = None
            if txt:
                cache[url] = tone.score(txt, min_policy_terms=6)
            new += 1
        # a speech whose text has not been read yet (or could not be) carries no
        # tone at all, rather than a verdict drawn from its title
        it = {**it, "member": m["id"], "tone": cache.get(url)}
        out.append(it)
    # keep the cache bounded
    if len(cache) > 600:
        for k in list(cache)[: len(cache) - 600]:
            cache.pop(k, None)
    return out


def _member_news(news: dict, member_id: str, limit=8):
    pool = news.get("items") or {}
    if news.get("by_member") is not None:
        items = [pool[i] for i in news["by_member"].get(member_id, []) if i in pool]
    else:
        items = [it for it in pool.values() if member_id in (it.get("members") or [])]
    items.sort(key=lambda it: it.get("published") or "", reverse=True)
    return [{k: it.get(k) for k in ("title", "url", "source", "published", "tone", "scoop")} for it in items[:limit]]


def _term_progress(since, end):
    try:
        s, e = date.fromisoformat(since), date.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    today = now_utc().date()
    tot = (e - s).days
    if tot <= 0:
        return None
    return {"pct": round(max(0, min(1, (today - s).days / tot)) * 100, 1), "days_left": (e - today).days}


def _finish_member(m, speeches, news, bank_votes):
    sp = [s for s in speeches if s["member"] == m["id"]][:10]
    nw = _member_news(news, m["id"])
    docs = [{"date": s["date"], "tone": s["tone"], "kind": s.get("kind")} for s in sp]
    docs += [{"date": n["published"], "tone": n["tone"], "kind": "headline"} for n in nw if n.get("tone")]
    m["speeches"] = [{k: s.get(k) for k in ("date", "kind", "title", "url", "venue", "tone")} for s in sp]
    m["news"] = nw
    m["tone"] = tone.aggregate(docs)
    m["stance_label"] = stance_label(m.get("stance"))
    m["votes"] = bank_votes.get(m["id"], [])
    end = m.get("leaving") or m.get("term_end")
    m["term"] = _term_progress(m.get("since"), end) if m.get("since") and end else None
    return m


# =========================================================================== Fed
def build_fed(http: Http, news: dict, implied: dict | None, force=False) -> dict:
    st = _state("fed")
    cur = load_json(CURATED / "fed.json", {})
    curated = cur.get("members", [])
    errors = {}
    # ---- composition (twice a day)
    if _due(st, "composition", 720, force) or "composition" not in st:
        try:
            st["composition"] = fed.composition(http)
            _mark(st, "composition")
        except Exception as e:  # noqa: BLE001
            errors["composition"] = str(e)[:200]
    comp = st.get("composition") or {}
    # ---- calendar + statements (hourly; statements cached forever)
    if _due(st, "calendar", 55, force) or "calendar" not in st:
        try:
            st["calendar"] = fed.calendar(http)
            _mark(st, "calendar")
        except Exception as e:  # noqa: BLE001
            errors["calendar"] = str(e)[:200]
    cal = st.get("calendar") or []
    today = now_utc().date().isoformat()
    stmts = st.setdefault("statements", {})
    past = [m for m in cal if m["date"] <= today and m.get("statement")][-12:]
    for m in past:
        if m["date"] not in stmts:
            try:
                stmts[m["date"]] = fed.statement(http, m["statement"])
            except Exception as e:  # noqa: BLE001
                errors["statement_" + m["date"]] = str(e)[:200]
    # meeting day: the statement link appears at 2pm ET, re-read calendar more often (handled by 55-min cadence)
    # ---- SEP (latest with an HTML table)
    seps = [m for m in cal if m.get("sep") and isinstance(m.get("sep"), str) and m["date"] <= today]
    if seps:
        latest = seps[-1]["sep"]
        if (st.get("sep") or {}).get("url") != latest:
            try:
                st["sep"] = fed.sep(http, latest)
            except Exception as e:  # noqa: BLE001
                errors["sep"] = str(e)[:200]
    # ---- speeches
    try:
        sp_raw = fed.speeches(http)
    except Exception as e:  # noqa: BLE001
        sp_raw, errors["speeches"] = [], str(e)[:200]

    # ---- members: official list = Board + 12 presidents (interim included).
    # A seat whose official page failed falls back to the researched profile.
    official = []
    board = comp.get("board", [])
    for b in board:
        official.append({"name": b["name"], "official_role": b.get("title"), "seat": "board", "url": b.get("url"),
                         "board_term_end": b.get("board_term_end"), "leadership_term_end": b.get("leadership_term_end"),
                         "took_office": b.get("took_office")})
    if not board:
        official += [{"name": c["name"], "seat": "board", "fallback": True} for c in curated if c.get("seat") == "board"]
    pres_by_bank = {p["bank"]: p for p in comp.get("presidents", []) if p.get("name")}
    for district in fed.DISTRICTS:
        p = pres_by_bank.get(district)
        if p:
            official.append({"name": p["name"], "official_role": p.get("title"), "seat": "president", "district": district,
                             "url": p.get("url"), "took_office": p.get("took_office")})
        else:
            c = next((c for c in curated if c.get("district") == district), None)
            if c:
                official.append({"name": c["name"], "seat": "president", "district": district, "fallback": True})
    year = comp.get("year") or now_utc().year
    voters_now = {_fl(x["name"]) for x in comp.get("members", [])}
    alt_now = {_fl(x["name"]) for x in comp.get("alternates", [])}
    rot = comp.get("rotation", {})
    next_year = str(int(year) + 1)
    next_banks = set((rot.get(next_year) or {}).get("members", []))

    members, seen = [], set()
    for o in official:
        c = _match(o["name"], curated)
        if c:
            m = dict(c)
            seen.add(c["id"])
        else:
            m = {"id": "fed-" + norm(o["name"]).split()[-1], "name": o["name"], "surname": o["name"].split()[-1],
                 "stance": None, "blurb": "New on the official roster: profile not yet researched.", "new": True,
                 "notes": [], "aliases": []}
        m["seat"] = o.get("seat") or m.get("seat")
        if o.get("district"):
            m["district"] = o["district"]
        if o.get("official_role"):
            m["official_role"] = o["official_role"]
        if o.get("url"):
            m["url"] = o["url"]
        if o.get("board_term_end"):
            m["term_end"] = o["board_term_end"]
        if o.get("leadership_term_end"):
            m["leadership_term_end"] = o["leadership_term_end"]
        if o.get("took_office") and not m.get("since"):
            m["since"] = o["took_office"]
        nn = _fl(o["name"])
        is_voter = nn in voters_now or (m["seat"] == "board")
        if m.get("district") == "New York":
            is_voter = True
        m["voter"] = bool(is_voter)
        m["alternate"] = nn in alt_now
        m["voter_next_year"] = m["seat"] == "board" or m.get("district") in next_banks
        members.append(m)
    departed = [c for c in curated if c["id"] not in seen and
                ((c.get("seat") == "board" and board) or (c.get("seat") == "president" and c.get("district") in pres_by_bank))]

    # ---- votes per member from statements
    roster = {_fl(x["name"]) for x in comp.get("members", [])}
    decisions = []
    votes_by_member: dict[str, list] = {}
    for d in sorted(stmts):
        s = stmts[d]
        if not s.get("action"):
            continue  # not a rate decision (e.g. strategy statement)
        decisions.append({"date": d, "action": s.get("action"), "move_bp": s.get("move_bp"), "range": s.get("range"),
                          "midpoint": s.get("midpoint"), "tally": s.get("tally"), "url": s.get("url"),
                          "dissents": s.get("dissents", [])})
        diss = {norm(x["name"]): x for x in s.get("dissents", [])}
        vf = {norm(n) for n in (s.get("voters_for") or [])}
        same_year_roster = roster if d[:4] == str(year) else set()
        for m in members:
            nn = norm(m["name"])
            key = next((k for k in diss if k.split()[-1] == nn.split()[-1] and k.split()[0] == nn.split()[0]), None)
            if key:
                v = {"date": d, "vote": diss[key]["direction"], "detail": diss[key]["preference"]}
            elif s.get("voters_for") is not None:
                hit = any(k.split()[-1] == nn.split()[-1] and k.split()[0] == nn.split()[0] for k in vf)
                v = {"date": d, "vote": "for" if hit else "nv"}
            elif same_year_roster:
                v = {"date": d, "vote": "for" if _fl(m["name"]) in same_year_roster else "nv"}
            else:
                v = {"date": d, "vote": "unknown"}
            v["action"] = s.get("action")
            votes_by_member.setdefault(m["id"], []).append(v)
    for k in votes_by_member:
        votes_by_member[k] = votes_by_member[k][-12:][::-1]

    speeches = _speech_items(http, st, sp_raw, members, fed.speech_text)
    members = [_finish_member(m, speeches, news, votes_by_member) for m in members]

    last = decisions[-1] if decisions else {}
    upcoming = [m for m in cal if m["date"] > today][:8]
    stmt_dates = sorted(d for d in stmts if stmts[d].get("action"))
    statement = None
    if len(stmt_dates) >= 2:
        a, b = stmts[stmt_dates[-2]], stmts[stmt_dates[-1]]
        statement = {"latest": {"date": stmt_dates[-1], "url": b.get("url"), "paragraphs": b.get("paragraphs")},
                     "previous": {"date": stmt_dates[-2], "url": a.get("url")},
                     "diff": redline(a.get("paragraphs") or [], b.get("paragraphs") or [])}
    rng = last.get("range")
    _mark(st, "build")
    _save_state("fed", st)
    return {
        "bank": "fed", "name": NAMES["fed"], "updated": iso(now_utc()),
        "policy": {"label": f"{_fmt(rng[0])}–{_fmt(rng[1])}%" if rng else None, "rate": last.get("midpoint"),
                   "instrument": "Fed funds target range", "last_decision": last,
                   "next_meeting": upcoming[0] if upcoming else None},
        "voting": {"year": year, "next_year": int(next_year), "next_year_banks": sorted(next_banks),
                   "rotation": rot, "alternates": comp.get("alternates", []),
                   "note": "All 7 governors and the New York Fed president vote every year; four of the other eleven presidents rotate annually."},
        "implied": implied,
        "members": members,
        "departed": [{"id": d["id"], "name": d["name"]} for d in departed],
        "decisions": decisions,
        "statement": statement,
        "projections": {"type": "sep", **(st.get("sep") or {})} if st.get("sep") else None,
        "calendar": upcoming,
        "changes": cur.get("changes", []),
        "scale": cur.get("scale"),
        "curated_asof": cur.get("asof"),
        "errors": errors,
        "sources": [fed.FOMC, fed.CAL, fed.BOARD, "https://www.federalreserve.gov/feeds/speeches.xml"],
    }


def _fmt(x):
    if x is None:
        return "?"
    return f"{x:.2f}".rstrip("0").rstrip(".") if x % 1 else f"{x:.2f}"


# =========================================================================== ECB
def build_ecb(http: Http, news: dict, implied: dict | None, force=False) -> dict:
    st = _state("ecb")
    cur = load_json(CURATED / "ecb.json", {})
    curated = cur.get("members", [])
    errors = {}
    if _due(st, "composition", 720, force) or "composition" not in st:
        try:
            st["composition"] = ecb.composition(http)
            st["rotation"] = ecb.voting_rotation(http)
            _mark(st, "composition")
        except Exception as e:  # noqa: BLE001
            errors["composition"] = str(e)[:200]
    comp = st.get("composition") or {}
    rot = (st.get("rotation") or {}).get("years", {})
    today = now_utc().date()
    if _due(st, "decisions", 55, force) or "decisions_index" not in st:
        try:
            st["decisions_index"] = ecb.decisions(http, [today.year - 1, today.year, today.year + 1])
            st["calendar"] = ecb.calendar(http)
            _mark(st, "decisions")
        except Exception as e:  # noqa: BLE001
            errors["decisions"] = str(e)[:200]
    dec_cache = st.setdefault("decisions", {})
    for d in (st.get("decisions_index") or [])[-10:]:
        if d["date"] not in dec_cache:
            try:
                dec_cache[d["date"]] = {"date": d["date"], **ecb.decision_text(http, d["url"])}
            except Exception as e:  # noqa: BLE001
                errors["decision_" + d["date"]] = str(e)[:200]
    if _due(st, "projections", 720, force) or "projections" not in st:
        try:
            st["projections"] = ecb.projections(http)
            _mark(st, "projections")
        except Exception as e:  # noqa: BLE001
            errors["projections"] = str(e)[:200]
    try:
        sp_raw = ecb.speeches(http)
    except Exception as e:  # noqa: BLE001
        sp_raw, errors["speeches"] = [], str(e)[:200]

    # voting this month and at the next meeting
    upcoming = [m for m in (st.get("calendar") or []) if m["date"] > today.isoformat()]
    next_meeting = upcoming[0]["date"] if upcoming else None
    year_rot = rot.get(str(today.year)) or {}
    nm_year_rot = rot.get(next_meeting[:4]) if next_meeting else None

    def has_vote(role, rot_year, month_idx):
        if not rot_year:
            return None
        if role in rot_year:
            return rot_year[role][month_idx]
        if "Executive Board" in role or "President of the ECB" in role or "Vice-President" in role:
            return True
        return None

    official = comp.get("members") or [{"name": c["name"], "role": c.get("role"), "executive_board": c.get("seat") == "eb"} for c in curated]
    members, seen = [], set()
    for o in official:
        c = _match(o["name"], curated)
        if c:
            m = dict(c)
            seen.add(c["id"])
        else:
            m = {"id": "ecb-" + norm(o["name"]).split()[-1], "name": o["name"], "surname": o["name"].split()[-1],
                 "stance": None, "blurb": "New on the official Governing Council list: profile not yet researched.",
                 "new": True, "notes": [], "aliases": [], "seat": "eb" if o.get("executive_board") else "ncb"}
        m["official_role"] = o.get("role")
        if o.get("url"):
            m["url"] = o["url"]
        role = o.get("role") or ""
        eb_role = "Members of the Executive Board of the ECB" if m.get("seat") == "eb" and "President" not in role else role
        if m.get("seat") == "eb" and "Vice-President" in role:
            eb_role = "Vice-President of the ECB"
        elif m.get("seat") == "eb" and role.startswith("President"):
            eb_role = "President of the ECB"
        m["voter"] = has_vote(eb_role, year_rot, today.month - 1)
        m["voter_next_meeting"] = has_vote(eb_role, nm_year_rot, int(next_meeting[5:7]) - 1) if next_meeting else None
        if m.get("voter") is None:
            m["voter"] = True if m.get("seat") == "eb" else None
        months = (year_rot or {}).get(eb_role)
        m["vote_months"] = months
        members.append(m)
    departed = [c for c in curated if c["id"] not in seen]

    decisions = []
    for d in sorted(dec_cache):
        x = dec_cache[d]
        decisions.append({"date": d, "action": x.get("action"), "move_bp": x.get("move_bp"), "dfr": x.get("dfr"),
                          "mro": x.get("mro"), "mlf": x.get("mlf"), "url": x.get("url")})
    speeches = _speech_items(http, st, sp_raw, members + cur.get("incoming", []), ecb.speech_text)
    members = [_finish_member(m, speeches, news, {}) for m in members]
    incoming = [_finish_member(dict(i), speeches, news, {}) for i in cur.get("incoming", [])]
    statement = None
    ds = sorted(dec_cache)
    if len(ds) >= 2:
        a, b = dec_cache[ds[-2]], dec_cache[ds[-1]]
        statement = {"latest": {"date": ds[-1], "url": b.get("url"), "paragraphs": b.get("paragraphs")},
                     "previous": {"date": ds[-2], "url": a.get("url")},
                     "diff": redline(a.get("paragraphs") or [], b.get("paragraphs") or [])}
    last = decisions[-1] if decisions else {}
    _mark(st, "build")
    _save_state("ecb", st)
    return {
        "bank": "ecb", "name": NAMES["ecb"], "updated": iso(now_utc()),
        "policy": {"label": f"{last['dfr']:.2f}%" if last.get("dfr") is not None else None, "rate": last.get("dfr"),
                   "instrument": "Deposit facility rate", "mro": last.get("mro"), "mlf": last.get("mlf"),
                   "last_decision": last, "next_meeting": upcoming[0] if upcoming else None},
        "voting": {"month": today.strftime("%B %Y"), "next_meeting": next_meeting, "rotation_years": sorted(rot),
                   "note": "Executive Board members always vote. NCB governors rotate monthly: the five largest economies share 4 votes, the other 16 governors share 11. Individual votes are not published."},
        "implied": implied,
        "members": members,
        "incoming": incoming,
        "departed": [{"id": d["id"], "name": d["name"]} for d in departed],
        "decisions": decisions,
        "statement": statement,
        "projections": {"type": "ecb_staff", **(st.get("projections") or {})} if st.get("projections") else None,
        "calendar": upcoming[:8],
        "changes": cur.get("changes", []),
        "scale": cur.get("scale"),
        "curated_asof": cur.get("asof"),
        "errors": errors,
        "sources": [ecb.GOVC, ecb.VOTING, ecb.PROJ, ecb.FEEDS["press"]],
    }


# =========================================================================== BoE
def build_boe(http: Http, news: dict, implied: dict | None, force=False) -> dict:
    st = _state("boe")
    cur = load_json(CURATED / "boe.json", {})
    curated = cur.get("members", [])
    errors = {}
    today = now_utc().date()
    if _due(st, "composition", 720, force) or "composition" not in st:
        try:
            st["composition"] = boe.composition(http)
            st["dates"] = boe.mpc_dates(http)
            _mark(st, "composition")
        except Exception as e:  # noqa: BLE001
            errors["composition"] = str(e)[:200]
    dates = st.get("dates") or []
    mpc_today = any(d["date"] == today.isoformat() for d in dates)
    if _due(st, "votes", 30 if mpc_today else 360, force) or "votes" not in st:
        try:
            st["votes"] = boe.votes(http)
            _mark(st, "votes")
        except Exception as e:  # noqa: BLE001
            errors["votes"] = str(e)[:200]
    mps_cache = st.setdefault("mps", {})
    past = [d["date"] for d in dates if d["date"] <= today.isoformat()][-6:]
    for d in past:
        if d not in mps_cache:
            try:
                r = boe.mps(http, d)
                if r:
                    mps_cache[d] = r
            except Exception as e:  # noqa: BLE001
                errors["mps_" + d] = str(e)[:200]
    if _due(st, "mpr", 720, force) or "mpr" not in st:
        try:
            st["mpr"] = boe.mpr(http)
            _mark(st, "mpr")
        except Exception as e:  # noqa: BLE001
            errors["mpr"] = str(e)[:200]
    try:
        sp_raw = boe.speeches(http)
    except Exception as e:  # noqa: BLE001
        sp_raw, errors["speeches"] = [], str(e)[:200]

    comp = st.get("composition") or {}
    official = comp.get("members") or [{"name": c["name"], "role": c.get("role")} for c in curated]
    members, seen = [], set()
    for o in official:
        c = _match(o["name"], curated)
        if c:
            m = dict(c)
            seen.add(c["id"])
        else:
            m = {"id": "boe-" + norm(o["name"]).split()[-1], "name": o["name"], "surname": o["name"].split()[-1],
                 "stance": None, "blurb": "New on the official MPC list: profile not yet researched.", "new": True,
                 "notes": [], "aliases": [], "seat": "external" if "External" in (o.get("role") or "") else "internal"}
        m["official_role"] = o.get("role")
        if o.get("url"):
            m["url"] = o["url"]
        if o.get("term_start"):
            m["since"] = m.get("since") or o["term_start"]
        if o.get("term_end"):
            m["term_end"] = o["term_end"]
        m["voter"] = True
        members.append(m)
    departed = [c for c in curated if c["id"] not in seen]

    vt = st.get("votes") or {"meetings": []}
    votes_by_member: dict[str, list] = {}
    decisions = []
    for mt in vt["meetings"]:
        dissents = []
        for nm, v in mt["votes"].items():
            direction = boe.vote_direction(v, mt["rate"])
            mm = _match(nm, members)
            if direction in ("hawk", "dove"):
                dissents.append({"name": nm, "direction": direction, "preference": f"voted for {v:.2f}%" if isinstance(v, float) else str(v)})
            if mm:
                votes_by_member.setdefault(mm["id"], []).append({"date": mt["date"], "vote": direction, "action": mt["action"],
                                                                "detail": f"{v:.2f}%" if isinstance(v, float) else str(v)})
        decisions.append({"date": mt["date"], "action": mt["action"], "rate": mt["rate"], "prev_rate": mt.get("prev_rate"),
                          "move_bp": round((mt["rate"] - (mt.get("prev_rate") or mt["rate"])) * 100), "tally": mt["tally"],
                          "dissents": dissents})
    for k in votes_by_member:
        votes_by_member[k] = votes_by_member[k][-12:][::-1]
    speeches = _speech_items(http, st, sp_raw, members, boe.speech_text)
    members = [_finish_member(m, speeches, news, votes_by_member) for m in members]
    ms = sorted(mps_cache)
    statement = None
    if len(ms) >= 2:
        a, b = mps_cache[ms[-2]], mps_cache[ms[-1]]
        statement = {"latest": {"date": ms[-1], "url": b.get("url"), "paragraphs": b.get("paragraphs"), "vote_detail": b.get("vote_detail")},
                     "previous": {"date": ms[-2], "url": a.get("url")},
                     "diff": redline(a.get("paragraphs") or [], b.get("paragraphs") or [])}
    last = decisions[-1] if decisions else {}
    if ms and last and ms[-1] > last.get("date", ""):
        # spreadsheet not yet updated after a meeting: surface the MPS headline instead
        last = {**last, "pending_spreadsheet": True}
    upcoming = [d for d in dates if d["date"] > today.isoformat()][:8]
    _mark(st, "build")
    _save_state("boe", st)
    return {
        "bank": "boe", "name": NAMES["boe"], "updated": iso(now_utc()),
        "policy": {"label": f"{last['rate']:.2f}%" if last.get("rate") is not None else None, "rate": last.get("rate"),
                   "instrument": "Bank Rate", "last_decision": last, "next_meeting": upcoming[0] if upcoming else None},
        "voting": {"note": "All nine MPC members vote at every meeting; individual votes are published with the minutes."},
        "implied": implied,
        "members": members,
        "departed": [{"id": d["id"], "name": d["name"]} for d in departed],
        "decisions": decisions,
        "statement": statement,
        "projections": {"type": "boe_mpr", **(st.get("mpr") or {})} if st.get("mpr") else None,
        "calendar": upcoming,
        "changes": cur.get("changes", []),
        "scale": cur.get("scale"),
        "curated_asof": cur.get("asof"),
        "errors": errors,
        "sources": [boe.MPC, boe.VOTES_XLSX, boe.DATES, boe.FEEDS["speech"]],
    }


def member_index_input() -> dict:
    """Names/aliases for news tagging, from curated files (official additions are
    picked up after the first build via data/{bank}.json)."""
    out = {}
    for bank in ("fed", "ecb", "boe"):
        cur = load_json(CURATED / f"{bank}.json", {})
        people = list(cur.get("members", [])) + list(cur.get("incoming", []))
        built = load_json(DATA / f"{bank}.json", {}) or {}
        known = {p["id"] for p in people}
        for m in built.get("members", []):
            if m.get("id") not in known and m.get("name"):
                people.append({"id": m["id"], "name": m["name"], "aliases": [], "ambiguous": True})
        out[bank] = people
    return out
