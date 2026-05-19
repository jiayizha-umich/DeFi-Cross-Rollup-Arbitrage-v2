#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import math
import statistics
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter

ROOT_DIR = Path(__file__).resolve().parents[1]
DETECTION_DIR = ROOT_DIR / "detection"
SIMULATE_DIR = ROOT_DIR / "simulate"
OUTPUT_DIR = ROOT_DIR / "visualize" / "output"

DETECTION_INPUT = DETECTION_DIR / "detected_simple_cycles.json"
SINGLE_SIM_INPUT = SIMULATE_DIR / "single_chain_snapshot_opportunities.json"
CROSS_SIM_INPUT = SIMULATE_DIR / "cross_chain_snapshot_opportunities.json"

DETECTION_DASHBOARD = OUTPUT_DIR / "detection_dashboard.png"
SIMULATION_DASHBOARD = OUTPUT_DIR / "simulation_dashboard.png"
VISUAL_SUMMARY = OUTPUT_DIR / "visual_summary.md"

CHAIN_ORDER = ["arbitrum", "base", "optimism"]
CHAIN_COLORS = {
    "arbitrum": "#4c78a8",
    "base": "#14b37d",
    "optimism": "#e45756",
}
MODE_COLORS = {
    "single-chain": "#355070",
    "cross-chain": "#f28f3b",
}
POSITIVE_COLOR = "#1f9d6f"
NEGATIVE_COLOR = "#c8553d"
NEUTRAL_COLOR = "#7f8c8d"


def load_json(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text())


def sorted_chains(chains: list[str] | set[str]) -> list[str]:
    ordered = [chain for chain in CHAIN_ORDER if chain in chains]
    remainder = sorted(chain for chain in chains if chain not in CHAIN_ORDER)
    return ordered + remainder


def currency_tick(value: float, _position: int | None = None) -> str:
    sign = "-" if value < 0 else ""
    absolute = abs(value)
    if absolute >= 1_000_000:
        return f"{sign}${absolute / 1_000_000:.1f}M"
    if absolute >= 1_000:
        return f"{sign}${absolute / 1_000:.1f}k"
    if absolute >= 100:
        return f"{sign}${absolute:.0f}"
    if absolute >= 1:
        return f"{sign}${absolute:.2f}"
    if absolute >= 0.01:
        return f"{sign}${absolute:.2f}"
    if absolute >= 0.001:
        return f"{sign}${absolute:.3f}"
    return f"{sign}${absolute:.4f}"


def compact_currency(value: float) -> str:
    return currency_tick(value)


def wrap_label(label: str, width: int = 34) -> str:
    return textwrap.fill(label, width=width, break_long_words=False, break_on_hyphens=False)


def compact_route_label(summary: str, width: int = 30) -> str:
    compact = (
        summary.replace("arbitrum:", "arb:")
        .replace("optimism:", "op:")
        .replace("base:", "base:")
        .replace("(v3)", "(3)")
        .replace("(v2)", "(2)")
    )
    return wrap_label(compact, width=width)


def make_positions(center: float, count: int, width: float = 0.34) -> list[float]:
    if count <= 1:
        return [center]
    step = width / (count - 1)
    start = center - width / 2
    return [start + step * index for index in range(count)]


def chain_color(chain: str) -> str:
    return CHAIN_COLORS.get(chain, "#6c757d")


