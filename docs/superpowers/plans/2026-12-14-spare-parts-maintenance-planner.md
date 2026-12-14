# AI-Based Spare Parts Demand & Maintenance Prioritization Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an end-to-end, explainable Spare Parts Demand & Maintenance Prioritization Planner on top of the Azure PdM dataset (`PdM_*.csv`) and deterministic synthetic supply/notes layers, with a Streamlit decision-support dashboard and a grounded read-only planning assistant.

**Architecture:** Pure-Python deterministic engine (`src/engine/`) computes all forecasts (Croston-SBA), asset health indices, lead-time gaps, safety stocks/ROPs, and separate maintenance vs. procurement priority scores as of a strict `AS_OF_DATE` cutoff—with zero Streamlit imports. A Hybrid RAG + tool-calling assistant (`src/assistant/`) retrieves technician notes, OEM manuals, and computed engine results with strict numeric grounding, while `app/` provides a 4-view Streamlit + Plotly UI.

**Tech Stack:** Python 3.11+, pandas, numpy, scikit-learn (entity resolution + TF-IDF/BM25 hybrid retrieval), streamlit, plotly, pytest, python-dotenv, openai (optional OpenAI-compatible LLM client with offline keyword fallback).

**Spec:** [AGENTS.md](../../../AGENTS.md) and [docs/METHODOLOGY.md](../../METHODOLOGY.md) (authoritative for all formulas, thresholds, data contracts, and edge cases).

## Global Constraints

- **Python computes every number:** The LLM/assistant only retrieves and explains computed tool outputs; it never computes scores, forecasts, quantities, or costs.
- **No future-data leakage:** All engine computations use timestamps `<= AS_OF_DATE` (`2015-10-31` default, confirmed against real PdM dates); future planned schedules known at cutoff are allowed; future failures are evaluation labels only.
- **Missing information is not zero risk:** Use `UNKNOWN_RISK = 0.3` from `config.py` and attach visible data-quality warnings; never convert missing inventory to `0`.
- **Honest labelling:** Scores are heuristic indices (0–100 / 0–1), not calibrated probabilities; downtime exposure is a heuristic, not expected loss.
- **Pure engine boundary:** `src/engine/` modules MUST have zero `streamlit` imports and accept/return DataFrames/dicts.
- **Raw data immutability:** Only `src/data/` reads root `PdM_*.csv` files; raw files are never edited.
- **Reproducibility:** `RNG_SEED = 42` for all synthetic generation; deterministic tie-breaks by `part_id` or `asset_id`.
- **What-if & backtest isolation:** All scenario overrides and backtests operate on deep copies and never mutate baseline data.

## Review Focus

1. **Missing telemetry & zero sensor std:** Assets with `< MIN_READINGS (12)` per day, `< MIN_BASELINE_DAYS (30)` baseline days, or `std_base ~ 0` must exclude the affected sensor with a warning and use `UNKNOWN_RISK (0.3)`—never divide by zero or report `health_score = 100`.
2. **Observed zero demand vs. no history:** A part with an all-zero monthly history produces `d = 0`, `days_of_cover = None`, `stock_gap = None`, and `dep_risk = 0`; a new SKU with `0` months of history flags `no_history` and sets `dep_risk = UNKNOWN_RISK` while still evaluating vital minimum stocking.
3. **PO timing & unknown ETA:** A PO with `eta > t_dry` (`po_late`) does not prevent stockout (`t_stockout = t_dry`); an overdue PO (`eta < t0`) assumes `OVERDUE_PO_DELAY_DAYS = 7` with `po_overdue`; an unknown ETA is excluded from `IP(H)` with a warning.
4. **Sufficient-stock guard & overrides:** Emergency overrides (`E1`/`E2`/`E3`) set score floors (`90`/`85`/`80`), but no purchase tier (`Order now` / `Order this week`) may be assigned when `suggested_order_qty == 0` or stock is sufficient.
5. **Leakage & deep-copy isolation:** Modifying rows after `AS_OF_DATE` in `PdM_telemetry.csv` / `work_orders` / `failures` must not alter `AS_OF_DATE` rankings; running `simulate_scenario` must leave baseline DataFrames unchanged.

