select invoice_id, job_id, customer_id, invoice_date, amount
from {{ source('raw', 'accounting_invoices') }}
