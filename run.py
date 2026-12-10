"""One entry point for the whole pipeline.

    python run.py all        reset, generate, load, transform, report
    python run.py generate   write the invented daily exports to data/incoming
    python run.py load       load every day through the checks
    python run.py transform  dbt seed and dbt build (models plus tests)
    python run.py docs       generate the dbt documentation site
    python run.py report     write output/load_report.html
    python run.py reset      drop everything the pipeline built
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
INCOMING = ROOT / "data" / "incoming"
DBT_ARGS = ["--project-dir", str(ROOT / "warehouse"), "--profiles-dir", str(ROOT / "warehouse")]


def _manifest() -> dict:
    return yaml.safe_load((ROOT / "pipeline" / "manifest.yml").read_text(encoding="utf-8"))


def generate() -> None:
    from pipeline import generate as gen
    n = gen.write(INCOMING)
    print(f"generate: wrote {n} files to {INCOMING.relative_to(ROOT)}")


def load() -> None:
    from pipeline import db
    from pipeline.load import load_all
    manifest = _manifest()
    with db.connect() as conn:
        db.ensure_schemas(conn, manifest)
        tally = load_all(conn, INCOMING, manifest)
    print("load: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))


def _dbt(*commands: list[str]) -> None:
    from dbt.cli.main import dbtRunner
    runner = dbtRunner()
    for command in commands:
        result = runner.invoke(command + DBT_ARGS)
        if not result.success:
            sys.exit(f"dbt {' '.join(command)} failed")


def transform() -> None:
    _dbt(["seed"], ["build"])


def docs() -> None:
    _dbt(["docs", "generate"])


def report() -> None:
    from pipeline import db, report as rpt
    out = ROOT / "output" / "load_report.html"
    with db.connect() as conn:
        rpt.build(conn, out)
    print(f"report: {out.relative_to(ROOT)}")


def reset() -> None:
    from pipeline import db
    with db.connect() as conn:
        db.reset(conn)
    print("reset: dropped raw, quarantine, audit and dbt schemas")


def run_all() -> None:
    reset()
    generate()
    load()
    transform()
    docs()
    report()


COMMANDS = {"all": run_all, "generate": generate, "load": load, "transform": transform,
            "docs": docs, "report": report, "reset": reset}

if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]]()
