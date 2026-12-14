# AGENTS.md: AI-Based Spare Parts Demand & Maintenance Prioritization Planner

## Goal
A 4-hour manufacturing hackathon prototype (Manufacturing, Problem Statement 2). A planning assistant for maintenance and stores teams: forecasts spare-part demand, flags shortages, prioritizes maintenance and procurement separately, suggests reorders, with explainable recommendations and a grounded assistant. Business usability and decision support matter more than model sophistication.

## Core principles (never violate)
1. **Python computes every number.** The LLM only retrieves and explains computed results via tools. It never calculates scores, forecasts, quantities or costs.
2. **No future-data leakage.** Everything is computed as of one `AS_OF_DATE`, using information known by the end of that date. Future planned schedules known at that cutoff are allowed; future actual production is not. Future failures are evaluation labels only.
3. **Missing information is not zero risk.** Use the unknown-risk default from config.py and attach a visible data-quality warning.
4. **Honest labelling.** Scores are heuristic indices, not calibrated probabilities. Downtime cost exposure is a heuristic, not expected loss or guaranteed savings. The benchmark is not a real factory. Inventory, supplier and cost data are generated, so the backtest says nothing about procurement savings.
5. **Simplest defensible approach.** No heavy ML, databases, microservices, additional frameworks or optimization solvers. When something is unspecified, choose the simplest option and write the assumption in docs/learning_notes.md.

## Authority of docs
`docs/METHODOLOGY.md` is the authoritative source for formulas, thresholds and edge cases. Read it before any engine work. If you think a formula is wrong, do not silently change it: report the issue and propose the change.

## Feature priorities (strict 4-hour scope; do not let P1/P2 delay P0)
- **P0:** data loading and validation, processed tables, demand forecast, asset health scoring, inventory risk, correct lead-time gap, separate maintenance and procurement priorities, reorder recommendations, explanations, Streamlit dashboard.
- **P1:** what-if simulation, procurement budget, crew-hours planning, historical backtest, optional historical failure-horizon estimation, planner overrides.
- **P2:** hosted LLM assistant, weekly brief and purchase-request draft, maintenance-notes analysis, extra charts. (The keyword fallback assistant is part of P2 and must work offline.)

## Environment and layout
Windows 10/11, PowerShell, Python 3.11+, venv at `venv/`. Libraries: pandas, numpy, statsforecast (CrostonSBA; fall back to a hand-written SBA), streamlit, plotly, pytest, python-dotenv, openai (OpenAI-compatible client).
```
config.py            AS_OF_DATE (default 2015-10-31; confirm against real date ranges), RNG_SEED=42, ALL weights/thresholds
data/raw/            untouched Azure PdM CSVs (never edit)
data/processed/      the data contract below + provenance.json
src/data/            inspect_raw, build_real_tables, build_synthetic_tables, synthetic_fallback, validate
src/engine/          pure functions, NO streamlit imports
src/assistant/       tools, grounding, llm, fallback, brief
app/                 streamlit (app.py + pages/)
tests/  docs/        docs/{METHODOLOGY,architecture,limitations,demo_script,learning_notes}.md
```

## Raw data (Kaggle Microsoft Azure Predictive Maintenance; MUST be verified after download)
Expected: PdM_telemetry(datetime, machineID, volt, rotate, pressure, vibration), PdM_machines(machineID, model, age), PdM_errors(datetime, machineID, errorID), PdM_maint(datetime, machineID, comp), PdM_failures(datetime, machineID, failure). Components comp1..comp4; failures are a subset of maint. Verify real columns, row counts, date ranges (telemetry 2015; maint possibly 2014-2015), provenance and license. Do not invent columns. The benchmark is public and probably simulated; do not present it as real factory operations. Only src/data/ may read data/raw.

## Data contract (data/processed/; names fixed; validate before the engine runs)
Dates: `YYYY-MM-DD`; datetimes: `YYYY-MM-DD HH:MM:SS`; months: first day `YYYY-MM-01`. Quantities are units; cost is one consistent currency; time in days unless stated.

