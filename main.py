"""
SEO Agent — entry point.

CLI usage:
    python main.py path/to/input.xlsx [output_dir]
    python main.py "https://docs.google.com/spreadsheets/d/.../edit"

Programmatic usage (from dashboard):
    from main import run_pipeline
    result = run_pipeline(
        source="https://docs.google.com/..." OR list of dicts,
        out_dir="output",
        progress_cb=lambda msg: print(msg)
    )
"""
import sys
import os
import io
import time
from contextlib import redirect_stdout
from datetime import datetime

import config
from modules import (
    input_reader,
    competitor_analyzer,
    ebryx_analyzer,
    report_builder,
    seo_data,
    run_index,
)
from modules.input_reader import _normalize_domain, _normalize_url, _normalize_domain as _nd


class _StreamingStdout:
    """File-like object that fans every print() out to a progress callback."""
    def __init__(self, callback):
        self.callback = callback
        self._buffer = ""

    def write(self, s):
        if not s:
            return
        sys.__stdout__.write(s)
        sys.__stdout__.flush()
        self._buffer += s
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip() and self.callback:
                try:
                    self.callback(line)
                except Exception:
                    pass

    def flush(self):
        sys.__stdout__.flush()


def run_pipeline(source, out_dir: str = "output", progress_cb=None) -> dict:
    """
    Run the full SEO pipeline.

    Args:
      source: one of
        - str path to a local .xlsx file
        - str Google Sheets URL
        - dict {"competitors": [{"name": ..., "website": ...}], "ebryx_pages": [url, ...]}
      out_dir: where reports go
      progress_cb: optional fn(line: str) called for each log line

    Returns:
      {
        "xlsx_path": str, "pdf_path": str,
        "timestamp": str (YYYYMMDD_HHMMSS),
        "ebryx_domain": str,
        "ebryx_dr": dict,
        "competitor_count": int,
        "ebryx_page_count": int,
        "ahrefs_units": int,
      }
    """
    os.makedirs(out_dir, exist_ok=True)

    # Route all `print(...)` through the progress callback if provided
    stream = _StreamingStdout(progress_cb) if progress_cb else None

    def _run():
        config.validate()
        seo_data.preflight()

        # Resolve input source
        if isinstance(source, dict):
            print("[main] Source: explicit dict (from dashboard)")
            competitors = [
                {
                    "name": c["name"],
                    "website": _normalize_url(c["website"]),
                    "domain": _nd(c["website"]),
                }
                for c in source.get("competitors", [])
                if c.get("name") and c.get("website")
            ]
            ebryx_pages_urls = [
                _normalize_url(u) for u in source.get("ebryx_pages", []) if u
            ]
        else:
            print(f"[main] Reading input: {source}")
            data = input_reader.read_input(source)
            competitors = data["competitors"]
            ebryx_pages_urls = data["ebryx_pages"]

        if not competitors:
            raise RuntimeError("No competitors found in input.")
        if not ebryx_pages_urls:
            raise RuntimeError("No Ebryx pages found in input.")

        print(f"[main] Competitors: {len(competitors)}, Ebryx pages: {len(ebryx_pages_urls)}")
        ebryx_domain = _normalize_domain(ebryx_pages_urls[0])
        print(f"[main] Ebryx domain: {ebryx_domain}")

        print("\n[main] --- Phase 1: Ebryx on-page analysis ---")
        ebryx_pages_results = ebryx_analyzer.analyze_ebryx_pages(ebryx_pages_urls)
        ebryx_top_kws = ebryx_analyzer.aggregate_top_keywords(ebryx_pages_results, top_n=10)
        ebryx_kw_list = [k["keyword"] for k in ebryx_top_kws]

        print("\n[main] --- Phase 2: Competitor analysis ---")
        competitor_results, ebryx_dr = competitor_analyzer.analyze_competitors(
            competitors, ebryx_domain, ebryx_kw_list
        )

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        xlsx_path = os.path.join(out_dir, f"seo_report_{ts}.xlsx")
        pdf_path = os.path.join(out_dir, f"seo_report_{ts}.pdf")

        print(f"\n[main] --- Phase 3: Building reports ---")
        print(f"  Writing Excel → {xlsx_path}")
        report_builder.build_excel(
            competitor_results, ebryx_dr, ebryx_pages_results,
            ebryx_top_kws, ebryx_domain, xlsx_path
        )
        print(f"  Writing PDF   → {pdf_path}")
        report_builder.build_pdf(
            competitor_results, ebryx_dr, ebryx_pages_results,
            ebryx_top_kws, ebryx_domain, pdf_path
        )

        ahrefs_units = 0
        try:
            from modules import seo_ahrefs
            ahrefs_units = seo_ahrefs.units_used_this_run()
        except Exception:
            pass
        seo_data.teardown()

        summary = {
            "timestamp": ts,
            "xlsx_path": xlsx_path,
            "pdf_path": pdf_path,
            "ebryx_domain": ebryx_domain,
            "ebryx_dr": ebryx_dr,
            "competitor_count": len(competitors),
            "ebryx_page_count": len(ebryx_pages_urls),
            "ahrefs_units": ahrefs_units,
            "competitor_results": competitor_results,
            "ebryx_pages_results": ebryx_pages_results,
            "ebryx_top_kws": ebryx_top_kws,
        }

        # Index this run into the SQLite DB for trends
        try:
            run_index.record_run(summary)
            print(f"[main] Run indexed in trends DB.")
        except Exception as e:
            print(f"[main] Failed to index run: {e}")

        print(f"\n[main] ✓ Done.\n  Excel: {xlsx_path}\n  PDF:   {pdf_path}")
        return summary

    if stream:
        with redirect_stdout(stream):
            return _run()
    return _run()


def main():
    """CLI entry point."""
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    source = sys.argv[1]
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "output"
    run_pipeline(source, out_dir=out_dir)


if __name__ == "__main__":
    main()
