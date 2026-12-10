-- Every status a job has held, with the window it held it (a type 2 history).
select
    job_id,
    status,
    updated_at as valid_from,
    lead(updated_at) over (partition by job_id order by updated_at) as valid_to,
    lead(updated_at) over (partition by job_id order by updated_at) is null as is_current
from {{ source('raw', 'crm_jobs') }}
