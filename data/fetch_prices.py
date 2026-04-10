#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import (
    CHAINS,
    DATA_DIR,
    DAY_END_EXCLUSIVE_TEXT,
    DAY_START_TEXT,
    execute_dune_sql,
    normalize_address,
    parse_iso_timestamp,
    read_json,
    render_sql_template,
    tuple_literal,
    write_json,
)


def main() -> None:
    reserve_token_addresses = read_json(DATA_DIR / "reserve_token_addresses.json", default={})
    if not reserve_token_addresses:
        raise RuntimeError("Run fetch_pool_universe.py first.")

    addresses = []
    for symbol in reserve_token_addresses:
        for chain in reserve_token_addresses[symbol]:
            addresses.append(normalize_address(reserve_token_addresses[symbol][chain]))

    sql = render_sql_template(
        DATA_DIR / "reserve_prices.sql",
        {
            "chains": tuple_literal(CHAINS),
            "addresses": tuple_literal(addresses),
            "day_start": DAY_START_TEXT,
            "day_end": DAY_END_EXCLUSIVE_TEXT,
        },
    )
    rows = execute_dune_sql(sql)

    prices: dict[str, dict[str, list[dict]]] = {}
    for row in rows:
        chain = str(row["chain"]).lower()
        address = normalize_address(str(row["address"]))
        prices.setdefault(chain, {})
        prices[chain].setdefault(address, [])
        timestamp = str(row["timestamp"])
        normalized_timestamp = datetime.fromtimestamp(parse_iso_timestamp(timestamp), tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S"
        )
        prices[chain][address].append(
            {
                "timestamp": normalized_timestamp,
                "price": float(row["price"]),
                "symbol": row.get("symbol"),
            }
        )

    for chain in prices:
        for address in prices[chain]:
            prices[chain][address] = sorted(prices[chain][address], key=lambda item: item["timestamp"])

    write_json(DATA_DIR / "prices.json", prices)
    print(f"Saved hourly reserve prices for {sum(len(prices[chain]) for chain in prices)} chain/address pairs.")


if __name__ == "__main__":
    main()