def summarize_detection(rows: list[dict]) -> dict:
    per_chain_rows: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        per_chain_rows[row["chain"]].append(row)

    per_chain = {}
    for chain, chain_rows in per_chain_rows.items():
        profits = [row["net_profit_usd"] for row in chain_rows if isinstance(row.get("net_profit_usd"), (int, float))]
        per_chain[chain] = {
            "count": len(chain_rows),
            "sum_net_profit_usd": sum(profits),
            "positive_count": sum(profit > 0 for profit in profits),
            "negative_count": sum(profit < 0 for profit in profits),
            "median_net_profit_usd": statistics.median(profits) if profits else 0.0,
        }

    unique_routes = {}
    route_counts = Counter(row["summary"] for row in rows)
    for row in rows:
        summary = row["summary"]
        best = unique_routes.get(summary)
        if best is None or row["net_profit_usd"] > best["net_profit_usd"]:
            unique_routes[summary] = {
                "summary": summary,
                "count": route_counts[summary],
                "net_profit_usd": row["net_profit_usd"],
            }

    return {
        "per_chain": per_chain,
        "swap_counts": Counter(row["swap_count"] for row in rows),
        "start_tokens": Counter(row["start_token_symbol"] for row in rows),
        "route_counts": route_counts,
        "top_unique_routes": sorted(
            unique_routes.values(),
            key=lambda item: (item["count"], item["net_profit_usd"]),
            reverse=True,
        ),
    }


def summarize_simulation(single_rows: list[dict], cross_rows: list[dict]) -> dict:
    rows = list(single_rows) + list(cross_rows)
    by_mode = {
        "single-chain": list(single_rows),
        "cross-chain": list(cross_rows),
    }
    profits_by_mode = {
        mode: [row["estimated_profit_usd"] for row in mode_rows]
        for mode, mode_rows in by_mode.items()
        if mode_rows
    }

    start_chain_mix: dict[str, Counter] = defaultdict(Counter)
    top_unique_routes = {}
    route_counts = Counter(row["summary"] for row in rows)

    for row in rows:
        start_chain_mix[row["mode"]][row["start_chain"]] += 1
        summary = row["summary"]
        best = top_unique_routes.get(summary)
        if best is None or row["estimated_profit_usd"] > best["estimated_profit_usd"]:
            top_unique_routes[summary] = {
                "summary": summary,
                "mode": row["mode"],
                "estimated_profit_usd": row["estimated_profit_usd"],
                "count": route_counts[summary],
            }

    return {
        "counts_by_mode": {mode: len(mode_rows) for mode, mode_rows in by_mode.items()},
        "profits_by_mode": profits_by_mode,
        "start_chain_mix": start_chain_mix,
        "top_unique_routes": sorted(
            top_unique_routes.values(),
            key=lambda item: item["estimated_profit_usd"],
            reverse=True,
        ),
    }


def setup_axes_style() -> None:
    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.facecolor": "#fcfcfc",
            "axes.edgecolor": "#d8d8d8",
            "axes.grid": True,
            "grid.color": "#e7e7e7",
            "grid.linewidth": 0.8,
            "axes.titleweight": "bold",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def add_bar_labels(ax, bars, formatter) -> None:
    for bar in bars:
        value = bar.get_height()
        if abs(value) < 1e-12:
            continue
        offset = max(abs(value) * 0.02, 0.6)
        y = value + offset if value >= 0 else value - offset
        va = "bottom" if value >= 0 else "top"
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            y,
            formatter(value),
            ha="center",
            va=va,
            fontsize=9,
            color="#333333",
        )


