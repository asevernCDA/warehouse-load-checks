"""The checks every file and every row must pass before it reaches the warehouse.

Pure functions with no database access, so they are unit tested on their own.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from statistics import median

TRUE_WORDS = {"true", "t", "1", "yes", "y"}
FALSE_WORDS = {"false", "f", "0", "no", "n"}


@dataclass
class CheckResult:
    check: str
    status: str  # pass | warn | fail
    detail: str


def cast(value: str | None, typ: str):
    """Read one CSV value as its declared type. Blank means missing."""
    if value is None or value.strip() == "":
        return None
    value = value.strip()
    if typ == "text":
        return value
    if typ == "int":
        return int(value)
    if typ == "numeric":
        return Decimal(value)
    if typ == "date":
        return date.fromisoformat(value)
    if typ == "timestamp":
        return datetime.fromisoformat(value)
    if typ == "bool":
        word = value.lower()
        if word in TRUE_WORDS:
            return True
        if word in FALSE_WORDS:
            return False
        raise ValueError(value)
    raise ValueError(f"unknown type {typ}")


def _as_date(value) -> date:
    return value.date() if isinstance(value, datetime) else value


def check_row(record: dict, columns: dict, batch_date: date, known_keys: dict[str, set]):
    """Check one row against its column rules.

    Returns (typed_row or None, reasons) where reasons is a list of
    (code, message) pairs. A row with any reason is rejected.
    """
    reasons: list[tuple[str, str]] = []
    typed: dict = {}
    for col, rule in columns.items():
        raw = record.get(col)
        try:
            value = cast(raw, rule["type"])
        except (ValueError, InvalidOperation):
            reasons.append(("unreadable", f"{col}: cannot read {raw!r} as {rule['type']}"))
            continue
        typed[col] = value
        if value is None:
            if rule.get("not_null"):
                reasons.append(("missing_value", f"{col}: value is missing"))
            continue
        if "allowed" in rule and value not in rule["allowed"]:
            reasons.append(("not_allowed", f"{col}: {value!r} is not an allowed value"))
        if "min" in rule and Decimal(value) < Decimal(str(rule["min"])):
            reasons.append(("below_minimum", f"{col}: {value} is below the minimum of {rule['min']}"))
        if rule.get("not_after_batch") and _as_date(value) > batch_date:
            reasons.append(("after_export_date", f"{col}: {value} is after the export date {batch_date}"))
        ref = rule.get("references")
        if ref and value not in known_keys.get(ref, set()):
            reasons.append(("reference_not_found", f"{col}: {value} not found in {ref}"))
    return (None if reasons else typed), reasons


def check_columns(header: list[str], columns: dict) -> CheckResult:
    expected, found = set(columns), set(header)
    missing, extra = sorted(expected - found), sorted(found - expected)
    if missing or extra:
        parts = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if extra:
            parts.append("unexpected " + ", ".join(extra))
        return CheckResult("columns_match", "fail", "; ".join(parts))
    return CheckResult("columns_match", "pass", f"{len(expected)} columns as expected")


def check_control(rows: list[dict], control: dict | None, amount_column: str) -> CheckResult:
    """Compare the file against the row count and amount total the source system reported."""
    if control is None:
        return CheckResult("control_totals", "fail", "no control total delivered for this file")
    total = Decimal("0")
    for row in rows:
        try:
            total += Decimal((row.get(amount_column) or "0").strip() or "0")
        except InvalidOperation:
            pass
    want_rows, want_total = int(control["row_count"]), Decimal(control["amount_total"])
    if len(rows) != want_rows or total != want_total:
        return CheckResult(
            "control_totals", "fail",
            f"file has {len(rows)} rows totaling {total}; source reported {want_rows} rows totaling {want_total}",
        )
    return CheckResult("control_totals", "pass", f"{want_rows} rows totaling {want_total} match the source")


def check_reject_rate(rejected: int, total: int, max_rate: float) -> CheckResult:
    if total and rejected / total > max_rate:
        return CheckResult(
            "reject_rate", "fail",
            f"{rejected} of {total} rows rejected, above the {max_rate:.0%} limit",
        )
    status = "warn" if rejected else "pass"
    return CheckResult("row_checks", status, f"{rejected} of {total} rows rejected")


def check_volume(rows: int, recent: list[int], ratio: float) -> CheckResult:
    if len(recent) < 3:
        return CheckResult("volume", "pass", "not enough history yet")
    typical = median(recent)
    if rows < ratio * typical:
        return CheckResult(
            "volume", "warn",
            f"{rows} rows against a recent median of {typical:g}",
        )
    return CheckResult("volume", "pass", f"{rows} rows against a recent median of {typical:g}")
