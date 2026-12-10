"""Load each day's export into Postgres, file by file, through the checks.

For every expected file:
  1. Is it there?                         missing  -> recorded, nothing loaded
  2. Are the columns the expected ones?   no       -> file fails, nothing loaded
  3. Do the source's control totals match? no      -> file fails, nothing loaded
  4. Every row against its column rules, references and key.
     Bad rows go to quarantine.rejected_rows with the reasons, good rows to raw.
  5. Too many rejected rows?              yes      -> file fails, nothing loaded
  6. Far fewer rows than usual?           yes      -> loaded with a warning
     (steady daily feeds only)

Every outcome is written to audit.load_runs and audit.check_results, so each
number in the warehouse can be traced to the file and the checks it passed.
"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

import psycopg

from .checks import (
    CheckResult,
    check_columns,
    check_control,
    check_reject_rate,
    check_row,
    check_volume,
)
from .db import table_name


def _read_csv(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def _read_controls(batch_dir: Path) -> dict[tuple[str, str], dict]:
    controls = {}
    for path in batch_dir.glob("*/control_totals.csv"):
        _, rows = _read_csv(path)
        for row in rows:
            controls[(path.parent.name, row["file"])] = row
    return controls


def _known_keys(cur, spec: dict) -> dict[str, set]:
    keys = {}
    for rule in spec["columns"].values():
        ref = rule.get("references")
        if ref and ref not in keys:
            source, file, column = ref.split(".")
            cur.execute(f"select distinct {column} from raw.{source}_{file}")
            keys[ref] = {r[0] for r in cur.fetchall()}
    return keys


def _existing_keys(cur, spec: dict) -> set[tuple]:
    cur.execute(f"select {', '.join(spec['key'])} from {table_name(spec)}")
    return set(cur.fetchall())


def _already_loaded(cur, batch_date: date, spec: dict, sha: str) -> bool:
    cur.execute(
        """select status, file_sha256 from audit.load_runs
           where batch_date = %s and source = %s and file = %s
           order by run_id desc limit 1""",
        (batch_date, spec["source"], spec["file"]),
    )
    row = cur.fetchone()
    return bool(row and row[0] in ("passed", "warned") and row[1] == sha)


def _recent_counts(cur, spec: dict, batch_date: date, lookback: int) -> list[int]:
    cur.execute(
        """select rows_in from audit.load_runs
           where source = %s and file = %s and batch_date < %s and status in ('passed', 'warned')
           order by batch_date desc limit %s""",
        (spec["source"], spec["file"], batch_date, lookback),
    )
    return [r[0] for r in cur.fetchall()]


def _record_run(cur, batch_date, spec, sha, status, results: list[CheckResult],
                rows_in=0, rows_loaded=0, rows_rejected=0) -> int:
    cur.execute(
        """insert into audit.load_runs
             (batch_date, source, file, file_sha256, status, rows_in, rows_loaded, rows_rejected)
           values (%s, %s, %s, %s, %s, %s, %s, %s) returning run_id""",
        (batch_date, spec["source"], spec["file"], sha, status, rows_in, rows_loaded, rows_rejected),
    )
    run_id = cur.fetchone()[0]
    cur.executemany(
        "insert into audit.check_results (run_id, check_name, status, detail) values (%s, %s, %s, %s)",
        [(run_id, r.check, r.status, r.detail) for r in results],
    )
    return run_id


def load_file(conn: psycopg.Connection, batch_dir: Path, batch_date: date, spec: dict,
              defaults: dict, controls: dict) -> str:
    path = batch_dir / spec["source"] / f"{spec['file']}.csv"
    with conn.cursor() as cur:
        if not path.exists():
            _record_run(cur, batch_date, spec, None, "missing",
                        [CheckResult("file_present", "fail", f"{path.name} was not delivered")])
            conn.commit()
            return "missing"

        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if _already_loaded(cur, batch_date, spec, sha):
            return "skipped"

        header, rows = _read_csv(path)
        results = [CheckResult("file_present", "pass", f"{len(rows)} rows delivered")]

        columns = check_columns(header, spec["columns"])
        results.append(columns)
        if columns.status == "fail":
            _record_run(cur, batch_date, spec, sha, "failed", results, rows_in=len(rows))
            conn.commit()
            return "failed"

        if "control" in spec:
            control = check_control(rows, controls.get((spec["source"], spec["file"])),
                                    spec["control"]["amount_column"])
            results.append(control)
            if control.status == "fail":
                _record_run(cur, batch_date, spec, sha, "failed", results, rows_in=len(rows))
                conn.commit()
                return "failed"

        known = _known_keys(cur, spec)
        existing = _existing_keys(cur, spec)
        seen: set[tuple] = set()
        good: list[tuple[int, dict]] = []
        rejected: list[tuple[int, dict, list[tuple[str, str]]]] = []
        for line_number, record in enumerate(rows, start=2):  # line 1 is the header
            typed, reasons = check_row(record, spec["columns"], batch_date, known)
            if typed is not None:
                key = tuple(typed[c] for c in spec["key"])
                if key in existing or key in seen:
                    reasons.append(("duplicate_key", f"key {', '.join(map(str, key))} was already loaded"))
                    typed = None
                else:
                    seen.add(key)
            if typed is None:
                rejected.append((line_number, record, reasons))
            else:
                good.append((line_number, typed))

        rate = check_reject_rate(len(rejected), len(rows), defaults["max_reject_rate"])
        results.append(rate)
        if rate.status == "fail":
            _record_run(cur, batch_date, spec, sha, "failed", results,
                        rows_in=len(rows), rows_rejected=len(rejected))
            conn.commit()
            return "failed"

        if spec.get("volume_check"):
            results.append(check_volume(
                len(rows), _recent_counts(cur, spec, batch_date, defaults["volume_lookback"]),
                defaults["volume_warn_ratio"]))

        status = "warned" if any(r.status == "warn" for r in results) else "passed"
        run_id = _record_run(cur, batch_date, spec, sha, status, results,
                             rows_in=len(rows), rows_loaded=len(good), rows_rejected=len(rejected))

        cols = list(spec["columns"])
        cur.executemany(
            f"insert into {table_name(spec)} ({', '.join(cols)}, _batch_date, _line_number) "
            f"values ({', '.join(['%s'] * (len(cols) + 2))})",
            [tuple(t[c] for c in cols) + (batch_date, n) for n, t in good],
        )
        cur.executemany(
            """insert into quarantine.rejected_rows
                 (run_id, batch_date, source, file, line_number, record, reason_codes, reasons)
               values (%s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (run_id, batch_date, spec["source"], spec["file"], n, json.dumps(rec),
                 [c for c, _ in reasons], [m for _, m in reasons])
                for n, rec, reasons in rejected
            ],
        )
    conn.commit()
    return status


def load_all(conn: psycopg.Connection, incoming: Path, manifest: dict) -> dict[str, int]:
    tally: dict[str, int] = {}
    for batch_dir in sorted(p for p in incoming.iterdir() if p.is_dir()):
        batch_date = date.fromisoformat(batch_dir.name)
        controls = _read_controls(batch_dir)
        for spec in manifest["files"]:
            status = load_file(conn, batch_dir, batch_date, spec, manifest["defaults"], controls)
            tally[status] = tally.get(status, 0) + 1
    return tally
