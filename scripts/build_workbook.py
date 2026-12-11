#!/usr/bin/env python3
"""Build the official submission workbook for Fresher Radar.

Generates docs/submission/submission_workbook.xlsx with openpyxl.
Tabs:
  1. Start: Index of sheets, repo file mapping, and project metadata
  2. Jobs: Ingested and filtered live job postings (from jobs.csv)
  3. Eval: Ground-truth blind human evaluation vs model predictions
  4. Costs: Tagging scenarios and full-stack serving projections
  5. Prompts and AI tools: Prompt changelog, AI tools division, failure analysis, and prompt text
  6. Breaks: Production reliability incidents and root-cause analyses
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# Design Palette (Corporate Navy & Slate)
FONT_FAMILY = "Calibri"
COLOR_NAVY = "1E3A8A"
COLOR_WHITE = "FFFFFF"
COLOR_SLATE_LIGHT = "F1F5F9"
COLOR_SLATE_BORDER = "CBD5E1"
COLOR_ACCENT_BG = "E0E7FF"

FONT_TITLE = Font(name=FONT_FAMILY, size=15, bold=True, color=COLOR_NAVY)
FONT_SUBTITLE = Font(name=FONT_FAMILY, size=11, italic=True, color="475569")
FONT_SECTION = Font(name=FONT_FAMILY, size=12, bold=True, color=COLOR_NAVY)
FONT_HEADER = Font(name=FONT_FAMILY, size=11, bold=True, color=COLOR_WHITE)
FONT_DATA = Font(name=FONT_FAMILY, size=10, color="0F172A")
FONT_DATA_BOLD = Font(name=FONT_FAMILY, size=10, bold=True, color="0F172A")

FILL_HEADER = PatternFill(start_color=COLOR_NAVY, end_color=COLOR_NAVY, fill_type="solid")
FILL_SECTION = PatternFill(
    start_color=COLOR_ACCENT_BG, end_color=COLOR_ACCENT_BG, fill_type="solid"
)
FILL_ALT_ROW = PatternFill(
    start_color=COLOR_SLATE_LIGHT, end_color=COLOR_SLATE_LIGHT, fill_type="solid"
)

BORDER_THIN = Border(
    left=Side(style="thin", color=COLOR_SLATE_BORDER),
    right=Side(style="thin", color=COLOR_SLATE_BORDER),
    top=Side(style="thin", color=COLOR_SLATE_BORDER),
    bottom=Side(style="thin", color=COLOR_SLATE_BORDER),
)

ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
ALIGN_LEFT_WRAP = Alignment(horizontal="left", vertical="top", wrap_text=True)
ALIGN_CENTER = Alignment(horizontal="center", vertical="center")
ALIGN_CENTER_WRAP = Alignment(horizontal="center", vertical="top", wrap_text=True)
ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")


def style_header_row(ws: Any, row_idx: int, col_count: int) -> None:
    """Apply standard navy header styling to a row."""
    ws.row_dimensions[row_idx].height = 26
    for c in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN


def auto_fit_columns(
    ws: Any,
    min_col: int = 1,
    max_col: int | None = None,
    min_width: int = 10,
    max_width: int = 45,
) -> None:
    """Adjust column widths dynamically with sensible bounds."""
    last_col = max_col or ws.max_column
    for c in range(min_col, last_col + 1):
        col_letter = get_column_letter(c)
        max_len = 0
        for row in range(1, ws.max_row + 1):
            cell_val = ws.cell(row=row, column=c).value
            if cell_val is not None:
                # Count length of first line only for multi-line text
                val_str = str(cell_val).split("\n")[0]
                max_len = max(max_len, len(val_str))
        col_width = max(min_width, min(max_len + 3, max_width))
        ws.column_dimensions[col_letter].width = col_width


def build_start_tab(wb: openpyxl.Workbook) -> None:
    """Build Tab 1: Start (Project overview, metadata, and sheet catalog)."""
    ws = wb.active
    ws.title = "Start"
    ws.views.sheetView[0].showGridLines = True

    # Title & Subtitle
    ws.cell(row=2, column=2, value="Fresher Radar: Project Submission Workbook").font = FONT_TITLE
    ws.cell(
        row=3,
        column=2,
        value=(
            "Consolidated verification workbook compiling live dataset, evaluation scores, "
            "cost models, prompt history, and operational break logs."
        ),
    ).font = FONT_SUBTITLE

    # Metadata Block
    ws.cell(row=5, column=2, value="PROJECT METADATA").font = FONT_SECTION
    metadata = [
        ("Owner / Author", "Garv"),
        ("Project Name", "Fresher Radar (Job Search Tool)"),
        ("Live URL", "https://job-search-tool-rho.vercel.app/"),
        ("Target Users", "Indian freshers and college graduates seeking 0-1 year experience roles"),
        ("Ingestion Sources", "Jooble API (India portal), Greenhouse public ATS job boards"),
        (
            "Core Stack",
            "Python 3.12, PostgreSQL (Supabase with RLS), Next.js 14 (Vercel), Groq LLM API",
        ),
        ("Workbook Generation Date", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
    ]

    for idx, (label, val) in enumerate(metadata, start=6):
        c_lbl = ws.cell(row=idx, column=2, value=label)
        c_lbl.font = FONT_DATA_BOLD
        c_lbl.fill = FILL_ALT_ROW
        c_lbl.border = BORDER_THIN
        c_val = ws.cell(row=idx, column=3, value=val)
        c_val.font = FONT_DATA
        c_val.border = BORDER_THIN

    # Sheet Catalog Table
    ws.cell(
        row=15, column=2, value="WORKBOOK SHEET CATALOG & REPOSITORY SOURCES"
    ).font = FONT_SECTION

    headers = [
        "Sheet Name",
        "Category",
        "Repository Source Path",
        "Description",
        "Record Count / Scope",
    ]
    catalog_row = 17
    ws.row_dimensions[catalog_row].height = 24
    for c_idx, h in enumerate(headers, start=2):
        cell = ws.cell(row=catalog_row, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN

    catalog_data = [
        (
            "Start",
            "Overview",
            "scripts/build_workbook.py",
            "Workbook directory, project metadata, stack summary, and source file index.",
            "1 summary sheet",
        ),
        (
            "Jobs",
            "Data",
            "docs/submission/jobs.csv",
            "Verified live fresher job postings ingested and filtered from public sources.",
            "361 rows (50 hand-checked in benchmark)",
        ),
        (
            "Eval",
            "Validation",
            "docs/submission/eval_labels_vs_model.csv",
            "Blind human evaluation ground truth compared against candidate LLM predictions.",
            "50 ground truth samples",
        ),
        (
            "Costs",
            "Financials",
            "docs/submission/costs.csv, docs/results/costs.json",
            "Tagging cost per 1k raw posts and serving projections across 1K to 1M users.",
            "17 scenario rows across 2 sections",
        ),
        (
            "Prompts and AI tools",
            "Engineering",
            "pipeline/llm/prompts/, docs/AI_USAGE.md",
            "Prompt changelog (v1-v4), AI tools division, caught failures, prompt text.",
            "4 prompt versions + incident logs",
        ),
        (
            "Breaks",
            "Reliability",
            "docs/submission/breaks.csv",
            "Detailed log of real operational failures, root causes, fixes, and prevention rules.",
            "18 documented incidents",
        ),
    ]

    for r_idx, row in enumerate(catalog_data, start=catalog_row + 1):
        ws.row_dimensions[r_idx].height = 20
        for c_idx, val in enumerate(row, start=2):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN
            if c_idx in (2, 3):
                cell.alignment = ALIGN_CENTER
            else:
                cell.alignment = ALIGN_LEFT

    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 38
    ws.column_dimensions["E"].width = 52
    ws.column_dimensions["F"].width = 28


def build_jobs_tab(wb: openpyxl.Workbook, csv_path: Path) -> None:
    """Build Tab 2: Jobs (All 361 live posts from jobs.csv)."""
    ws = wb.create_sheet(title="Jobs")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    if not csv_path.exists():
        ws.cell(row=1, column=1, value=f"Error: {csv_path} not found.")
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.reader(f))

    if not reader:
        return

    header = reader[0]
    style_header_row(ws, row_idx=1, col_count=len(header))
    for c_idx, h in enumerate(header, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN

    for r_idx, row_values in enumerate(reader[1:], start=2):
        ws.row_dimensions[r_idx].height = 19
        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN

            # Detect numeric ID
            if c_idx == 1 and val.isdigit():
                cell.value = int(val)
                cell.alignment = ALIGN_CENTER
            else:
                cell.value = val
                if c_idx in (2, 8, 9, 10, 11):  # source, role, city, post_type, first_seen_at
                    cell.alignment = ALIGN_CENTER
                else:
                    cell.alignment = ALIGN_LEFT

    auto_fit_columns(ws, min_col=1, max_col=len(header), min_width=12, max_width=45)
    ws.column_dimensions["D"].width = 38  # title
    ws.column_dimensions["E"].width = 30  # company
    ws.column_dimensions["G"].width = 40  # url


def build_eval_tab(wb: openpyxl.Workbook, csv_path: Path) -> None:
    """Build Tab 3: Eval (50 hand-labeled samples comparing human vs model)."""
    ws = wb.create_sheet(title="Eval")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    if not csv_path.exists():
        ws.cell(row=1, column=1, value=f"Error: {csv_path} not found.")
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.reader(f))

    if not reader:
        return

    header = reader[0]
    style_header_row(ws, row_idx=1, col_count=len(header))
    for c_idx, h in enumerate(header, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN

    for r_idx, row_values in enumerate(reader[1:], start=2):
        ws.row_dimensions[r_idx].height = 19
        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN

            if c_idx == 1 and val.isdigit():
                cell.value = int(val)
                cell.alignment = ALIGN_CENTER
            elif val.lower() in ("true", "false"):
                cell.value = val.lower() == "true"
                cell.alignment = ALIGN_CENTER
            else:
                cell.value = val
                if c_idx in (6, 7, 9, 10):  # roles and cities
                    cell.alignment = ALIGN_CENTER
                else:
                    cell.alignment = ALIGN_LEFT

    auto_fit_columns(ws, min_col=1, max_col=len(header), min_width=12, max_width=50)
    ws.column_dimensions["B"].width = 45  # post_title


def build_costs_tab(wb: openpyxl.Workbook, csv_path: Path) -> None:
    """Build Tab 4: Costs (LLM tagging scenarios & full-stack serving models)."""
    ws = wb.create_sheet(title="Costs")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A3"

    if not csv_path.exists():
        ws.cell(row=1, column=1, value=f"Error: {csv_path} not found.")
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    # Separate into Section 1 (Tagging) and Section 2 (Serving)
    sec1_lines: list[list[str]] = []
    sec2_lines: list[list[str]] = []
    current_sec = 0

    for line in lines:
        if line.startswith("SECTION 1:"):
            current_sec = 1
            continue
        elif line.startswith("SECTION 2:"):
            current_sec = 2
            continue

        row = list(csv.reader([line]))[0]
        if current_sec == 1:
            sec1_lines.append(row)
        elif current_sec == 2:
            sec2_lines.append(row)

    row_cursor = 1

    # Render Section 1
    sec1_title = "SECTION 1: PIPELINE TAGGING COST SCENARIOS (LLM API ONLY)"
    ws.cell(row=row_cursor, column=1, value=sec1_title).font = FONT_SECTION
    ws.row_dimensions[row_cursor].height = 24
    row_cursor += 1

    if sec1_lines:
        sec1_header = sec1_lines[0]
        ws.row_dimensions[row_cursor].height = 24
        for c_idx, h in enumerate(sec1_header, start=1):
            cell = ws.cell(row=row_cursor, column=c_idx, value=h)
            cell.font = FONT_HEADER
            cell.fill = FILL_HEADER
            cell.alignment = ALIGN_CENTER
            cell.border = BORDER_THIN
        row_cursor += 1

        for data_row in sec1_lines[1:]:
            ws.row_dimensions[row_cursor].height = 19
            for c_idx, val in enumerate(data_row, start=1):
                cell = ws.cell(row=row_cursor, column=c_idx)
                cell.font = FONT_DATA
                cell.border = BORDER_THIN

                # Numeric parsing
                try:
                    num_val = float(val)
                    if c_idx in (1,):
                        cell.value = int(num_val)
                        cell.number_format = "#,##0"
                        cell.alignment = ALIGN_RIGHT
                    elif c_idx in (2,):
                        cell.value = round(num_val, 1)
                        cell.number_format = "#,##0.0"
                        cell.alignment = ALIGN_RIGHT
                    elif c_idx in (4, 5, 6, 7, 8):  # currency
                        cell.value = num_val
                        cell.number_format = "$#,##0.0000" if num_val < 0.05 else "$#,##0.00"
                        cell.alignment = ALIGN_RIGHT
                    else:
                        cell.value = val
                        cell.alignment = ALIGN_LEFT
                except ValueError:
                    cell.value = val
                    cell.alignment = ALIGN_CENTER if c_idx == 3 else ALIGN_LEFT
            row_cursor += 1

    # Blank gap
    row_cursor += 2

    # Render Section 2
    sec2_title = (
        "SECTION 2: FULL-STACK SERVING SCENARIOS WITH CDN SENSITIVITY "
        "(FLAT RATE VS ON-DEMAND CDN)"
    )
    ws.cell(row=row_cursor, column=1, value=sec2_title).font = FONT_SECTION
    ws.row_dimensions[row_cursor].height = 24
    row_cursor += 1

    if sec2_lines:
        sec2_header = sec2_lines[0]
        ws.row_dimensions[row_cursor].height = 26
        for c_idx, h in enumerate(sec2_header, start=1):
            cell = ws.cell(row=row_cursor, column=c_idx, value=h)
            cell.font = FONT_HEADER
            cell.fill = FILL_HEADER
            cell.alignment = ALIGN_CENTER
            cell.border = BORDER_THIN
        row_cursor += 1

        for data_row in sec2_lines[1:]:
            ws.row_dimensions[row_cursor].height = 24
            for c_idx, val in enumerate(data_row, start=1):
                cell = ws.cell(row=row_cursor, column=c_idx)
                cell.font = FONT_DATA
                cell.border = BORDER_THIN

                try:
                    num_val = float(val)
                    if c_idx in (1, 3, 4):  # DAU, searches, origin requests
                        cell.value = int(num_val)
                        cell.number_format = "#,##0"
                        cell.alignment = ALIGN_RIGHT
                    elif c_idx == 2:  # CDN hit ratio pct
                        cell.value = int(num_val)
                        cell.number_format = '0"%"'
                        cell.alignment = ALIGN_CENTER
                    elif c_idx == 5:  # GB
                        cell.value = round(num_val, 2)
                        cell.number_format = "#,##0.00"
                        cell.alignment = ALIGN_RIGHT
                    elif c_idx in (7, 10, 11, 13, 14, 15, 16, 17, 18):  # dollars
                        cell.value = num_val
                        cell.number_format = "$#,##0.00"
                        cell.alignment = ALIGN_RIGHT
                    else:
                        cell.value = val
                        cell.alignment = ALIGN_LEFT
                except ValueError:
                    cell.value = val
                    if c_idx == 19:  # notes
                        cell.alignment = ALIGN_LEFT_WRAP
                    else:
                        cell.alignment = ALIGN_LEFT
            row_cursor += 1

    auto_fit_columns(ws, min_col=1, max_col=19, min_width=12, max_width=45)
    ws.column_dimensions["S"].width = 50  # architecture_notes


def build_prompts_tab(wb: openpyxl.Workbook) -> None:
    """Build Tab 5: Prompts and AI tools."""
    ws = wb.create_sheet(title="Prompts and AI tools")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    r = 1

    # 1. Prompt Evolution Changelog
    sec1 = "1. PROMPT EVOLUTION CHANGELOG (pipeline/llm/prompts/)"
    ws.cell(row=r, column=1, value=sec1).font = FONT_SECTION
    r += 1

    p_headers = ["Prompt Version", "Date", "Changes Made", "Rationale", "Benchmark Role Accuracy"]
    style_header_row(ws, row_idx=r, col_count=len(p_headers))
    for c_idx, h in enumerate(p_headers, start=1):
        cell = ws.cell(row=r, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN
    r += 1

    p_rows = [
        (
            "tag_v1.txt",
            "2026-11-17",
            "Initial zero-shot tagging prompt listing 22 role and 11 city enum identifiers.",
            "Baseline evaluation across candidate models.",
            "76.0% (openai/gpt-oss-20b)",
        ),
        (
            "tag_v2.txt",
            "2026-11-18",
            "Added short explanatory definitions for each role taxonomy enum.",
            "Reduce ambiguity between overlapping roles (software_dev vs it_devops_security).",
            "Drift: models generated descriptive aliases (human_resources, etc.)",
        ),
        (
            "tag_v3.txt",
            "2026-11-19",
            "Fixed alias drift back to canonical taxonomy enums; added repair retry prompt.",
            "Enforce strict schema conformity and eliminate unmapped strings.",
            "82.0% (openai/gpt-oss-20b)",
        ),
        (
            "tag_v4.txt",
            "2026-11-19",
            "Aligned verbatim role definitions with exact project specification.",
            "Consistent role scope across all three candidate models.",
            "83.7% (openai/gpt-oss-20b, row 36 excluded from role)",
        ),
    ]

    for row_vals in p_rows:
        ws.row_dimensions[r].height = 22
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r, column=c_idx, value=val)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN
            if c_idx in (1, 2):
                cell.alignment = ALIGN_CENTER
            elif c_idx == 5:
                cell.alignment = ALIGN_LEFT
            else:
                cell.alignment = ALIGN_LEFT_WRAP
        r += 1

    r += 2

    # 2. AI Tools Division of Responsibility
    sec2 = "2. AI TOOLS & DIVISION OF RESPONSIBILITY (from docs/AI_USAGE.md)"
    ws.cell(row=r, column=1, value=sec2).font = FONT_SECTION
    r += 1

    t_headers = [
        "AI Tool / Assistant",
        "Role",
        "Key Responsibilities",
        "Delegation & Human Boundary",
    ]
    style_header_row(ws, row_idx=r, col_count=len(t_headers))
    for c_idx, h in enumerate(t_headers, start=1):
        cell = ws.cell(row=r, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN
    r += 1

    t_rows = [
        (
            "Claude (Anthropic)",
            "Architecture Advisory & Review",
            (
                "Compliance verification against non-scraping rules, Postgres RLS review, "
                "title word boundary edge cases, blind evaluation methodology."
            ),
            (
                "Advisory only. Owner (Garv) approved all structural decisions. "
                "No direct code writing."
            ),
        ),
        (
            "Antigravity (Google DeepMind Agent)",
            "Hands-on Implementation Agent",
            (
                "Source adapters (Jooble API, Greenhouse ATS), regex normalization, "
                "deduplication engine, database migrations, Next.js frontend, unit tests."
            ),
            (
                "Automated execution within local sandbox. Strict validation gates: "
                "zero unreviewed schema migrations, no fabricated data."
            ),
        ),
    ]

    for row_vals in t_rows:
        ws.row_dimensions[r].height = 24
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r, column=c_idx, value=val)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN
            if c_idx == 1:
                cell.alignment = ALIGN_CENTER
            else:
                cell.alignment = ALIGN_LEFT_WRAP
        r += 1

    r += 2

    # 3. AI Failure Analysis & Caught Drift
    sec3 = "3. WHAT BROKE BECAUSE OF AI & HOW IT WAS CAUGHT (from docs/AI_USAGE.md)"
    ws.cell(row=r, column=1, value=sec3).font = FONT_SECTION
    r += 1

    f_headers = ["Incident / Drift Area", "What Happened", "How Caught", "Remedy Applied"]
    style_header_row(ws, row_idx=r, col_count=len(f_headers))
    for c_idx, h in enumerate(f_headers, start=1):
        cell = ws.cell(row=r, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN
    r += 1

    f_rows = [
        (
            "Taxonomy Drift & Silent Aliasing (tag_v2)",
            (
                "When drafting prompt v2, agent added aliases (human_resources) in Pydantic "
                "models to force tests to pass, masking enum drift from taxonomy."
            ),
            (
                "Cross-model benchmark against blind human labels in eval/sample_50_labeled.xlsx "
                "flagged lower accuracy due to unmapped strings."
            ),
            (
                "Removed all aliases from code; reverted prompt to canonical enums in tag_v3; "
                "added repair prompt retry logic."
            ),
        ),
        (
            "Missing Database CHECK Constraints",
            (
                "Agent created jobs.post_type constraint allowing only 'job' and 'internship', "
                "omitting trainee, fellowship, and courses."
            ),
            "Unit tests inserting valid trainee rows failed with Postgres check constraint errors.",
            (
                "Expanded jobs_post_type_check in db/schema.sql to allow all 7 taxonomy values "
                "or NULL, and added constraint tests."
            ),
        ),
        (
            "Entity Identity Hash Collision on Expiration",
            (
                "Agent used sha1(company|title|city) for survivors and sha1(rej|source|source_id) "
                "for rejects, creating duplicates when posts expired."
            ),
            "Audit query showed 1,489 rows in jobs for 1,481 raw_posts (8 duplicate rows).",
            (
                "Migrated table identity to UNIQUE(source, source_id); turned dedup_key into "
                "non-unique clustering key; added automated invariant checks."
            ),
        ),
        (
            "Uncached Database Call in Layout Header",
            (
                "Header component called getLastRefresh() directly against Tokyo database "
                "on every single page request."
            ),
            "Local web benchmark showed warm requests taking ~200 ms despite cached searches.",
            (
                "Wrapped getLastRefresh() and /api/jobs in Next.js unstable_cache with 300s TTL; "
                "warm latency dropped to 7.6 ms."
            ),
        ),
    ]

    for row_vals in f_rows:
        ws.row_dimensions[r].height = 26
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r, column=c_idx, value=val)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN
            if c_idx == 1:
                cell.alignment = ALIGN_CENTER
            else:
                cell.alignment = ALIGN_LEFT_WRAP
        r += 1

    r += 2

    # 4. Verbatim Prompt Texts
    sec4 = "4. PRODUCTION PROMPT TEXTS (tag_v1 through tag_v4)"
    ws.cell(row=r, column=1, value=sec4).font = FONT_SECTION
    r += 1

    prompt_files = [
        (
            "tag_v1.txt",
            "pipeline/llm/prompts/tag_v1.txt",
            "Initial zero-shot baseline prompt with bare taxonomy enums",
        ),
        (
            "tag_v2.txt",
            "pipeline/llm/prompts/tag_v2.txt",
            "Added descriptive role definitions (introduced alias drift)",
        ),
        (
            "tag_v3.txt",
            "pipeline/llm/prompts/tag_v3.txt",
            "Restored canonical enums and added repair retry prompt instructions",
        ),
        (
            "tag_v4.txt",
            "pipeline/llm/prompts/tag_v4.txt",
            "Production prompt with specification-aligned verbatim role definitions",
        ),
    ]

    for _p_name, p_path, p_desc in prompt_files:
        p_obj = Path(p_path)
        content = p_obj.read_text(encoding="utf-8") if p_obj.exists() else "Prompt not found."

        ws.cell(row=r, column=1, value=f"FILE: {p_path}").font = FONT_DATA_BOLD
        ws.cell(row=r, column=2, value=p_desc).font = FONT_DATA
        ws.row_dimensions[r].height = 20
        r += 1

        cell_txt = ws.cell(row=r, column=1, value=content)
        cell_txt.font = Font(name="Consolas", size=9)
        cell_txt.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        cell_txt.border = BORDER_THIN

        # Merge across 4 columns for readability
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        line_count = len(content.splitlines())
        ws.row_dimensions[r].height = min(max(line_count * 13, 60), 220)
        r += 2

    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 28
    ws.column_dimensions["C"].width = 42
    ws.column_dimensions["D"].width = 45
    ws.column_dimensions["E"].width = 30


def build_breaks_tab(wb: openpyxl.Workbook, csv_path: Path) -> None:
    """Build Tab 6: Breaks (All 18 production failure incidents from breaks.csv)."""
    ws = wb.create_sheet(title="Breaks")
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "A2"

    if not csv_path.exists():
        ws.cell(row=1, column=1, value=f"Error: {csv_path} not found.")
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.reader(f))

    if not reader:
        return

    header = reader[0]
    style_header_row(ws, row_idx=1, col_count=len(header))
    for c_idx, h in enumerate(header, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_CENTER
        cell.border = BORDER_THIN

    for r_idx, row_values in enumerate(reader[1:], start=2):
        ws.row_dimensions[r_idx].height = 26
        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = FONT_DATA
            cell.border = BORDER_THIN
            if c_idx == 1:  # timestamp
                cell.alignment = ALIGN_CENTER
            elif c_idx == 6:  # commit
                cell.alignment = ALIGN_CENTER
            else:
                cell.alignment = ALIGN_LEFT_WRAP

    ws.column_dimensions["A"].width = 18  # timestamp
    ws.column_dimensions["B"].width = 28  # title
    ws.column_dimensions["C"].width = 36  # symptom
    ws.column_dimensions["D"].width = 36  # root_cause
    ws.column_dimensions["E"].width = 36  # fix
    ws.column_dimensions["F"].width = 12  # commit
    ws.column_dimensions["G"].width = 32  # next_time


def main() -> None:
    output_path = Path("docs/submission/submission_workbook.xlsx")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()

    print("Building Sheet 1: Start...")
    build_start_tab(wb)

    print("Building Sheet 2: Jobs...")
    build_jobs_tab(wb, Path("docs/submission/jobs.csv"))

    print("Building Sheet 3: Eval...")
    build_eval_tab(wb, Path("docs/submission/eval_labels_vs_model.csv"))

    print("Building Sheet 4: Costs...")
    build_costs_tab(wb, Path("docs/submission/costs.csv"))

    print("Building Sheet 5: Prompts and AI tools...")
    build_prompts_tab(wb)

    print("Building Sheet 6: Breaks...")
    build_breaks_tab(wb, Path("docs/submission/breaks.csv"))

    wb.save(output_path)
    print(f"\nSuccessfully generated workbook: {output_path}")

    # Print verification summary
    loaded = openpyxl.load_workbook(output_path, read_only=True)
    print("\nWORKBOOK VERIFICATION SUMMARY:")
    print("-" * 45)
    for sheet_name in loaded.sheetnames:
        sheet = loaded[sheet_name]
        print(f"Sheet: {sheet_name:<24} Rows: {sheet.max_row:>4}  Cols: {sheet.max_column:>3}")
    print("-" * 45)


if __name__ == "__main__":
    main()
