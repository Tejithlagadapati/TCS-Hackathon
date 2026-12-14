# AI-Based Spare Parts Demand & Maintenance Prioritization Planner

An explainable, leakage-free decision-support application for **Manufacturing Problem Statement 2**, built on the **Microsoft Azure Predictive Maintenance (PdM)** benchmark paired with an event-anchored synthetic supply, schedule, technician-note, and OEM-manual layer.

- **Pure-Python Engine (`src/engine/`):** Croston-SBA intermittent demand forecasting with production-load & asset-risk uplift, sensor z-score + `HistGradientBoostingClassifier` health scoring, $\sigma_{LT}$ safety stock, vectorized `N = 2000` Monte Carlo shortage simulation, separate maintenance vs. procurement scoring (`E1`/`E2`/`E3` overrides + sufficient-stock guard), deep-copy What-If scenarios, and rolling-origin backtesting.
- **Grounded Agentic AI Copilot (`src/assistant/`):** Persistent local vector store + pure-Python BM25 Hybrid RAG (`RRF`) over technician notes (`<= AS_OF_DATE`) and OEM manuals, bounded Gemini ReAct tool calling (`MAX_AGENT_STEPS = 4`), strict numeric grounding gate (`verify_grounding`), prompt-injection delimiters, and 100% offline keyword fallback.
- **FastAPI + Swagger UI (`api/`):** OpenAPI docs at `/docs`, typed Pydantic v2 schemas, and SQLite persistence (`data/planner_state.db`) for human-in-the-loop planner overrides.
- **React + TypeScript Dashboard (`frontend/`):** 8 workspace views (`Command Center`, `Reorder Planner`, `Asset Priority`, `Demand Outlook`, `What-If Simulator`, `Impact & Backtest`, `Inventory Health`, `Supplier Performance`), global slide-over **Part Detail Drawer**, and persistent **AI Assistant Panel** — with zero client-side math.

> **Important Provenance & Caveat:** Equipment telemetry, errors, maintenance, and failure timestamps come from the public Azure PdM dataset (`PdM_*.csv`, cutoff `AS_OF_DATE = 2015-10-31`). Vendors, part costs, inventory snapshots, production schedules, technician notes, and OEM manual chunks are deterministically generated (`RNG_SEED = 42`). Scores are heuristic indices, not calibrated probabilities. See [docs/limitations.md](docs/limitations.md).

---

## Quickstart

### 1. Environment Setup (`.env`)

Create a `.env` file in the project root if you want live Gemini reasoning and embeddings (optional—everything runs offline with deterministic SVD + keyword fallback if omitted):

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.8-flash
```

### 2. Install Dependencies

```powershell
pip install -r requirements.txt  # or install fastapi, uvicorn, pandas, numpy, scikit-learn, pydantic, python-dotenv, google-genai, pytest, playwright
npm --prefix frontend install
```

### 3. One-Command Run (FastAPI + React SPA)

```powershell
.\scripts\run_app.ps1
```

Or run backend and frontend in separate terminals:

```powershell
# Terminal 1: FastAPI backend + Swagger UI
uvicorn api.main:app --reload --port 8000

# Terminal 2: Vite React frontend (proxies /api -> http://127.0.0.1:8000)
npm --prefix frontend run dev -- --port 5173
```

- **Dashboard UI:** `http://127.0.0.1:5173`
- **Swagger UI (OpenAPI):** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`

---

## Running Tests & Verification

```powershell
# Full unit, contract, engine, RAG eval, API, and Playwright E2E suite
pytest -v

# Frontend production build check
npm --prefix frontend run build
```

---

## Documentation

- [docs/METHODOLOGY.md](docs/METHODOLOGY.md) — Authoritative mathematical formulas, thresholds, and edge cases
- [docs/architecture.md](docs/architecture.md) — End-to-end architecture, module map, and data contract
- [docs/limitations.md](docs/limitations.md) — Real vs. synthetic provenance, heuristic caveats, and safeguards
- [docs/demo_script.md](docs/demo_script.md) — Walkthrough of Situations #1–#12 (spotlighting #3, #4, #5, #12)
- [docs/learning_notes.md](docs/learning_notes.md) — Plain-language explanations of design decisions
