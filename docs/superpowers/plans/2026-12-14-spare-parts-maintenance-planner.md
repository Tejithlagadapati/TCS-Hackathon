# AI-Based Spare Parts Demand & Maintenance Prioritization Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an end-to-end, explainable Spare Parts Demand & Maintenance Prioritization Planner on top of the Azure PdM dataset (`PdM_*.csv`) and deterministic synthetic supply/notes layers, with a **React + TypeScript dashboard**, a **FastAPI backend bridge**, and a **Gemini-powered grounded AI chatbot**.

**Architecture:** Pure-Python deterministic engine (`src/engine/`) computes all forecasts (Croston-SBA), asset health indices, lead-time gaps, safety stocks/ROPs, and separate maintenance vs. procurement priority scores as of a strict `AS_OF_DATE` cutoff—with zero UI/API imports. A **domain-specialized Agentic GenAI assistant** (`src/assistant/`) runs a bounded multi-step Gemini function-calling (ReAct) loop (`MAX_AGENT_STEPS = 4`) tuned exclusively for Manufacturing Spare Parts & Maintenance Planning—combining a domain-locked system prompt & glossary (`prompts.py`), Hybrid RAG over technician notes and OEM manuals (`rag.py`), read-only engine tools (`tools.py`), strict numeric grounding (`grounding.py`), and an offline keyword fallback (`fallback.py`). A lightweight FastAPI layer (`api/`) exposes read-only JSON endpoints to a Vite + React + TypeScript dashboard (`frontend/`). *(User preference overrides `AGENTS.md`'s default Streamlit UI with React + FastAPI while preserving all Python-only math and data-contract rules.)*

**Tech Stack:**
- **Engine & Data:** Python 3.11+ (3.14 installed), `pandas`, `numpy`, `scikit-learn` (entity resolution + TF-IDF/BM25 hybrid retrieval), `pytest`, `python-dotenv`
- **AI Chatbot:** `google-genai` (Gemini API via `GEMINI_API_KEY`, default `gemini-3.8-flash` / configurable `GEMINI_MODEL`) + offline keyword fallback
- **API Bridge:** `fastapi`, `uvicorn`
- **Frontend:** Node 24+, Vite, React, TypeScript, Tailwind CSS, `recharts`, `lucide-react`

**Spec:** [AGENTS.md](../../../AGENTS.md) and [docs/METHODOLOGY.md](../../METHODOLOGY.md) (authoritative for all formulas, thresholds, data contracts, and edge cases).

## Global Constraints

- **Python computes every number:** The Gemini LLM and React UI only retrieve, display, and explain computed tool outputs; neither ever computes scores, forecasts, quantities, or costs.
- **No future-data leakage:** All engine computations use timestamps `<= AS_OF_DATE` (`2015-10-31` default, confirmed against real PdM dates); future planned schedules known at cutoff are allowed; future failures are evaluation labels only.
- **Missing information is not zero risk:** Use `UNKNOWN_RISK = 0.3` from `config.py` and attach visible data-quality warnings; never convert missing inventory to `0`.
- **Honest labelling:** Scores are heuristic indices (0–100 / 0–1), not calibrated probabilities; downtime exposure is a heuristic, not expected loss.
- **Pure engine boundary:** `src/engine/` modules MUST have zero `fastapi` or UI imports and accept/return DataFrames/dicts.
- **Raw data immutability:** Only `src/data/` reads root `PdM_*.csv` files; raw files are never edited.
- **Secrets & read-only assistant:** Read `GEMINI_API_KEY` from environment variables (`.env`), never hardcode keys; the assistant never places purchase orders or modifies inventory.
- **Reproducibility:** `RNG_SEED = 42` for all synthetic generation; deterministic tie-breaks by `part_id` or `asset_id`.
- **What-if & backtest isolation:** All scenario overrides and backtests operate on deep copies and never mutate baseline data.

## Review Focus

1. **Missing telemetry & zero sensor std:** Assets with `< MIN_READINGS (12)` per day, `< MIN_BASELINE_DAYS (30)` baseline days, or `std_base ~ 0` must exclude the affected sensor with a warning and use `UNKNOWN_RISK (0.3)`—never divide by zero or report `health_score = 100`.
2. **Observed zero demand vs. no history:** A part with an all-zero monthly history produces `d = 0`, `days_of_cover = None`, `stock_gap = None`, and `dep_risk = 0`; a new SKU with `0` months of history flags `no_history` and sets `dep_risk = UNKNOWN_RISK` while still evaluating vital minimum stocking.
3. **PO timing & unknown ETA:** A PO with `eta > t_dry` (`po_late`) does not prevent stockout (`t_stockout = t_dry`); an overdue PO (`eta < t0`) assumes `OVERDUE_PO_DELAY_DAYS = 7` with `po_overdue`; an unknown ETA is excluded from `IP(H)` with a warning.
4. **Sufficient-stock guard & overrides:** Emergency overrides (`E1`/`E2`/`E3`) set score floors (`90`/`85`/`80`), but no purchase tier (`Order now` / `Order this week`) may be assigned when `suggested_order_qty == 0` or stock is sufficient.
5. **Leakage, grounding & deep-copy isolation:** Modifying rows after `AS_OF_DATE` must not alter `AS_OF_DATE` rankings; `simulate_scenario` must leave baseline DataFrames unchanged; `verify_grounding` must reject any number in a Gemini response that is absent from tool results.

---

### Task 1: Project Config & Raw Inspection (`config.py`, `src/data/inspect_raw.py`) [COMPLETED in `d7baa17`]

**Files:**
- Created: `config.py`, `src/__init__.py`, `src/data/__init__.py`, `src/data/inspect_raw.py`

- [x] **Completed:** Centralized all thresholds, weights, and `AS_OF_DATE = "2015-10-31"`, `RNG_SEED = 42` in `config.py`, and implemented raw Azure PdM inspection.

---

### Task 2: Real Tables, Synthetic Supply Layer & Strict Validation (`src/data/`) [COMPLETED in `d7baa17`]

**Files:**
- Created: `src/data/build_real_tables.py`, `src/data/build_synthetic_tables.py`, `src/data/synthetic_fallback.py`, `src/data/validate.py`
- Test: `tests/test_data_contract.py`

- [x] **Completed:** Built `data/processed/*` tables, `oem_manuals.json`, `scenarios.json`, `provenance.json`, and strict validation (`tests/test_data_contract.py` passing).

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
from src.engine.forecast import croston_sba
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
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `classification.py`, `cleaning.py`, and `forecast.py`**

Implement ABC/VED/FSN rules, Croston-SBA (`(1 - alpha/2) * z / p`), fallbacks, production-load adjustment, and WAPE calculation per `docs/METHODOLOGY.md` sections 1–2.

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
  - `score_asset_health(assets_df, health_daily_df, as_of_date: str) -> pd.DataFrame` (`sensor_anomaly`, `error_score`, `failure_risk_index`, `health_score`, `top_factors`, `warnings`, `est_days_to_failure=None`).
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

Implement `docs/METHODOLOGY.md` sections 3, 5, and 6 (including zero-std sensor exclusion, MOQ & `max_stock` cap, and `po_overdue` / `po_late` / unknown-ETA rules).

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

Assert that sufficient stock (`available=50`, `need_to_order=False`) never triggers a purchase tier even when linked asset risk is `0.9`, and that `E1` override fires for vital (`VED='V'`) zero-stock parts with active linked assets and no PO within 7 days.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scoring_and_planning.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `scoring.py`, `recommendations.py`, `planning.py`, and `kpis.py`**

Implement `docs/METHODOLOGY.md` sections 7–10, deterministic tie-breaks, and schema-compliant recommendation builders.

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

Assert that `simulate_scenario` leaves baseline DataFrames untouched and that mutating telemetry/failures after `AS_OF_DATE` produces identical `AS_OF_DATE` rankings.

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

### Task 7: P2 Domain-Specialized Agentic GenAI Chatbot, Hybrid RAG & Weekly Brief (`src/assistant/`)

**Files:**
- Create: `src/assistant/__init__.py`
- Create: `src/assistant/prompts.py`
- Create: `src/assistant/rag.py`
- Create: `src/assistant/tools.py`
- Create: `src/assistant/grounding.py`
- Create: `src/assistant/fallback.py`
- Create: `src/assistant/llm.py`
- Create: `src/assistant/brief.py`
- Test: `tests/test_assistant.py`

**Interfaces:**
- Consumes: `src/engine/*`, `notes.csv` (`<= AS_OF_DATE`), `oem_manuals.json`, env vars `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.8-flash`).
- Produces:
  - `prompts.py`: Domain-locked **Maintenance & Stores Planning Copilot** system instruction (`SYSTEM_PROMPT`), manufacturing glossary (VED, ABC, FSN, Croston-SBA, Lead-Time Gap, `E1`/`E2`/`E3` overrides, `AS_OF_DATE` cutoff), curated domain few-shot examples, and off-topic scope guard (`is_in_domain_scope(query: str) -> bool` / polite refusal for non-planner queries).
  - `HybridRetriever` (`rag.py`): BM25/exact part-ID + TF-IDF cosine similarity + metadata filter on `asset_id`/`part_id`/`comp_group`, returning citations `[NOTE-...]` / `[OEM-MAN-...]`.
  - Tool functions (`tools.py`): `get_dashboard_summary()`, `get_shortages()`, `get_procurement_priorities()`, `get_maintenance_priorities()`, `get_part_details(part_id)`, `get_asset_details(asset_id)`, `explain_recommendation(part_id)`, `get_budget_plan(budget)`, `simulate_scenario(parameters)`, `search_knowledge_base(query, asset_id, part_id)`, `generate_weekly_brief()`.
  - `verify_grounding(answer_text: str, tool_results: dict | list) -> tuple[bool, list[str]]` (extracts every numeric token in `answer_text` and rejects if any number is absent from collected tool results across all agent steps, falling back to deterministic rendering).
  - `answer_query(query: str, state: dict, history: list[dict] | None = None) -> dict` (runs a bounded multi-step Gemini ReAct / function-calling loop up to `MAX_AGENT_STEPS = 4` using `google-genai` when `GEMINI_API_KEY` is set, logging `agent_steps` / tools called, and verifying every number via `verify_grounding`; falls back seamlessly to `answer_query_offline` when `GEMINI_API_KEY` is missing or grounding fails).

