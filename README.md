# warehouse-load-checks

![build](https://github.com/asevernCDA/warehouse-load-checks/actions/workflows/ci.yml/badge.svg)

Your numbers come from four systems that export every night: the CRM, accounting, the ad platforms and call tracking. Any one of those exports can arrive late, arrive twice, change a column name or carry a bad row, and a dashboard built on top will report the wrong number without saying so.

This repository loads two months of daily exports from four systems into Postgres, and every file has to pass stated checks before a single row reaches the warehouse. Files that fail are stopped, bad rows are kept for review instead of dropped, and every outcome is written down so each number in the warehouse can be traced back to the file it came from. dbt models, tests and documentation sit on top.

**All data is invented.** A seeded script generates it, so every run produces the same files and the same results.

![Warehouse load report](docs/load_report.png)

## Run it

You need Docker and Python 3.12.

```bash
docker compose up -d --wait
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py all
pytest
```

`python run.py all` resets the database, generates the exports, loads them through the checks, builds and tests the dbt models, generates the dbt docs and writes `output/load_report.html`. The same steps run on every push in GitHub Actions.

## What the checks catch

The generator plants ten problems of the kind real exports have. The tests fail unless the loader catches every one of them and flags nothing else.

| Export date | Feed | What went wrong | What caught it |
|---|---|---|---|
| Jan 9 | accounting.invoices | One invoice exported twice | Duplicate key, row rejected |
| Jan 14 | crm.jobs | A job for a customer that does not exist | Reference check, row rejected |
| Jan 18 | calls.calls | The file never arrives | File missing |
| Jan 21 | ads.ad_spend | The `spend` column renamed `cost` | Column check, whole file stopped |
| Jan 27 | ads.ad_spend | A channel nobody set up appears | Allowed values, row rejected |
| Feb 3 | accounting.invoices | A credit memo exported as a negative invoice | Minimum check, row rejected |
| Feb 6 | calls.calls | A timestamp in a different format | Type check, row rejected |
| Feb 10 | accounting.payments | The file disagrees with the source system's control total | Control totals, whole file stopped |
| Feb 17 | calls.calls | Only part of the day's calls exported | Volume check, loaded with a warning |
| Feb 20 | crm.jobs | A status change dated a month in the future | Date check, row rejected |

dbt adds one more: a lead source typed as "Nextdoor" in the CRM is not in the channel map, so it shows as `unmapped` and the channel test warns instead of the lead quietly disappearing from channel reports.

## How a file is loaded

Every expected file is declared in [`pipeline/manifest.yml`](pipeline/manifest.yml) with its key, its columns and a rule for each column. For each export date, in order:

1. **Is the file there?** If not, it is recorded as missing.
2. **Are the columns the expected ones?** If not, the whole file is stopped.
3. **Does it match the source's control totals?** The accounting export sends a row count and amount total for each file. If they disagree, the whole file is stopped.
4. **Does every row pass its rules?** Types, required values, allowed values, minimums, dates no later than the export, references to records already loaded, and no duplicate keys. Rows that fail go to `quarantine.rejected_rows` with the reasons.
5. **Were too many rows rejected?** Above 20% the whole file is stopped, because something bigger is wrong.
6. **Far fewer rows than usual?** On steady daily feeds, a file under half the recent median loads with a warning.

Every check result goes to `audit.load_runs` and `audit.check_results`. Loading is safe to rerun: a file that already loaded with the same contents is skipped, and a corrected redelivery of a failed file is loaded.

## The warehouse

| Schema | What's in it |
|---|---|
| `raw` | Rows that passed every check, with the export date and line number they came from |
| `quarantine` | Rejected rows with every reason they failed |
| `audit` | One row per expected file per day, and every check run on it |
| `reference` | The channel map seed (how lead sources are typed in the CRM, mapped to one channel) |
| `staging` | Clean views over raw, including a status history for every job |
| `marts` | `fct_revenue_monthly` (invoiced, collected, open receivables), `fct_channel_monthly` (spend to collected revenue by channel, and how far each ad platform's lead count sits from the CRM's), `dim_customers`, `load_health_daily` |

dbt runs 36 tests: keys unique and present, every invoice tied to a job and every payment to an invoice, no negative amounts, no invoice paid more than its amount, and the revenue mart adding up to every invoice and payment loaded. Run `python run.py docs` for the documentation site in `warehouse/target`.

## Layout

```
pipeline/
  manifest.yml   every expected file and its rules
  checks.py      the checks, as plain functions (unit tested)
  load.py        loads each day's files through the checks
  generate.py    the invented exports and the ten planted problems
  report.py      the HTML load report
warehouse/       dbt project: sources, staging, marts, tests, seed
tests/           unit tests for the checks; end to end tests that every planted problem is caught
run.py           one entry point for every step
```

## License

MIT
