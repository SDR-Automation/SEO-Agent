"""Ahrefs API v3 client — primary source for DR, organic keywords, and backlinks.

Cost-conscious design:
  - Minimal `select` fields per endpoint (you can extend if needed)
  - Configurable row limits (default tiny: 5 keywords, 5 backlinks)
  - Disk cache keyed by (endpoint, target, params) — repeat runs are FREE
  - Per-call unit logging via x-api-units-cost-total-actual response header
  - Pre-flight subscription check to show remaining quota before the run
  - Rate-limit aware (60 req/min default, sleeps on 429)

Reference: https://docs.ahrefs.com/api/docs/
"""
import json
import os
import time
import hashlib
from datetime import date
from pathlib import Path
import requests
import config


API_BASE = "https://api.ahrefs.com/v3"
CACHE_DIR = Path(".ahrefs_cache")
CACHE_DIR.mkdir(exist_ok=True)


class AhrefsError(Exception):
    """Raised when an Ahrefs call fails and caller should consider fallback."""


# ---------- Cache helpers ----------
def _cache_key(endpoint: str, params: dict) -> Path:
    key_src = endpoint + json.dumps(params, sort_keys=True, default=str)
    h = hashlib.sha1(key_src.encode()).hexdigest()
    return CACHE_DIR / f"{h}.json"


def _cache_get(endpoint: str, params: dict):
    p = _cache_key(endpoint, params)
    if p.exists():
        try:
            return json.loads(p.read_text())
        except Exception:
            return None
    return None


def _cache_put(endpoint: str, params: dict, data: dict):
    p = _cache_key(endpoint, params)
    try:
        p.write_text(json.dumps(data))
    except Exception as e:
        print(f"  [ahrefs] cache write failed: {e}")


# ---------- Core request ----------
_units_used_this_run = 0


def _request(endpoint: str, params: dict, retries: int = 2) -> dict:
    """Make a GET request with caching, retry, and unit accounting."""
    global _units_used_this_run

    if not config.AHREFS_API_TOKEN or config.AHREFS_API_TOKEN.startswith("your_"):
        raise AhrefsError("AHREFS_API_TOKEN is not set")

    # Cache hit?
    cached = _cache_get(endpoint, params)
    if cached is not None:
        print(f"  [ahrefs] CACHE HIT: {endpoint} (0 units)")
        return cached

    url = f"{API_BASE}/{endpoint.lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {config.AHREFS_API_TOKEN}",
        "Accept": "application/json",
    }

    last_err = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, headers=headers, params=params, timeout=config.REQUEST_TIMEOUT)

            # Log unit consumption from response headers
            actual = r.headers.get("x-api-units-cost-total-actual")
            cache_status = r.headers.get("x-api-cache", "miss")
            if actual:
                try:
                    units = int(actual)
                    _units_used_this_run += units
                    print(f"  [ahrefs] {endpoint} -> {units} units consumed (cache: {cache_status})")
                except ValueError:
                    pass

            if r.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"  [ahrefs] 429 rate-limited, sleeping {wait}s")
                time.sleep(wait)
                continue

            if r.status_code == 401:
                raise AhrefsError("401 Unauthorized — check AHREFS_API_TOKEN")
            if r.status_code == 403:
                raise AhrefsError("403 Forbidden — endpoint may not be available on your plan")
            if r.status_code >= 400:
                raise AhrefsError(f"{r.status_code} from Ahrefs: {r.text[:300]}")

            data = r.json()
            _cache_put(endpoint, params, data)
            return data
        except AhrefsError:
            raise
        except Exception as e:
            last_err = e
            print(f"  [ahrefs] attempt {attempt+1} failed: {e}")
            time.sleep(2 ** attempt)
    raise AhrefsError(f"Failed after retries: {last_err}")


# ---------- Pre-flight: subscription info ----------
def get_subscription_info() -> dict:
    """FREE endpoint — call this once at startup to show user their quota."""
    try:
        data = _request("subscription-info/limits-and-usage", {})
        return data
    except Exception as e:
        print(f"  [ahrefs] subscription-info failed: {e}")
        return {}


def units_used_this_run() -> int:
    return _units_used_this_run


# ---------- Domain Rating ----------
def get_domain_rating(target: str) -> dict:
    """
    GET /v3/site-explorer/domain-rating
    Returns: {"domain_rating": float, "ahrefs_rank": int}
    Cost: 50 units (minimum) — this endpoint does not accept `select`.
    """
    params = {
        "target": target,
        "date": date.today().isoformat(),
        "protocol": "both",
    }
    data = _request("site-explorer/domain-rating", params)
    dr_obj = data.get("domain_rating", {})
    return {
        "domain_rating": dr_obj.get("domain_rating"),
        "ahrefs_rank": dr_obj.get("ahrefs_rank"),
    }


# ---------- Organic Keywords (Top N) ----------
def get_top_organic_keywords(target: str, limit: int = 5, country: str = "us") -> list[dict]:
    """
    GET /v3/site-explorer/organic-keywords
    Returns top keywords sorted by traffic.
    Fields kept minimal to control unit cost. Add more in `select` if your quota allows.
    """
    # Only request the fields we actually use. Each field adds per-row cost.
    select_fields = "keyword,best_position,volume,keyword_difficulty,traffic,cpc,url"
    params = {
        "target": target,
        "country": country,
        "date": date.today().isoformat(),
        "limit": limit,
        "order_by": "traffic:desc",
        "select": select_fields,
        "mode": "subdomains",
        "protocol": "both",
    }
    data = _request("site-explorer/organic-keywords", params)
    rows = data.get("keywords") or data.get("organic_keywords") or []
    out = []
    for r in rows:
        out.append({
            "keyword": r.get("keyword"),
            "position": r.get("best_position"),
            "volume": r.get("volume"),
            "kd": r.get("keyword_difficulty"),
            "traffic": r.get("traffic"),
            "cpc": r.get("cpc"),
            "url": r.get("url"),
        })
    return out


# ---------- Backlinks (Top N) ----------
def get_top_backlinks(target: str, limit: int = 5) -> list[dict]:
    """
    GET /v3/site-explorer/all-backlinks
    Returns top backlinks by source domain rating.
    Minimal field selection: anchor + url_from + dr of source.
    """
    select_fields = "anchor,url_from,url_to,domain_rating_source,traffic_domain,is_dofollow,first_seen"
    params = {
        "target": target,
        "limit": limit,
        "order_by": "domain_rating_source:desc",
        "select": select_fields,
        "mode": "subdomains",
        "protocol": "both",
        "aggregation": "1_per_domain",  # one backlink per referring domain — much more diverse
    }
    data = _request("site-explorer/all-backlinks", params)
    rows = data.get("backlinks") or []
    out = []
    for r in rows:
        out.append({
            "source_url": r.get("url_from"),
            "target_url": r.get("url_to"),
            "anchor_text": r.get("anchor") or "(no anchor)",
            "source_dr": r.get("domain_rating_source"),
            "source_traffic": r.get("traffic_domain"),
            "is_dofollow": r.get("is_dofollow"),
            "first_seen": r.get("first_seen"),
        })
    return out
