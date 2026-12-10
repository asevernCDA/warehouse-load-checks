-- Spend to collected revenue by channel and month, and how far the ad
-- platforms' own lead counts sit from the leads that reached the CRM.
with spend as (
    select date_trunc('month', spend_date)::date as month, channel,
           sum(spend) as spend, sum(clicks) as clicks, sum(platform_leads) as platform_leads
    from {{ ref('stg_ad_spend') }} group by 1, 2
),
leads as (
    select date_trunc('month', created_at)::date as month, channel, count(*) as crm_leads
    from {{ ref('stg_customers') }} group by 1, 2
),
jobs as (
    select date_trunc('month', booked_at)::date as month, channel,
           count(*) as booked_jobs,
           count(*) filter (where status = 'completed') as completed_jobs
    from {{ ref('stg_jobs') }} group by 1, 2
),
revenue as (
    select date_trunc('month', p.payment_date)::date as month, j.channel, sum(p.amount) as collected
    from {{ ref('stg_payments') }} p
    join {{ ref('stg_invoices') }} i on i.invoice_id = p.invoice_id
    join {{ ref('stg_jobs') }} j on j.job_id = i.job_id
    group by 1, 2
),
keys as (
    select month, channel from spend
    union select month, channel from leads
    union select month, channel from jobs
    union select month, channel from revenue
)
select
    k.month,
    k.channel,
    coalesce(s.spend, 0) as spend,
    coalesce(s.platform_leads, 0) as platform_leads,
    coalesce(l.crm_leads, 0) as crm_leads,
    coalesce(j.booked_jobs, 0) as booked_jobs,
    coalesce(j.completed_jobs, 0) as completed_jobs,
    coalesce(r.collected, 0) as collected,
    round(s.spend / nullif(l.crm_leads, 0), 2) as cost_per_lead,
    round(s.spend / nullif(j.booked_jobs, 0), 2) as cost_per_booked_job,
    round(r.collected / nullif(s.spend, 0), 2) as collected_per_dollar_spent,
    round(s.platform_leads::numeric / nullif(l.crm_leads, 0), 2) as platform_leads_per_crm_lead
from keys k
left join spend s on s.month = k.month and s.channel = k.channel
left join leads l on l.month = k.month and l.channel = k.channel
left join jobs j on j.month = k.month and j.channel = k.channel
left join revenue r on r.month = k.month and r.channel = k.channel
order by k.month, k.channel
