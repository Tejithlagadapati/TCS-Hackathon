# METHODOLOGY (heuristic starting points, NOT validated or empirically optimized)
All constants live in config.py. t0 = AS_OF_DATE. "Available information" = timestamps <= end of t0. DAYS_PER_MONTH = 30. `unknown(x)` = x if not None else UNKNOWN_RISK (0.3), plus a data-quality warning.

## 1. Classification
- **Annual value** = (qty over the last 12 complete months) x unit_cost. With 3-11 months of history, annualize as sum x 12 / months. With <3 months: ABC = "B", flag `abc_insufficient_history`.
- **ABC**: sort by annual value descending; with `cum_before` = cumulative share of value before the item: A if cum_before < 0.80, B if < 0.95, else C. Zero-value items are C. Thresholds 0.80/0.95/1.00 in config.
- **VED**: assigned `ved_class`. Missing or invalid -> "E" with a warning.
- **FSN** (last 12 complete months): N if no demand in 12 months; F if share of months with demand >= 0.5 AND last demand within 3 months; else S.
- Criticality weights: VED {V 1.0, E 0.6, D 0.2}; asset criticality {A 1.0, B 0.6, C 0.3}.

## 2. Demand forecast (monthly -> daily)
- Use monthly series up to the last complete month at or before t0 (include t0 month only if t0 is month-end) (zeros included).
- **Croston-SBA** (alpha 0.1): smooth non-zero demand sizes z and inter-demand intervals p; monthly forecast = (1 - alpha/2) x z / p. Needs >= 2 non-zero months.
- Fallbacks: <2 non-zero months -> mean of up to the last 12 months; 1-2 months of history -> mean of available months and flag `low_confidence_history`; 0 months of history (SKU absent) -> `no_history`; an observed series of all zeros -> forecast 0 (a real zero).
- `monthly_forecast`, then **daily d = monthly_forecast / 30**. Heuristic variability band (not a confidence interval): forecast +/- sigma_m (clip >= 0).
- **Production-load adjustment (applied once, to the mean only):** `load_factor = clip(mean upcoming planned load_pct known at t0 over next 30 days / baseline, 0.5, 1.5)`. Baseline = mean load_pct of the part's lines over the previous 52 weeks, else DEFAULT_BASELINE_LOAD (70). Use the asset-count-weighted average load factor across linked lines, counting each linked asset once; missing schedule -> factor 1.0 with a warning. `d_adj = d x load_factor`.
- **Variability:** sigma_m = std of the last 12 monthly values (needs >= 6 months, else DEFAULT_CV x monthly mean, flagged). Daily std `sigma_d = sigma_m / sqrt(30)`. Not scaled by load_factor as a simplifying assumption; the daily variance conversion assumes independent daily increments.

## 3. Asset health (per asset, as of t0)
- Recent window: last RECENT_DAYS = 7 days. Baseline window: days [t0-90, t0-14] (excludes the recent window). Days with reading_count < MIN_READINGS (12) are excluded. Baseline needs >= MIN_BASELINE_DAYS (30) valid days per sensor.
- **Sensor z-score** per sensor: `z = (mean_recent - mean_base) / std_base`. If std_base ~ 0 (below epsilon) or baseline/recent missing: the sensor is **excluded** (not set to 0) with a warning.
- **sensor_anomaly** = clip(max over valid sensors |z| / Z_FULL, 0, 1), Z_FULL = 4. No valid sensor -> None.
- **error_score** = clip(error_count_7d / ERR_FULL, 0, 1), ERR_FULL = 5. No error data -> None.
- **failure_risk_index** = 0.70 x unknown(sensor_anomaly) + 0.30 x unknown(error_score). An uncalibrated index in 0-1, **not a probability**.
- **health_score** = 100 x (1 - failure_risk_index). Missing telemetry sets `telemetry_missing`.

## 4. Estimated days-to-failure (optional P1; only with evidence)
P0 returns None unless a clearly labelled demo scenario supplies an assumed horizon. Such assumptions never enter evaluation. Historical estimates are conditional timing summaries, not remaining useful life predictions.
Build history asset-days with date <= t0 - 30 (labels are observed by t0). Bin failure_risk_index into 4 equal bins. For each bin: `rate` = share of asset-days followed by a failure within 30 days; `n_events` = number of distinct subsequent failure events (not repeated asset-days). If n_events >= MIN_EVENTS (10) and rate >= EVIDENCE_RATE (0.25): est_days_to_failure for assets in that bin = median days to the next failure among the asset-days that had a failure within 30 days (label it "median among failures within 30 days"). Otherwise **None**. Never fabricate. Not available for an asset -> unknown.