- [ ] **Step 1: Write the failing tests**

```python
from src.assistant.grounding import verify_grounding
from src.assistant.fallback import answer_query_offline
from src.assistant.prompts import build_system_prompt

def test_system_prompt_locks_domain_and_rules():
    prompt = build_system_prompt("2015-10-31")
    assert "2015-10-31" in prompt
    assert "never compute" in prompt.lower() or "tool" in prompt.lower()

def test_grounding_rejects_ungrounded_number():
    ok, ungrounded = verify_grounding("Reorder 999 units immediately.", {"suggested_order_qty": 12})
    assert ok is False
    assert "999" in ungrounded

def test_offline_assistant_works_without_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    res = answer_query_offline("Which parts have shortages?", state=...)
    assert res["grounded"] is True
    assert "citations" in res
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_assistant.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `prompts.py`, `rag.py`, `tools.py`, `grounding.py`, `fallback.py`, `llm.py`, and `brief.py`**

Implement domain-specialized system prompt + few-shot calibration + scope guard (`prompts.py`), Hybrid RAG (`rag.py`), deterministic tool wrappers (`tools.py`), strict numeric grounding check (`grounding.py`), offline keyword router (`fallback.py`), bounded multi-step Gemini agentic loop (`llm.py` using `google-genai` + `GEMINI_API_KEY`), and weekly brief/PR draft generator (`brief.py`).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_assistant.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/assistant/ tests/test_assistant.py
git commit -m "feat: add domain-specialized agentic Gemini chatbot, hybrid RAG, and grounding"
```

