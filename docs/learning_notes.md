# Learning Notes: Building the AI Spare Parts & Maintenance Planner

Plain-language notes capturing what each layer does, why key design choices were made, and what breaks if those invariants are violated.

---

## 1. Real Events vs. Synthetic Supply Layer (`src/data/`)

**What was built:**
- `src/data/inspect_raw.py` verifies the 5 raw Microsoft Azure Predictive Maintenance CSVs (`PdM_machines.csv` 100 rows, `PdM_telemetry.csv` 876,100 hourly rows, `PdM_errors.csv` 3,919 rows, `PdM_maint.csv` 3,286 rows, `PdM_failures.csv` 761 rows) without editing them.
- `src/data/build_real_tables.py` extracts `assets.csv`, `health_daily.csv` (36,600 daily rows with `reading_count` 0–24 and rolling 7-day error counts), `replacements.csv` (3,304 rows), and `failures.csv` (761 rows, strict subset of replacements).
- `src/data/build_synthetic_tables.py` generates event-anchored spare parts, vendor lead times, aliases, BOM mappings, zero-padded monthly consumption, inventory snapshots, weekly production schedules, technician notes (`<= AS_OF_DATE`), and isolated demo scenarios (`scenarios.json`).
- `src/data/synthetic_fallback.py` reproduces the full schema offline if raw Azure CSVs are absent, tagging `provenance.json` as `"synthetic"`.
- `src/data/validate.py` cleans exact duplicates and rejects negative numbers, broken foreign keys, `reserved_qty > on_hand`, `min_stock > max_stock`, or any note/snapshot past `AS_OF_DATE`.

**Why it matters:**
A real factory has equipment telemetry and work orders, while spare-part inventory and vendor lead times live in ERP tables. Anchoring synthetic part consumption to real `PdM_maint` timestamps avoids arbitrary fake demand while keeping real vs. synthetic boundaries transparent.

---

## 2. Pure-Python Engine & Leakage-Free Cutoff (`src/engine/`)

**What was built:**
- **Cleaning & Classification (`cleaning.py`, `classification.py`):** Merges messy storeroom aliases (`6205 BRG` -> `PRT-101`) using exact match + character n-gram TF-IDF cosine similarity, and classifies parts by ABC (value), VED (criticality), and FSN (turnover speed).
- **Asset Health (`risk.py`):** Compares the last 7 days of telemetry against `[t0-90, t0-14]` baseline windows (requiring `>= 12` readings/day and `>= 30` baseline days). Zero-variance or missing sensors are **excluded** and fallback to `UNKNOWN_RISK = 0.3` with warnings, rather than falsely reporting `health_score = 100`. A time-split `HistGradientBoostingClassifier` (`<= AS_OF_DATE`) is trained alongside the heuristic z-score for transparent comparison.
- **Demand Forecast (`forecast.py`):** Implements **Croston-SBA** (`(1 - alpha/2) * z / p`, `alpha = 0.1`) for intermittent spare-part demand, distinguishing an observed `0` demand history from `no_history` (brand-new SKU). Daily demand is decomposed into `d_base` + production-schedule `d_load_uplift` (`load_factor` clipped `[0.5, 1.5]`) + linked-asset `d_risk_uplift`.
- **Inventory & Monte Carlo (`inventory.py`):** Incorporates vendor lead-time variability ($\sigma_{LT}$) in safety stock and runs `N = 2000` vectorized Monte Carlo draws (`RNG_SEED = 42`) to estimate `shortage_probability`. Tracks two separate gaps: `stock_gap` (normal usage depletion vs. lead time) and `maintenance_gap` (imminent repair horizon vs. lead time, only if a repair shortfall exists).
- **Separate Priorities & Guards (`scoring.py`, `planning.py`, `kpis.py`):**
  - *Maintenance priority* depends only on machine health and criticality—never on whether a part is in stock.
  - *Procurement priority* combines criticality, stockout risk, failure risk, and lead-time risk with `E1`/`E2`/`E3` emergency overrides—but a **sufficient-stock guard** prevents recommending a purchase just because a machine is unhealthy if storeroom stock already covers demand.
  - Shared inventory is allocated greedily (`Ready` / `Constrained` / `Blocked`) without double-counting the same spare across two machines.
- **What-If & Backtest (`scenarios.py`, `backtest.py`):** Scenario overrides deep-copy baseline DataFrames so sliders never pollute baseline tables. Rolling-origin backtests compare **Policy A (Historical Average)** vs. **Policy B (Risk-Uplifted + Monte Carlo ROP)** strictly without future data leakage.

**Why it matters:**
Separating *which machine needs attention* from *what the storeroom needs to buy* solves the classic maintenance trap of either over-ordering parts for unhealthy machines that already have spares, or blocking urgent maintenance planning when stock is short.

---

## 3. Grounded Agentic AI Copilot (`src/assistant/`)

**What was built:**
- **Structured Note Extraction (`note_extractor.py`) & Hybrid RAG (`rag.py`):** Extracts `failure_mode`, `part_hint`, and `severity` from technician notes (`<= AS_OF_DATE`) and indexes notes + `oem_manuals.json` into a persistent local vector store (`data/vector_store/`) fused with pure-Python BM25 via Reciprocal Rank Fusion (RRF). Retrieved snippets are wrapped in `<retrieved_context untrusted="true">` tags to block prompt injection.
- **Bounded Tool Loop & Grounding Gate (`llm.py`, `tools.py`, `grounding.py`, `fallback.py`, `brief.py`):** Gemini (`google-genai`) invokes up to `MAX_AGENT_STEPS = 4` read-only tools. `verify_grounding` checks every numeric token in the LLM draft against tool outputs and falls back to deterministic structured rendering if any ungrounded number appears. Without `GEMINI_API_KEY`, the keyword-intent fallback runs 100% offline.

**Why it matters:**
In industrial planning, an LLM inventing a reorder quantity (`50` instead of `5`) or a unit cost causes real financial damage. Deterministic tool execution + strict numeric verification makes the assistant explainable and safe.

---

## 4. FastAPI, SQLite Overrides & React SPA (`api/`, `frontend/`)

**What was built:**
- **FastAPI + SQLite (`api/`):** Exposes typed OpenAPI `/docs`, `/redoc`, and REST endpoints while persisting human planner approvals, rejections, and quantity edits in `data/planner_state.db` (`api/db.py`), keeping `data/processed/*.csv` immutable.
- **React + TypeScript SPA (`frontend/`):** Renders 8 workspace views plus a global slide-over **Part Detail Drawer** and persistent **AI Assistant Panel**, with zero client-side financial or forecasting math.

**Why it matters:**
Planners can inspect why an item is flagged, test a supplier delay in What-If, log an override decision with a reason, and trace every number back to Python calculations and `[NOTE-...]` / `[OEM-MAN-...]` sources.
