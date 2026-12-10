select call_id, started_at, customer_id, tracking_source, answered, duration_seconds
from {{ source('raw', 'calls_calls') }}
