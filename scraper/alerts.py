"""Alerts: 'sources say' scoops, sharp moves in next-meeting pricing, new policy
decisions and changes to committee membership. Delivered by ntfy push and/or
SMTP email when the corresponding secrets are set; always logged to
data/alerts.json for the site."""
from __future__ import annotations

import os
import smtplib
from datetime import timedelta
from email.message import EmailMessage

import requests

from .common import DATA, iso, load_json, now_utc, parse_dt, save_json

BANK_TAG = {"fed": "FED", "ecb": "ECB", "boe": "BOE"}
PRICING_BP = float(os.environ.get("ALERT_PRICING_BP", "7"))
MAX_PER_RUN = int(os.environ.get("ALERT_MAX_PER_RUN", "8"))
SITE_URL = os.environ.get("SITE_URL", "")


def detect(banks: dict, news: dict) -> list[dict]:
    st = load_json(DATA / "state" / "alerts.json", {})
    first_run = not st
    now = now_utc()
    out = []
    # ---- pricing
    pr = st.setdefault("pricing", {})
    for b, d in banks.items():
        imp = d.get("implied") or {}
        today = now.date().isoformat()
        nxt = next((m for m in imp.get("meetings", []) if m.get("date") and m["date"] >= today), None)
        if not nxt or nxt.get("vs_current_bp") is None:
            continue
        base = pr.get(b)
        cur = {"meeting": nxt["date"], "bp": nxt["vs_current_bp"], "prob": nxt.get("move_prob"), "dir": nxt.get("direction")}
        if base is None or base.get("meeting") != nxt["date"]:
            pr[b] = cur
            continue
        delta = cur["bp"] - base["bp"]
        if abs(delta) >= PRICING_BP:
            out.append({"bank": b, "type": "pricing", "key": f"pricing:{b}:{nxt['date']}:{cur['bp']}",
                        "title": f"{BANK_TAG[b]}: {nxt['date']} meeting now prices {cur['bp']:+.0f}bp ({delta:+.0f}bp)",
                        "body": f"Probability of a move: {cur['prob']}%. Previous alert level: {base['bp']:+.0f}bp.",
                        "url": imp.get("source_url")})
            pr[b] = cur
    # ---- decisions
    dec = st.setdefault("decisions", {})
    for b, d in banks.items():
        last = (d.get("policy") or {}).get("last_decision") or {}
        if not last.get("date"):
            continue
        if dec.get(b) and last["date"] > dec[b]:
            dis = ", ".join(f"{x['name']} ({x['direction']})" for x in last.get("dissents") or [])
            out.append({"bank": b, "type": "decision", "key": f"decision:{b}:{last['date']}",
                        "title": f"{BANK_TAG[b]} decision: {last.get('action', '?')} {last.get('move_bp', 0):+d}bp" + (f", vote {last['tally']}" if last.get("tally") else ""),
                        "body": ("Dissents: " + dis) if dis else "No dissents.", "url": last.get("url")})
        dec[b] = last["date"]
    # ---- membership changes
    mem = st.setdefault("members", {})
    for b, d in banks.items():
        ids = sorted(m["id"] for m in d.get("members", []))
        if mem.get(b) and ids != mem[b]:
            added = sorted(set(ids) - set(mem[b]))
            removed = sorted(set(mem[b]) - set(ids))
            out.append({"bank": b, "type": "membership", "key": f"members:{b}:{'|'.join(ids)}",
                        "title": f"{BANK_TAG[b]} committee change",
                        "body": f"Added: {', '.join(added) or '-'}; removed: {', '.join(removed) or '-'}",
                        "url": None})
        mem[b] = ids
    # ---- news scoops
    sent = st.setdefault("sent", {})
    items = news.get("items") or {}
    for c in news.get("clusters") or []:
        if not c["flags"].get("scoop"):
            continue
        first = parse_dt(c.get("first_published"))
        if not first or now - first > timedelta(hours=8):
            continue
        key = f"scoop:{c['id']}"
        if key in sent:
            continue
        lead = items.get(c["lead"]) or {}
        only = " (only source so far)" if c["flags"].get("single") else f" ({c['n_outlets']} outlets)"
        for b in c["banks"]:
            out.append({"bank": b, "type": "scoop", "key": key,
                        "title": f"{BANK_TAG[b]} scoop: {lead.get('title', '')}",
                        "body": f"{lead.get('source', '')}{only}", "url": lead.get("url")})
            break
    # dedupe + cap
    final, seen = [], set()
    for a in out:
        if a["key"] in seen or a["key"] in sent:
            continue
        seen.add(a["key"])
        final.append(a)
    final = final[:MAX_PER_RUN]
    if first_run:
        final = []  # establish baselines silently
    for a in final:
        sent[a["key"]] = iso(now)
    # bound the sent map
    if len(sent) > 2000:
        for k in sorted(sent, key=sent.get)[: len(sent) - 2000]:
            sent.pop(k)
    save_json(DATA / "state" / "alerts.json", st, indent=None)
    return final


