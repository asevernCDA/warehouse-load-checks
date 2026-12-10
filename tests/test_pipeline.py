"""After `python run.py all`, every planted problem must be caught, and nothing else.

Skipped when no database is reachable.
"""
from datetime import date

import pytest

from pipeline import db
from pipeline.generate import DEFECTS


@pytest.fixture(scope="module")
def cur():
    try:
        conn = db.connect()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"no database: {exc}")
    with conn, conn.cursor() as c:
        c.execute("select to_regclass('audit.load_runs')")
        if c.fetchone()[0] is None:
            pytest.skip("pipeline has not been run")
        yield c


def latest(cur, day, source, file):
    cur.execute("""select status, run_id from audit.load_runs
                   where batch_date = %s and source = %s and file = %s
                   order by run_id desc limit 1""", (date.fromisoformat(day), source, file))
    return cur.fetchone()


def failing_checks(cur, run_id):
    cur.execute("select check_name from audit.check_results where run_id = %s and status <> 'pass'", (run_id,))
    return {r[0] for r in cur.fetchall()}


def rejected_codes(cur, run_id):
    cur.execute("select distinct unnest(reason_codes) from quarantine.rejected_rows where run_id = %s", (run_id,))
    return {r[0] for r in cur.fetchall()}


EXPECTED = {
    ("2026-01-09", "accounting", "invoices"): ("warned", "duplicate_key"),
    ("2026-01-14", "crm", "jobs"): ("warned", "reference_not_found"),
    ("2026-01-18", "calls", "calls"): ("missing", "file_present"),
    ("2026-01-21", "ads", "ad_spend"): ("failed", "columns_match"),
    ("2026-01-27", "ads", "ad_spend"): ("warned", "not_allowed"),
    ("2026-02-03", "accounting", "invoices"): ("warned", "below_minimum"),
    ("2026-02-06", "calls", "calls"): ("warned", "unreadable"),
    ("2026-02-10", "accounting", "payments"): ("failed", "control_totals"),
    ("2026-02-17", "calls", "calls"): ("warned", "volume"),
    ("2026-02-20", "crm", "jobs"): ("warned", "after_export_date"),
}


def test_every_defect_has_an_expectation():
    assert {(d, s, f) for d, s, f, *_ in DEFECTS} == set(EXPECTED)


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_planted_problem_is_caught(cur, key):
    status, run_id = latest(cur, *key)
    want_status, want_signal = EXPECTED[key]
    assert status == want_status
    assert want_signal in failing_checks(cur, run_id) | rejected_codes(cur, run_id)


def test_nothing_else_was_flagged(cur):
    cur.execute("""select distinct on (batch_date, source, file) batch_date::text, source, file, status
                   from audit.load_runs order by batch_date, source, file, run_id desc""")
    flagged = {(d, s, f) for d, s, f, status in cur.fetchall() if status != "passed"}
    assert flagged == set(EXPECTED)