def plot_detection_dashboard(rows: list[dict]) -> None:
    summary = summarize_detection(rows)
    chains = sorted_chains(summary["per_chain"].keys())

    fig, axes = plt.subplots(2, 3, figsize=(18, 10.5))
    fig.suptitle("Detected Cycle Dashboard", fontsize=18, fontweight="bold")

    ax = axes[0, 0]
    profits = [summary["per_chain"][chain]["sum_net_profit_usd"] for chain in chains]
    bars = ax.bar(chains, profits, color=[chain_color(chain) for chain in chains], width=0.62)
    ax.axhline(0, color="#666666", linewidth=1)
    ax.set_title("Net Profit by Rollup")
    ax.set_ylabel("Net profit (USD)")
    ax.yaxis.set_major_formatter(FuncFormatter(currency_tick))
    add_bar_labels(ax, bars, compact_currency)

    ax = axes[0, 1]
    positive = [summary["per_chain"][chain]["positive_count"] for chain in chains]
    negative = [summary["per_chain"][chain]["negative_count"] for chain in chains]
    positive_bars = ax.bar(chains, positive, color=POSITIVE_COLOR, width=0.62, label="Positive")
    negative_bars = ax.bar(chains, negative, bottom=positive, color=NEGATIVE_COLOR, width=0.62, label="Negative")
    ax.set_title("Cycle Outcomes by Rollup")
    ax.set_ylabel("Detected cycles")
    ax.legend(frameon=False)
    add_bar_labels(ax, positive_bars, lambda value: f"{int(value)}")
    for pos_bar, neg_value in zip(positive_bars, negative):
        if neg_value:
            ax.text(
                pos_bar.get_x() + pos_bar.get_width() / 2,
                pos_bar.get_height() + neg_value / 2,
                str(int(neg_value)),
                ha="center",
                va="center",
                fontsize=9,
                color="white",
            )

    ax = axes[0, 2]
    for index, chain in enumerate(chains):
        chain_rows = sorted(
            (row for row in rows if row["chain"] == chain),
            key=lambda row: row["net_profit_usd"],
        )
        profits = [row["net_profit_usd"] for row in chain_rows]
        positions = make_positions(index, len(profits))
        colors = [POSITIVE_COLOR if profit >= 0 else NEGATIVE_COLOR for profit in profits]
        ax.scatter(positions, profits, c=colors, s=36, alpha=0.8, edgecolors="white", linewidths=0.35)
        median = summary["per_chain"][chain]["median_net_profit_usd"]
        ax.scatter(index, median, s=120, color=chain_color(chain), marker="D", edgecolors="black", linewidths=0.5)
    ax.axhline(0, color="#666666", linewidth=1)
    ax.set_xticks(range(len(chains)))
    ax.set_xticklabels(chains)
    ax.set_yscale("symlog", linthresh=1.0)
    ax.yaxis.set_major_formatter(FuncFormatter(currency_tick))
    ax.set_title("Net Profit per Detected Cycle")
    ax.set_ylabel("Net profit (USD, symlog)")

    ax = axes[1, 0]
    swap_items = sorted(summary["swap_counts"].items())
    bars = ax.bar(
        [str(item[0]) for item in swap_items],
        [item[1] for item in swap_items],
        color="#6c5ce7",
        width=0.62,
    )
    ax.set_title("Cycle Length Distribution")
    ax.set_xlabel("Swap count")
    ax.set_ylabel("Detected cycles")
    add_bar_labels(ax, bars, lambda value: f"{int(value)}")

    ax = axes[1, 1]
    route_items = summary["top_unique_routes"][:6]
    route_labels = [compact_route_label(item["summary"], 26) for item in route_items][::-1]
    route_counts = [item["count"] for item in route_items][::-1]
    bars = ax.barh(route_labels, route_counts, color="#2a9d8f")
    ax.set_title("Most Common Cycle Motifs")
    ax.set_xlabel("Occurrences")
    for bar, value in zip(bars, route_counts):
        ax.text(value + 0.15, bar.get_y() + bar.get_height() / 2, str(value), va="center", fontsize=9)

    ax = axes[1, 2]
    max_axis = 1.0
    for chain in chains:
        chain_rows = [row for row in rows if row["chain"] == chain]
        gross = [max(float(row["gross_profit_usd"]), 1e-4) for row in chain_rows]
        gas = [max(float(row["gas_usd"]), 1e-4) for row in chain_rows]
        max_axis = max(max_axis, max(gross), max(gas))
        ax.scatter(gross, gas, alpha=0.75, s=42, color=chain_color(chain), label=chain.title())
    line = [1e-4, max_axis * 1.15]
    ax.plot(line, line, linestyle="--", color="#666666", linewidth=1)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.xaxis.set_major_formatter(FuncFormatter(currency_tick))
    ax.yaxis.set_major_formatter(FuncFormatter(currency_tick))
    ax.set_title("Gross Profit vs Gas Cost")
    ax.set_xlabel("Gross profit (USD)")
    ax.set_ylabel("Gas cost (USD)")
    ax.legend(frameon=False, loc="lower right")

    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(DETECTION_DASHBOARD, dpi=220, bbox_inches="tight")
    plt.close(fig)


