"""Google Sheets writeback (Phase 2) — optional.

Requires a Google service account credentials JSON. If not configured,
the dashboard falls back to saving edits to a local JSON file.

Setup steps (one-time):
  1. Go to https://console.cloud.google.com → create or pick a project
  2. APIs & Services → Library → enable "Google Sheets API"
  3. APIs & Services → Credentials → Create Credentials → Service Account
  4. Once created, click the account → Keys → Add Key → JSON → download
  5. Save the JSON as `service_account.json` in the project root
  6. Open your Google Sheet → Share → add the service account's
     `client_email` as Editor
  7. Set GOOGLE_SHEET_ID in .env (just the ID part of the URL)
"""
import json
import os
import re
from pathlib import Path

LOCAL_OVERRIDE_PATH = Path("local_input_override.json")
SA_PATH = Path("service_account.json")


def has_service_account() -> bool:
    return SA_PATH.exists()


def _client():
    """Lazy import + auth — only loads if service account is configured."""
    import gspread
    from google.oauth2.service_account import Credentials
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_file(str(SA_PATH), scopes=scopes)
    return gspread.authorize(creds)


def _extract_sheet_id(url_or_id: str) -> str:
    m = re.search(r"docs\.google\.com/spreadsheets/d/([a-zA-Z0-9_-]+)", url_or_id)
    return m.group(1) if m else url_or_id.strip()


def write_back(url_or_id: str, competitors: list[dict], ebryx_pages: list[str]) -> dict:
    """
    Push the edited lists back to the Google Sheet (Tab 1 + Tab 2).
    Falls back to local JSON if service account is not set up.
    """
    if not has_service_account():
        save_local_override(competitors, ebryx_pages)
        return {
            "mode": "local",
            "message": "Service account not configured. Saved to "
                       f"{LOCAL_OVERRIDE_PATH}. The dashboard will use these "
                       "values for the next run. To enable real writeback, "
                       "follow the setup in modules/google_sheets.py docstring.",
        }

    sheet_id = _extract_sheet_id(url_or_id)
    try:
        gc = _client()
        sh = gc.open_by_key(sheet_id)
        # Tab 1: competitors
        ws1 = sh.get_worksheet(0)
        ws1.clear()
        ws1.update("A1", [["Competitor Name", "Website"]])
        if competitors:
            ws1.update(
                "A2",
                [[c["name"], c["website"]] for c in competitors],
            )
        # Tab 2: pages
        ws2 = sh.get_worksheet(1)
        ws2.clear()
        ws2.update("A1", [["URL"]])
        if ebryx_pages:
            ws2.update("A2", [[u] for u in ebryx_pages])
        return {"mode": "gsheet", "message": "Saved back to Google Sheets."}
    except Exception as e:
        save_local_override(competitors, ebryx_pages)
        return {
            "mode": "local-after-error",
            "message": f"Google Sheets write failed ({e}). "
                       f"Saved to {LOCAL_OVERRIDE_PATH} instead.",
        }


def save_local_override(competitors: list[dict], ebryx_pages: list[str]) -> None:
    LOCAL_OVERRIDE_PATH.write_text(json.dumps({
        "competitors": competitors,
        "ebryx_pages": ebryx_pages,
    }, indent=2))


def load_local_override() -> dict | None:
    if LOCAL_OVERRIDE_PATH.exists():
        try:
            return json.loads(LOCAL_OVERRIDE_PATH.read_text())
        except Exception:
            return None
    return None
