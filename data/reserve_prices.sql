select
    blockchain as chain,
    lower(cast(contract_address as varchar)) as address,
    symbol,
    timestamp,
    price
from prices.hour
where
    blockchain in {{chains}} and
    timestamp >= cast('{{day_start}}' as timestamp) and
    timestamp < cast('{{day_end}}' as timestamp) and
    lower(cast(contract_address as varchar)) in {{addresses}}
order by chain, address, timestamp;