def plot_simulation_dashboard(single_rows: list[dict], cross_rows: list[dict]) -> None:
    summary = summarize_simulation(single_rows, cross_rows)
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    fig.suptitle("Snapshot Opportunity Dashboard", fontsize=18, fontweight="bold")

    ax = axes[0, 0]
    modes = ["single-chain", "cross-chain"]
    counts = [summary["counts_by_mode"].get(mode, 0) for mode in modes]
    bars = ax.bar(
        ["Single-chain", "Cross-chain"],
        counts,
        color=[MODE_COLORS[mode] for mode in modes],
        width=0.58,
    )
    ax.set_title("Opportunity Count by Mode")
    ax.set_ylabel("Snapshot opportunities")
    add_bar_labels(ax, bars, lambda value: f"{int(value)}")
    detail_lines = []
    for mode in modes:
        profits = summary["profits_by_mode"].get(mode, [])
        if profits:
            detail_lines.append(
                f"{mode}: median {compact_currency(statistics.median(profits))}, max {compact_currency(max(profits))}"
            )
    ax.text(
        0.98,
        0.98,
        "\n".join(detail_lines),
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=9,
        bbox={"facecolor": "white", "edgecolor": "#dddddd", "boxstyle": "round,pad=0.35"},
    )

    ax = axes[0, 1]
    mode_labels = []
    profit_sets = []
    active_modes = []
    for mode in modes:
        profits = summary["profits_by_mode"].get(mode, [])
        if profits:
            active_modes.append(mode)
            mode_labels.append("Single-chain" if mode == "single-chain" else "Cross-chain")
            profit_sets.append(profits)
    boxplot = ax.boxplot(
        profit_sets,
        patch_artist=True,
        tick_labels=mode_labels,
        widths=0.5,
        showfliers=False,
    )
    for patch, mode in zip(boxplot["boxes"], active_modes):
        patch.set_facecolor(MODE_COLORS[mode])
        patch.set_alpha(0.65)
    for median in boxplot["medians"]:
        median.set_color("#222222")
        median.set_linewidth(1.4)
    for index, profits in enumerate(profit_sets, start=1):
        positions = make_positions(index, len(profits), width=0.22)
        color = MODE_COLORS[active_modes[index - 1]]
        ax.scatter(positions, profits, s=28, alpha=0.75, color=color, edgecolors="white", linewidths=0.3)
    ax.yaxis.set_major_formatter(FuncFormatter(currency_tick))
    ax.set_title("Estimated Profit Distribution")
    ax.set_ylabel("Estimated profit (USD)")

    ax = axes[1, 0]
    all_chains = sorted_chains(
        {
            chain
            for mode_counter in summary["start_chain_mix"].values()
            for chain in mode_counter.keys()
        }
    )
    x_positions = list(range(len(all_chains)))
    width = 0.34
    for shift, mode in [(-width / 2, "single-chain"), (width / 2, "cross-chain")]:
        values = [summary["start_chain_mix"].get(mode, Counter()).get(chain, 0) for chain in all_chains]
        bars = ax.bar(
            [x + shift for x in x_positions],
            values,
            width=width,
            color=MODE_COLORS[mode],
            label="Single-chain" if mode == "single-chain" else "Cross-chain",
        )
        for bar, value in zip(bars, values):
            if value:
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    value + 0.12,
                    str(value),
                    ha="center",
                    va="bottom",
                    fontsize=9,
                )
    ax.set_xticks(x_positions)
    ax.set_xticklabels(all_chains)
    ax.set_title("Start Rollup Mix")
    ax.set_ylabel("Snapshot opportunities")
    ax.legend(frameon=False)

    ax = axes[1, 1]
    route_items = summary["top_unique_routes"][:6][::-1]
    route_labels = [compact_route_label(item["summary"], 28) for item in route_items]
    profits = [item["estimated_profit_usd"] for item in route_items]
    colors = [MODE_COLORS[item["mode"]] for item in route_items]
    bars = ax.barh(route_labels, profits, color=colors)
    ax.set_title("Top Snapshot Routes")
    ax.set_xlabel("Estimated profit (USD)")
    ax.xaxis.set_major_formatter(FuncFormatter(currency_tick))
    for bar, value in zip(bars, profits):
        ax.text(value + 2, bar.get_y() + bar.get_height() / 2, compact_currency(value), va="center", fontsize=9)
    ax.legend(
        handles=[
            Patch(color=MODE_COLORS["single-chain"], label="Single-chain"),
            Patch(color=MODE_COLORS["cross-chain"], label="Cross-chain"),
        ],
        frameon=False,
        loc="upper left",
    )

    fig.tight_layout(rect=(0, 0, 1, 0.97))
    # Avoid bbox_inches="tight" here: a single artist with a pathological extent can
    # explode the computed tight bounding box and produce absurd output widths.
    fig.savefig(SIMULATION_DASHBOARD, dpi=220)
    plt.close(fig)