## 5. Inventory timing and the lead-time gap (per part)
- `available_now = max(0, on_hand - reserved_qty)`. For a horizon H, `IP(H) = available_now + eligible_po_qty(H)`, where eligible PO quantity has a known ETA <= H. Missing ETA excludes the PO from timed availability and adds a warning. Missing inventory is unknown, not zero; suppress automatic purchase quantities until verified.
- `po_eta_days = max(0, eta - t0)` when ETA is known; otherwise None. All PO arrival comparisons require a known ETA. ETA before t0 = overdue: assume arrival after OVERDUE_PO_DELAY_DAYS (7) and flag `po_overdue`.
- Lead time `L`: vendor lead_time_mean_days. Vendor/lead time missing -> DEFAULT_LEAD_TIME_DAYS (45), on_time_rate 0.8, std 0.25 x L, flag `lead_time_assumed`.
- Projected available at day tau: `A(tau) = available_now - d_adj x tau + (open_po_qty if po_eta_days <= tau else 0)`.
- `days_of_cover = available_now / d_adj` (None if d_adj = 0).
- **Projected stockout day**: if d_adj = 0 -> None. Else `t_dry = available_now / d_adj`; if open_po_qty > 0 and po_eta_days <= t_dry then `t_stockout = po_eta_days + (available_now - d_adj x po_eta_days + open_po_qty) / d_adj`, else `t_stockout = t_dry` (a PO arriving after t_dry does not cover the gap; flag `po_late`).
- **stock_gap = t_stockout - L** (None if d_adj = 0). Stock-depletion risk.
- **Repair requirement** (only assets actually at risk): linked maintenance candidates with failure_risk_index >= RISK_ACTIVE (0.5) for which this SKU is the provisional inspection target from section 9. Do not assume every mapped SKU is needed. `Q_rep = sum of repair_qty over those assets`; `T_f = earliest known est_days_to_failure` among them (None if unknown). The driver asset is the one with the highest risk.
- `repair_shortfall = max(0, Q_rep - max(0, A(T_f)))` if Q_rep > 0 and T_f is known, else None. (This is a conservative stress scenario, not incremental expected demand: historical demand already includes replacements. Do not add the repair requirement to the forecast or sum both shortages.)
- **maintenance_gap = T_f - L, only if repair_shortfall > 0**; otherwise None (stock is projected to cover the repair, so no procurement emergency).
- **lead_time_gap (headline) = min of the non-None gaps**; `gap_type` in {stock_depletion, maintenance_procurement, none}. Always report both gaps separately. If T_f is unknown, maintenance_gap is None and never estimated.

## 6. Safety stock, reorder point, quantities, overstock
- Service-level z by VED: V 2.33, E 1.645, D 1.28.
- **Safety stock** `SS = z x sqrt(L x sigma_d^2 + d_adj^2 x sigma_L^2)` (L, sigma_L in days; sigma_d in units/day).
- **ROP = max(min_stock, d_adj x L + SS).** Vital spares have a configured minimum of at least one repair quantity even with zero observed demand.
- **need_to_order** = IP(L) < ROP, or known repair_shortfall > 0, or known stock_gap < 0, or E1 fires. A timing shortage may need mitigation rather than another normal purchase.
- **Suggested quantity:** H = L + REVIEW_DAYS (14); target = max(min_stock, d_adj x H + SS); base_qty = max(0, target - IP(H)). For a confirmed repair shortfall use max(base_qty, repair_shortfall) rather than summing. For E1 ensure the minimum vital stocking requirement is covered. Round up and apply MOQ. Cap ordinary purchases at max(0, max_stock - total committed inventory), except explicit emergency repair needs; if MOQ exceeds cap, flag for planner approval. Never silently exceed a cap. If need_to_order is false, quantity = 0. If data is unknown, quantity = None. Estimated cost = qty x unit_cost when known.
- If a late existing PO already covers eventual demand, prefer expediting, alternative sourcing or stock transfer rather than duplicate purchasing. When a gap is negative, show mitigation even if suggested quantity is zero. A normal order cannot prevent a shortage before its arrival. Only assign purchase tiers to positive quantities; show urgent mitigation separately (e.g. Monitor + urgent mitigation flag). Record reason and ETA.
- **Overstock:** `excess_qty = max(0, available_now - max(max_stock, d_adj x OVERSTOCK_COVER_DAYS))` (180 days). `capital_tied_up = excess_qty x unit_cost`. Missing max_stock -> flag and use 2 x min_stock.

