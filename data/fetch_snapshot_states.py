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
    DAY_END_TS,
    DAY_START_TS,
    SNAPSHOT_TS,
    V2_PAIR_ABI,
    V3_POOL_ABI,
    find_block_by_timestamp,
    get_web3,
    read_json,
    write_json,
)


def main() -> None:
    pools = read_json(DATA_DIR / "pools.json", default=[])
    if not pools:
        raise RuntimeError("Run fetch_pool_universe.py first.")

    pools_by_chain: dict[str, list[dict]] = {chain: [] for chain in CHAINS}
    for pool in pools:
        pools_by_chain[pool["chain"]].append(pool)

    blocks: dict[str, dict[str, int]] = {}
    snapshot_states: dict[str, dict[str, dict]] = {}

    for chain in CHAINS:
        w3 = get_web3(chain)
        if not w3.is_connected():
            raise RuntimeError(f"Could not connect to {chain} RPC: {w3.provider.endpoint_uri}")

        day_start_block = find_block_by_timestamp(w3, DAY_START_TS, "after")
        day_end_block = find_block_by_timestamp(w3, DAY_END_TS, "before")
        snapshot_block = find_block_by_timestamp(w3, SNAPSHOT_TS, "before")
        blocks[chain] = {
            "day_start_block": day_start_block,
            "day_end_block": day_end_block,
            "snapshot_block": snapshot_block,
        }
        snapshot_states[chain] = {}

        for pool in pools_by_chain[chain]:
            pool_address = pool["address"]
            try:
                if pool["version"] == "v2":
                    contract = w3.eth.contract(address=w3.to_checksum_address(pool_address), abi=V2_PAIR_ABI)
                    reserve0, reserve1, _ = contract.functions.getReserves().call(block_identifier=snapshot_block)
                    snapshot_states[chain][pool_address] = {
                        "version": "v2",
                        "reserve0": str(reserve0),
                        "reserve1": str(reserve1),
                    }
                else:
                    contract = w3.eth.contract(address=w3.to_checksum_address(pool_address), abi=V3_POOL_ABI)
                    sqrt_price_x96, tick, _, _, _, _, _ = contract.functions.slot0().call(block_identifier=snapshot_block)
                    liquidity = contract.functions.liquidity().call(block_identifier=snapshot_block)
                    fee = contract.functions.fee().call(block_identifier=snapshot_block)
                    snapshot_states[chain][pool_address] = {
                        "version": "v3",
                        "sqrt_price_x96": str(sqrt_price_x96),
                        "tick": str(tick),
                        "liquidity": str(liquidity),
                        "fee_tier": str(fee),
                    }
            except Exception as exc:
                snapshot_states[chain][pool_address] = {
                    "version": pool["version"],
                    "error": str(exc),
                }

        print(chain, blocks[chain], f"saved {len(snapshot_states[chain])} snapshot states")

    write_json(DATA_DIR / "blocks.json", blocks)
    write_json(DATA_DIR / "snapshot_states.json", snapshot_states)


if __name__ == "__main__":
    main()
