select payment_id, invoice_id, payment_date, amount, method
from {{ source('raw', 'accounting_payments') }}
