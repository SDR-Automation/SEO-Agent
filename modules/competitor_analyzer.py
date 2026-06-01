"""Competitor analysis orchestration."""
from . import seo_data, groq_client


def analyze_competitors(competitors: list[dict], ebryx_domain: str, ebryx_keywords: list[str]) -> tuple[list[dict], dict]:
    """
    For each competitor:
      - Domain Rating
      - Top 5 ranking keywords (with position/volume/KD/traffic when from Ahrefs)
      - Top backlinks (with source DR when from Ahrefs)
      - Keyword gap vs Ebryx (+ Groq prioritization)

    Returns: (per_competitor_results, ebryx_dr_dict)
    """
    print(f"\n[competitor] Fetching Domain Rating for {len(competitors)} competitors + Ebryx...")
    all_domains = [c["domain"] for c in competitors] + [ebryx_domain]
    dr_data = seo_data.get_domain_rating(all_domains)

    results = []
    for comp in competitors:
        print(f"\n[competitor] === {comp['name']} ({comp['domain']}) ===")
        dr = dr_data.get(comp["domain"], {})

        print(f"  → keywords...")
        kws_detailed = seo_data.get_top_keywords_detailed(comp["domain"], limit=5)
        kws_flat = [k["keyword"] for k in kws_detailed if k.get("keyword")]

        print(f"  → backlinks...")
        backlinks = seo_data.get_top_backlinks(comp["domain"], limit=5)

        print(f"  → keyword gap...")
        gap = seo_data.keyword_gap(ebryx_keywords, kws_flat)

        print(f"  → Groq prioritizing gap...")
        priority = groq_client.prioritize_keyword_gap(ebryx_domain, comp["name"], gap["competitor_only"])

        results.append({
            "name": comp["name"],
            "website": comp["website"],
            "domain": comp["domain"],
            "domain_rating": dr.get("page_rank"),
            "global_rank": dr.get("rank"),
            "dr_source": dr.get("source", "unknown"),
            "top_keywords": kws_flat,            # backwards-compat (flat list of strings)
            "top_keywords_detailed": kws_detailed,  # full per-keyword data
            "top_backlinks": backlinks,
            "keyword_gap": gap,
            "priority_gap": priority,
        })

    ebryx_dr = dr_data.get(ebryx_domain, {})
    return results, ebryx_dr
