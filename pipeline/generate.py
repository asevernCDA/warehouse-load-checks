"""Generate daily exports for a fictional home services company.

Four systems export one folder per day:
  crm/         customers.csv, jobs.csv (a row each time a job changes status)
  accounting/  invoices.csv, payments.csv, control_totals.csv
  ads/         ad_spend.csv (what each ad platform reports, leads included)
  calls/       calls.csv (call tracking)

Everything is invented and seeded, so every run produces the same files.
On top of the clean data, DEFECTS plants ten problems of the kind real
exports have. The loader's job is to catch every one of them.
"""
from __future__ import annotations

import csv
import random
import shutil
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

START = date(2026, 1, 1)
DAYS = 59  # January and February

# How each channel's leads are written by hand in the CRM. The dbt seed
# channel_map.csv maps these back to one channel name.
LEAD_SOURCE_SPELLINGS = {
    "google_ads": ["Google Ads", "google", "GOOGLE ADS", "Adwords", "google ppc"],
    "meta_ads": ["Facebook", "facebook ads", "Meta", "Instagram", "FB"],
    "local_services_ads": ["LSA", "Google LSA", "local services"],
    "referral": ["Referral", "friend referral"],
    "repeat": ["Repeat customer", "existing customer"],
    "organic_web": ["Website", "organic"],
}
UNMAPPED_SPELLING = "Nextdoor"  # not in channel_map, so dbt flags it

DAILY_LEADS = {
    "google_ads": (5, 11), "meta_ads": (3, 7), "local_services_ads": (2, 5),
    "referral": (1, 3), "repeat": (0, 2), "organic_web": (1, 3),
}
BOOK_RATE = {
    "google_ads": 0.42, "meta_ads": 0.22, "local_services_ads": 0.55,
    "referral": 0.65, "repeat": 0.75, "organic_web": 0.35,
}
CALL_RATE = {
    "google_ads": 0.70, "meta_ads": 0.30, "local_services_ads": 0.90,
    "referral": 0.60, "repeat": 0.60, "organic_web": 0.50,
}
CALL_TRACKING_SOURCE = {
    "google_ads": "google_ads", "meta_ads": "meta_ads", "local_services_ads": "local_services_ads",
    "referral": "direct", "repeat": "direct", "organic_web": "website",
}
CAMPAIGNS = {
    "google_ads": [("search_ac_repair", (180, 320)), ("search_furnace_repair", (120, 260)), ("pmax_brand", (40, 90))],
    "meta_ads": [("leadform_tuneup", (90, 180)), ("retargeting", (25, 60))],
    "local_services_ads": [("lsa_hvac", (110, 210))],
}
JOB_TYPES = [("repair", 0.55), ("maintenance", 0.30), ("install", 0.15)]
JOB_AMOUNT = {"repair": (150, 950), "maintenance": (89, 260), "install": (4200, 12500)}
ZIPS = ["50021", "50023", "50111", "50131", "50263", "50266", "50310", "50325"]

FILES = {
    "crm": {"customers": ["customer_id", "created_at", "zip", "lead_source"],
            "jobs": ["job_id", "customer_id", "job_type", "lead_source", "status", "updated_at"]},
    "accounting": {"invoices": ["invoice_id", "job_id", "customer_id", "invoice_date", "amount"],
                   "payments": ["payment_id", "invoice_id", "payment_date", "amount", "method"]},
    "ads": {"ad_spend": ["spend_date", "channel", "campaign", "spend", "clicks", "platform_leads"]},
    "calls": {"calls": ["call_id", "started_at", "customer_id", "tracking_source", "answered", "duration_seconds"]},
}

# Ten planted problems: (export date, source, file, what happens, what should catch it)
DEFECTS = [
    ("2026-01-09", "accounting", "invoices", "one invoice exported twice", "duplicate key, row rejected"),
    ("2026-01-14", "crm", "jobs", "a job for a customer that does not exist", "reference check, row rejected"),
    ("2026-01-18", "calls", "calls", "the file never arrives", "file missing"),
    ("2026-01-21", "ads", "ad_spend", "the spend column is renamed cost", "column check, file failed"),
    ("2026-01-27", "ads", "ad_spend", "a channel nobody set up appears", "allowed values, row rejected"),
    ("2026-02-03", "accounting", "invoices", "a credit memo exported as a negative invoice", "minimum check, row rejected"),
    ("2026-02-06", "calls", "calls", "a timestamp in a different format", "type check, row rejected"),
    ("2026-02-10", "accounting", "payments", "the file does not match the source's control total", "control totals, file failed"),
    ("2026-02-17", "calls", "calls", "only part of the day's calls exported", "volume check, warning"),
    ("2026-02-20", "crm", "jobs", "a status change dated a month in the future", "date check, row rejected"),
]


