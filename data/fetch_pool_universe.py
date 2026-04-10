#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import (
    CHAINS,
    DATA_DIR,
    LOOKBACK_START_TEXT,
    MIN_POOL_VOLUME_USD,
    RESERVE_SYMBOLS,
    TARGET_DATE,
    normalize_address,
    read_json,
    render_sql_template,
    tuple_literal,
    execute_dune_sql,
    write_json,
)


def normalize_pool_row(row: dict) -> dict:
    return {
        "protocol": "uniswap",
        "version": "v3" if "3" in str(row["version"]).lower() else "v2",
        "chain": str(row["chain"]).lower(),
        "address": normalize_address(str(row["pool_address"])),
        "volume_usd": float(row.get("volume_usd", 0) or 0),
        "token0": {
            "address": normalize_address(str(row["token0_address"])),
            "symbol": str(row["token0_symbol"]).upper(),
            "decimals": int(row["token0_decimals"]),
        },
        "token1": {
            "address": normalize_address(str(row["token1_address"])),
            "symbol": str(row["token1_symbol"]).upper(),
            "decimals": int(row["token1_decimals"]),
        },
    }


def main() -> None:
    reserve_symbols = read_json(DATA_DIR / "reserve_symbols.json", default=RESERVE_SYMBOLS)
    sql = render_sql_template(
        DATA_DIR / "pool_universe.sql",
        {
            "lookback_start": LOOKBACK_START_TEXT,
            "lookback_end": f"{TARGET_DATE} 23:59:59",
            "chains": tuple_literal(CHAINS),
            "reserve_symbols": tuple_literal([symbol.upper() for symbol in reserve_symbols]),
            "min_volume_usd": MIN_POOL_VOLUME_USD,
        },
    )
    rows = execute_dune_sql(sql)

    best_by_pool: dict[tuple[str, str], dict] = {}
    reserve_candidates: dict[str, dict[str, float]] = {}

    for row in rows:
        pool = normalize_pool_row(row)
        key = (pool["chain"], pool["address"])
        current = best_by_pool.get(key)
        if current is None or pool["volume_usd"] > current["volume_usd"]:
            best_by_pool[key] = pool

        for token_key in ("token0", "token1"):
            token = pool[token_key]
            if token["symbol"] in reserve_symbols:
                reserve_candidates.setdefault(token["symbol"], {})
                reserve_candidates[token["symbol"]].setdefault(pool["chain"] + ":" + token["address"], 0.0)
                reserve_candidates[token["symbol"]][pool["chain"] + ":" + token["address"]] += pool["volume_usd"]

    pools = sorted(best_by_pool.values(), key=lambda item: (-item["volume_usd"], item["chain"], item["address"]))

    reserve_token_addresses: dict[str, dict[str, str]] = {}
    for symbol, candidates in reserve_candidates.items():
        reserve_token_addresses[symbol] = {}
        best_per_chain: dict[str, tuple[str, float]] = {}
        for key, score in candidates.items():
            chain, address = key.split(":")
            current = best_per_chain.get(chain)
            if current is None or score > current[1]:
                best_per_chain[chain] = (address, score)
        for chain, (address, _) in best_per_chain.items():
            reserve_token_addresses[symbol][chain] = address

    write_json(DATA_DIR / "pools_raw.json", rows)
    write_json(DATA_DIR / "pools.json", pools)
    write_json(DATA_DIR / "reserve_token_addresses.json", reserve_token_addresses)

    print(f"Saved {len(pools)} normalized pools.")
    for symbol in sorted(reserve_token_addresses):
        print(symbol, reserve_token_addresses[symbol])


if __name__ == "__main__":
    main()