## 7. Scores (all factors normalized to 0-1)
- **criticality_score** = 0.6 x VED weight + 0.4 x (max linked asset criticality weight).
- **part failure_risk** = max failure_risk_index over linked assets (shared SKUs); report `exposed_assets` count. No mapping -> unknown + flag `no_asset_mapping`. (Component-level attribution is not modeled in the prototype.)
- **stockout_risk** = max(dep_risk, rep_risk): `dep_risk = clip(1 - stock_gap / S_SAFE, 0, 1)` with S_SAFE = 30; observed zero demand gives zero depletion risk; missing demand or inventory gives UNKNOWN_RISK with warning; `rep_risk` = 0 if no candidate repair or confirmed no shortfall; UNKNOWN_RISK if a candidate has unknown timing or inventory; `clip(1 - maintenance_gap / S_SAFE, 0, 1)` if shortfall with known T_f, otherwise UNKNOWN_RISK with warning. Missing data must not be interpreted as confirmed absence of shortage.
- **lead_time_risk** = clip((L / L_REF) x (1 + (1 - on_time_rate)), 0, 1), L_REF = 60.
- **procurement_priority_score** = 100 x (0.40 x criticality_score + 0.25 x stockout_risk + 0.20 x failure_risk + 0.15 x lead_time_risk). Weights are heuristic and adjustable.
- **maintenance_priority_score** (asset-level) = 100 x (0.50 x unknown(sensor_anomaly) + 0.30 x asset_criticality_weight + 0.20 x unknown(error_score)). It does **not** depend on part availability.

## 8. Emergency overrides and tiers
Overrides set a score floor (score = max(score, floor)) and record the rule id:
- **E1** (floor 90): VED = V, available_now = 0, at least one linked asset, and no known PO of sufficient quantity arriving within PO_COVER_DAYS (7).
- **E2** (floor 85): maintenance_gap < 0 and T_f <= IMMINENT_DAYS (14).
- **E3** (floor 80): stock_gap < 0 and VED in {V, E}, with d_adj > 0.

**Tier precedence (first match wins):**
1. **Order now:** positive suggested quantity and (any override fired or (need_to_order and score >= 70)).
2. **Order this week:** positive suggested quantity and need_to_order and score >= 45.
3. **Overstock review:** excess_qty > 0, VED != V, not need_to_order.
4. **Monitor:** everything else (including need_to_order with score < 45: show the suggested qty but low priority).

**Guard:** no purchase tier without positive quantity and a documented need. Overrides cannot bypass quantity, data-quality or availability checks. Raw score is not an actionable purchase recommendation. Urgent mitigation is independent of purchase tier. Never recommend a purchase merely because an asset is critical when stock suffices.

Expected behaviour:
| Situation | Maintenance priority | Procurement priority |
|---|---|---|
| Unhealthy machine, sufficient spare stock | High | No purchase if stock suffices |
| Healthy machine, unavailable vital spare | Low | High |
| Unhealthy machine, unavailable spare | High | High |
| Healthy machine, excess stock | Low | Low |