def write_summary(rows: list[dict], single_rows: list[dict], cross_rows: list[dict]) -> None:
    detection = summarize_detection(rows)
    simulation = summarize_simulation(single_rows, cross_rows)
    chains = sorted_chains(detection["per_chain"].keys())

    lines = [
        "# NEWDeFi Visual Summary",
        "",
        "## Detection Dashboard",
        "",
        "![Detection dashboard](detection_dashboard.png)",
        "",
        f"- Total detected cycles: {len(rows)}",
        f"- Total net profit: {compact_currency(sum(row['net_profit_usd'] for row in rows))}",
        f"- Dominant start token: {detection['start_tokens'].most_common(1)[0][0]}",
        "",
        "Per rollup:",
    ]

    for chain in chains:
        stats = detection["per_chain"][chain]
        lines.append(
            f"- {chain}: {stats['count']} cycles, {compact_currency(stats['sum_net_profit_usd'])} net, "
            f"{stats['positive_count']} positive / {stats['negative_count']} negative"
        )

    lines.extend(
        [
            "",
            "## Snapshot Dashboard",
            "",
            "![Simulation dashboard](simulation_dashboard.png)",
            "",
            f"- Single-chain opportunities: {len(single_rows)}",
            f"- Cross-chain opportunities: {len(cross_rows)}",
        ]
    )

    for mode in ["single-chain", "cross-chain"]:
        profits = simulation["profits_by_mode"].get(mode, [])
        if profits:
            lines.append(
                f"- {mode}: median {compact_currency(statistics.median(profits))}, "
                f"max {compact_currency(max(profits))}"
            )

    if simulation["top_unique_routes"]:
        top_route = simulation["top_unique_routes"][0]
        lines.extend(
            [
                "",
                "Top simulated route:",
                f"- {compact_currency(top_route['estimated_profit_usd'])} | {top_route['summary']}",
            ]
        )

    VISUAL_SUMMARY.write_text("\n".join(lines) + "\n")


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    setup_axes_style()

    rows = load_json(DETECTION_INPUT)
    single_rows = load_json(SINGLE_SIM_INPUT)
    cross_rows = load_json(CROSS_SIM_INPUT)

    if not rows:
        raise FileNotFoundError(f"Missing detection rows: {DETECTION_INPUT}")
    if not single_rows and not cross_rows:
        raise FileNotFoundError(
            f"Missing simulation rows: {SINGLE_SIM_INPUT} and {CROSS_SIM_INPUT}"
        )

    plot_detection_dashboard(rows)
    plot_simulation_dashboard(single_rows, cross_rows)
    write_summary(rows, single_rows, cross_rows)

    print(f"Wrote {DETECTION_DASHBOARD}")
    print(f"Wrote {SIMULATION_DASHBOARD}")
    print(f"Wrote {VISUAL_SUMMARY}")


if __name__ == "__main__":
    main()
