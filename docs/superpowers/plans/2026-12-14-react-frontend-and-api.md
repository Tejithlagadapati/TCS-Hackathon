# React Dashboard, FastAPI Bridge & Persistent AI Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a single-page **React + TypeScript** decision-support dashboard with a **left navigation sidebar**, **slide-over Part Detail drill-down**, and a **persistent right-hand Gemini Agentic AI Chat Panel**, backed by a **FastAPI** layer over the pure-Python engine (`src/engine/`) and assistant (`src/assistant/`).

**Architecture:** A single-app shell (`AppShell`) renders a left sidebar for the 8 workspace views (3 Must-Have + 3 Should-Have + 2 Nice-to-Have), a main content canvas where every screen ends with a plain-language **"What Should I Do?"** action card, a slide-over **Part Detail Drawer** (Dashboard #5) triggered by clicking any part row or clickable metric, and a **Persistent Right AI Assistant Panel** (Dashboard #9) connected to `POST /api/chat`. All numbers, charts, and simulations are computed in Python (`src/engine/`) and served as JSON by `api/main.py`.

**Tech Stack:**
- **Backend API:** `fastapi`, `uvicorn`, `pydantic` (wrapping `src/data/validate.py`, `src/engine/*`, `src/assistant/*`)
- **Frontend:** Vite, React 19, TypeScript, Tailwind CSS (`@tailwindcss/vite`), `recharts` (heatmaps, P50/P90 bands, sensor trends, lead-time timelines), `lucide-react`

**Spec:** [AGENTS.md](../../../AGENTS.md), [docs/METHODOLOGY.md](../../METHODOLOGY.md), and [2026-12-14-spare-parts-maintenance-planner.md](./2026-12-14-spare-parts-maintenance-planner.md).

## Global Constraints

- **Zero frontend math:** React never computes forecasts, risk scores, stock gaps, reorder quantities, or costs; it only renders API responses and sends user filter/override/what-if inputs.
- **Honest heuristic labelling:** Display scores as heuristic indices (0–100 / 0–1) and downtime exposure as heuristic exposure—never claim calibrated probabilities or guaranteed savings.
- **Traffic-light visual system:** Consistent Red (`critical` / `Order now` / `Blocked`), Amber (`warning` / `Order this week` / `Constrained`), and Green (`healthy` / `Monitor` / `Ready`) badges across all 10 dashboards.
- **Clickable numbers & plain language:** Every KPI, shortage count, and table row is clickable (opens **Part Detail Drawer** or asks the **AI Assistant** *"Why?"*); avoid ML jargon in UI labels.
- **Responsive layout:** Desktop (`1280x800+`) shows Left Sidebar + Main Canvas + Right Chat Panel; Mobile (`390x844`) collapses Sidebar into a drawer and Chat Panel into a toggleable sheet with zero horizontal overflow.

## Review Focus

1. **Human-in-the-loop overrides:** Approving, rejecting, or editing a reorder quantity in **Reorder Planner (#2)** must persist in API state, update the session's action summary, and never silently mutate `data/processed/*.csv`.
2. **Part Detail Drawer (#5) from any screen:** Clicking a part ID or clickable number in **Command Center (#1)**, **Reorder Planner (#2)**, **Asset Priority (#4)**, **Inventory Health (#6)**, or **Supplier Performance (#7)** must open the same Part Detail drawer with stock-vs-lead-time timeline and `[NOTE-...]` / `[OEM-MAN-...]` citations.
3. **What-If isolation (#8):** Running vendor delay (`+10d`), demand spike (`+20%`), or expedite simulations must display before/after deltas without altering baseline Command Center or Reorder Planner numbers.
4. **AI Chat grounding (#9):** Every numeric claim in the chat panel displays a `Grounded` badge and clickable citation chips; clicking *"Ask AI why"* on any row pre-fills and sends a grounded query.
5. **All 12 Main Situations reachable:** Demo scenarios #1–#12 (especially **#3 Asset at risk + part unavailable**, **#4 Vendor delay**, **#5 Overstock**, and **#12 Why/What-If**) are directly triggerable from UI controls and quick-prompt chips.

---

## Layout & Navigation Map (10 Dashboards)

| Priority | Dashboard | Route / Nav Item | Key Situations Covered |
|---|---|---|---|
| **Must** | 1. Command Center | `/` (Landing) | #1 Imminent stockout, #2 Deteriorating asset, #3 Worst-case escalation |
| **Must** | 2. Reorder Planner | `/reorder` | #1 Stockout, #3 Escalation, #10 Slow-moving critical, #11 Alias-merged view |
| **Must** | 4. Asset Priority | `/assets` | #2 Sensor drift, #7 Limited crew capacity, #8 Shutdown window |
| **Must** | 5. Part Detail | *Slide-over Drawer* | #3 Alternatives/expedite, #9 Repeat failure RAG, #12 "Why?" |
| **Must** | 9. AI Assistant | *Persistent Right Panel* | #9 Repeat failure notes, #12 "Why?" & "What-if?" with citations |
| **Should** | 3. Demand Outlook | `/demand` | #6 Demand spike, #8 Production schedule load factor, #10 Slow-moving |
| **Should** | 8. What-If Simulator | `/what-if` | #4 Vendor delay, #6 Demand spike, #8 Schedule change, #12 What-if |
| **Should** | 10. Impact & Backtest | `/impact` | Backtest TP/FP/FN, Precision@K, WAPE, RAG citation coverage |
| **Nice** | 6. Inventory Health | `/inventory` | #5 Overstock / dead stock, capital tied up, ABC-VED matrix |
| **Nice** | 7. Supplier Performance | `/suppliers` | #4 Vendor delay, lead-time variability, on-time rate, exposed parts |

---

### Task F1: FastAPI Endpoints for All 10 Dashboards (`api/`)

**Files:**
- Create: `api/__init__.py`
- Create: `api/schemas.py`
- Create: `api/main.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `src/data/validate.py`, `src/engine/*`, `src/assistant/*`.
- Produces REST endpoints:
  - `GET /api/health` (`as_of_date`, `provenance_source`, `gemini_configured`, `warnings`)
  - `GET /api/dashboard` (KPIs, line × criticality risk heatmap matrix, top 5 urgent actions, stockout/downtime trend)
  - `GET /api/parts` & `GET /api/parts/{part_id}` (stock vs. lead-time timeline, linked assets & risks, monthly usage history, AI explanation + RAG citations, substitute parts, alias merge provenance)
  - `GET /api/priorities` (procurement + maintenance lists with `budget` & `crew_hours` params, planner override state, alert feed)
  - `POST /api/overrides` (`part_id`, `action`: `approve | reject | edit`, `edited_qty`, `note`)
  - `GET /api/demand` (P50/P90-band forecast series, actual vs. predicted, demand by category/line, spike flags, WAPE)
  - `GET /api/assets/{asset_id}` (sensor trends, 7-day errors, top contributing factors, required parts & stock status)
  - `GET /api/inventory-health` (overstock/dead-stock list, capital tied up, ABC × VED counts, ROP vs. stock gap)
  - `GET /api/suppliers` (vendor lead-time mean vs. std, on-time rate, exposed parts & assets)
  - `GET /api/backtest` (TP/FP/FN, precision@K, recall@K, WAPE, RAG grounding stats)
  - `GET /api/scenarios` & `POST /api/simulate` (preset scenarios from `scenarios.json` + custom overrides `vendor_delay_days`, `demand_multiplier`, `order_qty_override`, `expedite`)
  - `POST /api/chat` (`query`, `history` -> `answer`, `grounded`, `mode`, `agent_steps`, `citations`, `mini_chart`)
  - `GET /api/brief` (weekly brief + purchase-request draft)

- [ ] **Step 1: Write failing API tests (`tests/test_api.py`)**

Test `/api/health`, `/api/dashboard`, `/api/priorities`, `/api/parts/{part_id}`, `/api/overrides`, `/api/simulate`, and `/api/chat`.

- [ ] **Step 2: Run `pytest tests/test_api.py -v` to verify failure**
- [ ] **Step 3: Implement `api/schemas.py` and `api/main.py`**
- [ ] **Step 4: Run `pytest tests/test_api.py -v` to verify pass**
- [ ] **Step 5: Commit `api/` and `tests/test_api.py`**

---

### Task F2: Frontend App Shell, Design Tokens & Persistent Layout (`frontend/`)

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`, `frontend/src/index.css`
- Create: `frontend/src/types/planner.ts`
- Create: `frontend/src/api/client.ts`
- Create: `frontend/src/components/AppShell.tsx` (Left Sidebar + Top Provenance/AS_OF_DATE Bar + Main Canvas + Persistent Right Chat Panel)
- Create: `frontend/src/components/StatusBadge.tsx` (Traffic-light badges: Red / Amber / Green)
- Create: `frontend/src/components/ActionFooter.tsx` (*"What Should I Do?"* bottom action card)

- [ ] **Step 1: Initialize Vite + React + TypeScript + Tailwind + Recharts + Lucide**

Run: `npm create vite@latest frontend -- --template react-ts` and install `recharts`, `lucide-react`, `tailwindcss`, `@tailwindcss/vite`; configure `/api` proxy in `vite.config.ts` to `http://127.0.0.1:8000`.

- [ ] **Step 2: Implement `types/planner.ts`, `api/client.ts`, `StatusBadge.tsx`, `ActionFooter.tsx`, and `AppShell.tsx`**

Include synthetic-data provenance banner, `AS_OF_DATE` pill, responsive mobile sidebar/chat toggles, and global `selectedPartId` state so any page can open the **Part Detail Drawer**.

- [ ] **Step 3: Run `npm --prefix frontend run build` to verify TypeScript & Vite compile cleanly**
- [ ] **Step 4: Commit `frontend/` scaffold and shell**

---

### Task F3: Must-Have Dashboards — Command Center (#1), Reorder Planner (#2) & Asset Priority (#4)

**Files:**
- Create: `frontend/src/pages/CommandCenter.tsx` (KPI cards, Line × Criticality Risk Heatmap, Top 5 Urgent Actions, Stockout/Downtime Trend)
- Create: `frontend/src/pages/ReorderPlanner.tsx` (Ranked table with shortage risk, lead-time gap, suggested qty/cost, filters by criticality/vendor/line, **Approve / Reject / Edit** buttons, Alert Feed)
- Create: `frontend/src/pages/AssetPriority.tsx` (Ranked asset list, sensor trend chart, top contributing factors, required parts & availability status, crew-capacity slider)

- [ ] **Step 1: Implement `CommandCenter.tsx`, `ReorderPlanner.tsx`, and `AssetPriority.tsx`**

Make every KPI number and table row clickable (`onSelectPart(partId)` or `onAskAI(prompt)`), apply traffic-light colors, and end each page with `ActionFooter`.

- [ ] **Step 2: Run `npm --prefix frontend run build` and verify zero errors**
- [ ] **Step 3: Commit Must-Have dashboard pages**

---

### Task F4: Must-Have Drill-Down & AI Chat — Part Detail Drawer (#5) & Persistent AI Assistant (#9)

**Files:**
- Create: `frontend/src/components/PartDetailDrawer.tsx` (Stock vs. Lead-Time timeline chart, linked assets & risk, monthly usage history, AI explanation with `[NOTE-...]` / `[OEM-MAN-...]` citations, substitute parts, alias-merge badge)
- Create: `frontend/src/components/AiAssistantPanel.tsx` (Persistent right chat panel with Gemini/Offline status badge, `Grounded` verification pill, suggested prompts for situations #1/#3/#4/#9/#12, citation chips, optional inline mini-chart/table, and Weekly Brief modal)

- [ ] **Step 1: Implement `PartDetailDrawer.tsx` and `AiAssistantPanel.tsx`, wire into `AppShell.tsx`**
- [ ] **Step 2: Run `npm --prefix frontend run build` and verify zero errors**
- [ ] **Step 3: Commit Part Detail Drawer and AI Assistant Panel**

---

### Task F5: Should-Have & Nice-to-Have Dashboards (#3, #8, #10, #6, #7) + End-to-End Verification

**Files:**
- Create: `frontend/src/pages/DemandOutlook.tsx` (#3: P50/P90 forecast band, actual vs. predicted, demand by category/line, spike flags, WAPE)
- Create: `frontend/src/pages/WhatIfSimulator.tsx` (#8: Preset demo scenarios + sliders for vendor delay, demand spike, order qty, expedite; before/after delta cards & best-option summary)
- Create: `frontend/src/pages/ImpactBacktest.tsx` (#10: Backtest TP/FP/FN, Precision@K/Recall@K, WAPE, RAG grounding quality)
- Create: `frontend/src/pages/InventoryHealth.tsx` (#6: Overstock/dead stock, cash tied up, ABC × VED matrix, ROP gap)
- Create: `frontend/src/pages/SupplierPerformance.tsx` (#7: Vendor lead-time vs. std, on-time rate, exposed parts & assets)
- Modify: `frontend/src/App.tsx` (route all 8 sidebar views)

- [ ] **Step 1: Implement all 5 pages and wire routes in `App.tsx`**
- [ ] **Step 2: Run `npm --prefix frontend run build` and `pytest -v`**
- [ ] **Step 3: Playwright E2E Verification**

Start `uvicorn api.main:app --port 8000` and `npm --prefix frontend run dev -- --port 5173`, then verify in Playwright at `1280x800` and `390x844`:
- All 8 sidebar views render with zero console/runtime errors.
- Clicking a part row opens `PartDetailDrawer` with citations.
- Submitting a chat query returns a grounded response in `AiAssistantPanel`.
- Running a What-If simulation updates before/after deltas without changing baseline Command Center KPIs.

- [ ] **Step 4: Commit `frontend/`**
