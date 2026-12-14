# AI-Based Spare Parts Demand and Maintenance Prioritization Planner — Datasets

Integrated dataset for **Manufacturing Problem Statement 2**, combining **Microsoft Azure Predictive Maintenance (PdM)** with a deterministic synthetic business layer for inventory, vendors, lead times, duplicate part names, work orders, technician notes, production schedules, and OEM manuals.

## Repository Contents

- `PdM_*.csv`: Raw Microsoft Azure Predictive Maintenance source files (`PdM_machines.csv`, `PdM_errors.csv`, `PdM_failures.csv`, `PdM_maint.csv`, `PdM_telemetry.csv`).
- `scripts/generate_dataset.py`: Deterministic generator (`SEED=42`) that builds the integrated dataset in `data/`.
- `data/`: Generated planner tables and RAG documents (each table includes a `data_origin` column):
  - `assets.csv` (100 rows) — Asset master enriched with `production_line`, `criticality`, and `downtime_cost_per_hour_usd`
  - `spare_parts.csv` (20 rows) — Canonical spare parts mapped to `comp1`–`comp4` plus slow-moving `aux` parts
  - `part_aliases.csv` (81 rows) — Messy duplicate part names for entity resolution
  - `asset_part_bom.csv` (567 rows) — Asset-to-part bill of materials
  - `vendors.csv` (5 rows) — Vendor lead times, variability, and delay risk
  - `inventory_stock.csv` (20 rows) — Current stock, safety stock, reorder points, and stockout/overstock flags
  - `open_purchase_orders.csv` (4 rows) — In-transit and delayed purchase orders
  - `work_orders.csv` (3,286 rows) — Maintenance & failure events anchored to real `PdM_maint.csv`/`PdM_failures.csv`/`PdM_errors.csv` timestamps with technician notes
  - `production_schedule.csv` (32 rows) — 8-week forward production schedule per line
  - `telemetry_daily_features.csv` (36,600 rows) — Daily aggregated sensor features and anomaly z-scores from `PdM_telemetry.csv`
  - `oem_manuals.json` (4 chunks) — OEM maintenance thresholds and replacement intervals for RAG citations
  - `dataset_manifest.json` — Row counts, columns, and lineage metadata

## Regenerate

```bash
python scripts/generate_dataset.py
```
