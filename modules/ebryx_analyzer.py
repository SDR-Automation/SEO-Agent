"""Per-page on-page SEO analysis for Ebryx's landing pages."""
from . import scraper, groq_client


def analyze_ebryx_pages(pages: list[str]) -> list[dict]:
    """
    For each Ebryx page, returns the full on-page audit:
      - URL structure
      - Meta title & description (current + suggestions)
      - Top keywords with density + relevancy
      - Heading hierarchy + critique
      - Internal linking & CTA recommendations
    """
    results = []
    for url in pages:
        print(f"\n[ebryx] Scraping {url}")
        parsed = scraper.scrape_and_parse(url)
        if not parsed:
            results.append({"url": url, "error": "Failed to fetch/parse"})
            continue

        print(f"  → keyword relevancy scoring...")
        kw_with_rel = groq_client.score_keyword_relevancy(
            parsed["url"], parsed["title"],
            parsed["top_bigrams"][:5] + parsed["top_keywords"][:5]
        )

        print(f"  → meta suggestions...")
        meta_sug = groq_client.suggest_meta_improvements(
            parsed["url"], parsed["title"], parsed["meta_description"]
        )

        print(f"  → heading critique...")
        head_crit = groq_client.critique_headings(parsed["url"], parsed["headings"])

        print(f"  → internal linking / CTA...")
        link_cta = groq_client.suggest_internal_linking_and_ctas(
            parsed["url"], parsed["title"],
            len(parsed["internal_links"]), len(parsed["cta_links"]),
            pages
        )

        results.append({
            **parsed,
            "keywords_scored": kw_with_rel,
            "meta_suggestions": meta_sug,
            "heading_critique": head_crit,
            "link_cta_suggestions": link_cta,
        })
    return results


def aggregate_top_keywords(page_results: list[dict], top_n: int = 10) -> list[dict]:
    """Aggregate top keywords across all Ebryx pages."""
    from collections import Counter
    agg = Counter()
    densities = {}
    for p in page_results:
        if "error" in p:
            continue
        for kw in p.get("top_bigrams", []) + p.get("top_keywords", []):
            agg[kw["keyword"]] += kw["count"]
            densities.setdefault(kw["keyword"], []).append(kw["density_pct"])
    out = []
    for k, c in agg.most_common(top_n):
        avg_d = sum(densities[k]) / len(densities[k])
        out.append({"keyword": k, "total_count": c, "avg_density_pct": round(avg_d, 2)})
    return out
