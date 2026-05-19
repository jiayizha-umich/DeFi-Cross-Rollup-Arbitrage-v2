#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import math
from typing import Any


def cp_amm_out(reserve_in: float, reserve_out: float, amount_in: float, fee_fraction: float = 0.003) -> float:
    if reserve_in <= 0 or reserve_out <= 0 or amount_in <= 0:
        return 0.0
    amount_in_after_fee = amount_in * (1.0 - fee_fraction)
    k = reserve_in * reserve_out
    return max(reserve_out - (k / (reserve_in + amount_in_after_fee)), 0.0)


def swap_v2(amount_in: float, reserve_in: float, reserve_out: float) -> float:
    return cp_amm_out(reserve_in, reserve_out, amount_in)


def swap_v3_snapshot(
    amount_in: float,
    zero_for_one: bool,
    sqrt_price_x96: int,
    liquidity: int,
    fee_tier: str | int,
) -> float:
    if amount_in <= 0 or sqrt_price_x96 <= 0 or liquidity <= 0:
        return 0.0

    fee_perc = float(fee_tier) / 1_000_000.0
    amount_in_after_fee = amount_in * (1.0 - fee_perc)
    if amount_in_after_fee <= 0:
        return 0.0

    sqrt_price = sqrt_price_x96 / float(2**96)
    if sqrt_price <= 0:
        return 0.0

    liquidity_f = float(liquidity)
    if zero_for_one:
        denominator = liquidity_f + (amount_in_after_fee * sqrt_price)
        if denominator <= 0:
            return 0.0
        next_sqrt_price = (liquidity_f * sqrt_price) / denominator
        amount_out = liquidity_f * max(sqrt_price - next_sqrt_price, 0.0)
        return max(amount_out, 0.0)

    next_sqrt_price = sqrt_price + (amount_in_after_fee / liquidity_f)
    if next_sqrt_price <= 0:
        return 0.0
    amount_out = liquidity_f * max((1.0 / sqrt_price) - (1.0 / next_sqrt_price), 0.0)
    return max(amount_out, 0.0)


def execute_route(path: list[dict[str, Any]], amount_in: float) -> tuple[float, list[float]]:
    amount_out = amount_in
    amounts = [amount_in]
    for swap in path:
        if swap["version"] == "v2":
            amount_out = swap_v2(amount_out, float(swap["reserve_in"]), float(swap["reserve_out"]))
        elif swap["version"] == "v3":
            amount_out = swap_v3_snapshot(
                amount_out,
                bool(swap["zero_for_one"]),
                int(swap["current_price"]),
                int(swap["liquidity"]),
                swap["fee_tier"],
            )
        else:
            return 0.0, amounts

        if amount_out <= 0:
            return 0.0, amounts
        amounts.append(amount_out)
    return amount_out, amounts


def ternary_search(path: list[dict[str, Any]], starting_r: float, expansions: int = 6) -> tuple[float, float, list[float]]:
    if starting_r <= 0:
        return 0.0, 0.0, [0.0]

    best_input = 0.0
    best_profit = 0.0
    best_between = [0.0]

    search_r = starting_r
    for _ in range(expansions):
        left = 0.0
        right = search_r

        for _ in range(60):
            in0 = left + (right - left) / 3.0
            in1 = right - (right - left) / 3.0

            out0, between0 = execute_route(path, in0)
            out1, between1 = execute_route(path, in1)
            profit0 = out0 - in0
            profit1 = out1 - in1

            if profit0 < profit1:
                left = in0
                if profit1 > best_profit:
                    best_input, best_profit, best_between = in1, profit1, between1
            else:
                right = in1
                if profit0 > best_profit:
                    best_input, best_profit, best_between = in0, profit0, between0

        # Expand range when optimum likely sits on the right boundary.
        if best_input >= (search_r * 0.9):
            search_r *= 10.0
            continue
        break

    return best_input, best_profit, best_between


def fast_v2_optimum(path: list[dict[str, Any]]) -> tuple[float, float, list[float]] | None:
    if len(path) < 2 or len(path) > 5:
        return None
    if any(route["version"] != "v2" for route in path):
        return None

    product_in = 1.0
    product_out = 1.0
    weight = 1.0
    for route in path:
        reserve_in = float(route["reserve_in"])
        reserve_out = float(route["reserve_out"])
        if reserve_in <= 0 or reserve_out <= 0:
            return None
        product_in *= reserve_in
        product_out *= reserve_out
        weight *= 0.997

    if weight <= 0 or product_in <= 0 or product_out <= 0:
        return None

    implied = (weight**len(path)) * (product_out / product_in)
    if implied <= 1.0:
        return 0.0, 0.0, [0.0]

    # Closed-form style approximation for CPMM cycles.
    a = 1.0
    for _route in path:
        a *= 0.997
    d_in = max((math.sqrt((a * product_in * product_out)) - product_in) / max(a, 1e-12), 0.0)
    if not math.isfinite(d_in) or d_in <= 0:
        return 0.0, 0.0, [0.0]

    out_amount, between = execute_route(path, d_in)
    profit = max(out_amount - d_in, 0.0)
    return d_in, profit, between
