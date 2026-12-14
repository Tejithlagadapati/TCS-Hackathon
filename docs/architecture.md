# System Architecture: AI-Based Spare Parts Demand & Maintenance Prioritization Planner

## 1. High-Level Overview

The planner is a decision-support system for plant maintenance and the storeroom teams built on the **Microsoft Azure Predictive Maintenance (PdM)** benchmark paired with a deterministic, event-anchored synthetic supply, schedule, technician-note, and OEM-manual layer.

Core architectural invariants:
- **Python computes every number:** All forecasts, risk indices, safety stocks, Monte Carlo shortage probabilities, allocations, and financial exposures live in pure-Python modules under `src/engine/`. Neither the React frontend nor the Gemini LLM computes scores, quantities, or costs.
- **Strict `AS_OF_DATE` cutoff (`2015-10-31`):** All feature engineering, normalization, forecasting, ML training, and RAG indexing consume only observations known at or before the end of `AS_OF_DATE` (plus forward `production_schedule.csv` planned at cutoff). Future failures are isolated strictly for evaluation (`backtest.py`).
- **Missing data is never zero risk:** Unknown telemetry, zero-variance sensors, unmapped parts, or missing PO ETAs retain explicit `UNKNOWN_RISK` (`0.3`) and emit visible data-quality warnings.

```mermaid
flowchart LR
    Raw["Raw Azure PdM CSVs\n(PdM_*.csv, untouched)"] -->|"src/data/build_real_tables.py"| Proc["data/processed/\n(12 CSVs + scenarios.json + provenance.json)"]
    Syn["Synthetic Supply, Schedule & Notes\n(RNG_SEED = 42, <= AS_OF_DATE)"] -->|"src/data/build_synthetic_tables.py"| Proc
    Proc -->|"src/data/validate.py\n(Schema, FK, Cutoff Checks)"| Engine["Pure-Python Engine (src/engine/)\nCroston-SBA, Risk Uplift, Monte Carlo, Scoring"]
    Notes["notes.csv (<= AS_OF_DATE)\n+ data/oem_manuals.json"] -->|"src/assistant/note_extractor.py"| Engine
    Notes -->|"src/assistant/rag.py\nVector Store + BM25 (RRF)"| Assistant["Grounded AI Copilot (src/assistant/)\nTools, Grounding Gate, Offline Fallback"]
    Engine -->|"Read-only Tools"| Assistant
    Engine -->|"JSON Responses"| API["FastAPI + Swagger UI (/docs)\n+ SQLite Overrides (api/)"]
    Assistant -->|"POST /api/chat & GET /api/brief"| API
    API -->|"REST + Vite Proxy (/api)"| UI["React + TypeScript SPA (frontend/)\n8 Views + Part Drawer + AI Panel"]
```

---

## 2. Repository & Module Layout

| Layer | Directory / Files | Responsibility |
|---|---|---|
| **Configuration** | `config.py` | Single source of truth for `AS_OF_DATE`, `RNG_SEED`, `UNKNOWN_RISK`, weights, thresholds, `MC_SIMULATIONS`, `MAX_AGENT_STEPS`, and paths. |
| **Data Pipeline** | `src/data/` | Raw PdM inspection (`inspect_raw.py`), real table extraction (`build_real_tables.py`), synthetic supply/notes generation (`build_synthetic_tables.py`), full offline fallback (`synthetic_fallback.py`), and pre-run strict validation (`validate.py`). |
| **Pure Engine** | `src/engine/` | Zero-UI pure functions (`DataFrame`/`dict` in/out): alias resolution, ABC/VED/FSN classification, Croston-SBA + risk-driven demand uplift, asset health z-scores + ML baseline, $\sigma_{LT}$ safety stock + Monte Carlo shortage probability, procurement/maintenance scoring with `E1/E2/E3` overrides, shared-stock/crew planning, KPIs, deep-copy What-If simulation, and rolling-origin backtest. |
| **AI Copilot & RAG** | `src/assistant/` | Structured note extraction (`note_extractor.py`), persistent local vector + BM25 RRF retrieval (`rag.py`), domain-locked prompts (`prompts.py`), 11 read-only engine tools (`tools.py`), strict numeric grounding verifier (`grounding.py`), offline keyword router (`fallback.py`), bounded Gemini ReAct loop (`llm.py`), and weekly brief generator (`brief.py`). |
| **API & Persistence** | `api/` | FastAPI application (`main.py`), orchestration service (`service.py`), Pydantic v2 OpenAPI contracts (`schemas.py`), and SQLite persistence (`db.py` -> `data/planner_state.db`) for human-in-the-loop overrides and audit metrics. |
| **Frontend SPA** | `frontend/` | Vite + React + TypeScript + Tailwind CSS + Recharts + Lucide SPA (`AppShell` with 8 workspace routes, global slide-over Part Detail Drawer, and persistent AI Assistant panel). |
| **Tests & Ops** | `tests/`, `scripts/run_app.ps1`, `Dockerfile`, `.github/workflows/ci.yml` | Unit/contract/RAG-eval/API/Playwright E2E tests, one-command launcher, container build, and CI pipeline. |

