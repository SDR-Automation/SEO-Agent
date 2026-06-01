"""HTML fetcher + on-page SEO parser."""
import re
import time
from collections import Counter
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
import config


# Basic English stopword list (good enough for keyword density)
STOPWORDS = set("""
a about above after again against all am an and any are aren as at be because been before being
below between both but by could did do does doing don down during each few for from further had
has have having he her here hers herself him himself his how i if in into is it its itself just
me more most my myself no nor not now of off on once only or other our ours ourselves out over
own same she should so some such than that the their theirs them themselves then there these
they this those through to too under until up very was we were what when where which while who
whom why will with would you your yours yourself yourselves we're they're it's that's there's
""".split())


def fetch(url: str) -> str | None:
    """Fetch HTML with retry, polite delay, and proper headers."""
    try:
        time.sleep(config.REQUEST_DELAY)
        r = requests.get(url, headers=config.HEADERS, timeout=config.REQUEST_TIMEOUT, allow_redirects=True)
        if r.status_code == 200 and r.text:
            return r.text
        print(f"  [scraper] {url} returned {r.status_code}")
    except Exception as e:
        print(f"  [scraper] error fetching {url}: {e}")
    return None


def _clean_text(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def parse_page(url: str, html: str) -> dict:
    """Extract all on-page SEO signals from HTML."""
    soup = BeautifulSoup(html, "lxml")

    # Strip scripts/styles for text-density calculation
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    # Title & meta description
    title = _clean_text(soup.title.string) if soup.title and soup.title.string else ""
    meta_desc = ""
    md = soup.find("meta", attrs={"name": "description"})
    if md and md.get("content"):
        meta_desc = _clean_text(md["content"])

    # Canonical
    canonical = ""
    link = soup.find("link", rel="canonical")
    if link and link.get("href"):
        canonical = link["href"]

    # Headings in document order
    headings = []
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        text = _clean_text(tag.get_text(" "))
        if text:
            headings.append({"level": tag.name.upper(), "text": text})

    # All visible text for density
    body_text = _clean_text(soup.get_text(" "))
    words = re.findall(r"\b[a-zA-Z][a-zA-Z\-']{2,}\b", body_text.lower())
    total_words = len(words)
    filtered = [w for w in words if w not in STOPWORDS]
    counter = Counter(filtered)

    # Top single-word keywords + density
    top_keywords = []
    for word, count in counter.most_common(15):
        density = (count / total_words * 100) if total_words else 0
        top_keywords.append({"keyword": word, "count": count, "density_pct": round(density, 2)})

    # Bigrams (often more meaningful)
    bigrams = Counter()
    for i in range(len(filtered) - 1):
        bigrams[f"{filtered[i]} {filtered[i+1]}"] += 1
    top_bigrams = []
    for phrase, count in bigrams.most_common(10):
        if count < 2:
            continue
        density = (count / max(1, total_words - 1) * 100)
        top_bigrams.append({"keyword": phrase, "count": count, "density_pct": round(density, 2)})

    # Links - separate internal vs external, capture CTAs
    page_domain = urlparse(url).netloc
    internal_links, external_links, cta_links = [], [], []
    cta_keywords = ("contact", "demo", "trial", "get started", "request", "schedule", "book", "signup", "sign up", "talk to", "consult")
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(url, href)
        link_text = _clean_text(a.get_text(" "))[:120]
        link_domain = urlparse(full).netloc
        entry = {"text": link_text, "href": full}
        if link_domain == page_domain or not link_domain:
            internal_links.append(entry)
        else:
            external_links.append(entry)
        if link_text and any(k in link_text.lower() for k in cta_keywords):
            cta_links.append(entry)

    # Images & alt-text coverage
    images = soup.find_all("img")
    img_total = len(images)
    img_with_alt = sum(1 for i in images if i.get("alt", "").strip())

    # URL structure breakdown
    parsed = urlparse(url)
    path_segments = [s for s in parsed.path.split("/") if s]

    return {
        "url": url,
        "title": title,
        "title_length": len(title),
        "meta_description": meta_desc,
        "meta_desc_length": len(meta_desc),
        "canonical": canonical,
        "headings": headings,
        "h1_count": sum(1 for h in headings if h["level"] == "H1"),
        "total_words": total_words,
        "top_keywords": top_keywords,
        "top_bigrams": top_bigrams,
        "internal_links": internal_links,
        "external_links": external_links,
        "cta_links": cta_links,
        "img_total": img_total,
        "img_with_alt": img_with_alt,
        "url_path": parsed.path,
        "url_segments": path_segments,
    }


def scrape_and_parse(url: str) -> dict | None:
    html = fetch(url)
    if not html:
        return None
    try:
        return parse_page(url, html)
    except Exception as e:
        print(f"  [scraper] parse error for {url}: {e}")
        return None
