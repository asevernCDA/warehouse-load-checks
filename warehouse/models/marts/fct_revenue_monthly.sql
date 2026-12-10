-- Invoiced and collected by month, with receivables still open at month end.
with invoiced as (
    select date_trunc('month', invoice_date)::date as month, sum(amount) as invoiced
    from {{ ref('stg_invoices') }} group by 1
),
collected as (
    select date_trunc('month', payment_date)::date as month, sum(amount) as collected
    from {{ ref('stg_payments') }} group by 1
),
months as (
    select month from invoiced union select month from collected
)
select
    m.month,
    coalesce(i.invoiced, 0) as invoiced,
    coalesce(c.collected, 0) as collected,
    sum(coalesce(i.invoiced, 0)) over (order by m.month)
      - sum(coalesce(c.collected, 0)) over (order by m.month) as open_receivables_at_month_end
from months m
left join invoiced i on i.month = m.month
left join collected c on c.month = m.month
order by m.month
