#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
try:
    from tqdm.auto import tqdm
except ImportError:  # pragma: no cover - fallback for minimal environments
    tqdm = None

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import (
    CHAINS,
    DATA_DIR,
    DETECTION_DIR,
    UNISWAP_V2_SWAP_TOPIC,
    UNISWAP_V3_SWAP_TOPIC,
    decode_maybe_hex,
    default_price_for_token,
    fetch_logs_by_topic,
    get_web3,
    load_prices,
    lookup_price,
    normalize_address,
    read_json,
    route_summary,
    stablecoin_addresses,
    to_signed_256,
    write_json,
)


def progress(iterable, **kwargs):
    return tqdm(iterable, **kwargs) if tqdm is not None else iterable


def parse_v2_swap(log: dict, pool: dict) -> dict | None:
    data = log["data"].replace("0x", "")
    amount0_in = int(data[0:64], 16)
    amount1_in = int(data[64:128], 16)
    amount0_out = int(data[128:192], 16)
    amount1_out = int(data[192:256], 16)

    if amount0_in == 0 and amount1_out == 0:
        return {
            "chain": pool["chain"],
            "pool": pool["address"],
            "version": "v2",
            "log_index": log["logIndex"],
            "block_number": log["blockNumber"],
            "tx_hash": log["transactionHash"],
            "in_token": pool["token1"]["address"].lower(),
            "out_token": pool["token0"]["address"].lower(),
            "in_symbol": pool["token1"]["symbol"],
            "out_symbol": pool["token0"]["symbol"],
            "in_decimals": int(pool["token1"]["decimals"]),
            "out_decimals": int(pool["token0"]["decimals"]),
            "in_amount": amount1_in,
            "out_amount": amount0_out,
        }
    if amount1_in == 0 and amount0_out == 0:
        return {
            "chain": pool["chain"],
            "pool": pool["address"],
            "version": "v2",
            "log_index": log["logIndex"],
            "block_number": log["blockNumber"],
            "tx_hash": log["transactionHash"],
            "in_token": pool["token0"]["address"].lower(),
            "out_token": pool["token1"]["address"].lower(),
            "in_symbol": pool["token0"]["symbol"],
            "out_symbol": pool["token1"]["symbol"],
            "in_decimals": int(pool["token0"]["decimals"]),
            "out_decimals": int(pool["token1"]["decimals"]),
            "in_amount": amount0_in,
            "out_amount": amount1_out,
        }
    return None


def parse_v3_swap(log: dict, pool: dict) -> dict:
    data = log["data"].replace("0x", "")
    amount0 = to_signed_256(int(data[0:64], 16))
    amount1 = to_signed_256(int(data[64:128], 16))

    if amount0 < 0:
        return {
            "chain": pool["chain"],
            "pool": pool["address"],
            "version": "v3",
            "log_index": log["logIndex"],
            "block_number": log["blockNumber"],
            "tx_hash": log["transactionHash"],
            "in_token": pool["token1"]["address"].lower(),
            "out_token": pool["token0"]["address"].lower(),
            "in_symbol": pool["token1"]["symbol"],
            "out_symbol": pool["token0"]["symbol"],
            "in_decimals": int(pool["token1"]["decimals"]),
            "out_decimals": int(pool["token0"]["decimals"]),
            "in_amount": amount1,
            "out_amount": abs(amount0),
        }
    return {
        "chain": pool["chain"],
        "pool": pool["address"],
        "version": "v3",
        "log_index": log["logIndex"],
        "block_number": log["blockNumber"],
        "tx_hash": log["transactionHash"],
        "in_token": pool["token0"]["address"].lower(),
        "out_token": pool["token1"]["address"].lower(),
        "in_symbol": pool["token0"]["symbol"],
        "out_symbol": pool["token1"]["symbol"],
        "in_decimals": int(pool["token0"]["decimals"]),
        "out_decimals": int(pool["token1"]["decimals"]),
        "in_amount": amount0,
        "out_amount": abs(amount1),
    }


def detect_candidates(
    swaps: list[dict], reserve_addresses: set[str], max_cycle_len: int = 6
) -> list[list[dict]]:
    candidates: list[list[dict]] = []
    seen = set()

    for start_index in range(len(swaps) - 1):
        start = swaps[start_index]
        if start["in_token"] not in reserve_addresses:
            continue

        sequence = [start]
        for next_index in range(start_index + 1, len(swaps)):
            current = swaps[next_index]
            previous = sequence[-1]
            if previous["out_token"] != current["in_token"]:
                break
            if previous["pool"] == current["pool"]:
                break

            # Hard cap cycle expansion to reduce per-transaction search time.
            if len(sequence) >= max_cycle_len:
                break
            sequence.append(current)
            if current["out_token"] == start["in_token"] and current["out_amount"] > start["in_amount"]:
                signature = tuple(item["log_index"] for item in sequence)
                if signature not in seen:
                    seen.add(signature)
                    candidates.append(sequence.copy())
                break

    return candidates


def gas_cost_native(chain: str, receipt: dict) -> float:
    gas_used = decode_maybe_hex(receipt["gasUsed"])
    gas_price = decode_maybe_hex(receipt.get("effectiveGasPrice") or receipt.get("gasPrice"))
    base_cost = gas_used * gas_price / 1e18

    if chain in {"base", "optimism"}:
        if receipt.get("l1Fee") is not None:
            base_cost += decode_maybe_hex(receipt["l1Fee"]) / 1e18
        elif receipt.get("l1GasUsed") is not None and receipt.get("l1GasPrice") is not None:
            base_cost += (
                decode_maybe_hex(receipt["l1GasUsed"]) * decode_maybe_hex(receipt["l1GasPrice"]) / 1e18
            )

    return base_cost