---

### Task 1: Project Config & Raw Inspection (`config.py`, `src/data/inspect_raw.py`)

**Files:**
- Create: `config.py`
- Create: `src/__init__.py`
- Create: `src/data/__init__.py`
- Create: `src/data/inspect_raw.py`
- Test: `tests/test_config_and_inspect.py`

**Interfaces:**
- Consumes: Root `PdM_*.csv` files (`PdM_machines.csv`, `PdM_telemetry.csv`, `PdM_errors.csv`, `PdM_maint.csv`, `PdM_failures.csv`).
- Produces: `config.py` (all constants: `AS_OF_DATE = "2015-10-31"`, `RNG_SEED = 42`, `DAYS_PER_MONTH = 30`, `UNKNOWN_RISK = 0.3`, `CROSTON_ALPHA = 0.1`, `RECENT_DAYS = 7`, `BASELINE_START_DAYS = 90`, `BASELINE_END_DAYS = 14`, `MIN_READINGS = 12`, `MIN_BASELINE_DAYS = 30`, `Z_FULL = 4.0`, `ERR_FULL = 5`, `RISK_ACTIVE = 0.5`, `OVERDUE_PO_DELAY_DAYS = 7`, `DEFAULT_LEAD_TIME_DAYS = 45`, `REVIEW_DAYS = 14`, `OVERSTOCK_COVER_DAYS = 180`, `S_SAFE = 30`, `L_REF = 60`, `IMMINENT_DAYS = 14`, `PO_COVER_DAYS = 7`, `EVAL_WINDOW_DAYS = 30`, `CAPACITY_K = 10`, `OPERATING_HOURS_PER_DAY = 16`, weights/service-levels), and `inspect_raw_pdm(raw_dir: Path) -> dict`.

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path
import config
from src.data.inspect_raw import inspect_raw_pdm

