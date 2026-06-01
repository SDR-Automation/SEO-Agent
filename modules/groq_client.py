"""Groq LLM wrapper for SEO reasoning tasks.

Groq does NOT provide SEO data — we use it for analytical reasoning:
  - keyword relevancy scoring
  - meta-tag rewrite suggestions
  - heading hierarchy critique
  - internal linking & CTA recommendations
  - keyword-gap prioritization
"""
import json
import time
from groq import Groq
import config


_client = None
def _get_client():
    global _client
    if _client is None:
        _client = Groq(api_key=config.GROQ_API_KEY)
    return _client


def _chat(system: str, user: str, expect_json: bool = False, retries: int = 2) -> str:
    """Single chat call with simple retry."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            kwargs = {
                "model": config.GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.2,
                "max_tokens": 1500,
            }
            if expect_json:
                kwargs["response_format"] = {"type": "json_object"}
            resp = _get_client().chat.completions.create(**kwargs)
            return resp.choices[0].message.content
        except Exception as e:
            last_err = e
            print(f"  [groq] attempt {attempt+1} failed: {e}")
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Groq call failed after retries: {last_err}")


def score_keyword_relevancy(page_url: str, page_title: str, keywords: list[dict]) -> list[dict]:
    """Score each top keyword 1-10 for relevancy to the page's likely intent.

    Returns: [{'keyword': str, 'count': int, 'density_pct': float, 'relevancy': int, 'reason': str}, ...]
    """
    if not keywords:
        return []
    kw_list = [k["keyword"] for k in keywords[:10]]
    system = (
        "You are an SEO analyst. Score each keyword's topical relevancy to the given page "
        "on a 1-10 scale based on the page URL and title. Return strictly valid JSON."
    )
    user = (
        f"PAGE URL: {page_url}\n"
        f"PAGE TITLE: {page_title}\n\n"
        f"KEYWORDS: {kw_list}\n\n"
        "Return JSON: {\"scores\": [{\"keyword\": \"...\", \"relevancy\": 1-10, \"reason\": \"one short sentence\"}]}"
    )
    try:
        raw = _chat(system, user, expect_json=True)
        data = json.loads(raw)
        score_map = {s["keyword"].lower(): s for s in data.get("scores", [])}
        out = []
        for k in keywords[:10]:
            s = score_map.get(k["keyword"].lower(), {})
            out.append({
                **k,
                "relevancy": s.get("relevancy", "N/A"),
                "reason": s.get("reason", ""),
            })
        return out
    except Exception as e:
        print(f"  [groq] relevancy scoring failed: {e}")
        return [{**k, "relevancy": "N/A", "reason": ""} for k in keywords[:10]]


def suggest_meta_improvements(url: str, title: str, meta_desc: str) -> dict:
    """Critique current meta-tags + propose improved versions."""
    system = (
        "You are an SEO specialist. Critique the current title & meta description, then propose "
        "an improved version. Title: aim 50-60 chars. Description: 150-160 chars. Return strict JSON."
    )
    user = (
        f"URL: {url}\nCURRENT TITLE ({len(title)} chars): {title}\n"
        f"CURRENT META DESC ({len(meta_desc)} chars): {meta_desc}\n\n"
        "Return JSON: {\"title_critique\": \"...\", \"suggested_title\": \"...\", "
        "\"desc_critique\": \"...\", \"suggested_description\": \"...\"}"
    )
    try:
        return json.loads(_chat(system, user, expect_json=True))
    except Exception as e:
        print(f"  [groq] meta suggestion failed: {e}")
        return {"title_critique": "", "suggested_title": "", "desc_critique": "", "suggested_description": ""}


def critique_headings(url: str, headings: list[dict]) -> dict:
    """Analyze heading hierarchy and suggest fixes."""
    system = (
        "You are an SEO content strategist. Analyze the heading sequence for hierarchy issues "
        "(missing H1, multiple H1s, skipped levels, weak keyword usage). Return strict JSON."
    )
    seq = [f"{h['level']}: {h['text'][:80]}" for h in headings[:30]]
    user = (
        f"URL: {url}\nHEADINGS:\n" + "\n".join(seq) + "\n\n"
        "Return JSON: {\"issues\": [\"...\"], \"recommendations\": [\"...\"]}"
    )
    try:
        return json.loads(_chat(system, user, expect_json=True))
    except Exception as e:
        print(f"  [groq] heading critique failed: {e}")
        return {"issues": [], "recommendations": []}


def suggest_internal_linking_and_ctas(url: str, page_title: str,
                                       internal_count: int, cta_count: int,
                                       all_ebryx_pages: list[str]) -> dict:
    """Propose internal linking opportunities + CTA improvements."""
    system = (
        "You are an SEO conversion strategist. Based on the page and the other pages on the site, "
        "suggest specific internal-linking opportunities and CTA improvements. Return strict JSON."
    )
    other_pages = [p for p in all_ebryx_pages if p != url][:20]
    user = (
        f"CURRENT PAGE: {url}\nTITLE: {page_title}\n"
        f"Current internal links on page: {internal_count}\n"
        f"Current CTA links on page: {cta_count}\n\n"
        f"OTHER SITE PAGES:\n" + "\n".join(other_pages) + "\n\n"
        "Return JSON: {\"internal_link_suggestions\": [\"specific page X should link to Y because Z\"], "
        "\"cta_suggestions\": [\"specific CTA improvement\"]}"
    )
    try:
        return json.loads(_chat(system, user, expect_json=True))
    except Exception as e:
        print(f"  [groq] linking/CTA failed: {e}")
        return {"internal_link_suggestions": [], "cta_suggestions": []}


def prioritize_keyword_gap(ebryx_domain: str, competitor_name: str,
                            competitor_only_kws: list[str]) -> dict:
    """Pick the highest-priority gap keywords Ebryx should target."""
    if not competitor_only_kws:
        return {"priority_keywords": [], "rationale": ""}
    system = (
        "You are an SEO strategist. From the competitor's keywords that the target site does not rank for, "
        "pick the top 5 most strategically valuable for the target to pursue. Return strict JSON."
    )
    user = (
        f"TARGET SITE: {ebryx_domain}\nCOMPETITOR: {competitor_name}\n\n"
        f"COMPETITOR-ONLY KEYWORDS:\n" + "\n".join(f"- {k}" for k in competitor_only_kws[:25]) + "\n\n"
        "Return JSON: {\"priority_keywords\": [{\"keyword\": \"...\", \"why\": \"one short reason\"}], "
        "\"rationale\": \"overall strategic note\"}"
    )
    try:
        return json.loads(_chat(system, user, expect_json=True))
    except Exception as e:
        print(f"  [groq] gap prioritization failed: {e}")
        return {"priority_keywords": [], "rationale": ""}
