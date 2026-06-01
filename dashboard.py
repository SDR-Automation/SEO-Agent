"""
SEO Agent Dashboard — local Streamlit web app.

Run with:
    streamlit run dashboard.py

Phases covered:
  1. View past runs + trigger new runs (Google Sheets URL or manual lists)
  2. Edit competitors / pages and save back (Google Sheets or local override)
  3. Compare runs over time (DR trends + keyword diffs)
"""
import json
import time
import threading
from queue import Queue, Empty
from pathlib import Path
from datetime import datetime

import streamlit as st
import pandas as pd
import altair as alt

import config
from main import run_pipeline
from modules import run_index, google_sheets
from modules.input_reader import read_input as read_input_file


# =============================================================
#  PAGE SETUP
# =============================================================
st.set_page_config(
    page_title="Ebryx SEO Agent",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Minor custom styling — restrained
st.markdown(
    """
    <style>
      .block-container { padding-top: 2rem; padding-bottom: 2rem; }
      .stMetric { background: #f8f9fb; padding: 1rem; border-radius: 8px;
                  border: 1px solid #e6e8ee; }
      .stMetric label { font-size: 0.85rem !important; color: #6b7280 !important; }
      .stMetric [data-testid="stMetricValue"] { font-size: 1.6rem !important;
                                                 font-weight: 600 !important; }
      h1 { font-weight: 700 !important; letter-spacing: -0.02em; }
      h2, h3 { letter-spacing: -0.01em; }
      div[data-testid="stExpander"] { border-radius: 8px; }
      .small-muted { color: #6b7280; font-size: 0.85rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


# =============================================================
#  STATE
# =============================================================
if "run_thread" not in st.session_state:
    st.session_state.run_thread = None
if "run_queue" not in st.session_state:
    st.session_state.run_queue = None
if "run_log" not in st.session_state:
    st.session_state.run_log = []
if "run_result" not in st.session_state:
    st.session_state.run_result = None
if "run_error" not in st.session_state:
    st.session_state.run_error = None
if "selected_ts" not in st.session_state:
    st.session_state.selected_ts = None


# =============================================================
#  SIDEBAR
# =============================================================
st.sidebar.markdown("### 🔧 Configuration")
gsheet_url = st.sidebar.text_input(
    "Google Sheets URL",
    placeholder="https://docs.google.com/spreadsheets/d/.../edit",
    help="Sheet must be set to 'Anyone with the link can view'.",
)

# Show env status
with st.sidebar.expander("API status", expanded=False):
    groq_ok = bool(config.GROQ_API_KEY and not config.GROQ_API_KEY.startswith("your_"))
    ahrefs_ok = bool(config.AHREFS_API_TOKEN and not config.AHREFS_API_TOKEN.startswith("your_"))
    st.markdown(f"- Groq API: {'✅' if groq_ok else '❌'}")
    st.markdown(f"- Ahrefs API: {'✅' if ahrefs_ok else '⚠️ free fallback'}")
    st.markdown(f"- USE_AHREFS: `{config.USE_AHREFS}`")
    st.markdown(f"- Google Sheets writeback: {'✅' if google_sheets.has_service_account() else '⚠️ local-only'}")

st.sidebar.markdown("---")
st.sidebar.markdown("### 📂 Past runs")
runs_df = run_index.list_runs()
if runs_df.empty:
    st.sidebar.info("No runs yet.")
else:
    options = []
    for _, r in runs_df.iterrows():
        ts = r["timestamp"]
        nice = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]} {ts[9:11]}:{ts[11:13]}"
        dr = r["ebryx_dr"] if pd.notna(r["ebryx_dr"]) else "?"
        options.append((ts, f"{nice} — DR {dr} — {r['competitor_count']} comp"))
    labels = [o[1] for o in options]
    ts_values = [o[0] for o in options]
    pick = st.sidebar.radio(
        "Select run",
        labels,
        index=0,
        key="sidebar_run_pick",
        label_visibility="collapsed",
    )
    st.session_state.selected_ts = ts_values[labels.index(pick)]


# =============================================================
#  HEADER
# =============================================================
st.title("Ebryx SEO Agent")
st.markdown(
    '<p class="small-muted">Local dashboard — competitor analysis + on-page audit + trend tracking</p>',
    unsafe_allow_html=True,
)


# =============================================================
#  TABS
# =============================================================
tab_run, tab_view, tab_manage, tab_trends = st.tabs([
    "Run", "View Report", "Manage Input", "Trends",
])


# -------------------------------------------------------------
#  TAB 1 — RUN
# -------------------------------------------------------------
with tab_run:
    st.markdown("### Trigger a new analysis")

    source_mode = st.radio(
        "Input source",
        ["Google Sheet URL (from sidebar)", "Local override file", "Manual entry"],
        horizontal=True,
    )

    manual_competitors_df = None
    manual_pages = None

    if source_mode == "Local override file":
        ov = google_sheets.load_local_override()
        if ov:
            st.success(f"Loaded {len(ov.get('competitors', []))} competitors and "
                       f"{len(ov.get('ebryx_pages', []))} pages from local_input_override.json")
            st.dataframe(pd.DataFrame(ov["competitors"]), use_container_width=True, hide_index=True)
        else:
            st.warning("No local override file found. Use the 'Manage Input' tab to create one.")

    elif source_mode == "Manual entry":
        st.markdown("**Competitors** (Name + Website)")
        manual_competitors_df = st.data_editor(
            pd.DataFrame({"Name": [""] * 3, "Website": [""] * 3}),
            num_rows="dynamic",
            use_container_width=True,
            key="manual_comp_editor",
        )
        st.markdown("**Ebryx Pages** (one URL per line)")
        manual_pages_str = st.text_area(
            "URLs", placeholder="https://ebryx.com/\nhttps://ebryx.com/services/",
            height=120, label_visibility="collapsed",
        )
        manual_pages = [u.strip() for u in manual_pages_str.split("\n") if u.strip()]

    st.markdown("---")
    col_run, col_status = st.columns([1, 3])
    with col_run:
        run_disabled = (
            st.session_state.run_thread is not None
            and st.session_state.run_thread.is_alive()
        )
        clicked = st.button(
            "▶ Run analysis",
            type="primary",
            use_container_width=True,
            disabled=run_disabled,
        )
    with col_status:
        if run_disabled:
            st.info("⏳ A run is in progress — check the log below.")

    # ----- Trigger run -----
    if clicked:
        # Build the source argument
        source = None
        err = None
        if source_mode == "Google Sheet URL (from sidebar)":
            if not gsheet_url.strip():
                err = "Paste a Google Sheets URL in the sidebar first."
            else:
                source = gsheet_url.strip()
        elif source_mode == "Local override file":
            ov = google_sheets.load_local_override()
            if not ov:
                err = "No local override file found."
            else:
                source = {
                    "competitors": ov["competitors"],
                    "ebryx_pages": ov["ebryx_pages"],
                }
        else:  # Manual entry
            comps = []
            for _, r in manual_competitors_df.iterrows():
                name = str(r.get("Name", "")).strip()
                website = str(r.get("Website", "")).strip()
                if name and website and name.lower() != "nan":
                    comps.append({"name": name, "website": website})
            if not comps:
                err = "Enter at least one competitor."
            elif not manual_pages:
                err = "Enter at least one Ebryx page URL."
            else:
                source = {"competitors": comps, "ebryx_pages": manual_pages}

        if err:
            st.error(err)
        else:
            # Spin up background thread + queue for live logs
            q = Queue()
            st.session_state.run_queue = q
            st.session_state.run_log = []
            st.session_state.run_result = None
            st.session_state.run_error = None

            def _worker(src, queue):
                try:
                    result = run_pipeline(
                        src,
                        out_dir="output",
                        progress_cb=lambda line: queue.put(("log", line)),
                    )
                    queue.put(("done", result))
                except Exception as e:
                    queue.put(("error", str(e)))

            t = threading.Thread(target=_worker, args=(source, q), daemon=True)
            t.start()
            st.session_state.run_thread = t
            st.rerun()

    # ----- Live log poll -----
    if st.session_state.run_thread is not None:
        q = st.session_state.run_queue
        # Drain queue
        try:
            while True:
                kind, payload = q.get_nowait()
                if kind == "log":
                    st.session_state.run_log.append(payload)
                elif kind == "done":
                    st.session_state.run_result = payload
                    st.session_state.run_thread = None
                elif kind == "error":
                    st.session_state.run_error = payload
                    st.session_state.run_thread = None
        except Empty:
            pass

        # Show log
        st.markdown("### Live log")
        log_text = "\n".join(st.session_state.run_log[-200:])
        st.code(log_text or "(starting...)", language=None)

        # Auto-refresh while running
        if st.session_state.run_thread is not None and st.session_state.run_thread.is_alive():
            time.sleep(1.2)
            st.rerun()

    # ----- Show result -----
    if st.session_state.run_error:
        st.error(f"Run failed: {st.session_state.run_error}")
    elif st.session_state.run_result:
        r = st.session_state.run_result
        st.success(f"✓ Run completed: {r['timestamp']}")
        st.markdown(f"**Excel:** `{r['xlsx_path']}`")
        st.markdown(f"**PDF:** `{r['pdf_path']}`")
        st.markdown(f"**Ahrefs units consumed:** {r.get('ahrefs_units', 0)}")
        st.info("Switch to the 'View Report' tab to explore the results.")


# -------------------------------------------------------------
#  TAB 2 — VIEW REPORT
# -------------------------------------------------------------
with tab_view:
    if not st.session_state.selected_ts:
        st.info("Pick a run from the sidebar to view it here.")
    else:
        ts = st.session_state.selected_ts
        run = run_index.load_run(ts)
        if not run:
            st.error("Selected run not found in database.")
        else:
            comps = run.get("competitor_results", [])
            pages = run.get("ebryx_pages_results", [])
            dr_obj = run.get("ebryx_dr") or {}
            ebryx_dr = dr_obj.get("page_rank")
            top_kws = run.get("ebryx_top_kws") or []

            # ---- Metric cards ----
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Ebryx Domain Rating", ebryx_dr if ebryx_dr is not None else "—")
            c2.metric("Competitors", len(comps))
            c3.metric("Pages audited", len(pages))
            c4.metric("Ahrefs units", run.get("ahrefs_units", 0))

            # ---- Download buttons ----
            col_a, col_b = st.columns(2)
            xlsx_path = run.get("xlsx_path")
            pdf_path = run.get("pdf_path")
            if xlsx_path and Path(xlsx_path).exists():
                col_a.download_button(
                    "⬇ Download Excel",
                    data=Path(xlsx_path).read_bytes(),
                    file_name=Path(xlsx_path).name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                )
            if pdf_path and Path(pdf_path).exists():
                col_b.download_button(
                    "⬇ Download PDF",
                    data=Path(pdf_path).read_bytes(),
                    file_name=Path(pdf_path).name,
                    mime="application/pdf",
                    use_container_width=True,
                )

            st.markdown("---")

            sub_comp, sub_gap, sub_pages = st.tabs([
                "Competitors", "Keyword Gap", "Ebryx Pages",
            ])

            # --- Competitors sub-tab ---
            with sub_comp:
                overview = pd.DataFrame([{
                    "Name": c.get("name"),
                    "Domain": c.get("domain"),
                    "DR": c.get("domain_rating"),
                    "Global Rank": c.get("global_rank"),
                    "DR Source": c.get("dr_source"),
                    "# Keywords": len(c.get("top_keywords") or []),
                    "# Backlinks": len(c.get("top_backlinks") or []),
                } for c in comps])
                if not overview.empty:
                    st.dataframe(overview, use_container_width=True, hide_index=True)

                    # DR bar chart
                    if "DR" in overview and overview["DR"].notna().any():
                        chart_data = overview[["Name", "DR"]].dropna()
                        st.altair_chart(
                            alt.Chart(chart_data)
                            .mark_bar(color="#1f3a93")
                            .encode(
                                x=alt.X("Name:N", sort="-y", title=None),
                                y=alt.Y("DR:Q", title="Domain Rating"),
                                tooltip=["Name", "DR"],
                            )
                            .properties(height=260),
                            use_container_width=True,
                        )

                    # Detail per competitor
                    for c in comps:
                        with st.expander(f"📁 {c.get('name')} — DR {c.get('domain_rating') or '?'}"):
                            kws_detailed = c.get("top_keywords_detailed") or []
                            if kws_detailed and any(k.get("position") is not None for k in kws_detailed):
                                st.markdown("**Top keywords (from Ahrefs)**")
                                st.dataframe(
                                    pd.DataFrame(kws_detailed),
                                    use_container_width=True,
                                    hide_index=True,
                                )
                            else:
                                st.markdown("**Top keywords**")
                                for k in c.get("top_keywords", []):
                                    st.markdown(f"- {k}")
                            st.markdown("**Top backlinks**")
                            bl = c.get("top_backlinks") or []
                            if bl:
                                st.dataframe(
                                    pd.DataFrame(bl),
                                    use_container_width=True,
                                    hide_index=True,
                                )
                            else:
                                st.caption("(none found)")

            # --- Keyword Gap sub-tab ---
            with sub_gap:
                gap_rows = []
                for c in comps:
                    g = c.get("keyword_gap") or {}
                    priority_map = {
                        p.get("keyword", "").lower(): p.get("why", "")
                        for p in (c.get("priority_gap") or {}).get("priority_keywords", [])
                    }
                    for k in g.get("competitor_only", []):
                        gap_rows.append({
                            "Competitor": c.get("name"),
                            "Type": "Competitor-only",
                            "Keyword": k,
                            "Priority Reason": priority_map.get(k.lower(), ""),
                        })
                    for k in g.get("shared", []):
                        gap_rows.append({
                            "Competitor": c.get("name"), "Type": "Shared",
                            "Keyword": k, "Priority Reason": "",
                        })
                if gap_rows:
                    gap_df = pd.DataFrame(gap_rows)
                    only_priority = st.checkbox("Show only priority gap keywords", value=False)
                    if only_priority:
                        gap_df = gap_df[gap_df["Priority Reason"] != ""]
                    st.dataframe(gap_df, use_container_width=True, hide_index=True)
                else:
                    st.info("No gap data available.")

            # --- Ebryx Pages sub-tab ---
            with sub_pages:
                if not pages:
                    st.info("No page data in this run.")
                else:
                    page_urls = [p.get("url") for p in pages]
                    pick_url = st.selectbox("Page", page_urls)
                    page = next((p for p in pages if p.get("url") == pick_url), None)
                    if page:
                        c1, c2, c3 = st.columns(3)
                        c1.metric("Words", page.get("total_words") or page.get("heading_count") or "—")
                        c2.metric("H1 count", page.get("h1_count") or "—")
                        c3.metric("Internal links", page.get("internal_link_count") or "—")

                        with st.expander("Title & meta", expanded=True):
                            st.markdown(f"**Current title:** {page.get('title') or '(missing)'}")
                            st.markdown(f"**Current meta description:** {page.get('meta_description') or '(missing)'}")
                            sug = page.get("meta_suggestions") or {}
                            if sug.get("title_critique"):
                                st.markdown(f"_Title critique:_ {sug['title_critique']}")
                            if sug.get("suggested_title"):
                                st.success(f"Suggested title: {sug['suggested_title']}")
                            if sug.get("desc_critique"):
                                st.markdown(f"_Description critique:_ {sug['desc_critique']}")
                            if sug.get("suggested_description"):
                                st.success(f"Suggested description: {sug['suggested_description']}")

                        with st.expander("Heading critique"):
                            hc = page.get("heading_critique") or {}
                            if hc.get("issues"):
                                st.markdown("**Issues:**")
                                for i in hc["issues"]:
                                    st.markdown(f"- {i}")
                            if hc.get("recommendations"):
                                st.markdown("**Recommendations:**")
                                for r in hc["recommendations"]:
                                    st.markdown(f"- {r}")

                        with st.expander("Internal linking & CTAs"):
                            lc = page.get("link_cta_suggestions") or {}
                            if lc.get("internal_link_suggestions"):
                                st.markdown("**Internal link suggestions:**")
                                for s in lc["internal_link_suggestions"]:
                                    st.markdown(f"- {s}")
                            if lc.get("cta_suggestions"):
                                st.markdown("**CTA suggestions:**")
                                for s in lc["cta_suggestions"]:
                                    st.markdown(f"- {s}")

                        with st.expander("Keyword density & relevancy"):
                            kw = page.get("keywords_scored") or []
                            if kw:
                                st.dataframe(pd.DataFrame(kw), use_container_width=True, hide_index=True)
                            else:
                                st.caption("(no keyword data)")


# -------------------------------------------------------------
#  TAB 3 — MANAGE INPUT
# -------------------------------------------------------------
with tab_manage:
    st.markdown("### Edit competitors & pages")
    st.caption(
        "Pull the current list from your Google Sheet, edit it inline, then either "
        "save back to the sheet (requires service account setup) or save to a local override file."
    )

    col_load1, col_load2 = st.columns([1, 3])
    with col_load1:
        load_clicked = st.button("⬇ Load from Google Sheet", use_container_width=True)
    if load_clicked:
        if not gsheet_url.strip():
            st.error("Paste a Google Sheets URL in the sidebar first.")
        else:
            try:
                data = read_input_file(gsheet_url.strip())
                st.session_state["mgmt_comps"] = pd.DataFrame(
                    [{"Name": c["name"], "Website": c["website"]} for c in data["competitors"]]
                )
                st.session_state["mgmt_pages"] = "\n".join(data["ebryx_pages"])
                st.success(f"Loaded {len(data['competitors'])} competitors, "
                           f"{len(data['ebryx_pages'])} pages.")
            except Exception as e:
                st.error(f"Load failed: {e}")

    if "mgmt_comps" not in st.session_state:
        ov = google_sheets.load_local_override()
        if ov:
            st.session_state["mgmt_comps"] = pd.DataFrame(
                [{"Name": c["name"], "Website": c["website"]} for c in ov["competitors"]]
            )
            st.session_state["mgmt_pages"] = "\n".join(ov["ebryx_pages"])
        else:
            st.session_state["mgmt_comps"] = pd.DataFrame({"Name": [""], "Website": [""]})
            st.session_state["mgmt_pages"] = ""

    st.markdown("**Competitors**")
    edited = st.data_editor(
        st.session_state["mgmt_comps"],
        num_rows="dynamic", use_container_width=True, key="mgmt_editor",
    )
    st.markdown("**Ebryx pages** (one URL per line)")
    edited_pages = st.text_area("URLs", value=st.session_state["mgmt_pages"], height=200, label_visibility="collapsed")

    col_s1, col_s2 = st.columns(2)
    if col_s1.button("💾 Save back to Google Sheet", use_container_width=True):
        if not gsheet_url.strip():
            st.error("Paste a Google Sheets URL in the sidebar first.")
        else:
            comps = [
                {"name": str(r["Name"]).strip(), "website": str(r["Website"]).strip()}
                for _, r in edited.iterrows()
                if str(r.get("Name", "")).strip() and str(r.get("Name", "")).strip().lower() != "nan"
            ]
            pages_list = [u.strip() for u in edited_pages.split("\n") if u.strip()]
            res = google_sheets.write_back(gsheet_url.strip(), comps, pages_list)
            if res["mode"] == "gsheet":
                st.success(res["message"])
            else:
                st.warning(res["message"])

    if col_s2.button("💾 Save to local override (no Sheets API needed)", use_container_width=True):
        comps = [
            {"name": str(r["Name"]).strip(), "website": str(r["Website"]).strip()}
            for _, r in edited.iterrows()
            if str(r.get("Name", "")).strip() and str(r.get("Name", "")).strip().lower() != "nan"
        ]
        pages_list = [u.strip() for u in edited_pages.split("\n") if u.strip()]
        google_sheets.save_local_override(comps, pages_list)
        st.success(f"Saved {len(comps)} competitors and {len(pages_list)} pages to local_input_override.json")


# -------------------------------------------------------------
#  TAB 4 — TRENDS
# -------------------------------------------------------------
with tab_trends:
    st.markdown("### Trends over time")
    all_runs = run_index.list_runs()
    if len(all_runs) < 2:
        st.info(f"Trends become useful after 2+ runs. You currently have {len(all_runs)} run(s).")
    else:
        # --- Ebryx DR line chart ---
        dr_hist = run_index.ebryx_dr_history()
        if not dr_hist.empty:
            dr_hist["dt"] = pd.to_datetime(dr_hist["timestamp"], format="%Y%m%d_%H%M%S")
            st.markdown("**Ebryx Domain Rating over time**")
            st.altair_chart(
                alt.Chart(dr_hist)
                .mark_line(point=True, color="#1f3a93")
                .encode(
                    x=alt.X("dt:T", title="Date"),
                    y=alt.Y("ebryx_dr:Q", title="DR"),
                    tooltip=["dt:T", "ebryx_dr"],
                )
                .properties(height=280),
                use_container_width=True,
            )

        # --- Per-competitor DR ---
        hist = run_index.competitor_history()
        if not hist.empty:
            hist["dt"] = pd.to_datetime(hist["timestamp"], format="%Y%m%d_%H%M%S")
            domains = sorted(hist["domain"].unique())
            picked = st.multiselect("Competitors to chart", domains, default=domains[:5])
            chart_df = hist[hist["domain"].isin(picked)]
            if not chart_df.empty:
                st.markdown("**Competitor Domain Rating over time**")
                st.altair_chart(
                    alt.Chart(chart_df)
                    .mark_line(point=True)
                    .encode(
                        x=alt.X("dt:T", title="Date"),
                        y=alt.Y("domain_rating:Q", title="DR"),
                        color=alt.Color("domain:N", title="Domain"),
                        tooltip=["dt:T", "domain", "domain_rating"],
                    )
                    .properties(height=320),
                    use_container_width=True,
                )

        # --- Diff two runs ---
        st.markdown("---")
        st.markdown("### Compare two runs")
        ts_options = all_runs["timestamp"].tolist()
        col_a, col_b = st.columns(2)
        ts_a = col_a.selectbox("Earlier run (A)", ts_options, index=min(1, len(ts_options) - 1))
        ts_b = col_b.selectbox("Later run (B)", ts_options, index=0)
        if ts_a == ts_b:
            st.info("Pick two different runs.")
        else:
            diff = run_index.diff_runs(ts_a, ts_b)
            if "error" in diff:
                st.error(diff["error"])
            else:
                c1, c2, c3 = st.columns(3)
                c1.metric("Ebryx DR (A)", diff.get("ebryx_dr_a") or "—")
                c2.metric("Ebryx DR (B)", diff.get("ebryx_dr_b") or "—")
                a_val = diff.get("ebryx_dr_a") or 0
                b_val = diff.get("ebryx_dr_b") or 0
                c3.metric("Δ", f"{b_val - a_val:+.1f}" if (a_val or b_val) else "—")

                st.markdown("**Keywords gained / lost per competitor**")
                for d in diff.get("competitor_diffs", []):
                    if not d["gained"] and not d["lost"]:
                        continue
                    with st.expander(f"{d['domain']}"):
                        col_g, col_l = st.columns(2)
                        col_g.markdown("**Gained**")
                        for k in d["gained"]:
                            col_g.markdown(f"- 🟢 {k}")
                        col_l.markdown("**Lost**")
                        for k in d["lost"]:
                            col_l.markdown(f"- 🔴 {k}")
