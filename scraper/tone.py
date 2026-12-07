"""Keyword hawk/dove tone score for speeches, interviews and headlines.

Deliberately simple and transparent: weighted phrase counts with a short
negation window. Score in [-1, 1]: +1 = only hawkish phrasing (tighter policy,
inflation worry), -1 = only dovish phrasing (looser policy, growth/jobs worry).
It is a drift indicator next to the researched placement, not a classifier.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

HAWK = [
    (r"inflation (?:is |remains |remained |still |stays |staying )?(?:too |uncomfortably |very |far )?(?:high|elevated|persistent|sticky|stubborn)", 1.5),
    (r"upside risks? (?:to|for) (?:the )?inflation", 1.5),
    (r"second[- ]round effects?", 1.0),
    (r"(?:de-?anchor|unanchor|unmoor)\w*", 1.0),
    (r"(?:further|more|additional|another|back-to-back|successive) (?:rate )?(?:hikes?|increases?|tightening|rate rises?)", 2.0),
    (r"(?:raise|raising|lift|lifting|increase|increasing|hike|hiking) (?:interest |policy |the policy |bank )?rates?", 1.5),
    (r"rate (?:hikes?|increases?|rises?)", 1.0),
    (r"(?:half[- ]point|50[- ]basis[- ]point|50bp|50 bp) (?:rate )?(?:hike|increase|move)", 2.0),
    (r"tighter (?:monetary )?policy|tighten(?:ing)? (?:monetary )?policy|policy tightening", 1.5),
    (r"behind the curve", 1.5),
    (r"(?:more|some) work to do|not (?:yet )?done|job is not (?:yet )?done", 1.5),
    (r"premature to (?:cut|ease|pause|stop)", 2.0),
    (r"(?:keep|maintain|hold) (?:policy |rates )?restrictive|restrictive for (?:longer|some time)", 1.0),
    (r"higher for longer", 1.5),
    (r"vigilan\w+", 0.7),
    (r"credibility", 0.7),
    (r"overheat\w*", 1.0),
    (r"(?:wage|pay) (?:growth|pressures?) (?:remains? |is )?(?:strong|elevated|high|robust)", 1.0),
    (r"inflation expectations (?:have )?(?:risen|rising|drift\w* up|moved up|increase\w*)", 1.2),
    (r"cannot (?:afford to )?(?:be complacent|look through)", 1.5),
    (r"act (?:decisively|forcefully|preemptively)", 1.2),
]
DOVE = [
    (r"downside risks? (?:to|for) (?:the )?(?:growth|activity|employment|the economy|the labou?r market)", 1.5),
    (r"labou?r market (?:is )?(?:weaken\w*|soften\w*|cool\w*|deteriorat\w*|loosen\w*)", 1.5),
    (r"unemployment (?:is )?(?:rising|rose|increas\w*|edg\w* up|climb\w*)", 1.5),
    (r"(?:spare capacity|slack)", 0.8),
    (r"disinflation\w*", 1.0),
    (r"inflation (?:is )?(?:easing|falling|fell|coming down|moderat\w*|cooling|declin\w*|returning to target)", 1.2),
    (r"(?:rate )?cuts?\b|(?:cut|cutting|lower|lowering|reduce|reducing) (?:interest |policy |the policy |bank )?rates?", 1.5),
    (r"(?:ease|easing) (?:monetary )?policy|policy easing|monetary easing", 1.5),
    (r"(?:pause|pausing|on hold|hold steady|wait and see|wait-and-see)", 1.0),
    (r"\b(?:patient|patience)\b", 1.0),
    (r"\b(?:gradual|gradually|measured|cautious|careful|with care)\b", 0.6),
    (r"over-?tighten\w*|tighten(?:ing)? too much|doing too much", 1.5),
    (r"look through", 1.2),
    (r"\btransitory\b|\btemporary\b|one-?off", 0.8),
    (r"weak(?:er|ening)? (?:growth|demand|activity|economy)", 1.0),
    (r"recession", 1.0),
    (r"(?:no|little) (?:need|urgency|rush) (?:to|for)|not in a (?:rush|hurry)", 1.2),
    (r"(?:accommodative|support(?:ing)? the economy)", 0.8),
    (r"financial stability risks?|market stress", 0.4),
]
MP_TERMS = re.compile(
    r"\b(?:inflation|interest rates?|policy rates?|federal funds|bank rate|deposit (?:facility )?rate|monetary policy|"
    r"rate (?:hike|cut|increase|decrease)s?|tighten\w*|eas(?:e|ing) policy|price stability|basis points?|"
    r"FOMC|Governing Council|Monetary Policy Committee)\b", re.I)
NEG = re.compile(r"\b(?:no|not|never|without|n't|against|nor|rule out|ruled out|oppose\w*)\b(?:\W+\w+){0,3}\W*$", re.I)

_H = [(re.compile(p, re.I), w) for p, w in HAWK]
_D = [(re.compile(p, re.I), w) for p, w in DOVE]


def score(text: str, min_policy_terms: int = 0) -> dict:
    """Return {'score': -1..1 | None, 'hawk': x, 'dove': y, 'hits': n, 'policy_terms': k}.
    With min_policy_terms > 0, text that barely mentions monetary policy (a speech
    on payments or supervision, say) gets score None so it cannot skew the tone."""
    if not text:
        return {"score": None, "hawk": 0.0, "dove": 0.0, "hits": 0, "policy_terms": 0}
    k = len(MP_TERMS.findall(text))
    if min_policy_terms and k < min_policy_terms:
        return {"score": None, "hawk": 0.0, "dove": 0.0, "hits": 0, "policy_terms": k, "off_topic": True}
    h = d = 0.0
    hits = 0
    for patterns, sign in ((_H, 1), (_D, -1)):
        for rx, w in patterns:
            for m in rx.finditer(text):
                window = text[max(0, m.start() - 40): m.start()]
                s = sign * (-1 if NEG.search(window) else 1)
                if s > 0:
                    h += w
                else:
                    d += w
                hits += 1
    tot = h + d
    if min_policy_terms and hits < 3:
        return {"score": None, "hawk": round(h, 2), "dove": round(d, 2), "hits": hits, "policy_terms": k, "off_topic": True}
    return {"score": round((h - d) / tot, 3) if tot else None, "hawk": round(h, 2), "dove": round(d, 2), "hits": hits, "policy_terms": k}


def aggregate(items: list[dict], now: datetime | None = None, half_life_days: float = 30.0, window_days: int = 120) -> dict | None:
    """Recency- and evidence-weighted mean of item scores -> {'score': -1..1, 'n': k, 'scale': -2..2}."""
    now = now or datetime.now(timezone.utc)
    num = den = 0.0
    n = 0
    for it in items:
        sc = (it.get("tone") or {}).get("score")
        if sc is None or not it.get("date"):
            continue
        try:
            dt = datetime.fromisoformat(it["date"].replace("Z", "+00:00"))
        except ValueError:
            continue
        age = (now - dt).total_seconds() / 86400
        if age > window_days or age < -2:
            continue
        evidence = min(3.0, math.log1p((it.get("tone") or {}).get("hits", 1)))
        w = 0.5 ** (age / half_life_days) * (evidence if it.get("kind") != "headline" else 0.35 * evidence)
        num += w * sc
        den += w
        n += 1
    if not den:
        return None
    s = num / den
    return {"score": round(s, 3), "scale": round(2 * s, 2), "n": n}
