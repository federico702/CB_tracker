"""Entry point: python -m scraper.run [--force]

Order: news -> banks (composition, decisions, votes, speeches, projections) ->
implied paths -> alerts -> write data/*.json for the site."""
from __future__ import annotations

import argparse
import time
import traceback
from collections import Counter
from datetime import timedelta
from urllib.parse import urlparse

from . import alerts, build, implied, news
from .common import DATA, Http, iso, load_json, now_utc, parse_dt, save_json

BUILDERS = {"fed": build.build_fed, "ecb": build.build_ecb, "boe": build.build_boe}


def _timed(meta, name, fn, *a, **kw):
    t0 = time.time()
    try:
        res = fn(*a, **kw)
        meta["modules"][name] = {"ok": True, "secs": round(time.time() - t0, 1)}
        return res
    except Exception as e:  # noqa: BLE001
        meta["modules"][name] = {"ok": False, "secs": round(time.time() - t0, 1), "error": f"{type(e).__name__}: {str(e)[:300]}",
                                 "trace": traceback.format_exc()[-1500:]}
        return None


def main(force: bool = False, test_alert: bool = False) -> int:
    http = Http(min_interval=1.0)
    now = now_utc()
    meta = {"run_started": iso(now), "modules": {}}

    # ---------------- news
    people = build.member_index_input()
    idx = news.build_member_index(people)
    news_out = _timed(meta, "news", news.run, http, idx, members_by_bank=people)
    if news_out is None:
        news_out = load_json(DATA / "news.json", {"items": {}, "clusters": []})
    else:
        meta["modules"]["news"].update({"items": len(news_out["items"]), "clusters": len(news_out["clusters"]),
                                        "new": len(news_out.get("new_ids", [])), "sources": news_out["sources"]})

    # ---------------- banks
    banks = {}
    for b, fn in BUILDERS.items():
        prev = load_json(DATA / f"{b}.json", {}) or {}
        res = _timed(meta, b, fn, http, news_out, prev.get("implied"), force=force)
        if res is None:
            res = prev
        else:
            meta["modules"][b]["errors"] = res.get("errors")
        banks[b] = res

    # ---------------- implied (every ~2h, or when forced)
    st = load_json(DATA / "state" / "run.json", {})
    last_imp = parse_dt(st.get("implied"))
    if force or last_imp is None or now - last_imp >= timedelta(minutes=115) or not all((banks[b] or {}).get("implied") for b in banks):
        rates = {b: ((banks[b] or {}).get("policy") or {}).get("rate") for b in banks}
        imp = _timed(meta, "implied", implied.run, http, rates)
        if imp:
            for b in banks:
                if banks[b] is not None and b in imp:
                    banks[b]["implied"] = imp[b]
            st["implied"] = iso(now)
    else:
        meta["modules"]["implied"] = {"ok": True, "skipped": "not due"}

    # ---------------- alerts
    new_alerts = _timed(meta, "alerts", alerts.detect, {b: v for b, v in banks.items() if v}, news_out) or []
    delivery = alerts.deliver(new_alerts) if new_alerts else {}
    alerts.log(new_alerts, delivery)
    meta["modules"].setdefault("alerts", {})["sent"] = len(new_alerts)
    if test_alert:
        # manual check that the phone and email channels work; not logged as an alert
        res = alerts.deliver([{
            "bank": "fed", "type": "test", "title": "CB Tracker test alert",
            "body": "Alerts are set up. You will hear from the tracker when next-meeting pricing moves 7bp or more, "
                    "a rate decision lands, a committee seat changes or a sources-say story breaks.",
            "url": alerts.SITE_URL or None}])
        meta["modules"]["alerts"]["test"] = res
        print("test alert:", res)

    # ---------------- write
    for b, v in banks.items():
        if v:
            save_json(DATA / f"{b}.json", v)
    news_pub = {k: v for k, v in news_out.items() if k != "new_ids"}
    save_json(DATA / "news.json", news_pub, indent=None)
    hosts = Counter()
    fails = Counter()
    for r in http.log:
        h = urlparse(r["url"]).netloc
        hosts[h] += 1
        if not r.get("status") or r["status"] >= 400:
            fails[h] += 1
    meta["http"] = {"requests": len(http.log), "by_host": dict(hosts), "failures": dict(fails)}
    meta["run_finished"] = iso(now_utc())
    save_json(DATA / "meta.json", meta)
    save_json(DATA / "state" / "run.json", st, indent=None)
    bad = [k for k, v in meta["modules"].items() if not v.get("ok")]
    print("modules:", {k: ("ok" if v.get("ok") else "FAIL") for k, v in meta["modules"].items()}, "requests:", len(http.log))
    for k in bad:
        print(f"--- {k}: {meta['modules'][k].get('error')}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--test-alert", action="store_true")
    args = ap.parse_args()
    raise SystemExit(main(force=args.force, test_alert=args.test_alert))
