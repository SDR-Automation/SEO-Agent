"""Centralized configuration loaded from .env file."""
import os
from dotenv import load_dotenv

load_dotenv()

# ----- LLM (Groq) -----
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

# ----- Ahrefs API (primary SEO data source) -----
AHREFS_API_TOKEN = os.getenv("AHREFS_API_TOKEN", "")
USE_AHREFS = os.getenv("USE_AHREFS", "true").lower() in ("true", "1", "yes")

# ----- Free fallback sources -----
OPEN_PAGERANK_API_KEY = os.getenv("OPEN_PAGERANK_API_KEY", "")
SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

# ----- HTTP scraping settings -----
REQUEST_DELAY = float(os.getenv("REQUEST_DELAY_SECONDS", "2"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "15"))
USER_AGENT = os.getenv(
    "USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
)

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

BRAND_NAME = "Ebryx"


def validate():
    """Raise clear errors if required keys are missing; warn for optional ones."""
    missing = []
    if not GROQ_API_KEY or GROQ_API_KEY.startswith("your_"):
        missing.append("GROQ_API_KEY")

    ahrefs_set = AHREFS_API_TOKEN and not AHREFS_API_TOKEN.startswith("your_")
    opr_set = OPEN_PAGERANK_API_KEY and not OPEN_PAGERANK_API_KEY.startswith("your_")

    if USE_AHREFS and not ahrefs_set:
        print("[WARN] USE_AHREFS=true but AHREFS_API_TOKEN is not set — will use free sources only.")
    if not USE_AHREFS and not opr_set:
        print("[WARN] Ahrefs disabled and OPEN_PAGERANK_API_KEY not set — DR scores will be empty.")

    if missing:
        raise RuntimeError(
            f"Missing required env vars: {', '.join(missing)}. "
            "Copy .env.example to .env and fill in your keys."
        )
