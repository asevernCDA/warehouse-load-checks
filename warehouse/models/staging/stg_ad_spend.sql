select spend_date, channel, campaign, spend, clicks, platform_leads
from {{ source('raw', 'ads_ad_spend') }}
