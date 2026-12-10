-- Current state of each job: the latest status change wins.
with changes as (
    select
        *,
        row_number() over (partition by job_id order by updated_at desc) as newest_first,
        min(updated_at) over (partition by job_id) as first_seen_at
    from {{ source('raw', 'crm_jobs') }}
)
select
    c.job_id,
    c.customer_id,
    c.job_type,
    c.lead_source as lead_source_raw,
    coalesce(m.channel, 'unmapped') as channel,
    c.first_seen_at as booked_at,
    c.status,
    c.updated_at as last_updated_at,
    case when c.status = 'completed' then c.updated_at end as completed_at
from changes c
left join {{ ref('channel_map') }} m
    on lower(trim(c.lead_source)) = m.lead_source
where c.newest_first = 1
