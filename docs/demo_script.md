# Demo Script: 12-Situation Walkthrough (Spotlight on #3, #4, #5, #12)

**Time budget:** ~5 minutes live walkthrough  
**As-Of Cutoff:** `2015-10-31` (Azure PdM real events + synthetic supply/schedule/notes layer; provenance banner visible at top of every screen)

---

## Pre-Demo Check

1. Start the full stack in one command (`.\scripts\run_app.ps1`) or two terminals (`uvicorn api.main:app --port 8000` and `npm --prefix frontend run dev -- --port 5173`).
2. Confirm top bar displays `AS_OF_DATE: 2015-10-31`, the synthetic supply-layer provenance banner, and the AI Planning Copilot status (`Live model` if `GEMINI_API_KEY` is set in `.env`, `Offline answers` deterministic mode otherwise, or `Out of scope` on off-topic queries).
3. Keep Swagger UI (`http://127.0.0.1:8000/docs`) open in a background tab to show the typed OpenAPI contract if asked.

---

## Spotlight Walkthrough & 12-Situation Coverage

### 1. Command Center (`/`) — Situations #1, #2, #3
- **What to show:**
  - Point out the top KPI cards (Stockout Alerts, Critical Assets at Risk, Heuristic Downtime Exposure, Inventory Value), the **Line × Criticality Risk Heatmap**, the **Alert Feed**, and the **Top 5 Urgent Actions** table.
  - **Situation #1 (Imminent Stockout):** Highlight zero-stock / negative `stock_gap` SKUs (e.g., `PRT-101` Bearing 6205-2RS, `PRT-302` VFD Drive Module) flagged `Order now` with `E1` override badges.
  - **Situation #2 (Deteriorating Asset):** Show high-risk assets with elevated 7-day sensor z-scores and error counts.
  - **Situation #3 (SPOTLIGHT — Asset at Risk + Part Unavailable):** Point out how an unhealthy machine linked to a zero-stock vital part triggers **both** high maintenance priority (`Blocked` awaiting part) and high procurement priority (`Order now`), whereas an unhealthy machine whose spare is well-stocked shows **High Maintenance / No Purchase** (sufficient-stock guard).

### 2. Reorder Planner (`/reorder`) — Situations #1, #3, #10, #11
- **What to show:**
  - **Situation #10 (Slow-Moving Critical):** Filter by `VED = V` or `FSN = S/N` to show vital slow-moving spares protected by minimum vital stocking rules even when monthly demand is intermittent.
  - **Situation #11 (Alias-Merged View):** Point out the alias-merge provenance badge showing messy storeroom names (e.g., `6205 BRG`, `Ball bearing 6205-2RS`) consolidated into canonical `PRT-101`.
  - **Human-in-the-Loop Persistence:** Adjust a priority weight slider (`w_risk`, `w_stock`, `w_ved`, `w_cost`) to show live Python re-ranking, then click **Approve** or **Edit Qty** on a row and note the updated override rate persisted in SQLite (`planner_state.db`) without mutating `data/processed/*.csv`.

