with raw as (
    select
        blockchain as chain,
        lower(cast(project_contract_address as varchar)) as pool_address,
        case
            when regexp_like(lower(coalesce(cast("version" as varchar), '')), '3') then 'v3'
            else 'v2'
        end as version,
        case
            when token_bought_address < token_sold_address then token_bought_symbol
            else token_sold_symbol
        end as token0_symbol,
        case
            when token_bought_address < token_sold_address then token_sold_symbol
            else token_bought_symbol
        end as token1_symbol,
        case
            when token_bought_address < token_sold_address then lower(cast(token_bought_address as varchar))
            else lower(cast(token_sold_address as varchar))
        end as token0_address,
        case
            when token_bought_address < token_sold_address then lower(cast(token_sold_address as varchar))
            else lower(cast(token_bought_address as varchar))
        end as token1_address,
        cast(
            replace(
                split_part(
                    format(
                        '%e',
                        max(
                            case
                                when token_bought_address < token_sold_address then token_bought_amount_raw / nullif(token_bought_amount, 0)
                                else token_sold_amount_raw / nullif(token_sold_amount, 0)
                            end
                        )
                    ),
                    'e',
                    2
                ),
                '+',
                ''
            ) as integer
        ) as token0_decimals,
        cast(
            replace(
                split_part(
                    format(
                        '%e',
                        max(
                            case
                                when token_bought_address < token_sold_address then token_sold_amount_raw / nullif(token_sold_amount, 0)
                                else token_bought_amount_raw / nullif(token_bought_amount, 0)
                            end
                        )
                    ),
                    'e',
                    2
                ),
                '+',
                ''
            ) as integer
        ) as token1_decimals,
        sum(amount_usd) as volume_usd
    from dex.trades
    where
        block_time >= cast('{{lookback_start}}' as timestamp) and
        block_time < cast('{{lookback_end}}' as timestamp) and
        blockchain in {{chains}} and
        project = 'uniswap' and
        (
            upper(coalesce(token_bought_symbol, '')) in {{reserve_symbols}} or
            upper(coalesce(token_sold_symbol, '')) in {{reserve_symbols}}
        )
    group by 1, 2, 3, 4, 5, 6, 7
)
select *
from raw
where volume_usd >= {{min_volume_usd}}
order by volume_usd desc;
