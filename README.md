# SEO Agent

Automated SEO competitor + on-page audit tool. Takes a 2-tab Excel input, produces Excel + PDF reports. Uses **Ahrefs API v3** as the primary data source for Domain Rating, organic keywords, and backlinks — with free-source fallback if Ahrefs fails or quota runs out.

## Architecture

```
Ahrefs API v3  ──┐
                 ├──►  seo_data.py (router)  ──►  competitor_analyzer
Free sources  ───┘                                       │
(fallback)                                               │
                          scraper  ──────────────►  ebryx_analyzer
                          (live HTML)                    │
                                                         ▼
                          Groq LLM ────────────►  report_builder
                          (reasoning)              ├── Excel (11 tabs)
                                                   └── PDF (multi-page)
```

## What it does

**Competitor analysis (Sheet1):**
- Domain Rating + Ahrefs Rank (from Ahrefs)
- Top 5 organic keywords with **ranking position, search volume, KD, traffic, CPC** (from Ahrefs)
- Top 5 backlinks with **source DR, source traffic, dofollow flag, first-seen date** (from Ahrefs)
- Keyword gap analysis vs Ebryx
- Groq prioritization: which gap keywords are worth pursuing

**Ebryx on-page audit (Sheet2):**
- Aggregate Domain Rating
- Top 10 keywords across pages (+ aggregate density)
- URL structure
- Meta title + description (current + Groq-rewritten)
- Keyword density (singles + bigrams) with Groq-scored relevancy
- Heading hierarchy + Groq critique
- Internal linking & CTA improvement suggestions (Groq)

## Setup (VS Code)

1. **Virtual environment**
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS/Linux:
   source venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Get API keys**
   - **Groq** (required) — https://console.groq.com → free, instant
   - **Ahrefs API token** (recommended) — In Ahrefs go to Account Settings → API keys → Create new key. Check Account Settings → Limits & usage for your monthly unit allowance.
   - **Open PageRank** (fallback, optional) — https://www.domcop.com/openpagerank/auth/signup → free 10k/month
   - **SerpAPI** (fallback, optional) — https://serpapi.com → 100 searches/month free

4. **Configure `.env`**
   ```bash
   cp .env.example .env
   ```
   Open `.env` and paste your keys. `USE_AHREFS=true` is the default.

## Run

```bash
python main.py input.xlsx              # outputs to ./output/
python main.py input.xlsx my_reports/  # custom output dir
```

You'll get:
- `output/seo_report_YYYYMMDD_HHMMSS.xlsx` — 11 tabs covering everything
- `output/seo_report_YYYYMMDD_HHMMSS.pdf`  — formatted report

## Ahrefs API unit cost (important)

Per Ahrefs docs:
- **Minimum** cost per call is 50 units
- Pricing depends on `select` fields + number of rows returned
- Default rate limit: **60 requests per minute**

This agent's defaults are **cost-conservative**:

| Per competitor      | Endpoint                | Approx units |
|---------------------|-------------------------|--------------|
| Domain Rating       | `/domain-rating`        | 50 (minimum)|
| 5 organic keywords  | `/organic-keywords`     | ~50-100     |
| 5 backlinks         | `/all-backlinks`        | ~50-100     |
| **Total per comp.** |                         | **~150-250**|

For 10 competitors plus 1 for Ebryx, plan on **~1,500 – 3,000 units per full run**.

The agent caches every API response to disk under `.ahrefs_cache/`, so **repeating the same run consumes 0 units**. Delete that folder to force fresh data.

**Watch the logs** — every Ahrefs call prints `x-api-units-cost-total-actual` so you see exactly what each call costs. The final line of the run reports total units consumed.

### Cost-control switches

```bash
# In .env:
USE_AHREFS=false        # disable Ahrefs, use only free sources
```

Set `limit=` higher in `modules/competitor_analyzer.py` if you want more keywords/backlinks per competitor (will increase cost proportionally).

## Input format

Excel file with two sheets:

**Sheet1 — Competitors**
| Competitor Name | Website            |
|-----------------|--------------------|
| Acme Security   | https://acme.com   |
| BetaSec         | https://betasec.io |

**Sheet2 — Ebryx Pages**
| URL                                       |
|-------------------------------------------|
| https://ebryx.com/services/penetration... |
| https://ebryx.com/solutions/mdr           |

Column names are flexible — anything containing "name"/"website"/"url" works.

## Project structure

```
seo-agent/
├── main.py
├── config.py
├── requirements.txt
├── .env.example
├── README.md
├── sample_input.xlsx
└── modules/
    ├── input_reader.py        # Excel input parsing
    ├── scraper.py             # HTML fetch + on-page parse
    ├── seo_data.py            # Router: Ahrefs first, free fallback
    ├── seo_ahrefs.py          # Ahrefs API v3 client
    ├── seo_free.py            # Free fallback sources
    ├── groq_client.py         # LLM reasoning (Groq)
    ├── competitor_analyzer.py
    ├── ebryx_analyzer.py
    └── report_builder.py      # Excel + PDF output
```

## Troubleshooting

| Error / Symptom | Fix |
|-----------------|-----|
| `401 Unauthorized` from Ahrefs | Token is wrong or expired. Regenerate at Account Settings → API keys |
| `403 Forbidden` from Ahrefs | Endpoint may not be available on your plan. Agent will auto-fallback to free sources |
| `429 Too Many Requests` from Ahrefs | Exceeded 60 req/min. Agent already retries with backoff |
| Ahrefs returns 0 keywords / backlinks | Domain may be too small for indexed data — fallback kicks in automatically |
| All Ahrefs calls fail | Check `USE_AHREFS=true` in `.env`, verify token, check `Limits & usage` for remaining quota |
| Want to test without burning units | Set `USE_AHREFS=false` in `.env` — uses free sources only |
| Want to re-run without spending units | Don't delete `.ahrefs_cache/` — repeat runs hit cache for 0 cost |

## How the fallback works

The router (`seo_data.py`) tries Ahrefs first for each request. If the call raises any exception (auth error, network blip, quota exhausted, no data for a tiny domain), it logs the failure and falls back to the free source for that specific domain — the rest of the run continues normally with Ahrefs. You can mix Ahrefs data for big competitors with free data for the long tail in a single run.
