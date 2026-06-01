"""Read the input from either a local .xlsx file OR a Google Sheets URL.

Sheet1: competitors, Sheet2: Ebryx pages.
"""
import io
import re
import os
import tempfile
import pandas as pd
import requests
from urllib.parse import urlparse
import tldextract


# Match any Google Sheets URL and pull out the sheet ID.
# Examples that match:
#   https://docs.google.com/spreadsheets/d/1AbC.../edit
#   https://docs.google.com/spreadsheets/d/1AbC.../edit#gid=0
#   https://docs.google.com/spreadsheets/d/1AbC.../edit?usp=sharing
_GSHEET_RE = re.compile(r"docs\.google\.com/spreadsheets/d/([a-zA-Z0-9_-]+)")


def _is_google_sheets_url(s: str) -> bool:
    return bool(s) and "docs.google.com/spreadsheets" in s


def _download_gsheet_as_xlsx(url: str) -> str:
    """
    Download a public Google Sheet as an .xlsx file and return the local path.
    The sheet must be shared as 'Anyone with the link can view'.
    """
    m = _GSHEET_RE.search(url)
    if not m:
        raise ValueError(f"Could not extract sheet ID from URL: {url}")
    sheet_id = m.group(1)

    # Google's built-in XLSX export endpoint — works for public sheets
    export_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx"
    print(f"[input] Downloading Google Sheet (id={sheet_id})...")
    r = requests.get(export_url, timeout=30, allow_redirects=True)
    if r.status_code != 200:
        if r.status_code in (401, 403):
            raise RuntimeError(
                "Google Sheet is not publicly accessible. "
                "Open the sheet, click Share, change General access to "
                "'Anyone with the link' (Viewer), then try again."
            )
        raise RuntimeError(f"Failed to download sheet (HTTP {r.status_code}): {r.text[:200]}")

    # Sanity check: the response should look like an XLSX (PK zip magic bytes)
    if not r.content.startswith(b"PK"):
        raise RuntimeError(
            "Downloaded file doesn't look like a valid XLSX. "
            "Make sure the sheet is set to 'Anyone with the link can view'."
        )

    # Write to a temp file so pandas can read it
    fd, tmp_path = tempfile.mkstemp(suffix=".xlsx", prefix="gsheet_")
    os.close(fd)
    with open(tmp_path, "wb") as f:
        f.write(r.content)
    print(f"[input] Sheet downloaded to {tmp_path} ({len(r.content)} bytes)")
    return tmp_path


def _normalize_domain(url_or_domain: str) -> str:
    """Extract clean registered domain (e.g. 'ebryx.com')."""
    if not url_or_domain:
        return ""
    s = url_or_domain.strip()
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    ext = tldextract.extract(s)
    if ext.domain and ext.suffix:
        return f"{ext.domain}.{ext.suffix}"
    return urlparse(s).netloc or s


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def read_input(path_or_url: str):
    """
    Accepts either a local .xlsx path or a public Google Sheets URL.

    Returns dict:
      {
        "competitors": [{"name": str, "website": str, "domain": str}, ...],
        "ebryx_pages": [url, url, ...]
      }
    """
    # If it's a Google Sheets URL, download it to a temp file first
    if _is_google_sheets_url(path_or_url):
        path = _download_gsheet_as_xlsx(path_or_url)
    else:
        path = path_or_url
        if not os.path.exists(path):
            raise FileNotFoundError(f"Input file not found: {path}")

    sheets = pd.read_excel(path, sheet_name=None)
    sheet_names = list(sheets.keys())
    if len(sheet_names) < 2:
        raise ValueError(
            f"Input file must have at least 2 sheets (found {len(sheet_names)}: {sheet_names})"
        )

    comp_df = sheets[sheet_names[0]]
    pages_df = sheets[sheet_names[1]]

    # Find competitor columns flexibly
    comp_df.columns = [str(c).strip().lower() for c in comp_df.columns]
    name_col = next((c for c in comp_df.columns if "name" in c or "competitor" in c), comp_df.columns[0])
    site_col = next((c for c in comp_df.columns if "site" in c or "url" in c or "web" in c or "domain" in c), comp_df.columns[-1])

    competitors = []
    for _, row in comp_df.iterrows():
        name = str(row[name_col]).strip()
        site = str(row[site_col]).strip()
        if not name or name.lower() in ("nan", "none", ""):
            continue
        competitors.append({
            "name": name,
            "website": _normalize_url(site),
            "domain": _normalize_domain(site),
        })

    # Find page-url column flexibly
    pages_df.columns = [str(c).strip().lower() for c in pages_df.columns]
    url_col = next((c for c in pages_df.columns if "url" in c or "link" in c or "page" in c), pages_df.columns[0])
    ebryx_pages = []
    for v in pages_df[url_col].tolist():
        s = str(v).strip()
        if s and s.lower() not in ("nan", "none"):
            ebryx_pages.append(_normalize_url(s))

    return {"competitors": competitors, "ebryx_pages": ebryx_pages}


if __name__ == "__main__":
    import sys, json
    data = read_input(sys.argv[1])
    print(json.dumps(data, indent=2))
