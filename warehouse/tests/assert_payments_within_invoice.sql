-- No invoice should be paid more than its amount.
select i.invoice_id, i.amount, sum(p.amount) as paid
from {{ ref('stg_invoices') }} i
join {{ ref('stg_payments') }} p using (invoice_id)
group by i.invoice_id, i.amount
having sum(p.amount) > i.amount + 0.01
