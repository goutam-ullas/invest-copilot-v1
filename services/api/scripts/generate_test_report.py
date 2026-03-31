#!/usr/bin/env python3
"""Generate a standalone HTML test report for the full test suite.

Usage:
    cd services/api
    PYTHONPATH=. python scripts/generate_test_report.py

Opens the report in your default browser when done.
"""
from __future__ import annotations

import html
import os
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

# Ensure services/api is on the path
API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

from app.evals.suite_report import CATEGORIES, run_category  # noqa: E402


def _status_color(status: str) -> str:
    return {
        "passed": "#22c55e",
        "failed": "#ef4444",
        "error": "#f97316",
        "skipped": "#a1a1aa",
    }.get(status, "#a1a1aa")


def _status_icon(status: str) -> str:
    return {
        "passed": "&#10003;",
        "failed": "&#10007;",
        "error": "&#9888;",
        "skipped": "&#9679;",
    }.get(status, "?")


def _pct_bar(pct: float) -> str:
    color = "#22c55e" if pct >= 90 else "#eab308" if pct >= 70 else "#ef4444"
    return (
        f'<div style="background:#1e1e2e;border-radius:4px;height:8px;width:120px;display:inline-block;vertical-align:middle;margin-left:8px">'
        f'<div style="background:{color};border-radius:4px;height:8px;width:{pct * 1.2:.1f}px"></div>'
        f'</div>'
    )


def _collect_failures(results: list[dict]) -> list[dict]:
    """Collect all failed/error tests across all categories."""
    failures = []
    for r in results:
        cat = r.get("category", {})
        for t in r.get("tests", []):
            if t["status"] in ("failed", "error"):
                failures.append({
                    "category_icon": cat.get("icon", "?"),
                    "category_title": cat.get("title", "?"),
                    "file": t.get("file", ""),
                    "class": t.get("class", ""),
                    "name": t.get("name", "?"),
                    "status": t["status"],
                    "error": t.get("error", "") or "",
                    "duration_ms": t.get("duration_ms", 0),
                })
    return failures


def _build_failures_section(failures: list[dict]) -> str:
    """Build the failed tests summary section HTML."""
    if not failures:
        return (
            '<div style="background:#0b1a0b;border:1px solid #166534;border-radius:8px;padding:20px;margin-bottom:28px;'
            'display:flex;align-items:center;gap:12px">'
            '  <span style="font-size:1.5rem">&#10003;</span>'
            '  <div>'
            '    <div style="font-weight:700;color:#22c55e;font-size:1.05rem">All Tests Passing</div>'
            '    <div style="color:#4ade80;font-size:0.85rem">No failures or errors detected across the entire suite.</div>'
            '  </div>'
            '</div>'
        )

    rows = []
    for f in failures:
        icon = "&#10007;" if f["status"] == "failed" else "&#9888;"
        color = "#ef4444" if f["status"] == "failed" else "#f97316"
        status_label = f["status"].upper()
        name = html.escape(f["name"])
        cls = html.escape(f["class"])
        file_name = html.escape(f["file"].replace("tests/", "").replace(".py", ""))
        cat_icon = f["category_icon"]
        err = html.escape(f["error"])

        display_name = f'<span style="color:#71717a">{cls}.</span>{name}' if cls else name
        error_block = (
            f'<div style="margin-top:6px;padding:8px 10px;background:#1a1a2e;border-radius:4px;'
            f'font-family:monospace;font-size:0.75rem;color:#f87171;white-space:pre-wrap;max-height:100px;overflow:auto">'
            f'{err}</div>'
        ) if err else ""

        rows.append(
            f'<div style="padding:10px 16px;border-bottom:1px solid #1e1e2e;display:flex;align-items:flex-start;gap:10px">'
            f'  <span style="color:{color};font-size:0.9rem;flex-shrink:0;margin-top:3px">{icon}</span>'
            f'  <div style="flex:1;min-width:0">'
            f'    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
            f'      <span style="font-size:0.85rem;color:#e4e4e7">{display_name}</span>'
            f'      <span style="font-size:0.7rem;padding:1px 6px;border-radius:3px;background:{color}22;color:{color};'
            f'        font-weight:600">{status_label}</span>'
            f'    </div>'
            f'    <div style="font-size:0.75rem;color:#71717a;margin-top:2px">'
            f'      {cat_icon} {html.escape(f["category_title"])} &middot; '
            f'      <span style="font-family:monospace">{file_name}</span>'
            f'    </div>'
            f'    {error_block}'
            f'  </div>'
            f'</div>'
        )

    rows_html = "\n".join(rows)
    count = len(failures)
    error_count = sum(1 for f in failures if f["status"] == "error")
    fail_count = count - error_count

    subtitle_parts = []
    if fail_count:
        subtitle_parts.append(f"{fail_count} failed")
    if error_count:
        subtitle_parts.append(f"{error_count} errors")
    subtitle = ", ".join(subtitle_parts)

    return (
        f'<div style="background:#1a0b0b;border:1px solid #7f1d1d;border-radius:8px;overflow:hidden;margin-bottom:28px">'
        f'  <div style="padding:14px 16px;display:flex;align-items:center;gap:10px;border-bottom:1px solid #450a0a">'
        f'    <span style="font-size:1.3rem;color:#ef4444">&#9888;</span>'
        f'    <div>'
        f'      <div style="font-weight:700;color:#ef4444;font-size:1.05rem">Failed Tests ({count})</div>'
        f'      <div style="color:#fca5a5;font-size:0.8rem">{subtitle} &mdash; fix these first</div>'
        f'    </div>'
        f'  </div>'
        f'  {rows_html}'
        f'</div>'
    )