def main() -> None:
    pools = read_json(DATA_DIR / "pools.json", default=[])
    blocks = read_json(DATA_DIR / "blocks.json", default={})
    prices = load_prices()
    reserve_token_addresses = read_json(DATA_DIR / "reserve_token_addresses.json", default={})
    if not pools:
        raise RuntimeError("Run fetch_pool_universe.py first.")

    reserve_addresses = {
        normalize_address(address)
        for per_chain in reserve_token_addresses.values()
        for address in per_chain.values()
    }
    stable_addresses = stablecoin_addresses()

    pools_by_chain: dict[str, dict[str, dict]] = {chain: {} for chain in CHAINS}
    for pool in pools:
        pools_by_chain[pool["chain"]][pool["address"]] = pool

    findings = []

    for chain in progress(CHAINS, desc="Chains"):
        w3 = get_web3(chain)
        if not w3.is_connected():
            raise RuntimeError(f"Could not connect to {chain} RPC.")

        day_start_block = blocks.get(chain, {}).get("day_start_block")
        day_end_block = blocks.get(chain, {}).get("day_end_block")
        if day_start_block is None or day_end_block is None:
            raise RuntimeError("Run fetch_snapshot_states.py first so day blocks are resolved.")

        addresses = list(pools_by_chain[chain].keys())
        logs = fetch_logs_by_topic(
            w3,
            addresses,
            UNISWAP_V2_SWAP_TOPIC,
            day_start_block,
            day_end_block,
            progress_desc=f"{chain} v2 chunks",
        )
        logs += fetch_logs_by_topic(
            w3,
            addresses,
            UNISWAP_V3_SWAP_TOPIC,
            day_start_block,
            day_end_block,
            progress_desc=f"{chain} v3 chunks",
        )

        swaps_by_tx: dict[str, list[dict]] = defaultdict(list)
        block_cache: dict[int, dict] = {}
        receipt_cache: dict[str, dict] = {}

        for log in progress(logs, desc=f"{chain} parse logs", leave=False):
            pool = pools_by_chain[chain].get(log["address"])
            if pool is None:
                continue

            topic0 = log["topics"][0]
            if isinstance(topic0, bytes):
                topic0 = topic0.hex()
            topic0 = str(topic0).lower()

            parsed = None
            if topic0 == UNISWAP_V2_SWAP_TOPIC:
                parsed = parse_v2_swap(log, pool)
            elif topic0 == UNISWAP_V3_SWAP_TOPIC:
                parsed = parse_v3_swap(log, pool)
            if parsed is not None:
                swaps_by_tx[parsed["tx_hash"]].append(parsed)

        for tx_hash, swaps in progress(swaps_by_tx.items(), desc=f"{chain} analyze tx", leave=False):
            swaps = sorted(swaps, key=lambda item: item["log_index"])
            candidates = detect_candidates(swaps, reserve_addresses, max_cycle_len=6)

            for candidate in candidates:
                start = candidate[0]
                end = candidate[-1]

                if start["in_token"] != end["out_token"]:
                    continue

                if tx_hash not in receipt_cache:
                    receipt_cache[tx_hash] = w3.eth.get_transaction_receipt(tx_hash)
                receipt = dict(receipt_cache[tx_hash])

                block_number = start["block_number"]
                if block_number not in block_cache:
                    block_cache[block_number] = w3.eth.get_block(block_number)
                block = block_cache[block_number]
                block_timestamp = int(block["timestamp"])

                token_price = lookup_price(prices, chain, start["in_token"], block_timestamp)
                if token_price is None:
                    token_price = default_price_for_token(start["in_symbol"], start["in_token"])
                if token_price is None:
                    continue

                native_price = None
                if "WETH" in reserve_token_addresses and chain in reserve_token_addresses["WETH"]:
                    native_price = lookup_price(
                        prices,
                        chain,
                        reserve_token_addresses["WETH"][chain],
                        block_timestamp,
                    )
                if native_price is None and reserve_token_addresses.get("WETH", {}).get(chain, "").lower() in stable_addresses:
                    native_price = 1.0
                if native_price is None:
                    continue

                gross_profit_raw = end["out_amount"] - start["in_amount"]
                gross_profit_token = gross_profit_raw / (10 ** start["in_decimals"])
                gross_profit_usd = gross_profit_token * token_price
                gas_native = gas_cost_native(chain, receipt)
                gas_usd = gas_native * native_price

                findings.append(
                    {
                        "chain": chain,
                        "tx_hash": tx_hash,
                        "block_number": block_number,
                        "block_timestamp": block_timestamp,
                        "swap_count": len(candidate),
                        "start_token_symbol": start["in_symbol"],
                        "start_token_address": start["in_token"],
                        "input_amount_raw": str(start["in_amount"]),
                        "output_amount_raw": str(end["out_amount"]),
                        "gross_profit_raw": str(gross_profit_raw),
                        "gross_profit_usd": gross_profit_usd,
                        "gas_native": gas_native,
                        "gas_usd": gas_usd,
                        "net_profit_usd": gross_profit_usd - gas_usd,
                        "summary": route_summary(
                            [
                                {
                                    "chain": item["chain"],
                                    "token_in_symbol": item["in_symbol"],
                                    "token_out_symbol": item["out_symbol"],
                                    "version": item["version"],
                                }
                                for item in candidate
                            ]
                        ),
                        "path": candidate,
                    }
                )

        print(chain, f"logs={len(logs)} findings={len([item for item in findings if item['chain'] == chain])}")

    findings = sorted(findings, key=lambda item: item["net_profit_usd"], reverse=True)
    write_json(DETECTION_DIR / "detected_simple_cycles.json", findings)
    print(f"Saved {len(findings)} simple cycle findings.")


if __name__ == "__main__":
    main()
