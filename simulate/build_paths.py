#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import DATA_DIR, MAX_PATH_LENGTH, SIMULATE_DIR, read_json, write_json


class PathBuilder:
    def __init__(self, reserve_tokens: dict[str, dict[str, str]]):
        self.reserve_tokens_by_chain: dict[str, dict[str, str]] = {}
        self.chain_to_chain_mapping: dict[str, dict[str, str]] = {}
        self.chains: list[str] = []

        for symbol, per_chain in reserve_tokens.items():
            for chain, address in per_chain.items():
                self.reserve_tokens_by_chain.setdefault(chain, {})
                self.reserve_tokens_by_chain[chain][symbol] = address.lower()
                if chain not in self.chains:
                    self.chains.append(chain)

        for chain_a in self.reserve_tokens_by_chain:
            for symbol, address_a in self.reserve_tokens_by_chain[chain_a].items():
                for chain_b in self.reserve_tokens_by_chain:
                    if chain_a == chain_b:
                        continue
                    if symbol in self.reserve_tokens_by_chain[chain_b]:
                        key = chain_a + "->" + chain_b
                        self.chain_to_chain_mapping.setdefault(key, {})
                        self.chain_to_chain_mapping[key][address_a] = self.reserve_tokens_by_chain[chain_b][symbol]

    def single_chain_paths(self, pools: list[dict], max_path_len: int = MAX_PATH_LENGTH) -> list[list[dict]]:
        reserve_paths_per_chain = {}
        for chain in self.chains:
            reserve_paths_per_chain[chain] = self._reserve_paths(
                [pool for pool in pools if pool["chain"] == chain], max_path_len, chain, cross_chain=False
            )

        candidates: list[list[dict]] = []
        for reserve_paths in reserve_paths_per_chain.values():
            for paths in reserve_paths.values():
                for path in paths:
                    if path[0]["token_in_address"].lower() == path[-1]["token_out_address"].lower():
                        candidates.append(path)
        return candidates

    def cross_chain_paths(self, pools: list[dict], max_path_len: int = MAX_PATH_LENGTH) -> list[list[dict]]:
        reserve_paths_per_chain = {}
        for chain in self.chains:
            reserve_paths_per_chain[chain] = self._reserve_paths(
                [pool for pool in pools if pool["chain"] == chain], max_path_len - 1, chain, cross_chain=True
            )

        candidates: list[list[dict]] = []
        for chain_a in self.chains:
            for start_address in self.reserve_tokens_by_chain[chain_a].values():
                for path_a in reserve_paths_per_chain[chain_a].get(start_address.lower(), []):
                    end_a = path_a[-1]["token_out_address"].lower()
                    for chain_b in self.chains:
                        if chain_a == chain_b:
                            continue
                        forward_key = chain_a + "->" + chain_b
                        backward_key = chain_b + "->" + chain_a
                        if end_a not in self.chain_to_chain_mapping.get(forward_key, {}):
                            continue
                        mapped_start_b = self.chain_to_chain_mapping[forward_key][end_a]
                        for path_b in reserve_paths_per_chain[chain_b].get(mapped_start_b, []):
                            end_b = path_b[-1]["token_out_address"].lower()
                            if end_b not in self.chain_to_chain_mapping.get(backward_key, {}):
                                continue
                            if self.chain_to_chain_mapping[backward_key][end_b] == start_address.lower():
                                if len(path_a) + len(path_b) <= max_path_len:
                                    candidates.append(path_b + path_a)
        return candidates

    def _reserve_paths(self, pools: list[dict], max_path_len: int, chain: str, cross_chain: bool) -> dict[str, list[list[dict]]]:
        reserve_addresses = {address.lower() for address in self.reserve_tokens_by_chain[chain].values()}
        adjacency: dict[str, list[dict]] = {}

        for pool in pools:
            token0 = pool["token0"]["address"].lower()
            token1 = pool["token1"]["address"].lower()
            adjacency.setdefault(token0, []).append({"end": token1, "pool": pool})
            adjacency.setdefault(token1, []).append({"end": token0, "pool": pool})

        reserve_paths = {address: [] for address in reserve_addresses}

        def dfs(current_token: str, start_token: str, path_pools: list[dict], used_pools: set[str], depth: int) -> None:
            if depth > max_path_len:
                return
            if depth > 0 and current_token in reserve_addresses:
                reserve_paths[start_token].append(self._format_path(path_pools, start_token, chain))
            for edge in adjacency.get(current_token, []):
                pool_address = edge["pool"]["address"].lower()
                if pool_address in used_pools:
                    continue
                if cross_chain and path_pools and edge["end"] == start_token:
                    continue
                dfs(
                    edge["end"],
                    start_token,
                    path_pools + [edge["pool"]],
                    used_pools | {pool_address},
                    depth + 1,
                )

        for reserve_address in reserve_addresses:
            dfs(reserve_address, reserve_address, [], set(), 0)

        return reserve_paths

    def _format_path(self, pools: list[dict], start_token: str, chain: str) -> list[dict]:
        formatted: list[dict] = []
        current = start_token
        for pool in pools:
            token0 = pool["token0"]["address"].lower()
            token1 = pool["token1"]["address"].lower()
            route = {
                "chain": chain,
                "address": pool["address"].lower(),
                "protocol": pool["protocol"],
                "version": pool["version"],
            }
            if current == token0:
                route.update(
                    {
                        "token_in_symbol": pool["token0"]["symbol"],
                        "token_out_symbol": pool["token1"]["symbol"],
                        "token_in_address": token0,
                        "token_out_address": token1,
                        "token_in_decimals": int(pool["token0"]["decimals"]),
                        "token_out_decimals": int(pool["token1"]["decimals"]),
                        "zero_for_one": True,
                    }
                )
                current = token1
            else:
                route.update(
                    {
                        "token_in_symbol": pool["token1"]["symbol"],
                        "token_out_symbol": pool["token0"]["symbol"],
                        "token_in_address": token1,
                        "token_out_address": token0,
                        "token_in_decimals": int(pool["token1"]["decimals"]),
                        "token_out_decimals": int(pool["token0"]["decimals"]),
                        "zero_for_one": False,
                    }
                )
                current = token0
            formatted.append(route)
        return formatted


def main() -> None:
    pools = read_json(DATA_DIR / "pools.json", default=[])
    reserve_tokens = read_json(DATA_DIR / "reserve_token_addresses.json", default={})
    if not pools or not reserve_tokens:
        raise RuntimeError("Run fetch_pool_universe.py first.")

    builder = PathBuilder(reserve_tokens)
    single_chain_paths = builder.single_chain_paths(pools)
    cross_chain_paths = builder.cross_chain_paths(pools)

    write_json(SIMULATE_DIR / "single_chain_paths.json", single_chain_paths)
    write_json(SIMULATE_DIR / "cross_chain_paths.json", cross_chain_paths)

    print(f"Saved {len(single_chain_paths)} single-chain paths.")
    print(f"Saved {len(cross_chain_paths)} cross-chain paths.")


if __name__ == "__main__":
    main()
