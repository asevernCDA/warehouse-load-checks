select
    c.customer_id,
    c.created_at,
    c.zip,
    c.lead_source as lead_source_raw,
    coalesce(m.channel, 'unmapped') as channel
from {{ source('raw', 'crm_customers') }} c
left join {{ ref('channel_map') }} m
    on lower(trim(c.lead_source)) = m.lead_source
