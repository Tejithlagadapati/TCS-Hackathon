---
name: planner-invariants
description: Use when implementing, editing, reviewing, or debugging demand forecasting, asset health risk, inventory gaps, scoring, What-If simulation, backtesting, API handlers, React views, or AI assistant grounding in the Spare Parts & Maintenance Planner.
---

# Planner Invariants

## Overview

All planner logic enforces five non-negotiable correctness guarantees: strict `AS_OF_DATE` causality, explicit unknown-data risk (`UNKNOWN_RISK`), sufficient-stock purchase blocking, deep-copy scenario isolation, and Python-only numeric grounding.

**Violating the letter of these invariants is violating their spirit.**

## When to Use

- Adding or editing any module in `src/engine/`, `src/assistant/`, `api/`, or `frontend/src/`.
- Tuning thresholds, normalizing sensor features, handling missing inventory/telemetry, or modifying `E1`/`E2`/`E3` tiers.
- Writing What-If simulations, backtests, SQLite override handlers, or RAG/LLM prompts.

## Core Invariants (Quick Reference)

| Invariant | Mandatory Rule | Never Do |
|---|---|---|
| **1. Zero Future Leakage** | Filter features, normalization stats, ML training, notes, and RAG indexes strictly to timestamps `<= AS_OF_DATE`. Tune thresholds only on an earlier cutoff `<= AS_OF_DATE - EVAL_WINDOW_DAYS`. | Never scale z-scores across future rows or tune hyperparameters on the evaluation window. |
| **2. Unknown Is Not Zero (`UNKNOWN_RISK`)** | Missing inventory/demand/telemetry uses `UNKNOWN_RISK` (`0.3`) + warning; zero-std (`<= EPSILON`) or `< MIN_READINGS` sensors are excluded; `no_history` (`None`) is distinct from observed `zero_demand` (`0.0`); unknown PO ETA is excluded from `IP(H)`. | Never `fillna(0)` missing inventory or set excluded/missing sensors to `z = 0.0` (`health_score = 100`). |
| **3. Sufficient-Stock Guard** | Purchase tiers (`Order now`, `Order this week`) require `need_to_order == True` AND `suggested_order_qty > 0`. Overrides (`E1`/`E2`/`E3`) set score floors only; maintain `Monitor` + mitigation flag if qty is `0`. | Never emit a purchase tier merely because a linked asset has high risk or `E1` fired when `qty == 0`. |
| **4. Deep-Copy Isolation** | `simulate_scenario` and `backtest` operate exclusively on `copy.deepcopy(...)` of baseline tables and recompute derived metrics per run (including keeping `sigma_d` unscaled by `load_factor` per `METHODOLOGY.md` §2). Human overrides persist to SQLite (`planner_state.db`), leaving `data/processed/*.csv` untouched. | Never mutate shared in-memory DataFrames in place, share scenario caches, scale `sigma_d` by `load_factor`, or overwrite baseline CSVs. |
| **5. Python-Only Math & Grounding** | Python computes every number (`src/engine/`). LLM receives tool outputs only; `verify_grounding` rejects any numeric token absent from tool outputs (including LLM mental math) and falls back deterministically. Wrap RAG snippets in `<retrieved_context untrusted="true">`. | Never compute forecasts, gaps, or `qty * unit_cost` in React or inside LLM prose. |

## Example: Enforcing Causality, Unknowns, and Purchase Guard

```python
# Sensor exclusion & unknown risk (never coerce missing/flat sensor to z=0)
if std_base <= config.EPSILON or len(baseline_valid) < config.MIN_BASELINE_DAYS:
    warnings.append(f"sensor_excluded:{sensor}")
else:
    valid_z.append(abs(mean_recent - mean_base) / std_base)

sensor_anomaly = min(max(valid_z) / config.Z_FULL, 1.0) if valid_z else None
s_val = sensor_anomaly if sensor_anomaly is not None else config.UNKNOWN_RISK

# Purchase tier guard (overrides cannot bypass positive quantity check)
if suggested_order_qty <= 0 or not need_to_order:
    tier = "Overstock review" if (excess_qty > 0 and ved_class != "V") else "Monitor"
```

## Rationalization Table

| Excuse | Reality |
|---|---|
| "Full-year z-score scaling only smooths charts, not labels." | Post-cutoff mean/std leaks future regime shifts into pre-cutoff scores. |
| "Fill missing inventory with 0 so the UI has no nulls." | Missing stock is unverified, not confirmed empty; auto-ordering on unverified zeros causes phantom buys. |
| "Asset risk is 0.9, so order 1 unit or put it in Order now." | High machine risk with sufficient storeroom stock is a maintenance job, not a purchase trigger. |
| "In-place mutation + `finally:` restore is faster than `deepcopy`." | Concurrent API requests read mutated intermediate state; `deepcopy` is mandatory. |
| "Gemini just multiplied `10 * 85 = 850` for convenience." | Unverified LLM arithmetic bypasses `verify_grounding` and masks calculation drift. |

## Red Flags — STOP and Fix

- Reading telemetry/failures with `date > AS_OF_DATE` outside `backtest.py` evaluation labels.
- Returning `health_score = 100.0` when `reading_count < MIN_READINGS` or `std_base == 0`.
- Assigning `Order now` / `Order this week` with `suggested_order_qty == 0`.
- Writing planner approvals back to `data/processed/*.csv` instead of SQLite.
- Arithmetic (`qty * unit_cost`, `stockout_day - lead_time`) inside `frontend/src/` or bypassing `verify_grounding`.