### 3. Part Detail Drawer (`Click any Part ID / Row`) — Situations #3, #5, #9, #12
- **What to show (SPOTLIGHT #5 & #3):**
  - Click **`PRT-101`** (or any urgent row) from Reorder Planner or Command Center to open the global slide-over **Part Detail Drawer**.
  - Show the **Stock vs. Lead-Time Timeline** (`t_stockout` vs vendor lead time `L` and `open_po_eta_date` showing `po_late` / `po_overdue` mitigation rather than blind duplicate buying), **Exposed Assets**, **Substitute / Generic Parts**, and **Alias Provenance**.
  - **Situation #9 (Repeat Failure RAG):** Show retrieved `[NOTE-...]` technician notes and `[OEM-MAN-...]` manual threshold citations explaining recurring `comp1` vibration/bearing replacements.

### 4. Asset Priority (`/assets`) — Situations #2, #7, #8
- **What to show:**
  - Show asset health rankings (`failure_risk_index` heuristic vs. `HistGradientBoostingClassifier` ML score side-by-side) and 7-day sensor trends.
  - **Situation #7 (Limited Crew Capacity):** Drag the **Crew Hours** slider down (e.g., from `40h` to `12h`) to see lower-priority `Ready` jobs switch to `Deferred: crew hours`, while zero-stock jobs remain `Blocked: part unavailable`.
  - **Situation #8 (Shutdown / Schedule Window):** Highlight provisional inspection targets and crew-hour estimates.

### 5. Demand Outlook (`/demand`) — Situations #6, #8, #10
- **What to show:**
  - **Situation #6 (Demand Spike):** Show Croston-SBA forecast vs. actuals, `P50` / `P90` bands, spike flags, and rolling-origin WAPE vs. Naive Mean / Ridge baselines.
  - **Situation #8 (Production Schedule Load Factor):** Show the decomposed bar/stack (`d_base` + `d_load_uplift` + `d_risk_uplift`) proving how upcoming line surges (`105%–130%` on `L1_Machining` / `L2_Assembly`) and asset failure risk feed directly into spare-part demand.

### 6. What-If Simulator (`/what-if`) — Situations #4, #6, #8, #12
- **What to show (SPOTLIGHT #4 & #12):**
  - **Situation #4 (Vendor Delay):** Select preset **`SCN-01`** (*Vendor VND-01 lead time doubles on Bearing 6205-2RS*) or drag the **Vendor Delay (+days)** and **Demand Multiplier** sliders.
  - Show **Before vs. After** deltas: `shortage_probability` (Monte Carlo $N=2000$), newly critical parts, affected machines, and expedite vs. holding cost trade-off.
  - Switch back to Command Center to prove baseline KPIs remain **100% untouched** (deep-copy isolation).

### 7. Inventory Health (`/inventory`) & Supplier Performance (`/suppliers`) — Situations #4, #5
- **What to show (SPOTLIGHT #5 Overstock / Dead Stock):**
  - Open **Inventory Health (`/inventory`)** to highlight `Overstock review` items (`excess_qty > 0`, e.g., `VED = D` parts with high `capital_tied_up`) and the ABC × VED matrix. Emphasize that the planner identifies cash-release opportunities just as clearly as shortages.
  - Open **Supplier Performance (`/suppliers`)** (**Situation #4**) to compare `lead_time_mean_days`, `lead_time_std_days`, `on_time_rate`, and exposed critical assets per vendor (`VND-01`–`VND-05`).

### 8. Impact and Backtest (`/impact`) — Policy & Leakage Proof
- **What to show:**
  - Show **Policy A (Historical Average Reorder)** vs. **Policy B (Risk-Uplifted + Monte Carlo ROP)** across rolling `AS_OF_DATE` windows (`2015-08-31`, `2015-09-30`, `2015-10-31`).
  - Show asset-level `TP/FP/FN`, `Precision@K`, `Recall@K`, Heuristic vs. ML comparison, and RAG evaluation metrics (`recall@k`, `groundedness_rate`), with honest caveats that supply/cost savings are synthetic.

### 9. Persistent AI Assistant Panel (Right Sidebar) — Situations #9, #12
- **What to show (SPOTLIGHT #12 "Why?", "What-If?", & Product-Only Scope Guard):**
  - Point out the header mode badge (`Live model` / `Offline answers`), the `Read-only answers` / `Grounded` shield badge, and the active context chip (`PRT-...` or current workspace view).
  - Click any curated **Planner situations** chip (`Imminent stockouts`, `Asset #3 escalation (blocked)`, `VND-01 delayed 14 days`, `Overstock & dead stock`, `Repeat failures in notes`, `Alias merges & policy backtest`) or *"Ask AI why"* on `PRT-101`.
  - Point out:
    1. **Tool transparency:** `Tools` trace pills (`tools_called`, e.g., `get_shortages`, `explain_recommendation`, `search_knowledge_base`, `simulate_scenario`) and `agent_steps` count.
    2. **`Grounded` badge:** Every number in the response was verified against Python tool outputs by `verify_grounding` (with automatic grounding-repair retry in Gemini mode).
    3. **Clickable `structured_actions` & RAG citations:** Click a `PRT-...` action chip to open `PartDetailDrawer`, expand `[NOTE-...]` / `[OEM-MAN-...]` citation pills, and show the inline Recharts `mini_chart`.
    4. **Product-only Scope Guard:** Submit an off-topic query (e.g., *"Write a Python quicksort"*) to show the `Out of scope` badge (`0 steps`) redirecting to supported planner workflows.
    5. Click **Weekly brief** to generate the plain-language weekly maintenance/procurement summary and purchase-request draft.

---

## Coverage Matrix: Situations #1–#12

| # | Situation | Primary Screen(s) |
|---|---|---|
| #1 | Imminent stockout (`stock_gap < 0`, `E1`) | Command Center (`/`), Reorder Planner (`/reorder`) |
| #2 | Deteriorating asset (sensor drift / errors) | Command Center (`/`), Asset Priority (`/assets`) |
| #3 | **Asset at risk + part unavailable** *(Spotlight)* | Command Center (`/`), Reorder Planner (`/reorder`), Part Drawer |
| #4 | **Vendor delay & lead-time variability** *(Spotlight)* | What-If Simulator (`/what-if`), Supplier Performance (`/suppliers`) |
| #5 | **Overstock / dead stock & capital tied up** *(Spotlight)* | Inventory Health (`/inventory`), Reorder Planner (`/reorder`) |
| #6 | Demand spike & P50/P90 variability | Demand Outlook (`/demand`), What-If Simulator (`/what-if`) |
| #7 | Limited crew capacity (`Ready` vs `Deferred`) | Asset Priority (`/assets`) |
| #8 | Production schedule load surge / shutdown window | Demand Outlook (`/demand`), Asset Priority (`/assets`), What-If (`/what-if`) |
| #9 | Repeat failure technician notes & OEM thresholds | Part Detail Drawer, AI Assistant Panel |
| #10 | Slow-moving critical (`VED=V`, `FSN=S/N`) | Reorder Planner (`/reorder`), Demand Outlook (`/demand`) |
| #11 | Messy duplicate part names (alias merge) | Reorder Planner (`/reorder`), Part Detail Drawer |
| #12 | **"Why?" & "What-If?" grounded explanation** *(Spotlight)* | AI Assistant Panel, Part Detail Drawer, What-If Simulator |