| File | Primary key | Columns (type, allowed values, units) | Foreign keys / notes |
|---|---|---|---|
| assets.csv | asset_id | asset_id int, model str, age int (years), line_id str, criticality {A,B,C}, downtime_cost_per_hr float >=0 | |
| health_daily.csv | (asset_id, date) | asset_id, date, volt_mean, rotate_mean, pressure_mean, vibration_mean (float, nullable), error_count_7d int >=0, **reading_count** int 0-24 | asset_id -> assets |
| replacements.csv | (asset_id, datetime, component) | asset_id, datetime, component {comp1..comp4}, is_failure bool | asset_id -> assets |
| failures.csv | (asset_id, datetime, component) | same fields minus is_failure | subset of replacements |
| parts.csv | part_id | part_id str, part_name, component (nullable), machine_model (nullable), unit_cost >=0, vendor_id, ved_class {V,E,D}, repair_hours >=0, **repair_qty** int >=1 (units used per repair of one asset), is_generic bool | vendor_id -> vendors |
| part_asset_map.csv | (part_id, asset_id) | **qty_per_asset** int >=1 (units installed per asset; repair_qty <= qty_per_asset) | both FKs; many-to-many; missing mappings warn; broken references fail |
| part_aliases.csv | raw_name | raw_name, part_id | part_id -> parts |
| vendors.csv | vendor_id | vendor_name, lead_time_mean_days >=0, lead_time_std_days >=0, on_time_rate 0-1, **min_order_qty** int >=1 | |
| inventory.csv | part_id | on_hand >=0, **reserved_qty** >=0, min_stock, max_stock, open_po_qty >=0, open_po_eta_date (nullable), as_of_date | one open PO per part (prototype limitation) |
| consumption_monthly.csv | (part_id, month) | qty >=0 | **include zero-demand months for every part over the full history up to the last complete month at or before AS_OF_DATE** |
| production_schedule.csv | (line_id, week_start) | load_pct 0-150 | line_id -> assets |
| notes.csv | note_id | asset_id, date, text | **date <= AS_OF_DATE only** |
| scenarios.json | id | id, description, part_id, asset_id, **overrides** (dict of table -> key -> field -> value) | kept separate from baseline |
| provenance.json | | source {"azure_pdm","synthetic"}, generated_tables list, generated_at | UI shows a banner for generated data |

Validation (`src/data/validate.py`): clean before strict validation. Drop exact duplicate rows; map aliases; aggregate distinct consumption records only when they represent separate transactions; select latest inventory snapshot known at cutoff (reject conflicting ties). Reject negative quantities, missing required fields, unresolved duplicate keys, broken foreign keys and invalid enums. Warn on absent mappings, missing optional values and unknown PO ETA. Validate reserved_qty <= on_hand, min_stock <= max_stock and finite numeric values. Report every fix. Never convert missing inventory to zero.

## Engine modules (details in docs/METHODOLOGY.md)
classification, cleaning, forecast, risk (asset health), inventory (timing, gaps, ROP, quantities), scoring (procurement and maintenance scores, overrides, tiers), recommendations (output schemas), planning (allocation, budget, crew hours), scenarios (what-if), backtest, kpis. All pure functions, DataFrames/dicts in and out.

## Recommendation outputs
**Procurement recommendation:** part_id, part_name, tier, priority_score (0-100), score_breakdown, available_stock, forecast_daily_demand, days_of_cover, reorder_point, stock_gap, maintenance_gap, lead_time_gap and gap_type, suggested_order_qty, estimated_cost, exposed_assets (count and ids), reasons (short human-readable strings), override_rules (ids), mitigation_actions, data_quality_warnings.
**Maintenance recommendation:** asset_id, health indicators (sensor anomaly, error score, failure-risk index), maintenance_priority_score, est_days_to_failure (or null), suggested inspection target, provisional required part and quantity, estimated crew hours, availability status {Ready, Constrained, Blocked}, scheduling constraint reason.
A negative gap means a projected timing shortfall, not a guaranteed failure or stockout.

