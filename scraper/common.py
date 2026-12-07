"""Shared helpers: polite HTTP client, JSON I/O, dates and text utilities."""
from __future__ import annotations

import html
import json
import os
import re
import time
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from dateutil import parser as dateparser
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CBT_DATA_DIR", ROOT / "data"))
CURATED = ROOT / "curated"

USER_AGENT = "CB-Tracker/1.0 (+https://github.com/federico702/CB_tracker)"

BANKS = ("fed", "ecb", "boe")


# --------------------------------------------------------------------------- HTTP
class Http:
    """requests.Session with retries, an identifying user agent and a per-host
    minimum delay so that no single site is hit in quick succession."""

    def __init__(self, min_interval: float = 1.0, timeout: float = 25.0):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-GB,en;q=0.9"})
        retry = Retry(total=2, backoff_factor=1.5, status_forcelist=(500, 502, 503, 504),
                      allowed_methods=("GET",), raise_on_status=False)
        self.s.mount("https://", HTTPAdapter(max_retries=retry))
        self.s.mount("http://", HTTPAdapter(max_retries=retry))
        self.min_interval = min_interval
        self.timeout = timeout
        self._last: dict[str, float] = {}
        self.log: list[dict] = []
        self.fixtures = os.environ.get("CBT_FIXTURES")  # offline testing: {url: path} json

    def _wait(self, host: str):
        last = self._last.get(host)
        if last is not None:
            gap = time.time() - last
            if gap < self.min_interval:
                time.sleep(self.min_interval - gap)
        self._last[host] = time.time()

    def get(self, url: str, **kw) -> requests.Response:
        if self.fixtures:
            return _fixture_response(self.fixtures, url)
        host = urlparse(url).netloc
        self._wait(host)
        t0 = time.time()
        try:
            r = self.s.get(url, timeout=self.timeout, **kw)
            self.log.append({"url": url, "status": r.status_code, "ms": int((time.time() - t0) * 1000)})
            return r
        except requests.RequestException as e:
            self.log.append({"url": url, "status": None, "err": repr(e)[:200]})
            raise

    def text(self, url: str) -> str:
        r = self.get(url)
        r.raise_for_status()
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding or "utf-8"
        return r.text

    def content(self, url: str) -> bytes:
        r = self.get(url)
        r.raise_for_status()
        return r.content


class _FakeResponse:
    def __init__(self, url, body: bytes, status=200):
        self.url = url
        self.content = body
        self.status_code = status
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for {self.url}")


def _fixture_response(mapping_path: str, url: str):
    mapping = json.loads(Path(mapping_path).read_text())
    path = mapping.get(url)
    if not path or not Path(path).exists():
        return _FakeResponse(url, b"", 404)
    return _FakeResponse(url, Path(path).read_bytes())


# --------------------------------------------------------------------------- JSON
def load_json(path: Path | str, default=None):
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path: Path | str, obj, indent: int | None = 1):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=indent, default=_json_default), encoding="utf-8")
    tmp.replace(p)


def _json_default(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, set):
        return sorted(o)
    raise TypeError(f"not serializable: {type(o)}")


# --------------------------------------------------------------------------- dates
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_dt(s: str | None, default_tz=timezone.utc) -> datetime | None:
    if not s:
        return None
    try:
        dt = dateparser.parse(s)
    except (ValueError, OverflowError, TypeError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return dt.astimezone(timezone.utc)


def parse_day(s: str | None) -> str | None:
    """Return YYYY-MM-DD for a human date such as 'December 9, 2026' or '9 Dec 2026'."""
    dt = parse_dt(s)
    return dt.date().isoformat() if dt else None


def excel_serial_to_date(n) -> str | None:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return None
    base = datetime(1899, 12, 30)
    return (base + _td(days=n)).date().isoformat()


def _td(**kw):
    from datetime import timedelta
    return timedelta(**kw)


# --------------------------------------------------------------------------- text
_ws = re.compile(r"\s+")


def clean(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = s.replace(" ", " ").replace("‑", "-").replace("‐", "-")
    return _ws.sub(" ", s).strip()


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm(s: str) -> str:
    """Lower-case, accent-free, punctuation-light key used to match names."""
    s = strip_accents(clean(s)).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return _ws.sub(" ", s).strip()


def slug(s: str) -> str:
    return norm(s).replace(" ", "-")


def pct(s: str | None) -> float | None:
    if s is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s.replace(",", ""))
    return float(m.group()) if m else None


def frac_to_float(s: str) -> float | None:
    """'3-3/4' -> 3.75, '1/4' -> 0.25, '4' -> 4.0"""
    s = s.strip().replace("‑", "-").replace("‑", "-")
    m = re.fullmatch(r"(\d+)(?:-(\d+)/(\d+))?", s)
    if m:
        whole = float(m.group(1))
        if m.group(2):
            whole += float(m.group(2)) / float(m.group(3))
        return whole
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    if m:
        return float(m.group(1)) / float(m.group(2))
    try:
        return float(s)
    except ValueError:
        return None
