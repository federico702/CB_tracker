"""Word-level redline between two statements, rendered as HTML."""
from __future__ import annotations

import difflib
import html
import re

_TOK = re.compile(r"\s+|[^\w\s]|\w+")


def _tokens(paragraphs: list[str]) -> list[str]:
    out = []
    for i, p in enumerate(paragraphs):
        if i:
            out.append("\n\n")
        out += _TOK.findall(p)
    return out


def redline(old: list[str], new: list[str]) -> dict:
    a, b = _tokens(old), _tokens(new)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    parts = []
    added = removed = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            parts.append(_esc("".join(a[i1:i2])))
        if op in ("delete", "replace"):
            seg = "".join(a[i1:i2])
            if seg.strip():
                parts.append(f"<del>{_esc(seg)}</del>")
                removed += len(seg.split())
        if op in ("insert", "replace"):
            seg = "".join(b[j1:j2])
            if seg.strip():
                if op == "replace" and parts and parts[-1].startswith("<del>"):
                    parts.append(" ")
                parts.append(f"<ins>{_esc(seg)}</ins>")
                added += len(seg.split())
    body = "".join(parts)
    paras = [f"<p>{p}</p>" for p in body.split("\n\n") if p.strip()]
    return {"html": "".join(paras), "added_words": added, "removed_words": removed,
            "similarity": round(sm.ratio(), 3)}


def _esc(s: str) -> str:
    return html.escape(s, quote=False)