---

### Task 8: FastAPI Backend Bridge (`api/`)

**Files:**
- Create: `api/__init__.py`
- Create: `api/schemas.py`
- Create: `api/main.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `src/data/validate.py`, `src/engine/*`, `src/assistant/*`.
- Produces: FastAPI app with CORS for Vite (`http://localhost:5173`) and endpoints:
  - `GET /api/health` (provenance source, `as_of_date`, `gemini_configured` boolean—never exposes key)
  - `GET /api/dashboard` (KPIs, shortage alerts, top procurement & maintenance rows, warnings)
  - `GET /api/parts` and `GET /api/parts/{part_id}` (forecast history + P50/variability, stock vs. lead-time gap, exposed assets)
  - `GET /api/priorities` (procurement + maintenance lists, planner override state, optional `budget` & `crew_hours` query params)
  - `POST /api/overrides` (record planner approve/reject override in memory)
  - `GET /api/backtest` (historical backtest metrics)
  - `GET /api/scenarios` and `POST /api/simulate` (deep-copy what-if simulation)
  - `POST /api/chat` (Gemini grounded AI chatbot with `query` + `history`, returning `answer`, `grounded`, `mode`, `citations`, `tool_results`)
  - `GET /api/brief` (weekly brief + purchase-request draft)

- [ ] **Step 1: Write the failing test**

```python
from fastapi.testclient import TestClient
from api.main import app

def test_api_health_and_dashboard():
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert "as_of_date" in r.json()
    d = client.get("/api/dashboard")
    assert d.status_code == 200
    assert "kpis" in d.json()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_api.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `api/schemas.py` and `api/main.py`**

Load & validate `data/processed/` once on startup into app state; delegate all calculations to `src/engine/` and `src/assistant/`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_api.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add api/ tests/test_api.py
git commit -m "feat: add FastAPI backend bridge for React dashboard and Gemini chatbot"
```

---

### Task 9: React + TypeScript Dashboard & AI Chatbot (`frontend/`)

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`
- Create: `frontend/src/api/client.ts` (typed fetch wrapper for `/api/*`)
- Create: `frontend/src/types/planner.ts` (TypeScript interfaces matching `api/schemas.py`)
- Create: `frontend/src/App.tsx` (top navigation, synthetic-data provenance banner, 4 views)
- Create: `frontend/src/pages/CommandCenter.tsx` (KPI cards, shortage alerts, top procurement vs. maintenance risk charts)
- Create: `frontend/src/pages/PartDetail.tsx` (part selector, Croston-SBA forecast & variability chart, stock vs. lead-time gap bar, BOM exposed assets)
- Create: `frontend/src/pages/PlannerTable.tsx` (separate Procurement & Maintenance priority tables, approve/reject overrides, budget & crew-hour constraint sliders, backtest metrics)
- Create: `frontend/src/pages/AssistantAndWhatIf.tsx` (Gemini AI Chatbot with citation chips + grounding badge + quick prompts, weekly brief generator, and interactive What-If scenario simulator)

**Interfaces:**
- Consumes: `http://127.0.0.1:8000/api/*` (proxied via Vite `/api` proxy).
- Produces: Production-buildable React + TypeScript SPA with zero client-side math (all numbers come from FastAPI/Python).

- [ ] **Step 1: Scaffold Vite + React + TypeScript + Tailwind + Recharts in `frontend/`**

Run: `npm create vite@latest frontend -- --template react-ts` and install `recharts`, `lucide-react`, `tailwindcss`, `@tailwindcss/vite`.

- [ ] **Step 2: Implement typed API client, shared layout with provenance banner, and the 4 dashboard pages**

Ensure responsive layout at both desktop (`1280x800`) and mobile (`390x844`), clear heuristic/synthetic disclaimers, and an interactive Gemini AI chat drawer/page showing `grounded` status and `[NOTE-...]` / `[OEM-MAN-...]` citations.

- [ ] **Step 3: Build & verify end-to-end**

Run `npm --prefix frontend run build` (must exit 0 with zero TypeScript/Vite errors).
Run `pytest -v` (all backend/engine/assistant/API tests pass).
Start FastAPI (`uvicorn api.main:app`) + Vite (`npm --prefix frontend run dev`) and verify all 4 views + AI chatbot in Playwright at `1280x800` and `390x844` with zero console/runtime errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/
git commit -m "feat: add React + TypeScript planner dashboard and Gemini AI chatbot UI"
```

---

### Task 10: Documentation & Final Review (`docs/`)

**Files:**
- Create: `docs/architecture.md`
- Create: `docs/limitations.md`
- Create: `docs/demo_script.md`
- Create: `docs/learning_notes.md`
- Modify: `README.md` (add quickstart for FastAPI + React + `.env` `GEMINI_API_KEY`)

- [ ] **Step 1: Write `docs/{architecture,limitations,demo_script,learning_notes}.md` and update `README.md`**

Document real vs. synthetic provenance, heuristic caveats, React + FastAPI + Gemini architecture, and the 5-step hackathon demo flow.

- [ ] **Step 2: Run full verification**

Run `pytest -v` and `npm --prefix frontend run build` and confirm all checks pass.

- [ ] **Step 3: Commit**

```bash
git add docs/ README.md
git commit -m "docs: add architecture, limitations, demo script, and learning notes"
```
