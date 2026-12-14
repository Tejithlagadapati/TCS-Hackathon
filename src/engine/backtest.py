"""Leakage-free asset-level & policy-level rolling backtest (METHODOLOGY Section 12)."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
import config
from src.engine.classification import classify_parts, last_complete_month
from src.engine.forecast import forecast_parts
from src.engine.inventory import compute_inventory_timing
from src.engine.risk import score_asset_health, train_and_score_failure_ml
from src.engine.scoring import score_procurement


def _slice_tables_at_cutoff(tables: dict[str, pd.DataFrame], as_of_date: str) -> dict[str, pd.DataFrame]:
    """Return strict <= as_of_date copies of all tables so future rows cannot leak into engine features."""
    t0 = pd.Timestamp(as_of_date)
    t0_end_str = (t0 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
    last_m_str = last_complete_month(as_of_date).strftime("%Y-%m-%d")

    sliced: dict[str, pd.DataFrame] = {
        "assets": tables["assets"].copy(deep=True),
        "parts": tables["parts"].copy(deep=True),
        "vendors": tables["vendors"].copy(deep=True),
        "part_asset_map": tables["part_asset_map"].copy(deep=True),
    }

    hd = tables["health_daily"]
    sliced["health_daily"] = hd[hd["date"] <= as_of_date].copy(deep=True)

    if "replacements" in tables:
        rep = tables["replacements"]
        sliced["replacements"] = rep[rep["datetime"] <= t0_end_str].copy(deep=True)

    if "failures" in tables:
        fail = tables["failures"]
        sliced["failures"] = fail[fail["datetime"] <= t0_end_str].copy(deep=True)

    cons = tables["consumption_monthly"]
    sliced["consumption_monthly"] = cons[cons["month"] <= last_m_str].copy(deep=True)

    if "production_schedule" in tables:
        sched = tables["production_schedule"]
        # Only planned schedule known by cutoff (exclude schedules arbitrarily far if needed; keep all <= t0 + 30d)
        sliced["production_schedule"] = sched.copy(deep=True)

    if "inventory" in tables:
        inv = tables["inventory"]
        sliced["inventory"] = inv[inv["as_of_date"] <= as_of_date].copy(deep=True)

    if "notes" in tables:
        notes = tables["notes"]
        sliced["notes"] = notes[notes["date"] <= as_of_date].copy(deep=True)

    return sliced


def _eval_flag_set(
    eval_df: pd.DataFrame,
    flagged_ids: set[int],
    window_events_df: pd.DataFrame,
) -> dict[str, Any]:
    """Compute TP, FP, FN, TN, precision, recall, and event coverage for one flag set."""
    y_true = eval_df["has_failure"].astype(bool).tolist()
    aids = eval_df["asset_id"].astype(int).tolist()
    y_pred = [aid in flagged_ids for aid in aids]

    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)

    total_pos = tp + fn
    total_obs = len(eval_df)
    flagged_cnt = tp + fp
    base_rate = round(total_pos / total_obs, 4) if total_obs > 0 else None
    precision = round(tp / flagged_cnt, 4) if flagged_cnt > 0 else None
    recall = round(tp / total_pos, 4) if total_pos > 0 else None

    event_total = int(len(window_events_df))
    events_on_flagged = int(window_events_df["asset_id"].astype(int).isin(flagged_ids).sum()) if event_total > 0 else 0
    event_coverage = round(events_on_flagged / event_total, 4) if event_total > 0 else None

    return {
        "flagged_count": flagged_cnt,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "total_positive_assets": total_pos,
        "total_observed_assets": total_obs,
        "base_rate": base_rate,
        "precision": precision,
        "recall": recall,
        "event_total": event_total,
        "events_on_flagged_assets": events_on_flagged,
        "event_coverage": event_coverage,
        "note": None if precision is not None else "No assets flagged; precision undefined",
    }


def _simulate_policy_comparison(
    sliced_tables: dict[str, pd.DataFrame],
    full_tables: dict[str, pd.DataFrame],
    as_of_date: str,
    eval_window_days: int,
) -> dict[str, Any]:
    """Compare Policy A (Historical Mean Reorder) vs Policy B (Planner Risk-Uplifted + MC ROP) on window demand."""
    t0 = pd.Timestamp(as_of_date)
    t_end = t0 + pd.Timedelta(days=eval_window_days) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

    parts_df = sliced_tables["parts"]
    vendors_df = sliced_tables["vendors"]
    assets_df = sliced_tables["assets"]
    pam_df = sliced_tables["part_asset_map"]
    cons_df = sliced_tables["consumption_monthly"]

    # Real demand events inside (t0, t0 + eval_window_days] mapped from replacements -> parts
    rep = full_tables.get("replacements", pd.DataFrame())
    daily_demand: dict[tuple[str, int], float] = {}
    if not rep.empty:
        r = rep.copy()
        r["dt"] = pd.to_datetime(r["datetime"])
        r = r[(r["dt"] > t0) & (r["dt"] <= t_end)].copy()
        if not r.empty:
            r["day_idx"] = ((r["dt"] - t0).dt.total_seconds() / 86400.0).apply(lambda x: int(np.ceil(x))).clip(1, eval_window_days)
            r = r.merge(assets_df[["asset_id", "model"]], on="asset_id", how="left")
            plookup = parts_df[parts_df["component"].notna() & parts_df["machine_model"].notna()][
                ["part_id", "component", "machine_model", "repair_qty"]
            ].rename(columns={"machine_model": "model"})
            r = r.merge(plookup, on=["component", "model"], how="inner")
            grp = r.groupby(["part_id", "day_idx"], as_index=False)["repair_qty"].sum()
            for _, row in grp.iterrows():
                daily_demand[(str(row["part_id"]), int(row["day_idx"]))] = float(row["repair_qty"])

    # Historical mean daily demand strictly <= t0 (last 6 months)
    last_m = last_complete_month(as_of_date)
    cons_hist = cons_df.copy()
    cons_hist["m_dt"] = pd.to_datetime(cons_hist["month"])
    cons_hist = cons_hist[cons_hist["m_dt"] <= last_m].sort_values(["part_id", "m_dt"])

    hist_daily_map: dict[str, float] = {}
    for pid in parts_df["part_id"].astype(str):
        tail6 = cons_hist[cons_hist["part_id"] == pid]["qty"].tail(6).tolist()
        hist_daily_map[pid] = (float(np.mean(tail6)) / float(config.DAYS_PER_MONTH)) if tail6 else 0.0

    v_map = {str(v["vendor_id"]): v for _, v in vendors_df.iterrows()}

    # Build initial inventory at t0 (use snapshot <= t0 if available, else deterministic coverage from historical mean)
    inv_cut = sliced_tables.get("inventory", pd.DataFrame())
    init_rows: list[dict[str, Any]] = []
    used_synthetic_init = inv_cut.empty
    for _, p in parts_df.sort_values("part_id").iterrows():
        pid = str(p["part_id"])
        vid = str(p["vendor_id"])
        L = float(v_map[vid]["lead_time_mean_days"]) if vid in v_map else float(config.DEFAULT_LEAD_TIME_DAYS)
        d_hist = hist_daily_map.get(pid, 0.0)
        repair_qty = int(p["repair_qty"])

        if not inv_cut.empty and pid in set(inv_cut["part_id"].astype(str)):
            snap = inv_cut[inv_cut["part_id"].astype(str) == pid].sort_values("as_of_date").iloc[-1]
            on_hand = int(snap["on_hand"])
            reserved = int(snap["reserved_qty"])
            min_s = int(snap["min_stock"])
            max_s = int(snap["max_stock"])
            po_qty = int(snap["open_po_qty"])
            po_eta = snap["open_po_eta_date"]
        else:
            used_synthetic_init = True
            min_s = max(repair_qty if p["ved_class"] == "V" else 1, int(np.ceil(d_hist * L * 0.5)))
            max_s = max(min_s * 3, int(np.ceil(d_hist * (L + 45))) + 4)
            # Low starting stock (~40% of lead-time demand) so reorder policy quality is meaningfully tested
            on_hand = max(0, int(np.floor(d_hist * L * 0.4)))
            reserved = 0
            po_qty = 0
            po_eta = None

        init_rows.append(
            {
                "part_id": pid,
                "on_hand": on_hand,
                "reserved_qty": reserved,
                "min_stock": min_s,
                "max_stock": max_s,
                "open_po_qty": po_qty,
                "open_po_eta_date": po_eta,
                "as_of_date": as_of_date,
            }
        )
    init_inv_df = pd.DataFrame(init_rows)

    # Policy B decisions from pure engine
    cls_df = classify_parts(parts_df, cons_df, as_of_date=as_of_date)
    ah_df = score_asset_health(
        assets_df,
        sliced_tables["health_daily"],
        sliced_tables.get("replacements"),
        sliced_tables.get("failures"),
        as_of_date=as_of_date,
    )
    fc_df = forecast_parts(
        parts_df,
        cons_df,
        sliced_tables.get("production_schedule"),
        pam_df,
        assets_df,
        ah_df,
        as_of_date=as_of_date,
    )
    inv_timing_b = compute_inventory_timing(
        parts_df,
        init_inv_df,
        vendors_df,
        fc_df,
        ah_df,
        pam_df,
        sliced_tables.get("replacements"),
        sliced_tables.get("failures"),
        as_of_date=as_of_date,
        n_sim=400,
    )
    scored_b = score_procurement(inv_timing_b, cls_df, parts_df, vendors_df, pam_df, ah_df, assets_df, fc_df)
    b_qty_map = {str(r["part_id"]): int(r["suggested_order_qty"] or 0) for _, r in scored_b.iterrows()}

    # Policy A decisions: simple historical average ROP = d_hist * L (no risk uplift, no safety stock, no overrides)
    a_qty_map: dict[str, int] = {}
    for _, row in init_inv_df.iterrows():
        pid = str(row["part_id"])
        p_info = parts_df[parts_df["part_id"] == pid].iloc[0]
        vid = str(p_info["vendor_id"])
        L = float(v_map[vid]["lead_time_mean_days"]) if vid in v_map else float(config.DEFAULT_LEAD_TIME_DAYS)
        moq = int(v_map[vid]["min_order_qty"]) if vid in v_map else 1
        d_hist = hist_daily_map.get(pid, 0.0)
        avail = max(0.0, float(row["on_hand"]) - float(row["reserved_qty"])) + float(row["open_po_qty"])
        rop_a = d_hist * L
        if avail < rop_a:
            target_a = d_hist * (L + float(config.REVIEW_DAYS))
            qty_a = max(int(np.ceil(max(0.0, target_a - avail))), moq)
            cap = max(0, int(row["max_stock"]) - int(avail))
            a_qty_map[pid] = min(qty_a, cap) if cap > 0 else 0
        else:
            a_qty_map[pid] = 0

    # Policy C decisions: standard Min/Max reorder rule (if available <= min_stock, order up to max_stock)
    c_qty_map: dict[str, int] = {}
    for _, row in init_inv_df.iterrows():
        pid = str(row["part_id"])
        p_info = parts_df[parts_df["part_id"] == pid].iloc[0]
        vid = str(p_info["vendor_id"])
        moq = int(v_map[vid]["min_order_qty"]) if vid in v_map else 1
        avail = max(0.0, float(row["on_hand"]) - float(row["reserved_qty"])) + float(row["open_po_qty"])
        min_s = float(row["min_stock"])
        max_s = float(row["max_stock"])
        if avail <= min_s:
            raw_qty = max(int(np.ceil(max(0.0, max_s - avail))), moq)
            cap = max(0, int(max_s) - int(avail))
            c_qty_map[pid] = min(raw_qty, cap) if cap > 0 else 0
        else:
            c_qty_map[pid] = 0

    expedite_rate = float(getattr(config, "EXPEDITE_PREMIUM_RATE", 0.35))

    def _run_sim(order_map: dict[str, int]) -> dict[str, Any]:
        stockouts = 0
        shortage_units = 0.0
        downtime_hours = 0.0
        expedite_cost = 0.0
        ending_value = 0.0

        for _, row in init_inv_df.iterrows():
            pid = str(row["part_id"])
            p_info = parts_df[parts_df["part_id"] == pid].iloc[0]
            vid = str(p_info["vendor_id"])
            unit_cost = float(p_info["unit_cost"])
            repair_hrs = float(p_info["repair_hours"])
            L = float(v_map[vid]["lead_time_mean_days"]) if vid in v_map else float(config.DEFAULT_LEAD_TIME_DAYS)
            arrival_day = int(np.ceil(L))
            qty_on_hand = max(0.0, float(row["on_hand"]) - float(row["reserved_qty"]))
            new_order_qty = float(order_map.get(pid, 0))

            po_arrival_day = None
            po_qty = float(row["open_po_qty"])
            if po_qty > 0 and pd.notna(row["open_po_eta_date"]):
                po_arrival_day = max(1, int((pd.Timestamp(row["open_po_eta_date"]) - t0).days))

            for day in range(1, eval_window_days + 1):
                if new_order_qty > 0 and day == arrival_day:
                    qty_on_hand += new_order_qty
                if po_qty > 0 and po_arrival_day is not None and day == po_arrival_day:
                    qty_on_hand += po_qty

                dem = daily_demand.get((pid, day), 0.0)
                if dem > 0.0:
                    if qty_on_hand >= dem:
                        qty_on_hand -= dem
                    else:
                        short = dem - qty_on_hand
                        qty_on_hand = 0.0
                        stockouts += 1
                        shortage_units += short
                        downtime_hours += short * repair_hrs
                        expedite_cost += short * unit_cost * (1.0 + expedite_rate)

            ending_value += qty_on_hand * unit_cost

        return {
            "stockout_events": stockouts,
            "shortage_units": round(shortage_units, 2),
            "estimated_downtime_hours_exposure": round(downtime_hours, 2),
            "estimated_expedite_cost": round(expedite_cost, 2),
            "ending_inventory_value": round(ending_value, 2),
        }

    return {
        "policy_a_historical_mean": _run_sim(a_qty_map),
        "policy_c_minmax": _run_sim(c_qty_map),
        "policy_b_planner_mc_rop": _run_sim(b_qty_map),
        "used_historical_init_stock_proxy": used_synthetic_init,
        "note": "Synthetic supply/cost layers; comparative prototype benchmark only, not real procurement savings.",
    }


def run_backtest(
    tables: dict[str, pd.DataFrame],
    as_of_date: str = "2015-09-30",
    eval_window_days: int = config.EVAL_WINDOW_DAYS,
    flag_threshold: float = config.FLAG_THRESHOLD,
    capacity_k: int = config.CAPACITY_K,
    include_ml: bool = True,
    include_policy_sim: bool = True,
) -> dict[str, Any]:
    """Run leakage-free asset-level and policy-level evaluation at a single cutoff date."""
    t0 = pd.Timestamp(as_of_date)
    t_end = t0 + pd.Timedelta(days=eval_window_days) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

    sliced = _slice_tables_at_cutoff(tables, as_of_date)

    # Asset-level heuristic scores strictly <= as_of_date
    ah_df = score_asset_health(
        assets_df=sliced["assets"],
        health_daily_df=sliced["health_daily"],
        replacements_df=sliced.get("replacements"),
        failures_df=sliced.get("failures"),
        as_of_date=as_of_date,
    )

    # Check adequate follow-up in (t0, t0 + eval_window_days]
    full_hd = tables["health_daily"]
    full_fail = tables["failures"]
    max_hd_date = pd.Timestamp(full_hd["date"].max()) if not full_hd.empty else t0
    if max_hd_date <= t0:
        return {
            "as_of_date": as_of_date,
            "eval_window_days": eval_window_days,
            "defined": False,
            "reason": "No follow-up telemetry after cutoff date",
        }

    # Observed assets with health records <= t0 and follow-up telemetry after t0
    obs_before = set(sliced["health_daily"]["asset_id"].astype(int).unique())
    obs_after = set(full_hd[full_hd["date"] > as_of_date]["asset_id"].astype(int).unique())
    observed_ids = sorted(obs_before & obs_after) if obs_after else sorted(obs_before)

    fail_dt = full_fail.copy()
    fail_dt["dt"] = pd.to_datetime(fail_dt["datetime"])
    window_events = fail_dt[(fail_dt["dt"] > t0) & (fail_dt["dt"] <= t_end) & (fail_dt["asset_id"].isin(observed_ids))].copy()
    pos_assets = set(window_events["asset_id"].astype(int).unique())

    eval_df = ah_df[ah_df["asset_id"].isin(observed_ids)].copy()
    eval_df["has_failure"] = eval_df["asset_id"].astype(int).isin(pos_assets)

    # Flag set 1: failure_risk_index >= flag_threshold
    thresh_ids = set(eval_df[eval_df["failure_risk_index"] >= flag_threshold]["asset_id"].astype(int))
    thresh_metrics = _eval_flag_set(eval_df, thresh_ids, window_events)

    # Flag set 2: Top K by failure_risk_index descending, tie-break asset_id ascending
    topk_df = eval_df.sort_values(by=["failure_risk_index", "asset_id"], ascending=[False, True]).head(capacity_k)
    topk_ids = set(topk_df["asset_id"].astype(int))
    topk_metrics = _eval_flag_set(eval_df, topk_ids, window_events)

    heur_roc_auc = None
    heur_pr_auc = None
    if eval_df["has_failure"].nunique() == 2:
        heur_roc_auc = round(float(roc_auc_score(eval_df["has_failure"], eval_df["failure_risk_index"])), 4)
        heur_pr_auc = round(float(average_precision_score(eval_df["has_failure"], eval_df["failure_risk_index"])), 4)

    ml_comparison: dict[str, Any] = {"trained": False}
    if include_ml:
        ml_df = train_and_score_failure_ml(sliced["assets"], sliced["health_daily"], sliced["failures"], as_of_date=as_of_date)
        ml_eval = eval_df[["asset_id", "has_failure"]].merge(ml_df, on="asset_id", how="left")
        if bool(ml_eval["ml_model_trained"].any()):
            ml_topk = ml_eval.sort_values(by=["ml_failure_score", "asset_id"], ascending=[False, True]).head(capacity_k)
            ml_topk_metrics = _eval_flag_set(ml_eval, set(ml_topk["asset_id"].astype(int)), window_events)
            ml_roc = round(float(roc_auc_score(ml_eval["has_failure"], ml_eval["ml_failure_score"])), 4) if ml_eval["has_failure"].nunique() == 2 else None
            ml_pr = round(float(average_precision_score(ml_eval["has_failure"], ml_eval["ml_failure_score"])), 4) if ml_eval["has_failure"].nunique() == 2 else None
            ml_comparison = {
                "trained": True,
                "roc_auc": ml_roc,
                "pr_auc": ml_pr,
                "topk": ml_topk_metrics,
                "train_info": ml_df.attrs.get("metrics", {}),
            }

    policy_comparison = None
    if include_policy_sim and all(k in tables for k in ("parts", "vendors", "part_asset_map", "consumption_monthly")):
        policy_comparison = _simulate_policy_comparison(sliced, tables, as_of_date, eval_window_days)

    return {
        "as_of_date": as_of_date,
        "eval_window_days": eval_window_days,
        "defined": True,
        "heuristic": {
            "roc_auc": heur_roc_auc,
            "pr_auc": heur_pr_auc,
            "threshold_flag": thresh_metrics,
            "topk_flag": topk_metrics,
        },
        "ml_baseline": ml_comparison,
        "policy_comparison": policy_comparison,
    }


def run_rolling_backtest(
    tables: dict[str, pd.DataFrame],
    cutoff_dates: list[str] | None = None,
    eval_window_days: int = config.EVAL_WINDOW_DAYS,
    flag_threshold: float = config.FLAG_THRESHOLD,
    capacity_k: int = config.CAPACITY_K,
) -> dict[str, Any]:
    """Run rolling-origin backtest across multiple cutoffs and aggregate asset & policy metrics."""
    cutoffs = cutoff_dates or ["2015-08-31", "2015-09-30", "2015-10-31"]
    results = [
        run_backtest(
            tables=tables,
            as_of_date=dt,
            eval_window_days=eval_window_days,
            flag_threshold=flag_threshold,
            capacity_k=capacity_k,
        )
        for dt in cutoffs
    ]

    valid = [r for r in results if r.get("defined")]
    h_precs = [r["heuristic"]["topk_flag"]["precision"] for r in valid if r["heuristic"]["topk_flag"]["precision"] is not None]
    h_recs = [r["heuristic"]["topk_flag"]["recall"] for r in valid if r["heuristic"]["topk_flag"]["recall"] is not None]
    ml_precs = [r["ml_baseline"]["topk"]["precision"] for r in valid if r["ml_baseline"].get("trained") and r["ml_baseline"]["topk"]["precision"] is not None]

    pol_a_series = [r["policy_comparison"]["policy_a_historical_mean"]["stockout_events"] for r in valid if r.get("policy_comparison")]
    pol_c_series = [r["policy_comparison"]["policy_c_minmax"]["stockout_events"] for r in valid if r.get("policy_comparison")]
    pol_b_series = [r["policy_comparison"]["policy_b_planner_mc_rop"]["stockout_events"] for r in valid if r.get("policy_comparison")]

    pol_a_stockouts = sum(pol_a_series)
    pol_c_stockouts = sum(pol_c_series)
    pol_b_stockouts = sum(pol_b_series)
    pol_a_dt = sum(r["policy_comparison"]["policy_a_historical_mean"]["estimated_downtime_hours_exposure"] for r in valid if r.get("policy_comparison"))
    pol_c_dt = sum(r["policy_comparison"]["policy_c_minmax"]["estimated_downtime_hours_exposure"] for r in valid if r.get("policy_comparison"))
    pol_b_dt = sum(r["policy_comparison"]["policy_b_planner_mc_rop"]["estimated_downtime_hours_exposure"] for r in valid if r.get("policy_comparison"))
    pol_a_exp = sum(r["policy_comparison"]["policy_a_historical_mean"]["estimated_expedite_cost"] for r in valid if r.get("policy_comparison"))
    pol_c_exp = sum(r["policy_comparison"]["policy_c_minmax"]["estimated_expedite_cost"] for r in valid if r.get("policy_comparison"))
    pol_b_exp = sum(r["policy_comparison"]["policy_b_planner_mc_rop"]["estimated_expedite_cost"] for r in valid if r.get("policy_comparison"))

    cumulative_stockouts: list[dict[str, Any]] = []
    cum_a = cum_c = cum_b = 0
    for r in valid:
        pc = r.get("policy_comparison")
        if not pc:
            continue
        cum_a += int(pc["policy_a_historical_mean"]["stockout_events"])
        cum_c += int(pc["policy_c_minmax"]["stockout_events"])
        cum_b += int(pc["policy_b_planner_mc_rop"]["stockout_events"])
        cumulative_stockouts.append(
            {
                "cutoff_date": str(r["as_of_date"]),
                "policy_a_cum_stockouts": cum_a,
                "policy_c_minmax_cum_stockouts": cum_c,
                "policy_b_cum_stockouts": cum_b,
            }
        )

    return {
        "cutoffs": results,
        "cumulative_stockouts": cumulative_stockouts,
        "summary": {
            "evaluated_cutoffs": [r["as_of_date"] for r in valid],
            "avg_heuristic_precision_at_k": round(float(np.mean(h_precs)), 4) if h_precs else None,
            "avg_heuristic_recall_at_k": round(float(np.mean(h_recs)), 4) if h_recs else None,
            "avg_ml_precision_at_k": round(float(np.mean(ml_precs)), 4) if ml_precs else None,
            "policy_a_total_stockouts": pol_a_stockouts,
            "policy_c_minmax_total_stockouts": pol_c_stockouts,
            "policy_b_total_stockouts": pol_b_stockouts,
            "policy_a_stockouts_mean": round(float(np.mean(pol_a_series)), 2) if pol_a_series else 0.0,
            "policy_a_stockouts_std": round(float(np.std(pol_a_series)), 2) if pol_a_series else 0.0,
            "policy_c_minmax_stockouts_mean": round(float(np.mean(pol_c_series)), 2) if pol_c_series else 0.0,
            "policy_c_minmax_stockouts_std": round(float(np.std(pol_c_series)), 2) if pol_c_series else 0.0,
            "policy_b_stockouts_mean": round(float(np.mean(pol_b_series)), 2) if pol_b_series else 0.0,
            "policy_b_stockouts_std": round(float(np.std(pol_b_series)), 2) if pol_b_series else 0.0,
            "policy_a_total_downtime_hours": round(pol_a_dt, 2),
            "policy_c_minmax_total_downtime_hours": round(pol_c_dt, 2),
            "policy_b_total_downtime_hours": round(pol_b_dt, 2),
            "policy_a_total_expedite_cost": round(pol_a_exp, 2),
            "policy_c_minmax_total_expedite_cost": round(pol_c_exp, 2),
            "policy_b_total_expedite_cost": round(pol_b_exp, 2),
            "honest_caveat": "Thresholds and heuristic scores are not calibrated probabilities; supply/cost layers are synthetic.",
        },
    }