## Assistant rules
Tools (validated arguments, structured JSON results with source fields and rule ids): `get_dashboard_summary()`, `get_shortages()`, `get_procurement_priorities()`, `get_maintenance_priorities()`, `get_part_details(part_id)`, `get_asset_details(asset_id)`, `explain_recommendation(part_id)`, `get_budget_plan(budget)`, `simulate_scenario(parameters)`, `generate_weekly_brief()`.
- The LLM gets tool results only, never raw datasets.
- Grounding check: every number in an LLM answer must appear in the tool results; if it cannot be verified, return the deterministic structured rendering instead.
- Important numbers are rendered deterministically (tables/templates), not free-written.
- A keyword-intent fallback calls the same tools and works with no API key or internet.
- The assistant never places purchase orders or modifies inventory (read-only).
- Config via env vars `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`; never hardcode secrets.

## Synthetic fallback
If Azure data is unavailable, `src/data/synthetic_fallback.py` produces a complete, schema-compatible set of processed files (including health_daily with drift before planted failures), using `np.random.default_rng(RNG_SEED)`, reproducible, with provenance.json source "synthetic" and a UI banner. It includes the four demo scenarios. Never present synthetic evaluation results as real-world performance.

## Leakage and scenario rules (mandatory)
- Forecasting, health scoring, normalization, classification, threshold calibration and prioritization use data known by AS_OF_DATE only. Future planned production is allowed only if known at cutoff. Evaluation labels are isolated from engine inputs. Rolling features never include future rows.
- Notes are generated only from events <= AS_OF_DATE.
- Baseline tables stay natural. Demo scenarios are `overrides` applied to **copies** (deep copies) in demo mode, never to the files, and never in backtest.
- Do not tune thresholds on the window used for reporting results. If tuning is needed, use a validation as-of date at least EVAL_WINDOW_DAYS earlier.
- Backtest and what-if operate on copies and must not modify the originals.

## Testing (pytest; report actual output, never assumed results)
Schema validation; asset-to-part mapping; zero demand; forecast fallbacks; missing telemetry; zero sensor std; reorder quantity (incl. MOQ and max_stock cap); lead-time gap with sufficient and insufficient stock; PO ETA handling (early, late, overdue); emergency overrides; the "sufficient stock = no purchase" guard; shared-inventory allocation; budget and crew-hour limits; what-if isolation (originals unchanged); backtest cutoff and leakage (changing rows after AS_OF_DATE must not change rankings); assistant fallback without API key; grounding check rejects an ungrounded number.

## Coding and learning rules
Readable Python for a learner; type hints; short docstrings and brief comments; no unnecessary abstractions; about 300 lines per file where practical; no dead code or unused dependencies; business logic outside the UI; all thresholds and weights in config.py; no hardcoded paths or secrets; raw files untouched. Guide the learner with short steps and syntax hints; provide full code when requested. After each task: run the relevant tests/commands, report the real output, and append to docs/learning_notes.md what was built, how it works and why it matters (plain language).

## Implementation phases (each ends with tests and a learning note)
1. Setup and raw inspection (verify schema, dates, license; update this file if reality differs).
2. Real tables and validation.
3. Synthetic supply side, scenarios (as overrides), provenance, fallback generator.
4. Engine core: classification, cleaning, forecast, asset health, inventory timing and gaps.
5. Scoring: procurement and maintenance scores, overrides, tiers, recommendations. **Then Streamlit P0 dashboard.**
6. P1: what-if, budget and crew hours, backtest, planner overrides.
7. P2: assistant tools, fallback, grounding, optional LLM, weekly brief.
8. Docs (README, architecture, limitations, demo script), full test run, critical review against this file.

## Time budget and acceptance
Phase 1: 10 min; Phase 2: 20 min; Phase 3: 30 min; Phase 4: 35 min; Phase 5: 45 min; Phase 6: 50 min; Phase 7: 25 min; Phase 8: 20 min. Total 235 minutes plus 5 minutes buffer. Stop optional work if P0 is not working. Phase 1 must report actual raw inspection results before engine implementation. Confirm AS_OF_DATE and dataset license at inspection; do not redistribute raw data until permissions are verified. No claim of tested performance until tests actually run.

