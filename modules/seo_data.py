"""Router module: tries Ahrefs first, falls back to free sources per-domain on failure.

This is the single import surface used by competitor_analyzer.py — the rest of the
project doesn't know or care which data source is being used.

Behavior controlled by USE_AHREFS env var (default true if AHREFS_API_TOKEN is set):
  - USE_AHREFS=true  : Ahrefs first, free fallback per-domain on error/quota
  - USE_AHREFS=false : Free sources only (no API charges)
"""
import config
from . import seo_free

try:
    from . import seo_ahrefs
    _ahrefs_available = True
except ImportError as e:
    print(f"[seo_data] Ahrefs module unavailable: {e}")
    seo_ahrefs = None
    _ahrefs_available = False


def _use_ahrefs() -> bool:
    """Decide whether to attempt Ahrefs at all this run."""
    if not _ahrefs_available:
        return False
    if not config.USE_AHREFS:
        return False
    if not config.AHREFS_API_TOKEN or config.AHREFS_API_TOKEN.startswith("your_"):
        return False
    return True


# ---------- Pre-flight ----------
def preflight():
    """Called once at start of run. Logs quota info and provider mode."""
    if _use_ahrefs():
        print("\n[seo_data] Provider: AHREFS (with free fallback)")
        info = seo_ahrefs.get_subscription_info()
        if info:
            print(f"[seo_data] Ahrefs subscription info: {info}")
        else:
            print("[seo_data] Could not fetch Ahrefs quota — proceeding cautiously.")
    else:
        print("\n[seo_data] Provider: FREE SOURCES ONLY")


def teardown():
    """Called at end of run. Reports total Ahrefs units used."""
    if _use_ahrefs():
        try:
            print(f"\n[seo_data] Ahrefs units consumed this run: {seo_ahrefs.units_used_this_run()}")
        except Exception:
            pass


# ---------- Domain Rating ----------
def get_domain_rating(domains: list[str]) -> dict[str, dict]:
    """
    Returns {domain: {'page_rank': float or None, 'rank': int or None, 'source': 'ahrefs'|'free'}}
    Normalizes Ahrefs' 'domain_rating' to 'page_rank' so the rest of the app stays unchanged.
    """
    out = {}

    if _use_ahrefs():
        for d in domains:
            try:
                r = seo_ahrefs.get_domain_rating(d)
                out[d] = {
                    "page_rank": r.get("domain_rating"),
                    "rank": r.get("ahrefs_rank"),
                    "source": "ahrefs",
                }
            except Exception as e:
                print(f"  [seo_data] Ahrefs DR failed for {d}: {e} — falling back to free")
                fb = seo_free.get_domain_rating([d])
                v = fb.get(d, {})
                out[d] = {
                    "page_rank": v.get("page_rank"),
                    "rank": v.get("rank"),
                    "source": "free",
                }
        return out

    # All free
    fb = seo_free.get_domain_rating(domains)
    for d, v in fb.items():
        out[d] = {
            "page_rank": v.get("page_rank"),
            "rank": v.get("rank"),
            "source": "free",
        }
    return out


# ---------- Top Keywords ----------
def get_top_keywords(domain: str, limit: int = 5) -> list[str]:
    """
    Returns flat list of top keyword strings (interface preserved for existing code).
    Ahrefs returns rich dicts; we flatten to strings here. Detailed dicts available
    via get_top_keywords_detailed().
    """
    detailed = get_top_keywords_detailed(domain, limit)
    return [k["keyword"] for k in detailed if k.get("keyword")]


def get_top_keywords_detailed(domain: str, limit: int = 5) -> list[dict]:
    """Detailed keyword data with ranking position / volume / KD / traffic / source."""
    if _use_ahrefs():
        try:
            kws = seo_ahrefs.get_top_organic_keywords(domain, limit=limit)
            return [{**k, "source": "ahrefs"} for k in kws]
        except Exception as e:
            print(f"  [seo_data] Ahrefs keywords failed for {domain}: {e} — falling back to free")
    # Fallback — wrap free keywords as minimal dicts
    free_kws = seo_free.get_top_keywords(domain, limit=limit)
    return [
        {"keyword": k, "position": None, "volume": None, "kd": None,
         "traffic": None, "cpc": None, "url": None, "source": "free"}
        for k in free_kws
    ]


# ---------- Backlinks ----------
def get_top_backlinks(domain: str, limit: int = 5) -> list[dict]:
    """Returns list of {source_url, anchor_text, source_dr (if ahrefs), ...}."""
    if _use_ahrefs():
        try:
            return [{**b, "source": "ahrefs"} for b in seo_ahrefs.get_top_backlinks(domain, limit=limit)]
        except Exception as e:
            print(f"  [seo_data] Ahrefs backlinks failed for {domain}: {e} — falling back to free")
    return [{**b, "source": "free"} for b in seo_free.get_top_backlinks(domain, limit=limit)]


# ---------- Gap analysis (unchanged from original) ----------
def keyword_gap(ebryx_kws: list[str], competitor_kws: list[str]) -> dict:
    """Identical to the free version — pure list logic, no API."""
    return seo_free.keyword_gap(ebryx_kws, competitor_kws)
