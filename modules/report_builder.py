"""Build Excel (multi-tab) and PDF deliverables from analysis results."""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)

# --- Excel styling helpers ---
HEADER_FILL = PatternFill("solid", start_color="1F3A93")
HEADER_FONT = Font(name="Arial", bold=True, color="FFFFFF", size=11)
SUBHEADER_FILL = PatternFill("solid", start_color="D6E4F2")
SUBHEADER_FONT = Font(name="Arial", bold=True, color="1F3A93", size=11)
DEFAULT_FONT = Font(name="Arial", size=10)
THIN = Side(border_style="thin", color="CCCCCC")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top", horizontal="left")


def _style_header_row(ws, row_idx: int, ncols: int):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER


def _autosize(ws, max_width: int = 60):
    for col in ws.columns:
        try:
            length = max((len(str(c.value)) for c in col if c.value is not None), default=10)
        except Exception:
            length = 12
        letter = get_column_letter(col[0].column)
        ws.column_dimensions[letter].width = min(max(length + 2, 12), max_width)


def _set_row(ws, row: int, values: list, wrap: bool = True):
    for i, v in enumerate(values, start=1):
        cell = ws.cell(row=row, column=i, value=v)
        cell.font = DEFAULT_FONT
        if wrap:
            cell.alignment = WRAP
        cell.border = BORDER


