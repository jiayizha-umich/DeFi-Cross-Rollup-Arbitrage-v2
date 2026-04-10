# NEWDeFi

This is a clean, smaller pipeline for **December 1, 2025 UTC**.

Folder layout:

- `data/`: public-data ingestion
- `simulate/`: path building and snapshot-style opportunity scan
- `detection/`: simple transaction-level cycle detection

This pipeline is intentionally simpler than the legacy repo:

- simulation is **snapshot + spot-price based**
- detection looks for **closed same-asset cycles** in tracked reserve tokens
- public data is preferred over the old checked-in dataset

## What It Uses

- **Dune** for:
  - pool universe
  - hourly reserve-token prices
- **Public RPC** for:
  - historical blocks
  - pool snapshot state
  - swap logs
  - transaction receipts

The default target day is **2025-12-01 UTC**.

## Setup

1. Copy `.env.example` to `NEWDeFi/.env`.
2. Install dependencies:

```powershell
pip install -r NEWDeFi/requirements.txt
```

3. Dune will execute these SQL files directly:

- [pool_universe.sql](C:/Users/Fabian/Desktop/598project/DeFi-Cross-Rollup-Arbitrage/NEWDeFi/data/pool_universe.sql)
- [reserve_prices.sql](C:/Users/Fabian/Desktop/598project/DeFi-Cross-Rollup-Arbitrage/NEWDeFi/data/reserve_prices.sql)

Only `DUNE_API_KEY` is required in `NEWDeFi/.env`.

## Run Order

### 1. Fetch public data

```powershell
python NEWDeFi/data/fetch_pool_universe.py
python NEWDeFi/data/fetch_prices.py
python NEWDeFi/data/fetch_snapshot_states.py
```

This creates:

- `NEWDeFi/data/pools.json`
- `NEWDeFi/data/reserve_token_addresses.json`
- `NEWDeFi/data/prices.json`
- `NEWDeFi/data/blocks.json`
- `NEWDeFi/data/snapshot_states.json`

### 2. Build simulation paths

```powershell
python NEWDeFi/simulate/build_paths.py
python NEWDeFi/simulate/run_snapshot_scan.py
```

Outputs:

- `NEWDeFi/simulate/single_chain_paths.json`
- `NEWDeFi/simulate/cross_chain_paths.json`
- `NEWDeFi/simulate/single_chain_snapshot_opportunities.json`
- `NEWDeFi/simulate/cross_chain_snapshot_opportunities.json`

### 3. Run simple detection

```powershell
python NEWDeFi/detection/detect_simple_cycles.py
python NEWDeFi/detection/analyze_detected_cycles.py
```

Output:

- `NEWDeFi/detection/detected_simple_cycles.json`
- `NEWDeFi/detection/detected_simple_cycles_summary.json`
- `NEWDeFi/detection/detected_simple_cycles_summary.md`

### 4. Generate visuals

```powershell
python NEWDeFi/visualize/generate_visuals.py
```

Outputs:

- `NEWDeFi/visualize/output/detection_dashboard.png`
- `NEWDeFi/visualize/output/simulation_dashboard.png`
- `NEWDeFi/visualize/output/visual_summary.md`

## Design Notes

### Detection

Detection is kept simple on purpose.

It:

- scans Uniswap v2/v3 swap logs for tracked pools
- groups swaps by transaction
- looks for contiguous cycles where:
  - token continuity holds
  - pool changes each step
  - the cycle starts and ends in the same reserve token
- prices only the starting token and gas cost

It does **not** try to revalue every intermediary token balance.

### Simulation

Simulation is also simplified.

It:

- builds reserve-token paths up to `NEWDEFI_MAX_PATH_LENGTH`
- fetches one public-RPC snapshot block
- computes fee-adjusted **spot multipliers**
- estimates profit on a fixed USD notional

It does **not** replay intraday event history or model v3 tick crossing slippage.

## When To Fall Back

If Dune query execution or public RPC throughput becomes the bottleneck, then the old dataset path is still the fallback. But this new folder is designed so we try the public path first.
