-- The monthly revenue mart must add up to every invoice and payment loaded.
with mart as (
    select sum(invoiced) as invoiced, sum(collected) as collected from {{ ref('fct_revenue_monthly') }}
), source as (
    select (select sum(amount) from {{ ref('stg_invoices') }}) as invoiced,
           (select sum(amount) from {{ ref('stg_payments') }}) as collected
)
select * from mart, source
where abs(mart.invoiced - source.invoiced) > 0.01 or abs(mart.collected - source.collected) > 0.01
