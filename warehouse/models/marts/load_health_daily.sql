-- One row per export date: how many expected files arrived, passed, warned or failed.
with latest as (
    select distinct on (batch_date, source, file) *
    from {{ source('audit', 'load_runs') }}
    order by batch_date, source, file, run_id desc
)
select
    batch_date,
    count(*) as files_expected,
    count(*) filter (where status = 'passed') as passed,
    count(*) filter (where status = 'warned') as warned,
    count(*) filter (where status = 'failed') as failed,
    count(*) filter (where status = 'missing') as missing,
    sum(rows_loaded) as rows_loaded,
    sum(rows_rejected) as rows_rejected
from latest
group by batch_date
order by batch_date
