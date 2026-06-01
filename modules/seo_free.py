"""Pulls SEO metrics from free sources:
   - Domain Rating  : Open PageRank API (free 10k req/month)
   - Keywords       : SerpAPI free tier OR Google scraping fallback
   - Backlinks      : OpenLinkProfiler (free, no key)
"""
import re
import time
from urllib.parse import quote_plus
import requests
from bs4 import BeautifulSoup
import config


# -------- Domain Rating via Open PageRank --------
def get_domain_rating(domains: list[str]) -> dict[str, dict]:
    """Returns {domain: {'page_rank': float, 'rank': int}}"""
    if not config.OPEN_PAGERANK_API_KEY or config.OPEN_PAGERANK_API_KEY.startswith("your_"):
        return {d: {"page_rank": None, "rank": None, "error": "No API key"} for d in domains}
    out = {}
    # API accepts up to 100 domains per call
    url = "https://openpagerank.com/api/v1.0/getPageRank"
    headers = {"API-OPR": config.OPEN_PAGERANK_API_KEY}
    for i in range(0, len(domains), 100):
        batch = domains[i:i+100]
        params = [("domains[]", d) for d in batch]
        try:
            r = requests.get(url, headers=headers, params=params, timeout=config.REQUEST_TIMEOUT)
            data = r.json()
            for entry in data.get("response", []):
                d = entry.get("domain", "")
                out[d] = {
                    "page_rank": entry.get("page_rank_decimal"),
                    "rank": entry.get("rank"),
                }
        except Exception as e:
            for d in batch:
                out[d] = {"page_rank": None, "rank": None, "error": str(e)}
    return out


# -------- Keyword discovery via SerpAPI OR Google scrape --------
def _keywords_from_meta(domain: str) -> list[str]:
    """Fallback: pull meta keywords / title-derived terms from the homepage."""
    keywords = []
    try:
        time.sleep(config.REQUEST_DELAY)
        r = requests.get(f"https://{domain}", headers=config.HEADERS, timeout=config.REQUEST_TIMEOUT)
        soup = BeautifulSoup(r.text, "lxml")
        # meta keywords (rare but free signal)
        mk = soup.find("meta", attrs={"name": "keywords"})
        if mk and mk.get("content"):
            keywords += [k.strip() for k in mk["content"].split(",") if k.strip()]
        # title words
        if soup.title and soup.title.string:
            title_words = re.findall(r"\b[a-zA-Z]{4,}\b", soup.title.string)
            keywords += title_words
        # H1/H2 phrases
        for h in soup.find_all(["h1", "h2"])[:10]:
            t = h.get_text(" ").strip()
            if t and len(t) < 80:
                keywords.append(t)
    except Exception as e:
        print(f"  [seo_data] meta-kw fetch failed for {domain}: {e}")
    # Dedupe preserving order
    seen, out = set(), []
    for k in keywords:
        kl = k.lower().strip()
        if kl and kl not in seen and len(kl) > 2:
            seen.add(kl)
            out.append(k.strip())
    return out


def _keywords_from_serpapi(domain: str, limit: int) -> list[str]:
    """Use SerpAPI's Google search to find pages ranking for the domain."""
    if not config.SERPAPI_KEY:
        return []
    try:
        params = {
            "engine": "google",
            "q": f"site:{domain}",
            "api_key": config.SERPAPI_KEY,
            "num": min(limit * 2, 20),
        }
        r = requests.get("https://serpapi.com/search", params=params, timeout=config.REQUEST_TIMEOUT)
        data = r.json()
        kws = []
        for result in data.get("organic_results", []):
            title = result.get("title", "")
            if title:
                # Strip brand-name suffix patterns
                clean = re.sub(r"\s*[\|\-–—]\s*.+$", "", title).strip()
                if clean and len(clean) < 100:
                    kws.append(clean)
        return kws[:limit]
    except Exception as e:
        print(f"  [seo_data] serpapi failed for {domain}: {e}")
        return []


def get_top_keywords(domain: str, limit: int = 10) -> list[str]:
    """Best-effort keyword discovery from free signals."""
    kws = _keywords_from_serpapi(domain, limit)
    if len(kws) < limit:
        kws += _keywords_from_meta(domain)
    # Dedupe, cap
    seen, out = set(), []
    for k in kws:
        kl = k.lower().strip()
        if kl and kl not in seen:
            seen.add(kl)
            out.append(k.strip())
        if len(out) >= limit:
            break
    return out


# -------- Backlinks via OpenLinkProfiler --------
def get_top_backlinks(domain: str, limit: int = 5) -> list[dict]:
    """Scrape OpenLinkProfiler's free results page."""
    backlinks = []
    try:
        time.sleep(config.REQUEST_DELAY)
        url = f"https://www.openlinkprofiler.org/r/{quote_plus(domain)}"
        r = requests.get(url, headers=config.HEADERS, timeout=config.REQUEST_TIMEOUT)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "lxml")
        # OLP renders a results table; rows have class 'rt-tr'
        # We grab all anchor tags inside the main results container as a robust fallback.
        rows = soup.select("table tr")
        for tr in rows[1:]:
            cells = tr.find_all("td")
            if len(cells) < 2:
                continue
            link = cells[0].find("a", href=True)
            if not link:
                continue
            href = link.get("href", "").strip()
            anchor = link.get_text(" ").strip()
            if href.startswith("http"):
                backlinks.append({
                    "source_url": href,
                    "anchor_text": anchor[:120] or "(no anchor)",
                })
            if len(backlinks) >= limit:
                break
    except Exception as e:
        print(f"  [seo_data] backlinks failed for {domain}: {e}")
    return backlinks


# -------- Keyword Gap Analysis --------
def keyword_gap(ebryx_kws: list[str], competitor_kws: list[str]) -> dict:
    """Return keywords competitor ranks for but Ebryx does not (and vice versa)."""
    ebryx_set = {k.lower() for k in ebryx_kws}
    comp_set = {k.lower() for k in competitor_kws}
    gap_competitor_only = [k for k in competitor_kws if k.lower() not in ebryx_set]
    shared = [k for k in competitor_kws if k.lower() in ebryx_set]
    return {
        "competitor_only": gap_competitor_only,
        "shared": shared,
        "ebryx_only": [k for k in ebryx_kws if k.lower() not in comp_set],
    }
