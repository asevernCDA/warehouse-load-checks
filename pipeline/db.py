"""Database connection and the schemas the loader owns."""
from __future__ import annotations

import os

import psycopg

PG_TYPES = {
    "text": "text",
    "int": "integer",
    "numeric": "numeric(12,2)",
    "date": "date",
    "timestamp": "timestamp",
    "bool": "boolean",
}

AUDIT_DDL = """
create schema if not exists raw;
create schema if not exists quarantine;
create schema if not exists audit;

create table if not exists audit.load_runs (
    run_id        bigserial primary key,
    batch_date    date not null,
    source        text not null,
    file          text not null,
    file_sha256   text,
    status        text not null check (status in ('passed', 'warned', 'failed', 'missing')),
    rows_in       integer not null default 0,
    rows_loaded   integer not null default 0,
    rows_rejected integer not null default 0,
    loaded_at     timestamptz not null default now()
);

create table if not exists audit.check_results (
    run_id     bigint not null references audit.load_runs (run_id),
    check_name text not null,
    status     text not null check (status in ('pass', 'warn', 'fail')),
    detail     text
);

create table if not exists quarantine.rejected_rows (
    run_id       bigint not null references audit.load_runs (run_id),
    batch_date   date not null,
    source       text not null,
    file         text not null,
    line_number  integer not null,
    record       jsonb not null,
    reason_codes text[] not null,
    reasons      text[] not null
);
"""


def connect() -> psycopg.Connection:
    return psycopg.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5433")),
        user=os.environ.get("PGUSER", "warehouse"),
        password=os.environ.get("PGPASSWORD", "warehouse"),
        dbname=os.environ.get("PGDATABASE", "warehouse"),
    )


def table_name(spec: dict) -> str:
    return f"raw.{spec['source']}_{spec['file']}"


def ensure_schemas(conn: psycopg.Connection, manifest: dict) -> None:
    with conn.cursor() as cur:
        cur.execute(AUDIT_DDL)
        for spec in manifest["files"]:
            cols = ",\n    ".join(f"{c} {PG_TYPES[r['type']]}" for c, r in spec["columns"].items())
            cur.execute(
                f"""create table if not exists {table_name(spec)} (
    {cols},
    _batch_date date not null,
    _line_number integer not null,
    _loaded_at timestamptz not null default now()
)"""
            )
    conn.commit()


def reset(conn: psycopg.Connection) -> None:
    """Drop everything the pipeline and dbt build, for a clean rerun."""
    with conn.cursor() as cur:
        for schema in ("raw", "quarantine", "audit", "staging", "marts", "reference", "analytics"):
            cur.execute(f"drop schema if exists {schema} cascade")
    conn.commit()