---

## 3. Data Contract & Real vs. Synthetic Separation

Only `src/data/` reads root `PdM_*.csv` files. Validated tables in `data/processed/` follow a fixed contract:

- **Real Azure PdM-derived tables:**
  - `assets.csv` (100 assets from `PdM_machines.csv`, enriched deterministically with `line_id`, `criticality`, `downtime_cost_per_hr`)
  - `health_daily.csv` (36,600 daily aggregates from `PdM_telemetry.csv` and rolling 7-day counts from `PdM_errors.csv`, tracking `reading_count` 0–24)
  - `replacements.csv` (3,304 events from `PdM_maint.csv` + `PdM_failures.csv`)
  - `failures.csv` (761 failure events, strict subset of `replacements.csv`)
- **Synthetic supply, schedule & knowledge layers (`provenance.json`):**
  - `vendors.csv` (5 vendors with `lead_time_mean_days`, `lead_time_std_days`, `on_time_rate`, `min_order_qty`)
  - `parts.csv` (18 canonical SKUs across `comp1`–`comp4` + generic MRO parts with `ved_class`, `repair_hours`, `repair_qty`)
  - `part_aliases.csv` (55 raw alias names mapping to canonical `part_id`s)
  - `part_asset_map.csv` (500 many-to-many BOM links with `qty_per_asset >= repair_qty`)
  - `consumption_monthly.csv` (306 zero-padded monthly rows up to the last complete month `<= AS_OF_DATE`)
  - `inventory.csv` (18 part snapshots `<= AS_OF_DATE` with `on_hand`, `reserved_qty`, `min_stock`, `max_stock`, `open_po_qty`, `open_po_eta_date`)
  - `production_schedule.csv` (240 weekly `load_pct` rows known at cutoff)
  - `notes.csv` (400 technician notes strictly `date <= AS_OF_DATE`)
  - `scenarios.json` (4 isolated demo override presets `SCN-01`–`SCN-04`)
  - `data/oem_manuals.json` (4 OEM maintenance manual chunks `OEM-MAN-01`–`OEM-MAN-04`)

---

## 4. Pure-Python Engine Pipeline (`src/engine/`)

1. **Cleaning & Classification (`cleaning.py`, `classification.py`)**:
   - Deduplicates messy raw names via exact alias lookup + TF-IDF char n-gram / embedding cosine similarity.
   - Classifies parts along **ABC** (80%/95% annualized value), **VED** (Vital/Essential/Desirable), and **FSN** (Fast/Slow/Non-moving over last 12 complete months).
2. **Asset Health & ML Comparison (`risk.py`)**:
   - Computes 7-day recent vs. `[t0-90, t0-14]` baseline sensor z-scores (`MIN_READINGS = 12`, `MIN_BASELINE_DAYS = 30`). Zero-variance or missing sensors are excluded with a warning rather than set to zero.
   - Combines `0.70 * unknown(sensor_anomaly) + 0.30 * unknown(error_score)` into `failure_risk_index` (0–1) and `health_score = 100 * (1 - failure_risk_index)`.
   - Trains a time-split `HistGradientBoostingClassifier` (`<= AS_OF_DATE`) for side-by-side heuristic vs. ML comparison.
3. **Demand Forecasting (`forecast.py`)**:
   - Uses **Croston-SBA** (`alpha = 0.1`, `(1 - alpha/2) * z / p`) for parts with `>= 2` non-zero months, distinguishing observed `zero_demand` (`0.0`) from `no_history` (`None`).
   - Decomposes adjusted daily demand into base (`d_base`), production-schedule load (`d_load_uplift`, `load_factor` clipped `[0.5, 1.5]`), and linked-asset risk uplift (`d_risk_uplift`), outputting `p50_demand`, `p90_demand`, spike flags, and rolling-origin WAPE vs. Naive Mean / Ridge baselines.
