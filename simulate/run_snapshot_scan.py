#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import (
    DATA_DIR,
    DAY_START_TS,
    MIN_MULTIPLIER,
    SIMULATE_DIR,
    SIMULATION_NOTIONAL_USD,
    default_price_for_token,
    load_prices,
    lookup_price,
    read_json,
    route_summary,
    write_json,
)


def route_multiplier(route: dict, states: dict) -> float | None:
    state = states.get(route["chain"], {}).get(route["address"])
    if state is None or "error" in state:
        return None

    decimal_factor = 10 ** (int(route["token_in_decimals"]) - int(route["token_out_decimals"]))

    if route["version"] == "v2":
        reserve0 = float(state["reserve0"])
        reserve1 = float(state["reserve1"])
        reserve_in = reserve0 if route["zero_for_one"] else reserve1
        reserve_out = reserve1 if route["zero_for_one"] else reserve0
        if reserve_in <= 0 or reserve_out <= 0:
            return None
        return (reserve_out / reserve_in) * decimal_factor * 0.997

    sqrt_price = float(state["sqrt_price_x96"]) / (2**96)
    raw_price = sqrt_price * sqrt_price
    fee_factor = 1.0 - (float(state["fee_tier"]) / 1_000_000.0)
    if raw_price <= 0:
        return None
    if route["zero_for_one"]:
        return raw_price * decimal_factor * fee_factor
    return (1.0 / raw_price) * decimal_factor * fee_factor


def estimate_profit(path: list[dict], states: dict, prices: dict) -> dict | None:
    multiplier = 1.0
    for route in path:
        route_mult = route_multiplier(route, states)
        if route_mult is None or route_mult <= 0:
            return None
        multiplier *= route_mult

    if multiplier < MIN_MULTIPLIER:
        return None

    start = path[0]
    start_price = lookup_price(prices, start["chain"], start["token_in_address"], DAY_START_TS)
    if start_price is None:
        start_price = default_price_for_token(start["token_in_symbol"], start["token_in_address"])
    if start_price is None or start_price <= 0:
        return None

    token_input = SIMULATION_NOTIONAL_USD / start_price
    token_output = token_input * multiplier
    estimated_profit_usd = (token_output - token_input) * start_price

    return {
        "path_length": len(path),
        "mode": "cross-chain" if len({route["chain"] for route in path}) > 1 else "single-chain",
        "start_chain": start["chain"],
        "start_token_symbol": start["token_in_symbol"],
        "start_token_address": start["token_in_address"],
        "multiplier": multiplier,
        "log_gain": math.log(multiplier),
        "notional_usd": SIMULATION_NOTIONAL_USD,
        "estimated_profit_usd": estimated_profit_usd,
        "summary": route_summary(path),
        "path": path,
    }


def main() -> None:
    prices = load_prices()
    states = read_json(DATA_DIR / "snapshot_states.json", default={})
    single_paths = read_json(SIMULATE_DIR / "single_chain_paths.json", default=[])
    cross_paths = read_json(SIMULATE_DIR / "cross_chain_paths.json", default=[])

    if not states or (not single_paths and not cross_paths):
        raise RuntimeError("Run fetch_snapshot_states.py and build_paths.py first.")

    single_opportunities = []
    for path in single_paths:
        result = estimate_profit(path, states, prices)
        if result is not None:
            single_opportunities.append(result)

    cross_opportunities = []
    for path in cross_paths:
        result = estimate_profit(path, states, prices)
        if result is not None:
            cross_opportunities.append(result)

    single_opportunities = sorted(single_opportunities, key=lambda item: item["estimated_profit_usd"], reverse=True)
    cross_opportunities = sorted(cross_opportunities, key=lambda item: item["estimated_profit_usd"], reverse=True)

    write_json(SIMULATE_DIR / "single_chain_snapshot_opportunities.json", single_opportunities)
    write_json(SIMULATE_DIR / "cross_chain_snapshot_opportunities.json", cross_opportunities)

    print(f"Single-chain opportunities: {len(single_opportunities)}")
    print(f"Cross-chain opportunities: {len(cross_opportunities)}")
    if single_opportunities:
        print("Top single-chain:", single_opportunities[0]["estimated_profit_usd"], single_opportunities[0]["summary"])
    if cross_opportunities:
        print("Top cross-chain:", cross_opportunities[0]["estimated_profit_usd"], cross_opportunities[0]["summary"])


if __name__ == "__main__":
    main()
