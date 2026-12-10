select
    c.customer_id,
    c.created_at,
    c.zip,
    c.channel,
    min(j.booked_at) as first_booked_at,
    count(distinct j.job_id) as jobs,
    coalesce(sum(p.amount), 0) as collected
from {{ ref('stg_customers') }} c
left join {{ ref('stg_jobs') }} j on j.customer_id = c.customer_id
left join {{ ref('stg_invoices') }} i on i.job_id = j.job_id
left join {{ ref('stg_payments') }} p on p.invoice_id = i.invoice_id
group by c.customer_id, c.created_at, c.zip, c.channel
