"""Unit tests for the load checks. No database needed."""
from datetime import date
from decimal import Decimal

from pipeline.checks import check_columns, check_control, check_reject_rate, check_row, check_volume

COLUMNS = {
    "invoice_id": {"type": "text", "not_null": True},
    "job_id": {"type": "text", "not_null": True, "references": "crm.jobs.job_id"},
    "invoice_date": {"type": "date", "not_null": True, "not_after_batch": True},
    "amount": {"type": "numeric", "not_null": True, "min": 0},
    "method": {"type": "text", "allowed": ["card", "check"]},
}
KNOWN = {"crm.jobs.job_id": {"J1"}}
BATCH = date(2026, 1, 10)


def row(**overrides):
    base = {"invoice_id": "I1", "job_id": "J1", "invoice_date": "2026-01-10", "amount": "100.00", "method": "card"}
    return {**base, **overrides}


def codes(record):
    _, reasons = check_row(record, COLUMNS, BATCH, KNOWN)
    return [c for c, _ in reasons]


def test_clean_row_passes_and_is_typed():
    typed, reasons = check_row(row(), COLUMNS, BATCH, KNOWN)
    assert reasons == []
    assert typed["amount"] == Decimal("100.00")
    assert typed["invoice_date"] == date(2026, 1, 10)


def test_each_rule_catches_its_problem():
    assert codes(row(invoice_id="")) == ["missing_value"]
    assert codes(row(job_id="J404")) == ["reference_not_found"]
    assert codes(row(invoice_date="01/10/2026")) == ["unreadable"]
    assert codes(row(invoice_date="2026-02-01")) == ["after_export_date"]
    assert codes(row(amount="-5")) == ["below_minimum"]
    assert codes(row(method="cash")) == ["not_allowed"]


def test_optional_blank_value_is_allowed():
    assert codes(row(method="")) == []


def test_columns_check_names_what_changed():
    result = check_columns(["invoice_id", "job_id", "invoice_date", "cost", "method"], COLUMNS)
    assert result.status == "fail"
    assert "missing amount" in result.detail and "unexpected cost" in result.detail


def test_control_totals():
    rows = [{"amount": "10.00"}, {"amount": "5.50"}]
    assert check_control(rows, {"row_count": "2", "amount_total": "15.50"}, "amount").status == "pass"
    assert check_control(rows, {"row_count": "2", "amount_total": "265.50"}, "amount").status == "fail"
    assert check_control(rows, None, "amount").status == "fail"


def test_reject_rate_and_volume():
    assert check_reject_rate(0, 10, 0.2).status == "pass"
    assert check_reject_rate(1, 10, 0.2).status == "warn"
    assert check_reject_rate(3, 10, 0.2).status == "fail"
    assert check_volume(5, [20, 22, 21], 0.5).status == "warn"
    assert check_volume(18, [20, 22, 21], 0.5).status == "pass"
    assert check_volume(1, [20], 0.5).status == "pass"