def generate_html(results: list[dict]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    total = sum(r.get("summary", {}).get("total", 0) for r in results)
    passed = sum(r.get("summary", {}).get("passed", 0) for r in results)
    failed = sum(r.get("summary", {}).get("failed", 0) for r in results)
    errors = sum(r.get("summary", {}).get("errors", 0) for r in results)
    skipped = sum(r.get("summary", {}).get("skipped", 0) for r in results)
    duration = sum(r.get("duration_s", 0) for r in results)
    overall_rate = round(passed / max(total - skipped, 1) * 100, 1)

    # ── Collect failures ──
    failures = _collect_failures(results)
    failures_html = _build_failures_section(failures)

    # ── Build category sections ──
    category_sections = []
    for r in results:
        cat = r.get("category", {})
        s = r.get("summary", {})
        files = r.get("files", [])
        skip_reason = r.get("skipped_reason")

        cat_id = cat.get("id", "unknown")
        cat_title = cat.get("title", cat_id)
        cat_icon = cat.get("icon", "?")
        cat_rate = s.get("pass_rate", 0)

        # File sections
        file_sections = []
        if skip_reason:
            file_sections.append(
                f'<div style="padding:16px;color:#a1a1aa;font-style:italic">{html.escape(skip_reason)}</div>'
            )
        else:
            for f in files:
                fname = f.get("name", "unknown")
                tests = f.get("tests", [])
                f_passed = sum(1 for t in tests if t["status"] == "passed")
                f_total = len(tests)
                f_color = "#22c55e" if f_passed == f_total else "#ef4444"

                rows = []
                for t in tests:
                    st = t["status"]
                    icon = _status_icon(st)
                    color = _status_color(st)
                    name = html.escape(t.get("name", "?"))
                    cls = html.escape(t.get("class", ""))
                    dur = t.get("duration_ms", 0)
                    err = html.escape(t.get("error", "") or "")

                    display_name = f'<span style="color:#71717a">{cls}.</span>{name}' if cls else name
                    error_row = (
                        f'<div style="margin-top:4px;padding:6px 10px;background:#1a1a2e;border-radius:4px;'
                        f'font-family:monospace;font-size:0.75rem;color:#f87171;white-space:pre-wrap;max-height:120px;overflow:auto">'
                        f'{err}</div>'
                    ) if err and st in ("failed", "error") else ""

                    rows.append(
                        f'<div style="padding:6px 12px;border-bottom:1px solid #1e1e2e;display:flex;align-items:flex-start;gap:8px">'
                        f'  <span style="color:{color};font-size:0.9rem;flex-shrink:0;margin-top:2px">{icon}</span>'
                        f'  <div style="flex:1;min-width:0">'
                        f'    <div style="font-size:0.85rem">{display_name}'
                        f'      <span style="color:#71717a;font-size:0.75rem;margin-left:8px">{dur:.0f}ms</span>'
                        f'    </div>'
                        f'    {error_row}'
                        f'  </div>'
                        f'</div>'
                    )

                test_rows = "\n".join(rows)
                file_sections.append(
                    f'<details style="margin:0">'
                    f'  <summary style="padding:10px 16px;cursor:pointer;display:flex;align-items:center;gap:8px;'
                    f'    border-bottom:1px solid #1e1e2e;font-size:0.9rem;user-select:none">'
                    f'    <span style="color:{f_color};font-weight:600;font-size:0.8rem;min-width:50px">'
                    f'      {f_passed}/{f_total}</span>'
                    f'    <span style="font-family:monospace;color:#e4e4e7">{html.escape(fname)}</span>'
                    f'  </summary>'
                    f'  <div style="border-bottom:1px solid #27272a">{test_rows}</div>'
                    f'</details>'
                )

        files_html = "\n".join(file_sections)
        rate_bar = _pct_bar(cat_rate)
        cat_status_color = "#22c55e" if cat_rate >= 90 else "#eab308" if cat_rate >= 70 else "#ef4444" if s.get("total", 0) > 0 else "#a1a1aa"

        category_sections.append(
            f'<div style="background:#111118;border:1px solid #27272a;border-radius:8px;overflow:hidden;margin-bottom:16px">'
            f'  <div style="padding:14px 16px;display:flex;align-items:center;gap:12px;border-bottom:1px solid #27272a;background:#0d0d14">'
            f'    <span style="font-size:1.3rem">{cat_icon}</span>'
            f'    <div style="flex:1">'
            f'      <div style="font-weight:600;color:#e4e4e7">{html.escape(cat_title)}</div>'
            f'      <div style="font-size:0.78rem;color:#71717a">{html.escape(cat.get("description", ""))}</div>'
            f'    </div>'
            f'    <div style="text-align:right">'
            f'      <span style="color:{cat_status_color};font-weight:700;font-size:1.1rem">{cat_rate}%</span>{rate_bar}'
            f'      <div style="font-size:0.75rem;color:#71717a;margin-top:2px">'
            f'        {s.get("passed",0)} passed, {s.get("failed",0)} failed, {s.get("skipped",0)} skipped'
            f'        &mdash; {r.get("duration_s", 0):.1f}s'
            f'      </div>'
            f'    </div>'
            f'  </div>'
            f'  {files_html}'
            f'</div>'
        )

    categories_html = "\n".join(category_sections)

    # ── Overall status ──
    overall_color = "#22c55e" if overall_rate >= 90 else "#eab308" if overall_rate >= 70 else "#ef4444"
    overall_label = "PASSING" if overall_rate >= 90 else "DEGRADED" if overall_rate >= 70 else "FAILING"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Dawo Test Report &mdash; {now}</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ background:#09090b; color:#d4d4d8; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; line-height:1.5; }}
  a {{ color:#3388CC; text-decoration:none; }}
  details > summary {{ list-style:none; }}
  details > summary::-webkit-details-marker {{ display:none; }}
  details > summary::before {{ content:"\\25B6"; font-size:0.6rem; margin-right:6px; color:#71717a; display:inline-block; transition:transform 0.15s; }}
  details[open] > summary::before {{ transform:rotate(90deg); }}
</style>
</head>
<body>
<div style="max-width:960px;margin:0 auto;padding:32px 20px">

  <!-- Header -->
  <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:32px">
    <div>
      <h1 style="font-size:1.6rem;color:#e4e4e7;font-weight:700">
        <span style="color:#3388CC">Dawo</span> Test Report
      </h1>
      <div style="color:#71717a;font-size:0.85rem">{now}</div>
    </div>
    <div style="text-align:right">
      <div style="font-size:2.2rem;font-weight:800;color:{overall_color}">{overall_rate}%</div>
      <div style="font-size:0.85rem;color:{overall_color};font-weight:600">{overall_label}</div>
    </div>
  </div>

  <!-- Summary Cards -->
  <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-bottom:28px">
    <div style="background:#111118;border:1px solid #27272a;border-radius:8px;padding:14px;text-align:center">
      <div style="font-size:1.8rem;font-weight:700;color:#e4e4e7">{total}</div>
      <div style="font-size:0.78rem;color:#71717a">Total</div>
    </div>
    <div style="background:#111118;border:1px solid #27272a;border-radius:8px;padding:14px;text-align:center">
      <div style="font-size:1.8rem;font-weight:700;color:#22c55e">{passed}</div>
      <div style="font-size:0.78rem;color:#71717a">Passed</div>
    </div>
    <div style="background:#111118;border:1px solid #27272a;border-radius:8px;padding:14px;text-align:center">
      <div style="font-size:1.8rem;font-weight:700;color:#ef4444">{failed}</div>
      <div style="font-size:0.78rem;color:#71717a">Failed</div>
    </div>
    <div style="background:#111118;border:1px solid #27272a;border-radius:8px;padding:14px;text-align:center">
      <div style="font-size:1.8rem;font-weight:700;color:#f97316">{errors}</div>
      <div style="font-size:0.78rem;color:#71717a">Errors</div>
    </div>
    <div style="background:#111118;border:1px solid #27272a;border-radius:8px;padding:14px;text-align:center">
      <div style="font-size:1.8rem;font-weight:700;color:#a1a1aa">{duration:.1f}s</div>
      <div style="font-size:0.78rem;color:#71717a">Duration</div>
    </div>
  </div>

  <!-- Failed Tests (upfront) -->
  {failures_html}

  <!-- Categories -->
  {categories_html}

  <!-- Footer -->
  <div style="text-align:center;padding:24px 0;color:#52525b;font-size:0.78rem">
    Generated by <span style="color:#3388CC">Dawo</span> test runner &mdash;
    {len(results)} categories, {total} tests
  </div>

</div>
</body>
</html>"""


def main():
    print("\n  \033[1;34mDawo Test Report Generator\033[0m\n")

    results = []
    for cat in CATEGORIES:
        cat_id = cat["id"]
        print(f"  Running \033[1m{cat['icon']} {cat['title']}\033[0m ({len(cat['files'])} files)...", end="", flush=True)
        r = run_category(cat_id, timeout=300)
        s = r.get("summary", {})
        skip = r.get("skipped_reason")
        if skip:
            print(f"  \033[33mskipped\033[0m — {skip}")
        else:
            rate = s.get("pass_rate", 0)
            color = "32" if rate >= 90 else "33" if rate >= 70 else "31"
            print(f"  \033[{color}m{s.get('passed',0)}/{s.get('total',0)} passed ({rate}%)\033[0m  [{r.get('duration_s',0):.1f}s]")
        results.append(r)

    # Generate HTML
    report_html = generate_html(results)

    out_dir = API_DIR / "reports"
    out_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = out_dir / f"test_report_{ts}.html"
    latest_path = out_dir / "test_report_latest.html"

    out_path.write_text(report_html, encoding="utf-8")
    latest_path.write_text(report_html, encoding="utf-8")

    total = sum(r.get("summary", {}).get("total", 0) for r in results)
    passed = sum(r.get("summary", {}).get("passed", 0) for r in results)
    failed = sum(r.get("summary", {}).get("failed", 0) for r in results)
    skipped_count = sum(r.get("summary", {}).get("skipped", 0) for r in results)
    rate = round(passed / max(total - skipped_count, 1) * 100, 1)

    # Print failures summary
    failures = _collect_failures(results)
    if failures:
        print(f"\n  \033[1;31m{len(failures)} FAILED TESTS:\033[0m")
        for f in failures:
            st_color = "31" if f["status"] == "failed" else "33"
            print(f"    \033[{st_color}m{_status_icon(f['status'])}\033[0m {f['category_icon']} {f['name']}")
            if f["error"]:
                # First line of error only
                first_line = f["error"].split("\n")[0][:120]
                print(f"      \033[90m{first_line}\033[0m")

    color = "32" if rate >= 90 else "33" if rate >= 70 else "31"
    print(f"\n  \033[1mTotal: {passed}/{total} passed, {failed} failed, {skipped_count} skipped — \033[{color}m{rate}%\033[0m\033[0m")
    print(f"  Report: \033[4m{out_path}\033[0m")
    print(f"  Latest: \033[4m{latest_path}\033[0m\n")

    webbrowser.open(f"file://{out_path}")


if __name__ == "__main__":
    main()
