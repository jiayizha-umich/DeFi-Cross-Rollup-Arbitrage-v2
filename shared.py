#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
try:
    from tqdm.auto import tqdm
except ImportError:  # pragma: no cover - fallback for minimal environments
    tqdm = None
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
SIMULATE_DIR = ROOT_DIR / "simulate"
DETECTION_DIR = ROOT_DIR / "detection"

load_dotenv(ROOT_DIR / ".env")

CHAINS = ["arbitrum", "base", "optimism"]
RESERVE_SYMBOLS = ["WETH", "USDC", "USDT", "WBTC", "DAI"]

TARGET_DATE = os.getenv("NEWDEFI_TARGET_DATE", "2025-12-01").strip()
SNAPSHOT_TIME = os.getenv("NEWDEFI_SNAPSHOT_TIME", f"{TARGET_DATE}T00:00:00Z").strip()
LOOKBACK_DAYS = int(os.getenv("NEWDEFI_LOOKBACK_DAYS", "365"))
MIN_POOL_VOLUME_USD = float(os.getenv("NEWDEFI_MIN_POOL_VOLUME_USD", "100000000"))
MAX_PATH_LENGTH = int(os.getenv("NEWDEFI_MAX_PATH_LENGTH", "4"))
SIMULATION_NOTIONAL_USD = float(os.getenv("NEWDEFI_SIMULATION_NOTIONAL_USD", "1000"))
MIN_MULTIPLIER = float(os.getenv("NEWDEFI_MIN_MULTIPLIER", "1.001"))

DUNE_API_KEY = os.getenv("DUNE_API_KEY", "").strip()

RPC_URLS = {
    "arbitrum": os.getenv("ARBITRUM_RPC_URL", "https://arb1.arbitrum.io/rpc").strip(),
    "base": os.getenv("BASE_RPC_URL", "https://mainnet.base.org").strip(),
    "optimism": os.getenv("OPTIMISM_RPC_URL", "https://mainnet.optimism.io").strip(),
}

UNISWAP_V2_SWAP_TOPIC = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
UNISWAP_V3_SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"

V2_PAIR_ABI = [
    {
        "inputs": [],
        "name": "getReserves",
        "outputs": [
            {"internalType": "uint112", "name": "_reserve0", "type": "uint112"},
            {"internalType": "uint112", "name": "_reserve1", "type": "uint112"},
            {"internalType": "uint32", "name": "_blockTimestampLast", "type": "uint32"},
        ],
        "stateMutability": "view",
        "type": "function",
    }
]