def _ts(value: datetime) -> str:
    return value.isoformat(sep=" ", timespec="seconds")


def _weighted(rng: random.Random, options: list[tuple[str, float]]) -> str:
    return rng.choices([o for o, _ in options], weights=[w for _, w in options])[0]


def _money(rng: random.Random, low: float, high: float) -> Decimal:
    return Decimal(str(round(rng.uniform(low, high), 2)))


def build(seed: int = 42) -> dict[date, dict[tuple[str, str], list[dict]]]:
    rng = random.Random(seed)
    end = START + timedelta(days=DAYS - 1)
    out: dict[date, dict[tuple[str, str], list[dict]]] = defaultdict(lambda: defaultdict(list))
    counters = defaultdict(int)

    def next_id(prefix: str, width: int) -> str:
        counters[prefix] += 1
        return f"{prefix}{counters[prefix]:0{width}d}"

    def emit(when: date, source: str, file: str, row: dict) -> None:
        if when <= end:
            out[when][(source, file)].append(row)

    leads_by_day_channel: dict[tuple[date, str], int] = defaultdict(int)

    for offset in range(DAYS):
        day = START + timedelta(days=offset)
        for channel, (low, high) in DAILY_LEADS.items():
            for _ in range(rng.randint(low, high)):
                leads_by_day_channel[(day, channel)] += 1
                customer_id = next_id("C", 5)
                created = datetime.combine(day, time(7)) + timedelta(seconds=rng.randint(0, 13 * 3600))
                spelling = UNMAPPED_SPELLING if rng.random() < 0.01 else rng.choice(LEAD_SOURCE_SPELLINGS[channel])
                emit(day, "crm", "customers", {"customer_id": customer_id, "created_at": _ts(created),
                                               "zip": rng.choice(ZIPS), "lead_source": spelling})

                if rng.random() < CALL_RATE[channel]:
                    started = created + timedelta(seconds=rng.randint(0, 300))
                    answered = rng.random() < 0.82
                    emit(started.date(), "calls", "calls", {
                        "call_id": next_id("CALL", 6), "started_at": _ts(started),
                        "customer_id": customer_id if rng.random() < 0.92 else "",
                        "tracking_source": CALL_TRACKING_SOURCE[channel],
                        "answered": "true" if answered else "false",
                        "duration_seconds": rng.randint(60, 900) if answered else 0,
                    })

                if rng.random() >= BOOK_RATE[channel]:
                    continue
                job_id = next_id("J", 6)
                job_type = _weighted(rng, JOB_TYPES)
                booked = created + timedelta(minutes=rng.randint(10, 2 * 24 * 60))
                job = {"job_id": job_id, "customer_id": customer_id, "job_type": job_type,
                       "lead_source": rng.choice(LEAD_SOURCE_SPELLINGS[channel])}
                emit(booked.date(), "crm", "jobs", {**job, "status": "booked", "updated_at": _ts(booked)})

                finished = datetime.combine(booked.date() + timedelta(days=rng.randint(1, 7)), time(9)) \
                    + timedelta(seconds=rng.randint(0, 8 * 3600))
                completed = rng.random() < 0.88
                emit(finished.date(), "crm", "jobs",
                     {**job, "status": "completed" if completed else "cancelled", "updated_at": _ts(finished)})
                if not completed:
                    continue

                invoice_id = next_id("INV", 6)
                amount = _money(rng, *JOB_AMOUNT[job_type])
                emit(finished.date(), "accounting", "invoices", {
                    "invoice_id": invoice_id, "job_id": job_id, "customer_id": customer_id,
                    "invoice_date": finished.date().isoformat(), "amount": str(amount)})

                method = "financing" if job_type == "install" and rng.random() < 0.5 else \
                    rng.choice(["card", "card", "card", "check", "ach"])
                roll = rng.random()
                if roll < 0.80:
                    plan = [(rng.randint(0, 21), amount)]
                elif roll < 0.88:
                    half = (amount / 2).quantize(Decimal("0.01"))
                    plan = [(rng.randint(0, 10), half), (rng.randint(11, 30), amount - half)]
                else:
                    plan = []  # still open
                for days_after, paid in plan:
                    paid_on = finished.date() + timedelta(days=days_after)
                    emit(paid_on, "accounting", "payments", {
                        "payment_id": next_id("P", 6), "invoice_id": invoice_id,
                        "payment_date": paid_on.isoformat(), "amount": str(paid), "method": method})

        # calls that never became a customer: wrong numbers, vendors, hang ups
        for _ in range(rng.randint(2, 6)):
            started = datetime.combine(day, time(7)) + timedelta(seconds=rng.randint(0, 13 * 3600))
            emit(day, "calls", "calls", {
                "call_id": next_id("CALL", 6), "started_at": _ts(started), "customer_id": "",
                "tracking_source": rng.choice(["google_ads", "local_services_ads", "website", "direct"]),
                "answered": "true" if rng.random() < 0.6 else "false",
                "duration_seconds": rng.randint(5, 120)})

        # ad platforms report spend, clicks and their own lead count, which runs high
        for channel, campaigns in CAMPAIGNS.items():
            spends = [(name, _money(rng, *band)) for name, band in campaigns]
            total = sum(s for _, s in spends)
            platform_total = round(leads_by_day_channel[(day, channel)] * rng.uniform(1.10, 1.45))
            for name, spend in spends:
                emit(day, "ads", "ad_spend", {
                    "spend_date": day.isoformat(), "channel": channel, "campaign": name,
                    "spend": str(spend), "clicks": int(spend / Decimal(str(rng.uniform(4, 9)))),
                    "platform_leads": round(platform_total * float(spend / total))})
    return out


