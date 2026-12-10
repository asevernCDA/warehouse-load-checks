-- One row per month and channel in the channel mart.
select month, channel, count(*) as n
from {{ ref('fct_channel_monthly') }}
group by month, channel
having count(*) > 1