# ---------------- EXCEL BUILDER ----------------
def build_excel(competitor_results, ebryx_dr, ebryx_pages, ebryx_top_kws, ebryx_domain, out_path):
    wb = Workbook()
    wb.remove(wb.active)

    # ----- Tab 1: Summary -----
    ws = wb.create_sheet("Summary")
    ws["A1"] = "SEO Audit Summary"
    ws["A1"].font = Font(name="Arial", bold=True, size=16, color="1F3A93")
    ws.merge_cells("A1:D1")

    ws["A3"] = "Target Domain"
    ws["B3"] = ebryx_domain
    ws["A4"] = "Target Domain Rating"
    ws["B4"] = ebryx_dr.get("page_rank") if ebryx_dr else "N/A"
    ws["A5"] = "Target Global Rank"
    ws["B5"] = ebryx_dr.get("rank") if ebryx_dr else "N/A"
    ws["A6"] = "Competitors Analyzed"
    ws["B6"] = len(competitor_results)
    ws["A7"] = "Ebryx Pages Audited"
    ws["B7"] = len(ebryx_pages)
    for r in range(3, 8):
        ws.cell(row=r, column=1).font = Font(name="Arial", bold=True, size=11)
    _autosize(ws)

    # ----- Tab 2: Competitor Overview -----
    ws = wb.create_sheet("Competitor Overview")
    headers = ["Competitor", "Website", "Domain", "Domain Rating", "Global Rank",
               "# Top Keywords", "# Backlinks Found", "DR Source"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for c in competitor_results:
        ws.append([
            c["name"], c["website"], c["domain"],
            c.get("domain_rating", "N/A"),
            c.get("global_rank", "N/A"),
            len(c.get("top_keywords", [])),
            len(c.get("top_backlinks", [])),
            c.get("dr_source", ""),
        ])
    for r in range(2, ws.max_row + 1):
        _set_row(ws, r, [ws.cell(row=r, column=col).value for col in range(1, len(headers) + 1)], wrap=False)
    _autosize(ws)

    # ----- Tab 3: Competitor Keywords -----
    ws = wb.create_sheet("Competitor Keywords")
    headers = ["Competitor", "Rank", "Keyword", "Position", "Search Volume",
               "Keyword Difficulty", "Traffic", "CPC", "Ranking URL", "Data Source"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for c in competitor_results:
        detailed = c.get("top_keywords_detailed") or []
        if detailed:
            for i, kw in enumerate(detailed, start=1):
                ws.append([
                    c["name"], i, kw.get("keyword", ""),
                    kw.get("position", ""), kw.get("volume", ""),
                    kw.get("kd", ""), kw.get("traffic", ""),
                    kw.get("cpc", ""), kw.get("url", ""),
                    kw.get("source", ""),
                ])
        else:
            # Backwards-compat for any pre-existing free-only data
            for i, kw in enumerate(c.get("top_keywords", []), start=1):
                ws.append([c["name"], i, kw, "", "", "", "", "", "", "free"])
    _autosize(ws, max_width=50)

    # ----- Tab 4: Competitor Backlinks -----
    ws = wb.create_sheet("Competitor Backlinks")
    headers = ["Competitor", "Source URL", "Target URL", "Anchor Text",
               "Source DR", "Source Traffic", "Dofollow", "First Seen", "Data Source"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for c in competitor_results:
        for b in c.get("top_backlinks", []):
            ws.append([
                c["name"],
                b.get("source_url", ""),
                b.get("target_url", ""),
                b.get("anchor_text", ""),
                b.get("source_dr", ""),
                b.get("source_traffic", ""),
                b.get("is_dofollow", ""),
                b.get("first_seen", ""),
                b.get("source", ""),
            ])
    _autosize(ws, max_width=60)

    # ----- Tab 5: Keyword Gap -----
    ws = wb.create_sheet("Keyword Gap vs Ebryx")
    headers = ["Competitor", "Gap Type", "Keyword", "Priority Reason"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for c in competitor_results:
        priority_map = {p["keyword"].lower(): p.get("why", "")
                        for p in c.get("priority_gap", {}).get("priority_keywords", [])}
        for k in c["keyword_gap"]["competitor_only"]:
            ws.append([c["name"], "Competitor-only (Ebryx missing)", k, priority_map.get(k.lower(), "")])
        for k in c["keyword_gap"]["shared"]:
            ws.append([c["name"], "Shared", k, ""])
        for k in c["keyword_gap"]["ebryx_only"]:
            ws.append([c["name"], "Ebryx-only", k, ""])
    _autosize(ws)

    # ----- Tab 6: Ebryx Top Keywords -----
    ws = wb.create_sheet("Ebryx Top Keywords")
    headers = ["Keyword", "Total Count Across Pages", "Avg Density (%)"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for k in ebryx_top_kws:
        ws.append([k["keyword"], k["total_count"], k["avg_density_pct"]])
    _autosize(ws)

    # ----- Tab 7: Ebryx Page Audit (one row per page) -----
    ws = wb.create_sheet("Ebryx Page Audit")
    headers = [
        "URL", "URL Path", "Path Segments", "Title", "Title Len",
        "Meta Description", "Meta Desc Len", "Suggested Title", "Suggested Description",
        "H1 Count", "Total Headings", "Total Words", "Internal Links", "External Links",
        "CTA Links Found", "Images", "Images w/ Alt"
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for p in ebryx_pages:
        if "error" in p:
            ws.append([p["url"], "", "", f"ERROR: {p['error']}", *([""] * 13)])
            continue
        sug = p.get("meta_suggestions", {}) or {}
        ws.append([
            p["url"], p["url_path"], " / ".join(p["url_segments"]),
            p["title"], p["title_length"],
            p["meta_description"], p["meta_desc_length"],
            sug.get("suggested_title", ""),
            sug.get("suggested_description", ""),
            p["h1_count"], len(p["headings"]), p["total_words"],
            len(p["internal_links"]), len(p["external_links"]),
            len(p["cta_links"]), p["img_total"], p["img_with_alt"],
        ])
    _autosize(ws, max_width=50)

    # ----- Tab 8: Ebryx Page Keywords (with density + relevancy) -----
    ws = wb.create_sheet("Ebryx Keyword Density")
    headers = ["URL", "Keyword / Phrase", "Count", "Density (%)", "Relevancy (1-10)", "Reason"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for p in ebryx_pages:
        if "error" in p:
            continue
        for kw in p.get("keywords_scored", []):
            ws.append([
                p["url"], kw["keyword"], kw["count"], kw["density_pct"],
                kw.get("relevancy", "N/A"), kw.get("reason", "")
            ])
    _autosize(ws, max_width=50)

    # ----- Tab 9: Heading Sequence -----
    ws = wb.create_sheet("Ebryx Heading Sequence")
    headers = ["URL", "Order", "Level", "Heading Text"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for p in ebryx_pages:
        if "error" in p:
            continue
        for i, h in enumerate(p["headings"], start=1):
            ws.append([p["url"], i, h["level"], h["text"]])
    _autosize(ws, max_width=80)

    # ----- Tab 10: Heading Critique & Recommendations -----
    ws = wb.create_sheet("Heading Critique")
    headers = ["URL", "Issues", "Recommendations"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for p in ebryx_pages:
        if "error" in p:
            continue
        hc = p.get("heading_critique", {}) or {}
        ws.append([
            p["url"],
            "\n".join(f"• {i}" for i in hc.get("issues", [])),
            "\n".join(f"• {r}" for r in hc.get("recommendations", [])),
        ])
    _autosize(ws, max_width=80)

    # ----- Tab 11: Internal Linking & CTA Suggestions -----
    ws = wb.create_sheet("Linking & CTA Suggestions")
    headers = ["URL", "Internal Link Suggestions", "CTA Suggestions"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    for p in ebryx_pages:
        if "error" in p:
            continue
        s = p.get("link_cta_suggestions", {}) or {}
        ws.append([
            p["url"],
            "\n".join(f"• {x}" for x in s.get("internal_link_suggestions", [])),
            "\n".join(f"• {x}" for x in s.get("cta_suggestions", [])),
        ])
    _autosize(ws, max_width=80)

    wb.save(out_path)
    return out_path


# ---------------- PDF BUILDER ----------------
def build_pdf(competitor_results, ebryx_dr, ebryx_pages, ebryx_top_kws, ebryx_domain, out_path):
    doc = SimpleDocTemplate(out_path, pagesize=A4,
                            leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], textColor=colors.HexColor("#1F3A93"),
                        fontSize=20, spaceAfter=12)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], textColor=colors.HexColor("#1F3A93"),
                        fontSize=14, spaceAfter=8)
    h3 = ParagraphStyle("h3", parent=styles["Heading3"], textColor=colors.HexColor("#333333"),
                        fontSize=12, spaceAfter=6)
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=10, leading=13)
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=9, leading=11)

    story = []
    story.append(Paragraph("SEO Audit Report", h1))
    story.append(Paragraph(f"<b>Target site:</b> {ebryx_domain}", body))
    dr_str = ebryx_dr.get("page_rank") if ebryx_dr else "N/A"
    rank_str = ebryx_dr.get("rank") if ebryx_dr else "N/A"
    story.append(Paragraph(f"<b>Domain Rating:</b> {dr_str} &nbsp;&nbsp; <b>Global Rank:</b> {rank_str}", body))
    story.append(Spacer(1, 12))

    # Competitor overview table
    story.append(Paragraph("1. Competitor Overview", h2))
    table_data = [["Competitor", "Domain", "DR", "Rank"]]
    for c in competitor_results:
        table_data.append([
            c["name"], c["domain"],
            str(c.get("domain_rating", "N/A")),
            str(c.get("global_rank", "N/A")),
        ])
    t = Table(table_data, colWidths=[5 * cm, 5 * cm, 2.5 * cm, 2.5 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A93")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FB")]),
    ]))
    story.append(t)
    story.append(Spacer(1, 14))

    # Per-competitor detail
    for c in competitor_results:
        story.append(Paragraph(f"Competitor: {c['name']}", h3))
        story.append(Paragraph(f"<b>Website:</b> {c['website']}", small))
        story.append(Paragraph(
            f"<b>DR:</b> {c.get('domain_rating', 'N/A')} &nbsp; <b>Global Rank:</b> {c.get('global_rank', 'N/A')}",
            small))

        story.append(Paragraph("<b>Top 5 Keywords:</b>", small))
        detailed = c.get("top_keywords_detailed") or []
        if detailed:
            for kw in detailed:
                pos = kw.get("position")
                vol = kw.get("volume")
                kd = kw.get("kd")
                extra = []
                if pos is not None:
                    extra.append(f"pos #{pos}")
                if vol is not None:
                    extra.append(f"vol {vol}")
                if kd is not None:
                    extra.append(f"KD {kd}")
                suffix = f" ({', '.join(extra)})" if extra else ""
                story.append(Paragraph(f"• {kw.get('keyword', '')}{suffix}", small))
        else:
            for kw in c["top_keywords"]:
                story.append(Paragraph(f"• {kw}", small))

        story.append(Paragraph("<b>Top Backlinks:</b>", small))
        if not c["top_backlinks"]:
            story.append(Paragraph("• None found", small))
        for b in c["top_backlinks"]:
            dr_info = f" [DR {b.get('source_dr')}]" if b.get("source_dr") is not None else ""
            story.append(Paragraph(
                f"• {b['anchor_text']}{dr_info} — {b['source_url']}", small))

        story.append(Paragraph("<b>Priority Gap Keywords (Ebryx should target):</b>", small))
        prio = c.get("priority_gap", {}).get("priority_keywords", [])
        if not prio:
            story.append(Paragraph("• None identified", small))
        for p in prio:
            story.append(Paragraph(f"• <b>{p.get('keyword','')}</b> — {p.get('why','')}", small))

        rationale = c.get("priority_gap", {}).get("rationale", "")
        if rationale:
            story.append(Paragraph(f"<i>Strategic note:</i> {rationale}", small))
        story.append(Spacer(1, 10))

    story.append(PageBreak())

    # Ebryx section
    story.append(Paragraph(f"2. {ebryx_domain} On-Page Audit", h2))
    story.append(Paragraph(f"<b>Domain Rating:</b> {dr_str}", body))

    story.append(Paragraph("Top 10 Aggregated Keywords:", h3))
    kw_table = [["Keyword", "Count", "Avg Density %"]]
    for k in ebryx_top_kws:
        kw_table.append([k["keyword"], str(k["total_count"]), str(k["avg_density_pct"])])
    t2 = Table(kw_table, colWidths=[8 * cm, 3 * cm, 3 * cm])
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A93")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FB")]),
    ]))
    story.append(t2)
    story.append(Spacer(1, 12))

    # Per-page detail
    for p in ebryx_pages:
        story.append(PageBreak())
        story.append(Paragraph(f"Page: {p['url']}", h3))

        if "error" in p:
            story.append(Paragraph(f"<b>ERROR:</b> {p['error']}", small))
            continue

        story.append(Paragraph(f"<b>URL Path:</b> {p['url_path']}", small))
        story.append(Paragraph(f"<b>Path Segments:</b> {' / '.join(p['url_segments']) or '(root)'}", small))
        story.append(Spacer(1, 4))

        sug = p.get("meta_suggestions", {}) or {}
        story.append(Paragraph("<b>Title</b>", small))
        story.append(Paragraph(f"Current ({p['title_length']} chars): {p['title']}", small))
        if sug.get("title_critique"):
            story.append(Paragraph(f"<i>Critique:</i> {sug['title_critique']}", small))
        if sug.get("suggested_title"):
            story.append(Paragraph(f"<i>Suggested:</i> {sug['suggested_title']}", small))
        story.append(Spacer(1, 4))

        story.append(Paragraph("<b>Meta Description</b>", small))
        story.append(Paragraph(f"Current ({p['meta_desc_length']} chars): {p['meta_description'] or '(missing)'}", small))
        if sug.get("desc_critique"):
            story.append(Paragraph(f"<i>Critique:</i> {sug['desc_critique']}", small))
        if sug.get("suggested_description"):
            story.append(Paragraph(f"<i>Suggested:</i> {sug['suggested_description']}", small))
        story.append(Spacer(1, 6))

        story.append(Paragraph("<b>Heading Sequence</b>", small))
        for h in p["headings"][:25]:
            story.append(Paragraph(f"{h['level']}: {h['text'][:120]}", small))
        if len(p["headings"]) > 25:
            story.append(Paragraph(f"...and {len(p['headings']) - 25} more", small))

        hc = p.get("heading_critique", {}) or {}
        if hc.get("issues"):
            story.append(Paragraph("<b>Heading Issues:</b>", small))
            for i in hc["issues"]:
                story.append(Paragraph(f"• {i}", small))
        if hc.get("recommendations"):
            story.append(Paragraph("<b>Heading Recommendations:</b>", small))
            for r in hc["recommendations"]:
                story.append(Paragraph(f"• {r}", small))
        story.append(Spacer(1, 6))

        story.append(Paragraph("<b>Keyword Density & Relevancy (Top)</b>", small))
        for kw in p.get("keywords_scored", [])[:8]:
            story.append(Paragraph(
                f"• <b>{kw['keyword']}</b> — count {kw['count']}, density {kw['density_pct']}%, "
                f"relevancy {kw.get('relevancy', 'N/A')} ({kw.get('reason', '')})",
                small))
        story.append(Spacer(1, 6))

        story.append(Paragraph(
            f"<b>Links:</b> {len(p['internal_links'])} internal / "
            f"{len(p['external_links'])} external / {len(p['cta_links'])} CTAs",
            small))

        lc = p.get("link_cta_suggestions", {}) or {}
        if lc.get("internal_link_suggestions"):
            story.append(Paragraph("<b>Internal Link Suggestions:</b>", small))
            for s in lc["internal_link_suggestions"]:
                story.append(Paragraph(f"• {s}", small))
        if lc.get("cta_suggestions"):
            story.append(Paragraph("<b>CTA Suggestions:</b>", small))
            for s in lc["cta_suggestions"]:
                story.append(Paragraph(f"• {s}", small))

    doc.build(story)
    return out_path
