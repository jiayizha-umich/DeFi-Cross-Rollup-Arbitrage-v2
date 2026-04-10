#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from shared import DETECTION_DIR, write_json

INPUT_FILE = DETECTION_DIR / "detected_simple_cycles.json"
SUMMARY_JSON = DETECTION_DIR / "detected_simple_cycles_summary.json"
SUMMARY_MD = DETECTION_DIR / "detected_simple_cycles_summary.md"


def summarize_rows(rows: list[dict]) -> dict:
    values = [row["net_profit_usd"] for row in rows if isinstance(row.get("net_profit_usd"), (int, float))]
    if not values:
        return {
            "count": len(rows),
            "numeric_count": 0,
            "sum_net_profit_usd": 0.0,
            "mean_net_profit_usd": None,
            "median_net_profit_usd": None,
            "min_net_profit_usd": None,
            "max_net_profit_usd": None,
            "positive_count": 0,
            "negative_count": 0,
            "zero_count": 0,
        }

    return {
        "count": len(rows),
        "numeric_count": len(values),
        "sum_net_profit_usd": sum(values),
        "mean_net_profit_usd": statistics.mean(values),
        "median_net_profit_usd": statistics.median(values),
        "min_net_profit_usd": min(values),
        "max_net_profit_usd": max(values),
        "positive_count": sum(value > 0 for value in values),
        "negative_count": sum(value < 0 for value in values),
        "zero_count": sum(value == 0 for value in values),
    }


def top_examples(rows: list[dict], count: int, reverse: bool) -> list[dict]:
    ordered = sorted(rows, key=lambda row: row.get("net_profit_usd", 0), reverse=reverse)
    output = []
    for row in ordered[:count]:
        output.append(
            {
                "chain": row["chain"],
                "net_profit_usd": row["net_profit_usd"],
                "gross_profit_usd": row["gross_profit_usd"],
                "gas_usd": row["gas_usd"],
                "swap_count": row["swap_count"],
                "summary": row["summary"],
                "tx_hash": row["tx_hash"],
            }
        )
    return output


def main() -> None:
    rows = json.loads(INPUT_FILE.read_text())

    per_chain = {}
    for chain in sorted({row["chain"] for row in rows}):
        per_chain[chain] = summarize_rows([row for row in rows if row["chain"] == chain])

    summary = {
        "overall": summarize_rows(rows),
        "per_chain": per_chain,
        "swap_count_distribution": dict(sorted(Counter(row["swap_count"] for row in rows).items())),
        "start_token_distribution": dict(Counter(row["start_token_symbol"] for row in rows).most_common()),
        "top_positive_examples": top_examples(rows, 10, True),
        "top_negative_examples": top_examples(rows, 10, False),
    }

    write_json(SUMMARY_JSON, summary)

    lines = [
        "# Detected Simple Cycles Summary",
        "",
        f"Rows: {summary['overall']['count']}",
        f"Sum net profit USD: {summary['overall']['sum_net_profit_usd']:.6f}",
        f"Median net profit USD: {summary['overall']['median_net_profit_usd']:.6f}",
        f"Positive rows: {summary['overall']['positive_count']}",
        f"Negative rows: {summary['overall']['negative_count']}",
        "",
        "## Per Chain",
        "",
    ]

    for chain, stats in summary["per_chain"].items():
        lines.append(
            f"- {chain}: count={stats['count']}, sum={stats['sum_net_profit_usd']:.6f}, "
            f"median={stats['median_net_profit_usd']:.6f}, positive={stats['positive_count']}, negative={stats['negative_count']}"
        )

    lines.extend(
        [
            "",
            "## Swap Count Distribution",
            "",
            *[f"- {swap_count}: {count}" for swap_count, count in summary["swap_count_distribution"].items()],
            "",
            "## Top Positive Examples",
            "",
        ]
    )

    for row in summary["top_positive_examples"][:5]:
        lines.append(
            f"- {row['net_profit_usd']:.6f} USD | {row['chain']} | swaps={row['swap_count']} | {row['summary']}"
        )

    lines.extend(
        [
            "",
            "## Top Negative Examples",
            "",
        ]
    )

    for row in summary["top_negative_examples"][:5]:
        lines.append(
            f"- {row['net_profit_usd']:.6f} USD | {row['chain']} | swaps={row['swap_count']} | {row['summary']}"
        )

    SUMMARY_MD.write_text("\n".join(lines) + "\n")
    print(f"Wrote {SUMMARY_JSON}")
    print(f"Wrote {SUMMARY_MD}")


if __name__ == "__main__":
    main()
