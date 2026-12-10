"""Write a one page HTML load report from the audit tables."""
from __future__ import annotations

import html
from pathlib import Path

import psycopg

REASON_LABELS = {
    "duplicate_key": "Already loaded (duplicate key)",
    "reference_not_found": "Points to a record that does not exist",
    "not_allowed": "Value not in the allowed list",
    "below_minimum": "Below the allowed minimum",
    "unreadable": "Value in the wrong format",
    "after_export_date": "Dated after the export",
    "missing_value": "Required value missing",
}
STATUS_COLORS = {"passed": "#2f855a", "warned": "#d69e2e", "failed": "#c53030", "missing": "#4a5568"}

CSS = """
body { font-family: Segoe UI, Helvetica, Arial, sans-serif; color: #1a202c; margin: 32px; max-width: 1180px; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 16px; margin: 28px 0 10px; }
.sub { color: #4a5568; margin: 0 0 20px; }
.tiles { display: flex; gap: 12px; }
.tile { border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px 16px; min-width: 120px; }
.tile b { display: block; font-size: 24px; } .tile span { color: #4a5568; font-size: 13px; }
table { border-collapse: collapse; font-size: 13px; width: 100%; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #edf2f7; vertical-align: top; }
th { color: #4a5568; font-weight: 600; }
.grid td { padding: 0; border: 1px solid #fff; width: 15px; height: 18px; }
.grid th { font-weight: 400; white-space: nowrap; padding-right: 10px; border: none; }
.pill { color: #fff; border-radius: 10px; padding: 1px 8px; font-size: 12px; }
.legend span { display: inline-block; margin-right: 14px; font-size: 12px; color: #4a5568; }
.legend i { display: inline-block; width: 12px; height: 12px; margin-right: 4px; vertical-align: -2px; border-radius: 2px; }
"""


def _pill(status: str) -> str:
    return f'<span class="pill" style="background:{STATUS_COLORS[status]}">{status}</span>'


def build(conn: psycopg.Connection, out_path: Path) -> None:
    cur = conn.cursor()
    cur.execute("""
        with latest as (
            select distinct on (batch_date, source, file) *
            from audit.load_runs order by batch_date, source, file, run_id desc)
        select batch_date, source || '.' || file as feed, status, rows_in, rows_loaded, rows_rejected, run_id
        from latest order by batch_date, feed""")
    runs = cur.fetchall()
    days = sorted({r[0] for r in runs})
    feeds = sorted({r[1] for r in runs})
    by_key = {(r[0], r[1]): r for r in runs}

    counts = {s: sum(1 for r in runs if r[2] == s) for s in STATUS_COLORS}
    rows_in = sum(r[3] for r in runs)
    rows_loaded = sum(r[4] for r in runs)
    rows_rejected = sum(r[5] for r in runs)

    cur.execute("""
        select r.batch_date, r.source || '.' || r.file, r.status, c.check_name,
               c.detail || coalesce(': ' || (select string_agg(distinct q.reason, '; ')
                   from quarantine.rejected_rows qr, unnest(qr.reasons) as q(reason)
                   where qr.run_id = r.run_id and c.check_name = 'row_checks'), '')
        from audit.load_runs r join audit.check_results c using (run_id)
        where c.status in ('fail', 'warn')
          and r.run_id in (select max(run_id) from audit.load_runs group by batch_date, source, file)
        order by r.batch_date, 2, c.check_name""")
    issues = cur.fetchall()

    cur.execute("""
        select code, count(*), min(source || '.' || file), min(batch_date)
        from quarantine.rejected_rows, unnest(reason_codes) as code
        group by code order by count(*) desc""")
    reasons = cur.fetchall()

    tiles = "".join(
        f'<div class="tile"><b>{v}</b><span>{html.escape(k)}</span></div>' for k, v in [
            ("files expected", len(runs)), ("passed", counts["passed"]), ("passed with warnings", counts["warned"]),
            ("failed", counts["failed"]), ("missing", counts["missing"]),
            ("rows loaded", f"{rows_loaded:,}"), ("rows rejected", f"{rows_rejected:,}"),
        ])

    head = "".join(f'<td title="{d}" style="border:none;font-size:10px;color:#718096">'
                   f'{d.strftime("%b") if d.day == 1 else ""}</td>' for d in days)
    grid_rows = []
    for feed in feeds:
        cells = []
        for d in days:
            r = by_key.get((d, feed))
            color = STATUS_COLORS[r[2]] if r else "#edf2f7"
            label = f"{feed} {d}: {r[2] if r else 'no run'}"
            cells.append(f'<td title="{html.escape(label)}" style="background:{color}"></td>')
        grid_rows.append(f"<tr><th>{html.escape(feed)}</th>{''.join(cells)}</tr>")
    legend = "".join(f'<span><i style="background:{c}"></i>{s}</span>' for s, c in STATUS_COLORS.items())

    issue_rows = "".join(
        f"<tr><td>{d}</td><td>{html.escape(feed)}</td><td>{_pill(status)}</td>"
        f"<td>{html.escape(check)}</td><td>{html.escape(detail or '')}</td></tr>"
        for d, feed, status, check, detail in issues)
    reason_rows = "".join(
        f"<tr><td>{html.escape(REASON_LABELS.get(code, code))}</td><td>{n}</td>"
        f"<td>{html.escape(feed)}</td><td>{first}</td></tr>" for code, n, feed, first in reasons)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(f"""<!doctype html><html><head><meta charset="utf-8">
<title>Warehouse load report</title><style>{CSS}</style></head><body>
<h1>Warehouse load report</h1>
<p class="sub">{days[0]} to {days[-1]} &middot; {len(feeds)} feeds from 4 systems &middot; {rows_in:,} rows delivered &middot; invented data</p>
<div class="tiles">{tiles}</div>
<h2>Every expected file, every day</h2>
<table class="grid"><tr><th></th>{head}</tr>{''.join(grid_rows)}</table>
<p class="legend">{legend}</p>
<h2>Files that failed, went missing or loaded with a warning</h2>
<table><tr><th>Export date</th><th>Feed</th><th>Status</th><th>Check</th><th>What it found</th></tr>{issue_rows}</table>
<h2>Why rows were rejected (kept in quarantine for review)</h2>
<table><tr><th>Reason</th><th>Rows</th><th>Feed</th><th>First seen</th></tr>{reason_rows}</table>
</body></html>""", encoding="utf-8")