def test_config_constants_and_raw_inspection():
    assert config.AS_OF_DATE == "2015-10-31"
    assert config.RNG_SEED == 42
    summary = inspect_raw_pdm(Path("."))
    assert summary["PdM_machines.csv"]["rows"] == 100
    assert summary["PdM_failures.csv"]["rows"] == 761
    assert "2015-10-31" >= summary["PdM_telemetry.csv"]["min_date"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_config_and_inspect.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'config'`

- [ ] **Step 3: Implement `config.py` and `inspect_raw_pdm(raw_dir: Path) -> dict`**

Centralize every weight, threshold, and path constant from `docs/METHODOLOGY.md` in `config.py`; implement `inspect_raw_pdm` to report row counts, columns, and date ranges for all 5 `PdM_*.csv` files without modifying them.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_config_and_inspect.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add config.py src/__init__.py src/data/__init__.py src/data/inspect_raw.py tests/test_config_and_inspect.py
git commit -m "feat: add config constants and raw Azure PdM inspector"
```

---

### Task 2: Real Tables, Synthetic Supply Layer & Strict Validation (`src/data/`)

**Files:**
- Create: `src/data/build_real_tables.py`
- Create: `src/data/build_synthetic_tables.py`
- Create: `src/data/synthetic_fallback.py`
- Create: `src/data/validate.py`
- Test: `tests/test_data_contract.py`

**Interfaces:**
- Consumes: `config.py`, root `PdM_*.csv` files.
- Produces:
  - `build_real_tables(raw_dir: Path, out_dir: Path, as_of_date: str) -> dict[str, pd.DataFrame]` producing `assets.csv`, `health_daily.csv` (with `reading_count`), `replacements.csv`, `failures.csv`.
  - `build_synthetic_tables(real_tables: dict, out_dir: Path, as_of_date: str, seed: int) -> dict` producing `parts.csv` (with `ved_class`, `repair_qty`, `repair_hours`, `is_generic`), `part_asset_map.csv` (`qty_per_asset`), `part_aliases.csv`, `vendors.csv` (`min_order_qty`), `inventory.csv` (`on_hand`, `reserved_qty`, `min_stock`, `max_stock`, `open_po_qty`, `open_po_eta_date`, `as_of_date`), `consumption_monthly.csv` (full zero-padded history up to last complete month `<= as_of_date`), `production_schedule.csv`, `notes.csv` (`date <= as_of_date` only), `oem_manuals.json`, `scenarios.json`, `provenance.json`.
  - `generate_synthetic_fallback(out_dir: Path, as_of_date: str, seed: int) -> dict` (when `PdM_*.csv` are absent).
  - `validate_processed_dir(processed_dir: Path, as_of_date: str) -> tuple[dict, list[str]]` (deduplicates exact rows, maps aliases, validates `reserved_qty <= on_hand`, `min_stock <= max_stock`, `repair_qty <= qty_per_asset`, FKs, enums, finite numerics, and `notes.date <= as_of_date`).

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd
import pytest
from pathlib import Path
from src.data.build_real_tables import build_real_tables
from src.data.build_synthetic_tables import build_synthetic_tables
from src.data.validate import validate_processed_dir, DataValidationError

def test_processed_contract_and_validation(tmp_path: Path):
    real = build_real_tables(Path("."), tmp_path, as_of_date="2015-10-31")
    build_synthetic_tables(real, tmp_path, as_of_date="2015-10-31", seed=42)
    tables, warnings = validate_processed_dir(tmp_path, as_of_date="2015-10-31")
    assert (tables["notes"]["date"] <= "2015-10-31").all()
    assert (tables["inventory"]["reserved_qty"] <= tables["inventory"]["on_hand"]).all()
    assert (tables["inventory"]["min_stock"] <= tables["inventory"]["max_stock"]).all()
    assert (tables["health_daily"]["reading_count"].between(0, 24)).all()

def test_validation_rejects_negative_qty_and_broken_fk(tmp_path: Path):
    real = build_real_tables(Path("."), tmp_path, as_of_date="2015-10-31")
    build_synthetic_tables(real, tmp_path, as_of_date="2015-10-31", seed=42)
    inv = pd.read_csv(tmp_path / "inventory.csv")
    inv.loc[0, "on_hand"] = -5
    inv.to_csv(tmp_path / "inventory.csv", index=False)
    with pytest.raises(DataValidationError):
        validate_processed_dir(tmp_path, as_of_date="2015-10-31")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_data_contract.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `build_real_tables.py`, `build_synthetic_tables.py`, `synthetic_fallback.py`, and `validate.py`**

Implement exact schemas from `AGENTS.md`, ensuring `consumption_monthly.csv` includes zero-demand months for every part up to the last complete month `<= AS_OF_DATE`, `notes.csv` filters `date <= AS_OF_DATE`, and `scenarios.json` stores 4 deep-copy override scenarios separately from baseline.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_data_contract.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/data/ tests/test_data_contract.py
git commit -m "feat: add processed data contract builders, fallback, and validator"
```

---

### Task 3: Engine Core — Classification, Cleaning & Demand Forecast (`src/engine/classification.py`, `cleaning.py`, `forecast.py`)

**Files:**
- Create: `src/engine/__init__.py`
- Create: `src/engine/classification.py`
- Create: `src/engine/cleaning.py`
- Create: `src/engine/forecast.py`
- Test: `tests/test_forecast_and_cleaning.py`

**Interfaces:**
- Consumes: `config.py`, `parts`, `part_aliases`, `consumption_monthly`, `production_schedule`, `part_asset_map`, `assets`.
- Produces:
  - `resolve_part_aliases(raw_names: list[str], aliases_df: pd.DataFrame) -> pd.DataFrame` (exact + TF-IDF char n-gram cosine similarity deduplication).
  - `classify_parts(parts_df: pd.DataFrame, consumption_df: pd.DataFrame, as_of_date: str) -> pd.DataFrame` (ABC 0.80/0.95, VED weights, FSN classification).
  - `forecast_parts(parts_df, consumption_df, schedule_df, map_df, assets_df, as_of_date: str) -> pd.DataFrame` (Croston-SBA `alpha=0.1`, `<2` non-zero fallback, zero-demand vs `no_history` distinction, `load_factor` clipped `[0.5, 1.5]`, `d_adj`, `sigma_d`, and WAPE vs naive historical mean).

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd
from src.engine.forecast import croston_sba, forecast_parts
from src.engine.cleaning import resolve_part_aliases

def test_zero_demand_vs_no_history():
    assert croston_sba([0, 0, 0, 0, 0, 0]) == (0.0, "zero_demand")
    assert croston_sba([]) == (None, "no_history")

def test_alias_deduplication():
    aliases = pd.DataFrame([
        {"raw_name": "Bearing 6205-2RS", "part_id": "PRT-101"},
        {"raw_name": "6205 BRG", "part_id": "PRT-101"},
    ])
    res = resolve_part_aliases(["Ball bearing 6205"], aliases)
    assert res.loc[0, "part_id"] == "PRT-101"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_forecast_and_cleaning.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `classification.py`, `cleaning.py`, and `forecast.py`**

Implement ABC/VED/FSN rules, Croston-SBA (`(1 - alpha/2) * z / p`), fallbacks, production-load adjustment, and WAPE calculation.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_forecast_and_cleaning.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/engine/__init__.py src/engine/classification.py src/engine/cleaning.py src/engine/forecast.py tests/test_forecast_and_cleaning.py
git commit -m "feat: add ABC/VED/FSN classification, alias cleaning, and Croston-SBA forecast"
```

---

### Task 4: Engine Core — Asset Health Risk & Inventory Timing/Gaps (`src/engine/risk.py`, `inventory.py`)

**Files:**
- Create: `src/engine/risk.py`
- Create: `src/engine/inventory.py`
- Test: `tests/test_risk_and_inventory.py`

**Interfaces:**
- Consumes: `assets`, `health_daily`, `failures`, `parts`, `part_asset_map`, `vendors`, `inventory`, `forecast_df`.
- Produces:
  - `score_asset_health(assets_df, health_daily_df, as_of_date: str) -> pd.DataFrame` (`sensor_anomaly`, `error_score`, `failure_risk_index`, `health_score`, `top_factors`, `warnings`, `est_days_to_failure=None` for P0).
  - `compute_inventory_timing(parts_df, inv_df, vendors_df, forecast_df, asset_risk_df, map_df, replacements_df, as_of_date: str) -> pd.DataFrame` (`available_now`, `IP_L`, `IP_H`, `days_of_cover`, `t_stockout`, `stock_gap`, `repair_shortfall`, `maintenance_gap`, `lead_time_gap`, `gap_type`, `safety_stock`, `reorder_point`, `need_to_order`, `suggested_order_qty`, `estimated_cost`, `excess_qty`, `capital_tied_up`, `warnings`).

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd
from src.engine.risk import score_asset_health
from src.engine.inventory import compute_stockout_day

def test_missing_telemetry_uses_unknown_risk_not_perfect():
    assets = pd.DataFrame([{"asset_id": 1, "model": "model1", "age": 10, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 2000.0}])
    empty_health = pd.DataFrame(columns=["asset_id", "date", "volt_mean", "rotate_mean", "pressure_mean", "vibration_mean", "error_count_7d", "reading_count"])
    res = score_asset_health(assets, empty_health, "2015-10-31")
    assert res.loc[0, "failure_risk_index"] == 0.3
    assert "telemetry_missing" in res.loc[0, "warnings"]

def test_late_po_does_not_cover_stockout():
    t_stockout, po_late = compute_stockout_day(available_now=5.0, d_adj=1.0, open_po_qty=20.0, po_eta_days=10.0)
    assert t_stockout == 5.0
    assert po_late is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_risk_and_inventory.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `risk.py` and `inventory.py`**

Implement exact `docs/METHODOLOGY.md` sections 3, 5, and 6 (including zero-std sensor exclusion, MOQ & `max_stock` cap, and `po_overdue` / `po_late` / unknown-ETA rules).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_risk_and_inventory.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/engine/risk.py src/engine/inventory.py tests/test_risk_and_inventory.py
git commit -m "feat: add asset health risk and inventory lead-time gap engine"
```

---

### Task 5: Scoring, Emergency Overrides, Recommendations & Planning (`src/engine/scoring.py`, `recommendations.py`, `planning.py`, `kpis.py`)

**Files:**
- Create: `src/engine/scoring.py`
- Create: `src/engine/recommendations.py`
- Create: `src/engine/planning.py`
- Create: `src/engine/kpis.py`
- Test: `tests/test_scoring_and_planning.py`

**Interfaces:**
- Consumes: `inventory_timing_df`, `asset_risk_df`, `parts`, `assets`, `part_asset_map`, `replacements`, `vendors`.
- Produces:
  - `score_procurement(timing_df, parts_df, assets_df, map_df, asset_risk_df, vendors_df) -> pd.DataFrame` (4 normalized factors, `E1`/`E2`/`E3` score floors, 4 tiers, sufficient-stock guard).
  - `score_maintenance(asset_risk_df, assets_df) -> pd.DataFrame` (independent of part availability).
  - `allocate_shared_stock_and_crew(maint_df, proc_df, map_df, replacements_df, parts_df, crew_hours_limit: float) -> pd.DataFrame` (statuses `Ready`, `Constrained`, `Blocked`, `Deferred: crew hours`).
  - `compute_kpis(proc_df, maint_df, assets_df) -> dict` (including heuristic downtime cost exposure deduplicated per asset).

- [ ] **Step 1: Write the failing tests**

```python
def test_sufficient_stock_never_triggers_purchase_tier():
    # Unhealthy machine (risk=0.9) + ample stock (available=50, need_to_order=False) -> Monitor, qty=0
    ...

def test_e1_override_fires_for_vital_zero_stock():
    # VED='V', available_now=0, linked asset exists, no PO <= 7d -> floor 90, 'E1' in override_rules
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scoring_and_planning.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `scoring.py`, `recommendations.py`, `planning.py`, and `kpis.py`**

Implement exact `docs/METHODOLOGY.md` sections 7–10, deterministic tie-breaks, and schema-compliant recommendation builders.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_scoring_and_planning.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/engine/scoring.py src/engine/recommendations.py src/engine/planning.py src/engine/kpis.py tests/test_scoring_and_planning.py
git commit -m "feat: add procurement/maintenance scoring, overrides, and crew/stock allocation"
```

---

### Task 6: P1 What-If Scenarios, Budget Planning & Leakage-Free Backtest (`src/engine/scenarios.py`, `backtest.py`)

**Files:**
- Create: `src/engine/scenarios.py`
- Create: `src/engine/backtest.py`
- Test: `tests/test_scenarios_and_backtest.py`

**Interfaces:**
- Consumes: `src/engine/*`, `scenarios.json`, `failures`.
- Produces:
  - `simulate_scenario(baseline_tables: dict, overrides: dict, as_of_date: str) -> dict` (deep-copies inputs, applies overrides, recomputes pipeline, returns `before`, `after`, `newly_critical_parts`, `affected_assets`).
  - `plan_procurement_budget(proc_df: pd.DataFrame, budget: float) -> pd.DataFrame` (greedy `Order now` then `Order this week`).
  - `run_backtest(tables: dict, as_of_date: str, eval_window_days: int = 30, capacity_k: int = 10) -> dict` (builds features strictly `<= as_of_date`, evaluates `(as_of_date, as_of_date + window]`, reports TP/FP/FN, precision, recall, precision@K, recall@K, event coverage).

- [ ] **Step 1: Write the failing tests**

```python
def test_what_if_does_not_mutate_originals():
    ...

def test_backtest_no_future_leakage():
    # Mutate telemetry/failures after AS_OF_DATE and assert AS_OF_DATE asset rankings are identical
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scenarios_and_backtest.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `scenarios.py` and `backtest.py`**

Implement deep-copy scenario simulation, greedy budget allocation, and strict cutoff backtest per `docs/METHODOLOGY.md` sections 12–13.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_scenarios_and_backtest.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/engine/scenarios.py src/engine/backtest.py tests/test_scenarios_and_backtest.py
git commit -m "feat: add deep-copy what-if simulation, budget planner, and leakage-free backtest"
```

---

### Task 7: P2 Hybrid RAG, Grounded Assistant & Weekly Brief (`src/assistant/`)

**Files:**
- Create: `src/assistant/__init__.py`
- Create: `src/assistant/rag.py`
- Create: `src/assistant/tools.py`
- Create: `src/assistant/grounding.py`
- Create: `src/assistant/fallback.py`
- Create: `src/assistant/llm.py`
- Create: `src/assistant/brief.py`
- Test: `tests/test_assistant.py`

**Interfaces:**
- Consumes: `src/engine/*`, `notes.csv` (`<= AS_OF_DATE`), `oem_manuals.json`, env vars `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`.
- Produces:
  - `HybridRetriever` (BM25/exact part-ID + TF-IDF cosine similarity + metadata filter on `asset_id`/`part_id`, returning citations `[NOTE-...]` / `[OEM-MAN-...]`).
  - Tool functions: `get_dashboard_summary()`, `get_shortages()`, `get_procurement_priorities()`, `get_maintenance_priorities()`, `get_part_details(part_id)`, `get_asset_details(asset_id)`, `explain_recommendation(part_id)`, `get_budget_plan(budget)`, `simulate_scenario(parameters)`, `generate_weekly_brief()`.
  - `verify_grounding(answer_text: str, tool_results: dict) -> tuple[bool, list[str]]` (extracts every numeric token in `answer_text` and rejects if any number is absent from `tool_results`, falling back to deterministic rendering).
  - `answer_query(query: str, state: dict) -> dict` (offline keyword-intent fallback + optional OpenAI-compatible LLM phrasing).

- [ ] **Step 1: Write the failing tests**

```python
from src.assistant.grounding import verify_grounding
from src.assistant.fallback import answer_query_offline

def test_grounding_rejects_ungrounded_number():
    ok, ungrounded = verify_grounding("Reorder 999 units immediately.", {"suggested_order_qty": 12})
    assert ok is False
    assert "999" in ungrounded

def test_offline_assistant_works_without_api_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    res = answer_query_offline("Which parts have shortages?", state=...)
    assert res["grounded"] is True
    assert len(res["citations"]) >= 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_assistant.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `rag.py`, `tools.py`, `grounding.py`, `fallback.py`, `llm.py`, and `brief.py`**

Implement Hybrid RAG, deterministic tool wrappers, strict numeric grounding check, offline keyword router, optional LLM wrapper, and weekly brief/PR draft generator.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_assistant.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/assistant/ tests/test_assistant.py
git commit -m "feat: add hybrid RAG, grounded tools, offline fallback assistant, and brief"
```

---

### Task 8: Streamlit Business Dashboard, Docs & End-to-End Verification (`app/`, `docs/`)

**Files:**
- Create: `app/app.py`
- Create: `app/pages/1_Command_Center.py`
- Create: `app/pages/2_Part_Detail_and_Forecast.py`
- Create: `app/pages/3_Reorder_and_Maintenance_Planner.py`
- Create: `app/pages/4_Assistant_and_WhatIf.py`
- Create: `docs/architecture.md`
- Create: `docs/limitations.md`
- Create: `docs/demo_script.md`
- Create: `docs/learning_notes.md`

**Interfaces:**
- Consumes: `src/data/validate.py`, `src/engine/*`, `src/assistant/*`.
- Produces: Multi-page Streamlit + Plotly dashboard showing synthetic-data provenance banner, KPIs, shortage alerts, P50/variability forecast chart, stock vs. lead-time chart, separate maintenance & procurement priority tables with planner approve/reject overrides, budget & crew-hour constraints, backtest metrics, what-if simulator, and grounded chat + weekly brief.

- [ ] **Step 1: Implement `app/app.py` and the 4 pages under `app/pages/`**

Keep all business math in `src/engine/`; UI only renders tables, Plotly charts, and assistant responses.

- [ ] **Step 2: Write `docs/{architecture,limitations,demo_script,learning_notes}.md`**

Document real vs. synthetic provenance, heuristic caveats, and the 5-step hackathon demo flow.

- [ ] **Step 3: Run full `pytest` suite and verify Streamlit UI via Playwright**

Run: `pytest -v`
Expected: All tests PASS with zero failures.
Launch `streamlit run app/app.py --server.headless true` and verify rendered pages at `1280x800` and `390x844` with zero console/runtime errors.

- [ ] **Step 4: Commit**

```bash
git add app/ docs/
git commit -m "feat: add Streamlit planner dashboard, docs, and verified end-to-end tests"
```