SMTP_BY_DOMAIN = {
    "icloud.com": "smtp.mail.me.com", "me.com": "smtp.mail.me.com", "mac.com": "smtp.mail.me.com",
    "gmail.com": "smtp.gmail.com", "googlemail.com": "smtp.gmail.com",
    "outlook.com": "smtp-mail.outlook.com", "hotmail.com": "smtp-mail.outlook.com", "live.com": "smtp-mail.outlook.com",
    "yahoo.com": "smtp.mail.yahoo.com",
}


def email_settings() -> tuple[str | None, str | None]:
    """(SMTP host, recipient). Only SMTP_USER and SMTP_PASSWORD are required: the
    server follows from the address for iCloud, Gmail, Outlook and Yahoo, and the
    alerts go to that same address unless ALERT_EMAIL_TO says otherwise."""
    user = (os.environ.get("SMTP_USER") or "").strip()
    host = (os.environ.get("SMTP_HOST") or "").strip() or SMTP_BY_DOMAIN.get(user.rpartition("@")[2].lower())
    to = (os.environ.get("ALERT_EMAIL_TO") or "").strip() or user or None
    if not (host and to and (user or os.environ.get("SMTP_HOST"))):
        return None, None
    return host, to


def deliver(alerts: list[dict]) -> dict:
    res = {"ntfy": None, "email": None}
    if not alerts:
        return res
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        ok = 0
        for a in alerts:
            try:
                headers = {"Title": a["title"][:200].encode("utf-8"), "Tags": a["type"],
                           "Priority": "high" if a["type"] in ("decision", "scoop") else "default"}
                if a.get("url"):
                    headers["Click"] = a["url"]
                r = requests.post(f"{server}/{topic}", data=(a.get("body") or "").encode("utf-8"),
                                  headers=headers, timeout=15)
                ok += r.status_code < 300
            except requests.RequestException:
                pass
        res["ntfy"] = ok
    host, to = email_settings()
    if host and to:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"CB Tracker: {len(alerts)} alert(s) – " + alerts[0]["title"][:80]
            msg["From"] = os.environ.get("ALERT_EMAIL_FROM") or os.environ.get("SMTP_USER") or to
            msg["To"] = to
            lines = []
            for a in alerts:
                lines.append(f"• {a['title']}\n  {a.get('body') or ''}\n  {a.get('url') or ''}")
            if SITE_URL:
                lines.append(f"\nTracker: {SITE_URL}")
            msg.set_content("\n\n".join(lines))
            port = int(os.environ.get("SMTP_PORT") or "587")
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls()
                if os.environ.get("SMTP_USER"):
                    s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
                s.send_message(msg)
            res["email"] = True
        except Exception as e:  # noqa: BLE001
            res["email"] = f"error: {str(e)[:120]}"
    return res


def log(alerts: list[dict], delivery: dict) -> None:
    path = DATA / "alerts.json"
    hist = load_json(path, {"alerts": []})
    ts = iso(now_utc())
    for a in alerts:
        hist["alerts"].insert(0, {**{k: a.get(k) for k in ("bank", "type", "title", "body", "url")}, "time": ts,
                                  "delivered": {k: bool(v) for k, v in delivery.items()}})
    hist["alerts"] = hist["alerts"][:200]
    hist["channels"] = {"ntfy": bool(os.environ.get("NTFY_TOPIC")), "email": bool(email_settings()[0])}
    save_json(path, hist)