## 9. Maintenance planning
- Activity only for assets with failure_risk_index >= RISK_ACTIVE (0.5), configurable. Suggest inspecting the asset model's most frequently failed component before t0 (top-1; no component-level risk model). Replacement is provisional, subject to inspection; no historical failures means unknown target. Required part = the SKU for that component linked to the asset; qty = repair_qty; crew_hours = that SKU's repair_hours. Assets with no linked parts: "required parts unknown" warning, never "Blocked".
- **Shared-stock allocation:** sort activities by maintenance_priority_score descending; allocate `available_now` of each SKU in that order (no double allocation). Status: Ready (full allocation), Constrained (partial, or a PO arrives before the activity's T_f), Blocked (none available).
- **Crew hours:** greedy by priority, scheduling only Ready activities with full required stock and sufficient remaining CREW_HOURS; skip Constrained until parts are available; skipped activities are "Deferred: crew hours". Blocked ones are "Blocked: part unavailable". Not claimed optimal.

## 10. Downtime exposure (heuristic, not expected loss)
For parts with a projected shortfall: `exposure = downtime_cost_per_hr(driver asset) x (repair_hours + max(0, L - T_f) x OPERATING_HOURS_PER_DAY)` (16 h/day; if T_f is unknown use repair_hours only and warn). Aggregate plant exposure once per asset (maximum applicable exposure across linked SKUs), not a sum of duplicated downtime. KPI wording: "downtime cost exposure if flagged shortfalls materialize".

## 11. Edge cases
| Case | Behaviour |
|---|---|
| Zero historical demand (observed) | d = 0; days_of_cover and stock_gap None; no depletion risk; repair path still evaluated. |
| No history at all (new SKU) | `no_history` warning; depletion risk unknown; minimum stocking rule can still apply. |
| Zero inventory | available_now = 0; E1 may fire for vital parts; days_of_cover = 0. |
| Missing telemetry | Sensor excluded; unknown(.) used; `telemetry_missing`; never health = perfect. |
| Insufficient forecast history | Fallbacks in section 2, with warnings. |
| Zero sensor std | Sensor excluded with a warning. |
| Missing vendor lead time | Default 45 days, conservative, warning. |
| Unknown days-to-failure | None, no maintenance_gap, no fabricated value. |
| Negative/invalid input | Clipped or rejected by validation, flagged. |
| Duplicates | Per validation rules in AGENTS.md. |
| PO after the required date | Counted by ETA; does not cover earlier need; `po_late`. |
| Missing asset-to-part mapping | Validation warning; part risk unknown, not zero. Broken foreign keys are hard errors. |
| Shared SKU | Max linked risk, exposed_assets count, no duplicated inventory, allocation by priority. |

## 12. Backtest (asset-level; P1)
1. Choose as_of (t0) and EVAL_WINDOW_DAYS (30). Rank assets by failure_risk_index using data <= t0 only.
2. An asset is **positive** if it has >= 1 failure in (t0, t0 + window]. Evaluate two separate flag sets: failure_risk_index >= FLAG_THRESHOLD (0.5), and top CAPACITY_K (10) by risk, ties broken by asset_id.
3. Report TP, FP, FN, total positive assets, precision, recall, and the base rate. Report precision@K and recall@K separately. Undefined metrics are None with explanation; use only observed assets with adequate follow-up. Event coverage is reported separately for each flag set.
4. Report separately **event-level**: total failure events in the window and how many occurred on flagged assets.
5. Choose thresholds before looking at the evaluation window; use an earlier validation date if tuning is needed. Report weak results honestly. No procurement-savings claims.

## 13. What-if and constraints (P1)
- **What-if** on deep copies: vendor lead-time delay, production-load multiplier, reduced inventory, changed asset criticality, changed supplier lead time. Recompute forecasts, risks and recommendations; show before/after, newly critical parts (moved into Order now) and affected machines. Originals are never modified.
- **Budget:** consider "Order now" then "Order this week" by priority descending; take each purchase if `estimated_cost` (incl. MOQ) fits the remaining budget, else defer ("exceeds remaining budget"). Greedy, not optimal.

## 14. Additional implementation conventions
- All dates use the benchmark time basis consistently. At a historical cutoff, rebuild features from eligible observations; do not reuse later inventory or generated future-aware features. Keep evaluation labels in a separate evaluation path.
- A zero-demand forecast is distinct from no history. Unknown demand suppresses demand-derived quantities; minimum vital stock can still be recommended when inventory is known.
- Unknown ETA never counts as available stock. Validate all quantities and numeric ranges before scoring.
- Use a deterministic tie-break by part_id or asset_id for ranking and allocation. Recompute shared-stock allocation after scenario changes.
- For P0 use a simple planned load baseline if historical schedule is absent, with a visible assumption.
- The synthetic supply-side data and planted scenarios are not evidence of real-world procurement effectiveness.