V3_POOL_ABI = [
    {
        "inputs": [],
        "name": "slot0",
        "outputs": [
            {"internalType": "uint160", "name": "sqrtPriceX96", "type": "uint160"},
            {"internalType": "int24", "name": "tick", "type": "int24"},
            {"internalType": "uint16", "name": "observationIndex", "type": "uint16"},
            {"internalType": "uint16", "name": "observationCardinality", "type": "uint16"},
            {"internalType": "uint16", "name": "observationCardinalityNext", "type": "uint16"},
            {"internalType": "uint8", "name": "feeProtocol", "type": "uint8"},
            {"internalType": "bool", "name": "unlocked", "type": "bool"},
        ],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "liquidity",
        "outputs": [{"internalType": "uint128", "name": "", "type": "uint128"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "fee",
        "outputs": [{"internalType": "uint24", "name": "", "type": "uint24"}],
        "stateMutability": "view",
        "type": "function",
    },
]


def parse_iso_timestamp(value: str) -> int:
    text = str(value).strip()

    # Handle plain ISO strings first.
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except ValueError:
        pass

    # Dune may return timestamps like `2025-12-01 00:00:00.000 UTC`
    # or even spaced variants such as `2025-12-01 00:00:00.000 U C`.
    collapsed = re.sub(r"\s+", " ", text).replace(" U C", " UTC").strip()
    match = re.search(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(\.\d+)?", collapsed)
    if match:
        rebuilt = f"{match.group(1)}T{match.group(2)}{match.group(3) or ''}+00:00"
        return int(datetime.fromisoformat(rebuilt).timestamp())

    raise ValueError(f"Invalid isoformat string: {value!r}")


DAY_START_TS = parse_iso_timestamp(f"{TARGET_DATE}T00:00:00Z")
DAY_END_TS = parse_iso_timestamp(f"{TARGET_DATE}T23:59:59Z")
SNAPSHOT_TS = parse_iso_timestamp(SNAPSHOT_TIME)
DAY_START_TEXT = datetime.fromtimestamp(DAY_START_TS, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
DAY_END_EXCLUSIVE_TEXT = (
    datetime.fromtimestamp(DAY_START_TS, tz=timezone.utc) + timedelta(days=1)
).strftime("%Y-%m-%d %H:%M:%S")
LOOKBACK_START_TEXT = (
    datetime.fromtimestamp(DAY_START_TS, tz=timezone.utc) - timedelta(days=LOOKBACK_DAYS)
).strftime("%Y-%m-%d %H:%M:%S")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with open(path, "r") as f:
        return json.load(f)


def write_json(path: Path, payload: Any) -> None:
    ensure_parent(path)
    with open(path, "w") as f:
        json.dump(payload, f, indent=2)


def normalize_address(value: str) -> str:
    return value.lower()


def tuple_literal(values: list[str]) -> str:
    unique_values = []
    seen = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            unique_values.append(value)
    return "(" + ",".join([f"'{value}'" for value in unique_values]) + ")"


def to_signed_256(value: int) -> int:
    if value >= 2**255:
        return value - 2**256
    return value


def decode_maybe_hex(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        if value.startswith("0x"):
            return int(value, 16)
        return int(float(value))
    return int(value)


def get_web3(chain: str) -> Web3:
    w3 = Web3(Web3.HTTPProvider(RPC_URLS[chain], request_kwargs={"timeout": 60}))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    return w3


def render_sql_template(template_path: Path, replacements: dict[str, Any]) -> str:
    sql = template_path.read_text()
    for key, value in replacements.items():
        sql = sql.replace("{{" + key + "}}", str(value))
    return sql


def execute_dune_sql(sql: str, api_key: str | None = None) -> list[dict[str, Any]]:
    api_key = (api_key or DUNE_API_KEY).strip()
    if not api_key:
        raise RuntimeError("Missing DUNE_API_KEY.")

    headers = {
        "X-Dune-API-Key": api_key,
        "Content-Type": "application/json",
    }
    execute_response = requests.post(
        "https://api.dune.com/api/v1/sql/execute",
        headers=headers,
        json={"sql": sql, "performance": "medium"},
        timeout=60,
    )
    execute_response.raise_for_status()
    execution_id = execute_response.json()["execution_id"]

    while True:
        status_response = requests.get(
            f"https://api.dune.com/api/v1/execution/{execution_id}/status",
            headers=headers,
            timeout=60,
        )
        status_response.raise_for_status()
        status_payload = status_response.json()
        if status_payload.get("is_execution_finished"):
            if status_payload.get("state") != "QUERY_STATE_COMPLETED":
                raise RuntimeError(f"Dune query failed: {status_payload}")
            break
        time.sleep(2)

    rows: list[dict[str, Any]] = []
    next_offset = 0
    while True:
        result_response = requests.get(
            f"https://api.dune.com/api/v1/execution/{execution_id}/results",
            headers=headers,
            params={"limit": 1000, "offset": next_offset},
            timeout=60,
        )
        result_response.raise_for_status()
        result_payload = result_response.json()
        rows.extend(result_payload.get("result", {}).get("rows", []))
        next_uri = result_payload.get("next_uri")
        next_offset = result_payload.get("next_offset")
        if not next_uri or next_offset is None:
            break

    return rows


def find_block_by_timestamp(w3: Web3, target_timestamp: int, mode: str) -> int:
    latest_block = w3.eth.block_number
    low = 1
    high = latest_block
    best = latest_block if mode == "after" else 1

    while low <= high:
        middle = (low + high) // 2
        block = w3.eth.get_block(middle)
        block_timestamp = int(block["timestamp"])

        if block_timestamp == target_timestamp:
            return middle

        if block_timestamp < target_timestamp:
            if mode == "before":
                best = middle
            low = middle + 1
        else:
            if mode == "after":
                best = middle
            high = middle - 1

    return best


def _normalize_log(log: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(log)
    normalized["address"] = normalized["address"].lower()
    normalized["blockNumber"] = decode_maybe_hex(normalized["blockNumber"])
    normalized["transactionIndex"] = decode_maybe_hex(normalized["transactionIndex"])
    normalized["logIndex"] = decode_maybe_hex(normalized["logIndex"])
    if isinstance(normalized.get("data"), bytes):
        normalized["data"] = normalized["data"].hex()
    if isinstance(normalized.get("transactionHash"), bytes):
        normalized["transactionHash"] = normalized["transactionHash"].hex()
    return normalized


def _fetch_logs_recursive(
    w3: Web3,
    addresses: list[str],
    topic0: str,
    from_block: int,
    to_block: int,
) -> list[dict[str, Any]]:
    params = {
        "fromBlock": hex(from_block),
        "toBlock": hex(to_block),
        "address": addresses,
        "topics": [[topic0]],
    }
    try:
        response = w3.provider.make_request("eth_getLogs", [params])
        if "result" in response:
            return [_normalize_log(log) for log in response["result"]]
        raise RuntimeError(str(response.get("error", response)))
    except Exception as exc:
        if len(addresses) > 1:
            middle = len(addresses) // 2
            return _fetch_logs_recursive(w3, addresses[:middle], topic0, from_block, to_block) + _fetch_logs_recursive(
                w3, addresses[middle:], topic0, from_block, to_block
            )

        if from_block < to_block:
            middle = (from_block + to_block) // 2
            return _fetch_logs_recursive(w3, addresses, topic0, from_block, middle) + _fetch_logs_recursive(
                w3, addresses, topic0, middle + 1, to_block
            )

        raise RuntimeError(
            f"eth_getLogs failed for address chunk {addresses} at block {from_block}: {exc}"
        ) from exc


def fetch_logs_by_topic(
    w3: Web3,
    addresses: list[str],
    topic0: str,
    from_block: int,
    to_block: int,
    address_chunk_size: int = 50,
    progress_desc: str | None = None,
) -> list[dict[str, Any]]:
    all_logs: list[dict[str, Any]] = []
    chunks = range(0, len(addresses), address_chunk_size)
    if tqdm is not None:
        chunks = tqdm(chunks, desc=progress_desc or "RPC log chunks", leave=False)
    for index in chunks:
        address_chunk = addresses[index : index + address_chunk_size]
        all_logs.extend(_fetch_logs_recursive(w3, address_chunk, topic0, from_block, to_block))
    return all_logs


def load_prices() -> dict[str, dict[str, list[dict[str, Any]]]]:
    return read_json(DATA_DIR / "prices.json", default={})


def lookup_price(prices: dict[str, Any], chain: str, address: str, timestamp: int) -> float | None:
    points = prices.get(chain, {}).get(address.lower(), [])
    if not points:
        return None

    selected = None
    for point in points:
        point_timestamp = parse_iso_timestamp(point["timestamp"])
        if point_timestamp <= timestamp:
            selected = point
        else:
            break

    return None if selected is None else float(selected["price"])


def load_reserve_token_addresses() -> dict[str, dict[str, str]]:
    return read_json(DATA_DIR / "reserve_token_addresses.json", default={})


def stablecoin_addresses() -> set[str]:
    mapping = load_reserve_token_addresses()
    addresses: set[str] = set()
    for symbol in ("USDC", "USDT", "DAI"):
        for address in mapping.get(symbol, {}).values():
            addresses.add(address.lower())
    return addresses


def default_price_for_token(symbol: str, address: str) -> float | None:
    if symbol.upper() in {"USDC", "USDT", "DAI"}:
        return 1.0
    if address.lower() in stablecoin_addresses():
        return 1.0
    return None


def route_summary(path: list[dict[str, Any]]) -> str:
    return " -> ".join(
        [
            f"{route['chain']}:{route['token_in_symbol']}/{route['token_out_symbol']}({route['version']})"
            for route in path
        ]
    )
