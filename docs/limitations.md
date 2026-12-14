# Limitations, Data Provenance & Honest Modelling Caveats

This prototype is built for a manufacturing planning hackathon (**Problem Statement 2: Spare Parts Demand & Maintenance Prioritization**). Before interpreting any KPI, score, or backtest metric as operational reality, review the boundaries below.

---

## 1. Real vs. Synthetic Data Provenance

| Layer | Tables / Files | Origin | What Is Real vs. Generated |
|---|---|---|---|
| **Equipment, Telemetry, Errors, Maintenance & Failures** | `PdM_machines.csv` (100 rows), `PdM_telemetry.csv` (876,100 hourly rows), `PdM_errors.csv` (3,919 rows), `PdM_maint.csv` (3,286 rows), `PdM_failures.csv` (761 rows) $\rightarrow$ `assets.csv`, `health_daily.csv`, `replacements.csv`, `failures.csv` | **Microsoft Azure Predictive Maintenance (PdM)** public benchmark | Real benchmark timestamps, machine ages/models, sensor readings, error codes, and component replacement/failure events. Note: Azure PdM itself is a public benchmark dataset (synthetic/simulated telemetry), not live telemetry from an active customer factory. `line_id`, `criticality`, and `downtime_cost_per_hr` on `assets.csv` are deterministically assigned (`RNG_SEED = 42`). |
| **Supply, Inventory, Vendors, Schedule & Costs** | `vendors.csv`, `parts.csv`, `part_aliases.csv`, `part_asset_map.csv`, `consumption_monthly.csv`, `inventory.csv`, `production_schedule.csv` | **Synthetic (`src/data/build_synthetic_tables.py`)** | Part consumption is anchored to real `PdM_maint.csv` timestamps mapped to `comp1`–`comp4` parts, while unit costs, vendor lead times (`lead_time_mean_days`, `lead_time_std_days`, `on_time_rate`), `min_order_qty`, initial stock (`on_hand`, `reserved_qty`, `open_po_qty`), and weekly `load_pct` schedules are synthetically generated. |
| **Technician Notes & OEM Manuals** | `notes.csv` (400 rows), `data/oem_manuals.json` (4 chunks) | **Synthetic** | Technician notes are generated deterministically from replacement/failure events `<= AS_OF_DATE` (`2015-10-31`) using templates; OEM manual thresholds are synthetic reference passages for RAG citation testing. |
| **Demo Scenarios** | `scenarios.json` (`SCN-01`–`SCN-04`) | **Synthetic overrides** | Isolated override definitions applied only to deep copies in What-If simulation, never to baseline files or backtests. |

The UI displays a persistent provenance banner whenever `provenance.json` or generated supply layers are active.

---

## 2. Heuristic Score & Probability Caveats

1. **Scores are heuristic indices, not calibrated probabilities:**
   - `failure_risk_index` (`0.0`–`1.0`), `health_score` (`0`–`100`), `procurement_priority_score` (`0`–`100`), and `maintenance_priority_score` (`0`–`100`) combine weighted z-scores, error counts, VED/ABC classes, and gap ratios. They rank relative urgency; they are **not** calibrated failure probabilities.
2. **Monte Carlo `shortage_probability` is model-conditional:**
   - `shortage_probability` (`N = 2000` draws) reflects the parameterized Croston-SBA + risk-uplifted demand mean/std and Normal vendor lead-time variability (`max(1, Normal(L_mean, L_std))`). It is not an empirically calibrated factory stockout probability.
3. **Heuristic downtime cost exposure:**
   - KPIs report *"downtime cost exposure if flagged shortfalls materialize"*. This is a risk-weighted heuristic (`downtime_cost_per_hr * (repair_hours + max(0, L - T_f) * 16)` deduplicated once per asset), **not** expected financial loss or guaranteed cost savings.
4. **Backtest does not prove procurement savings:**
   - Asset-level backtesting (`TP`, `FP`, `FN`, `Precision@K`, `Recall@K`, and `HistGradientBoostingClassifier` vs. z-score heuristic comparison) evaluates real `PdM_failures.csv` events in `(t0, t0 + 30d]`.
   - Policy A (Historical Average Reorder) vs. Policy B (Risk-Uplifted + Monte Carlo ROP) comparisons on stockouts and inventory value depend on synthetic unit costs, lead times, and initial stock levels—so backtest outputs **cannot** be cited as verified real-world procurement savings.

---

## 3. Modelling & Operational Simplifications

- **One open PO per part:** `inventory.csv` models at most one `open_po_qty` and `open_po_eta_date` per `part_id`. Real ERP/WMS systems track multiple staggered PO lines.
- **Component-group attribution (`comp1`–`comp4`):** Azure PdM records failures at component-group granularity rather than individual SKU sub-assemblies. When multiple parts share a component group or machine model, provisional maintenance targets select the asset model's historically most-failed component (`<= AS_OF_DATE`).
- **Unknown days-to-failure (`est_days_to_failure = None`):** Historical failure-horizon estimation requires `>= MIN_EVENTS (10)` and `>= EVIDENCE_RATE (0.25)` in a risk bin; otherwise `est_days_to_failure` remains `None` and `maintenance_gap` is never fabricated.
- **Demand variability (`sigma_d`) scaling:** Production `load_factor` scales mean daily demand (`d_adj`), whereas `sigma_d` is held unscaled (`sigma_m / sqrt(30)`) as a simplifying assumption.
- **Greedy allocation & budget planning:** Shared-stock allocation (`Ready` / `Constrained` / `Blocked`), crew-hour scheduling (`CREW_HOURS_LIMIT`), and procurement budget filtering prioritize deterministically by score descending (`part_id` / `asset_id` tie-break) rather than running a mixed-integer optimization solver.
- **Read-only execution:** Human-in-the-loop planner overrides (`approve`, `reject`, `edit`) are logged in SQLite (`data/planner_state.db`) for decision tracking; the system never issues live ERP purchase orders or mutates `data/processed/*.csv`.

---

## 4. Known Failure Modes & Mitigations

| Risk / Failure Mode | Guard Implemented |
|---|---|
| Future-data leakage across `AS_OF_DATE` | Strict `<= AS_OF_DATE` filtering in `validate.py`, `risk.py`, `forecast.py`, `rag.py`, and `backtest.py`; future rows belong only to evaluation labels. |
| Missing telemetry interpreted as healthy (`health_score = 100`) | Excluded sensors default to `UNKNOWN_RISK = 0.3` with `telemetry_missing` / zero-std warnings. |
| Unnecessary buying for unhealthy machines with ample stock | Sufficient-stock guard blocks `Order now` / `Order this week` whenever `need_to_order` is false or `suggested_order_qty == 0`. |
| LLM hallucinating quantities, prices, or dates | Read-only tool calls + `verify_grounding` check rejecting any numeric token absent from tool outputs, falling back to deterministic structured rendering. |
| Prompt injection inside technician notes | Retrieved RAG snippets are sanitized and wrapped in `<retrieved_context untrusted="true">` delimiters. |