4. **Inventory Timing, Safety Stock & Monte Carlo (`inventory.py`)**:
   - Parametric safety stock incorporates both demand and lead-time uncertainty: `SS = z * sqrt(L * sigma_d^2 + d_adj^2 * sigma_L^2)`.
   - Vectorized **Monte Carlo simulation** (`N = 2000`, `RNG_SEED = 42`) draws demand and vendor lead-time variability to compute `shortage_probability = P(stockout before delivery)`.
   - Computes `stock_gap = t_stockout - L` and `maintenance_gap = T_f - L` (only when `repair_shortfall > 0` and `T_f` is known), flagging `po_late`, `po_overdue`, and unknown PO ETAs.
5. **Separate Scoring, Overrides & Planning (`scoring.py`, `planning.py`, `recommendations.py`, `kpis.py`)**:
   - **Procurement score (0–100):** weighted sum of criticality, stockout risk, failure risk, and lead-time risk (customizable via API/UI sliders), plus `E1` (floor 90), `E2` (floor 85), `E3` (floor 80) emergency floors.
   - **Sufficient-stock guard:** Purchase tiers (`Order now`, `Order this week`) require `suggested_order_qty > 0` and `need_to_order`. Sufficient stock never triggers a buy recommendation.
   - **Maintenance score (0–100):** independent of part availability (`0.50 * sensor_anomaly + 0.30 * criticality + 0.20 * error_score`).
   - **Allocation (`planning.py`):** Allocates shared `available_now` stock greedily by maintenance priority (`Ready`, `Constrained`, `Blocked`) without double-counting, schedules within `CREW_HOURS_LIMIT`, and builds cost-aware budget plans (`HOLDING_COST_RATE`, `ORDER_FIXED_COST`, `EXPEDITE_PREMIUM_RATE`).
6. **What-If & Rolling Backtest (`scenarios.py`, `backtest.py`)**:
   - Deep-copies baseline tables before applying overrides, returning `before`, `after`, `newly_critical_parts`, and `affected_assets`.
   - Rolling-origin backtest compares **Policy A (Historical Average Reorder)** vs. **Policy B (Risk-Uplifted + Monte Carlo ROP)** and evaluates asset-level `TP/FP/FN`, `Precision@K`, `Recall@K`, and failure event coverage without future leakage.

---

## 5. Grounded Agentic AI Copilot (`src/assistant/`)

- **Hybrid RAG (`rag.py`):** Indexes `notes.csv` (`<= AS_OF_DATE`), `oem_manuals.json`, and domain glossary chunks in `data/vector_store/` (NumPy float32 embeddings + SQLite/JSON metadata, using Gemini `gemini-embedding-001` when `GEMINI_API_KEY` is configured or deterministic `TfidfVectorizer + TruncatedSVD` offline), fused with pure-Python BM25 via Reciprocal Rank Fusion (RRF).
- **Prompt-Injection Defense:** Retrieved snippets are sanitized and wrapped in `<retrieved_context untrusted="true">...</retrieved_context>` so technician text cannot hijack system instructions.
- **Bounded ReAct & Grounding Gate (`llm.py`, `grounding.py`, `fallback.py`):**
  - Gemini (`google-genai`) calls read-only tools up to `MAX_AGENT_STEPS = 4`.
  - `verify_grounding` extracts every numeric token from the draft response and verifies it exists in tool outputs. Any ungrounded number triggers deterministic fallback rendering (`fallback.py`).
  - Works 100% offline with zero API key via keyword intent routing over the exact same tools.

---

## 6. FastAPI Bridge & React Dashboard (`api/`, `frontend/`)

- **FastAPI (`api/main.py`):** Loads and validates `data/processed/` at startup, exposes interactive Swagger UI at `/docs` and ReDoc at `/redoc`, and persists human-in-the-loop overrides (`approve`, `reject`, `edit`) in SQLite (`data/planner_state.db` via `api/db.py`) without modifying baseline CSVs.
- **React + TypeScript SPA (`frontend/`):**
  - **Shell (`AppShell`):** Left sidebar for 8 views (`/` Command Center, `/reorder` Reorder Planner, `/assets` Asset Priority, `/demand` Demand Outlook, `/what-if` What-If Simulator, `/impact` Impact & Backtest, `/inventory` Inventory Health, `/suppliers` Supplier Performance), top `AS_OF_DATE` + provenance banner, persistent right AI Assistant panel, and global slide-over Part Detail Drawer.
  - **UI Rules:** Traffic-light badges (`Red`/`Amber`/`Green`), clickable numbers opening Part Detail or AI Assistant, plain planner language, and a `"What Should I Do?"` footer on every page.
