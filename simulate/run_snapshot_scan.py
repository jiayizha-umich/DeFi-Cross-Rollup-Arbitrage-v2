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
from simulate.amm_profit import fast_v2_optimum, ternary_search


def build_simulation_path(path: list[dict], states: dict) -> list[dict] | None:
    simulation_path: list[dict] = []
    for route in path:
        state = states.get(route["chain"], {}).get(route["address"])
        if state is None or "error" in state:
            return None

        if route["version"] == "v2":
            reserve0 = float(state["reserve0"])
            reserve1 = float(state["reserve1"])
            reserve_in = reserve0 if route["zero_for_one"] else reserve1
            reserve_out = reserve1 if route["zero_for_one"] else reserve0
            if reserve_in <= 0 or reserve_out <= 0:
                return None
            simulation_path.append(
                {
                    "version": "v2",
                    "reserve_in": reserve_in,
                    "reserve_out": reserve_out,
                    "zero_for_one": route["zero_for_one"],
                }
            )
            continue

        if route["version"] == "v3":
            liquidity = int(state["liquidity"])
            sqrt_price_x96 = int(state["sqrt_price_x96"])
            if liquidity <= 0 or sqrt_price_x96 <= 0:
                return None
            simulation_path.append(
                {
                    "version": "v3",
                    "zero_for_one": route["zero_for_one"],
                    "current_tick": int(state.get("tick", "0")),
                    "current_price": sqrt_price_x96,
                    "liquidity": liquidity,
                    "fee_tier": str(state["fee_tier"]),
                }
            )
            continue

        return None
    return simulation_path


def estimate_profit(path: list[dict], states: dict, prices: dict) -> dict | None:
    simulation_path = build_simulation_path(path, states)
    if simulation_path is None:
        return None

    start = path[0]
    start_decimals = int(start["token_in_decimals"])
    start_price = lookup_price(prices, start["chain"], start["token_in_address"], DAY_START_TS)
    if start_price is None:
        start_price = default_price_for_token(start["token_in_symbol"], start["token_in_address"])
    if start_price is None or start_price <= 0:
        return None

    # Seed optimizer from the same user-visible USD notional.
    initial_token_input = (SIMULATION_NOTIONAL_USD / start_price) * (10**start_decimals)
    if initial_token_input <= 0:
        return None

    fast_result = fast_v2_optimum(simulation_path)
    if fast_result is not None:
        optimal_input_raw, token_profit_raw, between = fast_result
    else:
        optimal_input_raw, token_profit_raw, between = 0.0, 0.0, [0.0]

    # If closed-form v2 sizing is unavailable or numerically unhelpful, fall back to search.
    if optimal_input_raw <= 0 or token_profit_raw <= 0:
        optimal_input_raw, token_profit_raw, between = ternary_search(simulation_path, initial_token_input)

    if optimal_input_raw <= 0 or token_profit_raw <= 0:
        return None

    token_input = optimal_input_raw / (10**start_decimals)
    token_profit = token_profit_raw / (10**start_decimals)
    token_output = token_input + token_profit
    if token_input <= 0 or token_output <= token_input:
        return None

    multiplier = token_output / token_input
    if multiplier < MIN_MULTIPLIER:
        return None
    estimated_profit_usd = token_profit * start_price

    return {
        "path_length": len(path),
        "mode": "cross-chain" if len({route["chain"] for route in path}) > 1 else "single-chain",
        "start_chain": start["chain"],
        "start_token_symbol": start["token_in_symbol"],
        "start_token_address": start["token_in_address"],
        "multiplier": multiplier,
        "log_gain": math.log(multiplier),
        "notional_usd": SIMULATION_NOTIONAL_USD,
        "optimal_input_token": token_input,
        "estimated_output_token": token_output,
        "estimated_profit_token": token_profit,
        "estimated_profit_usd": estimated_profit_usd,
        "summary": route_summary(path),
        "path": path,
        "between_hop_amounts_raw": between,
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