def plant_defects(days: dict, renamed: dict, missing: set, control_offsets: dict) -> None:
    d = date.fromisoformat

    invoices = days[d("2026-01-09")][("accounting", "invoices")]
    invoices.append(dict(invoices[0]))

    days[d("2026-01-14")][("crm", "jobs")].append({
        "job_id": "J900001", "customer_id": "C99999", "job_type": "repair",
        "lead_source": "Google Ads", "status": "booked", "updated_at": "2026-01-14 10:12:00"})

    missing.add((d("2026-01-18"), "calls", "calls"))

    renamed[(d("2026-01-21"), "ads", "ad_spend")] = {"spend": "cost"}

    days[d("2026-01-27")][("ads", "ad_spend")].append({
        "spend_date": "2026-01-27", "channel": "tiktok_ads", "campaign": "test_campaign",
        "spend": "45.00", "clicks": 30, "platform_leads": 1})

    some_job = days[d("2026-02-03")][("accounting", "invoices")][0]
    days[d("2026-02-03")][("accounting", "invoices")].append({
        "invoice_id": "CM000001", "job_id": some_job["job_id"], "customer_id": some_job["customer_id"],
        "invoice_date": "2026-02-03", "amount": "-125.00"})

    days[d("2026-02-06")][("calls", "calls")].append({
        "call_id": "CALL900001", "started_at": "02/06/2026 9:14 AM", "customer_id": "",
        "tracking_source": "direct", "answered": "true", "duration_seconds": 75})

    control_offsets[(d("2026-02-10"), "accounting", "payments")] = Decimal("250.00")

    calls = days[d("2026-02-17")][("calls", "calls")]
    del calls[int(len(calls) * 0.3):]

    some_customer = days[d("2026-02-20")][("crm", "customers")][0]["customer_id"]
    days[d("2026-02-20")][("crm", "jobs")].append({
        "job_id": "J900002", "customer_id": some_customer, "job_type": "maintenance",
        "lead_source": "Website", "status": "booked", "updated_at": "2026-03-20 09:00:00"})


def write(root: Path, seed: int = 42) -> int:
    days = build(seed)
    renamed: dict = {}
    missing: set = set()
    control_offsets: dict = {}
    plant_defects(days, renamed, missing, control_offsets)

    if root.exists():
        shutil.rmtree(root)
    files_written = 0
    for offset in range(DAYS):
        day = START + timedelta(days=offset)
        for source, files in FILES.items():
            folder = root / day.isoformat() / source
            folder.mkdir(parents=True, exist_ok=True)
            controls = []
            for file, columns in files.items():
                if (day, source, file) in missing:
                    continue
                rows = days[day][(source, file)]
                rename = renamed.get((day, source, file), {})
                header = [rename.get(c, c) for c in columns]
                with (folder / f"{file}.csv").open("w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(header)
                    for row in rows:
                        writer.writerow([row[c] for c in columns])
                files_written += 1
                if source == "accounting":
                    total = sum(Decimal(r["amount"]) for r in rows)
                    total += control_offsets.get((day, source, file), Decimal("0"))
                    controls.append({"file": file, "row_count": len(rows), "amount_total": f"{total:.2f}"})
            if controls:
                with (folder / "control_totals.csv").open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["file", "row_count", "amount_total"])
                    writer.writeheader()
                    writer.writerows(controls)
    return files_written
