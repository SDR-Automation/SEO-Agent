"""Lightweight SQLite store for run history — enables trend analysis.

Stores a flat record per run + per (run, competitor) row. Read-side helpers
return pandas DataFrames so the dashboard can chart them directly.
"""
import json
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from typing import Optional
import pandas as pd

DB_PATH = Path("trends.db")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    timestamp TEXT PRIMARY KEY,
    run_date TEXT NOT NULL,
    ebryx_domain TEXT,
    ebryx_dr REAL,
    ebryx_rank INTEGER,
    competitor_count INTEGER,
    ebryx_page_count INTEGER,
    ahrefs_units INTEGER,
    xlsx_path TEXT,
    pdf_path TEXT,
    summary_json TEXT
);

CREATE TABLE IF NOT EXISTS competitor_snapshots (
    timestamp TEXT,
    name TEXT,
    domain TEXT,
    domain_rating REAL,
    global_rank INTEGER,
    dr_source TEXT,
    keyword_count INTEGER,
    backlink_count INTEGER,
    top_keywords_json TEXT,
    PRIMARY KEY (timestamp, domain),
    FOREIGN KEY (timestamp) REFERENCES runs(timestamp) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_comp_domain ON competitor_snapshots(domain);
CREATE INDEX IF NOT EXISTS idx_runs_date ON runs(run_date);
"""


@contextmanager
def _conn():
    c = sqlite3.connect(DB_PATH)
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with _conn() as c:
        c.executescript(_SCHEMA)


def record_run(summary: dict) -> None:
    """Insert a completed run + per-competitor snapshots."""
    init_db()
    ts = summary["timestamp"]
    run_date = ts[:8]  # YYYYMMDD
    dr_obj = summary.get("ebryx_dr") or {}

    with _conn() as c:
        c.execute(
            """INSERT OR REPLACE INTO runs
            (timestamp, run_date, ebryx_domain, ebryx_dr, ebryx_rank,
             competitor_count, ebryx_page_count, ahrefs_units,
             xlsx_path, pdf_path, summary_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                ts, run_date, summary.get("ebryx_domain"),
                dr_obj.get("page_rank"), dr_obj.get("rank"),
                summary.get("competitor_count"), summary.get("ebryx_page_count"),
                summary.get("ahrefs_units", 0),
                summary.get("xlsx_path"), summary.get("pdf_path"),
                json.dumps(_strip_for_storage(summary)),
            ),
        )
        c.execute("DELETE FROM competitor_snapshots WHERE timestamp = ?", (ts,))
        for comp in summary.get("competitor_results", []):
            c.execute(
                """INSERT INTO competitor_snapshots
                (timestamp, name, domain, domain_rating, global_rank,
                 dr_source, keyword_count, backlink_count, top_keywords_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ts, comp.get("name"), comp.get("domain"),
                    comp.get("domain_rating"), comp.get("global_rank"),
                    comp.get("dr_source"),
                    len(comp.get("top_keywords") or []),
                    len(comp.get("top_backlinks") or []),
                    json.dumps(comp.get("top_keywords") or []),
                ),
            )


def _strip_for_storage(summary: dict) -> dict:
    """Keep run JSON compact — drop heaviest per-page detail."""
    out = {k: v for k, v in summary.items() if k != "ebryx_pages_results"}
    pages = []
    for p in summary.get("ebryx_pages_results", []):
        pages.append({
            "url": p.get("url"),
            "title": p.get("title"),
            "meta_description": p.get("meta_description"),
            "h1_count": p.get("h1_count"),
            "total_words": p.get("total_words"),
            "heading_count": len(p.get("headings") or []),
            "internal_link_count": len(p.get("internal_links") or []),
            "cta_count": len(p.get("cta_links") or []),
            "meta_suggestions": p.get("meta_suggestions"),
            "heading_critique": p.get("heading_critique"),
            "link_cta_suggestions": p.get("link_cta_suggestions"),
            "keywords_scored": p.get("keywords_scored", [])[:10],
        })
    out["ebryx_pages_results"] = pages
    return out


def list_runs() -> pd.DataFrame:
    init_db()
    with _conn() as c:
        return pd.read_sql_query(
            "SELECT timestamp, run_date, ebryx_domain, ebryx_dr, "
            "competitor_count, ebryx_page_count, ahrefs_units "
            "FROM runs ORDER BY timestamp DESC",
            c,
        )


def load_run(timestamp: str) -> Optional[dict]:
    init_db()
    with _conn() as c:
        cur = c.execute("SELECT summary_json FROM runs WHERE timestamp = ?", (timestamp,))
        row = cur.fetchone()
        return json.loads(row[0]) if row else None


def competitor_history(domain: Optional[str] = None) -> pd.DataFrame:
    init_db()
    with _conn() as c:
        if domain:
            return pd.read_sql_query(
                "SELECT * FROM competitor_snapshots WHERE domain = ? ORDER BY timestamp",
                c, params=(domain,),
            )
        return pd.read_sql_query(
            "SELECT * FROM competitor_snapshots ORDER BY timestamp", c,
        )


def ebryx_dr_history() -> pd.DataFrame:
    init_db()
    with _conn() as c:
        return pd.read_sql_query(
            "SELECT timestamp, ebryx_dr FROM runs WHERE ebryx_dr IS NOT NULL ORDER BY timestamp",
            c,
        )


def diff_runs(ts_a: str, ts_b: str) -> dict:
    """Compute keyword gains/losses + DR delta between two runs (b - a)."""
    a = load_run(ts_a)
    b = load_run(ts_b)
    if not a or not b:
        return {"error": "Run(s) not found"}

    def comp_kws(run):
        out = {}
        for c in run.get("competitor_results", []):
            out[c["domain"]] = set(c.get("top_keywords") or [])
        return out

    a_kws, b_kws = comp_kws(a), comp_kws(b)
    diffs = []
    for domain in set(a_kws) | set(b_kws):
        gained = list(b_kws.get(domain, set()) - a_kws.get(domain, set()))
        lost = list(a_kws.get(domain, set()) - b_kws.get(domain, set()))
        diffs.append({"domain": domain, "gained": gained, "lost": lost})

    return {
        "ebryx_dr_a": (a.get("ebryx_dr") or {}).get("page_rank"),
        "ebryx_dr_b": (b.get("ebryx_dr") or {}).get("page_rank"),
        "competitor_diffs": diffs,
    }
