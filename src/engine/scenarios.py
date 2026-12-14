"""End-to-end pure-Python pipeline runner and deep-copy What-If scenario simulator (METHODOLOGY Section 13)."""

from __future__ import annotations

from typing import Any
import pandas as pd
import config
from src.engine.classification import classify_parts
from src.engine.forecast import forecast_parts
from src.engine.inventory import compute_inventory_timing
from src.engine.kpis import compute_kpis
from src.engine.planning import allocate_shared_stock_and_crew
from src.engine.recommendations import (
    build_maintenance_recommendations,
    build_procurement_recommendations,
)
from src.engine.risk import score_asset_health, train_and_score_failure_ml
from src.engine.scoring import score_maintenance, score_procurement


def run_engine_pipeline(
    tables: dict[str, pd.DataFrame],
    as_of_date: str = config.AS_OF_DATE,
    weights: dict[str, float] | None = None,
    crew_hours_limit: float = config.CREW_HOURS_LIMIT,
    estimate_horizon: bool = False,
    assumed_horizons: dict[int, float] | None = None,
    include_ml: bool = False,
    notes_features_df: pd.DataFrame | None = None,
    n_sim: int = config.MC_SIMULATIONS,
) -> dict[str, Any]:
    """Execute the complete pure-Python planning pipeline without mutating input tables."""
    assets_df = tables["assets"]
    health_df = tables["health_daily"]
    rep_df = tables.get("replacements")
    fail_df = tables.get("failures")
    parts_df = tables["parts"]
    pam_df = tables["part_asset_map"]
    vendors_df = tables["vendors"]
    inv_df = tables["inventory"]
    cons_df = tables["consumption_monthly"]
    sched_df = tables.get("production_schedule")

    classification_df = classify_parts(parts_df, cons_df, as_of_date=as_of_date)
    asset_health_df = score_asset_health(
        assets_df=assets_df,
        health_daily_df=health_df,
        replacements_df=rep_df,
        failures_df=fail_df,
        notes_features_df=notes_features_df,
        as_of_date=as_of_date,
        estimate_horizon=estimate_horizon,
        assumed_horizons=assumed_horizons,
    )

    ml_metrics: dict[str, Any] = {}
    if include_ml and fail_df is not None:
        ml_df = train_and_score_failure_ml(assets_df, health_df, fail_df, as_of_date=as_of_date)
        ml_metrics = dict(ml_df.attrs.get("metrics", {}))
        asset_health_df = asset_health_df.merge(
            ml_df[["asset_id", "ml_failure_score", "ml_model_trained"]],
            on="asset_id",
            how="left",
        )
    else:
        asset_health_df["ml_failure_score"] = None
        asset_health_df["ml_model_trained"] = False

    forecast_df = forecast_parts(
        parts_df=parts_df,
        consumption_monthly_df=cons_df,
        production_schedule_df=sched_df,
        part_asset_map_df=pam_df,
        assets_df=assets_df,
        asset_health_df=asset_health_df,
        as_of_date=as_of_date,
    )

    inventory_timing_df = compute_inventory_timing(
        parts_df=parts_df,
        inventory_df=inv_df,
        vendors_df=vendors_df,
        forecast_df=forecast_df,
        asset_health_df=asset_health_df,
        part_asset_map_df=pam_df,
        replacements_df=rep_df,
        failures_df=fail_df,
        as_of_date=as_of_date,
        n_sim=n_sim,
    )

    scored_proc_df = score_procurement(
        inventory_timing_df=inventory_timing_df,
        classification_df=classification_df,
        parts_df=parts_df,
        vendors_df=vendors_df,
        part_asset_map_df=pam_df,
        asset_health_df=asset_health_df,
        assets_df=assets_df,
        forecast_df=forecast_df,
        weights=weights,
    )

    maint_scores_df = score_maintenance(assets_df, asset_health_df)
    maint_alloc_df = allocate_shared_stock_and_crew(
        maintenance_scores_df=maint_scores_df,
        assets_df=assets_df,
        parts_df=parts_df,
        part_asset_map_df=pam_df,
        inventory_df=inv_df,
        replacements_df=rep_df,
        failures_df=fail_df,
        as_of_date=as_of_date,
        crew_hours_limit=crew_hours_limit,
    )

    kpis = compute_kpis(
        scored_proc_df=scored_proc_df,
        maint_alloc_df=maint_alloc_df,
        assets_df=assets_df,
        inventory_df=inv_df,
        parts_df=parts_df,
        asset_health_df=asset_health_df,
        as_of_date=as_of_date,
    )

    proc_recs = build_procurement_recommendations(scored_proc_df)
    maint_recs = build_maintenance_recommendations(maint_alloc_df)

    return {
        "classification_df": classification_df,
        "asset_health_df": asset_health_df,
        "forecast_df": forecast_df,
        "inventory_timing_df": inventory_timing_df,
        "scored_proc_df": scored_proc_df,
        "maint_scores_df": maint_scores_df,
        "maint_alloc_df": maint_alloc_df,
        "kpis": kpis,
        "procurement_recommendations": proc_recs,
        "maintenance_recommendations": maint_recs,
        "forecast_benchmark": dict(forecast_df.attrs.get("benchmark", {})),
        "ml_metrics": ml_metrics,
    }


def _apply_scenario_overrides(
    sim_tables: dict[str, pd.DataFrame],
    scenario_spec: dict[str, Any],
    as_of_date: str,
) -> None:
    """Mutate sim_tables (already deep-copied) according to structured overrides and flat parameters."""
    overrides = scenario_spec.get("overrides") or {}
    target_part = scenario_spec.get("part_id")

    # 1. Structured table -> key -> field -> value overrides (scenarios.json contract)
    if "vendors" in overrides:
        v_df = sim_tables["vendors"]
        for vid, fields in overrides["vendors"].items():
            mask = v_df["vendor_id"].astype(str) == str(vid)
            for field, val in fields.items():
                if field in v_df.columns:
                    v_df.loc[mask, field] = val

    if "production_schedule" in overrides and "production_schedule" in sim_tables:
        s_df = sim_tables["production_schedule"]
        for line_id, fields in overrides["production_schedule"].items():
            mask_future = (s_df["line_id"].astype(str) == str(line_id)) & (s_df["week_start"] > as_of_date)
            if not mask_future.any():
                mask_future = s_df["line_id"].astype(str) == str(line_id)
            for field, val in fields.items():
                if field in s_df.columns:
                    s_df.loc[mask_future, field] = val

    if "inventory" in overrides:
        i_df = sim_tables["inventory"]
        for pid, fields in overrides["inventory"].items():
            mask = (i_df["part_id"].astype(str) == str(pid)) & (i_df["as_of_date"] <= as_of_date)
            if mask.any():
                latest_idx = i_df.loc[mask, "as_of_date"].idxmax()
                for field, val in fields.items():
                    if field in i_df.columns:
                        i_df.at[latest_idx, field] = val
                if float(i_df.at[latest_idx, "reserved_qty"]) > float(i_df.at[latest_idx, "on_hand"]):
                    i_df.at[latest_idx, "reserved_qty"] = i_df.at[latest_idx, "on_hand"]

    if "assets" in overrides:
        a_df = sim_tables["assets"]
        for aid_key, fields in overrides["assets"].items():
            mask = a_df["asset_id"].astype(int) == int(aid_key)
            for field, val in fields.items():
                if field in a_df.columns:
                    a_df.loc[mask, field] = val

    if "parts" in overrides:
        p_df = sim_tables["parts"]
        for pid, fields in overrides["parts"].items():
            mask = p_df["part_id"].astype(str) == str(pid)
            for field, val in fields.items():
                if field in p_df.columns:
                    p_df.loc[mask, field] = val

    # 2. Custom interactive parameters
    vendor_delay = scenario_spec.get("vendor_delay_days")
    if vendor_delay is not None and float(vendor_delay) != 0.0:
        v_df = sim_tables["vendors"]
        delay = float(vendor_delay)
        vendor_id = scenario_spec.get("vendor_id")
        if vendor_id:
            mask = v_df["vendor_id"].astype(str) == str(vendor_id)
        elif target_part:
            p_match = sim_tables["parts"][sim_tables["parts"]["part_id"].astype(str) == str(target_part)]
            vids = set(p_match["vendor_id"].astype(str))
            mask = v_df["vendor_id"].astype(str).isin(vids)
        else:
            mask = pd.Series(True, index=v_df.index)
        v_df.loc[mask, "lead_time_mean_days"] = (v_df.loc[mask, "lead_time_mean_days"].astype(float) + delay).clip(lower=1.0)

    demand_mult = scenario_spec.get("demand_multiplier")
    if demand_mult is not None and float(demand_mult) != 1.0:
        c_df = sim_tables["consumption_monthly"]
        mult = max(0.0, float(demand_mult))
        if target_part:
            mask = c_df["part_id"].astype(str) == str(target_part)
        else:
            mask = pd.Series(True, index=c_df.index)
        c_df.loc[mask, "qty"] = (c_df.loc[mask, "qty"].astype(float) * mult).round().astype(int)

    load_mult = scenario_spec.get("load_multiplier")
    if load_mult is not None and float(load_mult) != 1.0 and "production_schedule" in sim_tables:
        s_df = sim_tables["production_schedule"]
        mask = s_df["week_start"] > as_of_date
        if not mask.any():
            mask = pd.Series(True, index=s_df.index)
        s_df.loc[mask, "load_pct"] = (s_df.loc[mask, "load_pct"].astype(float) * float(load_mult)).clip(0.0, 150.0)

    inv_mult = scenario_spec.get("inventory_multiplier")
    if inv_mult is not None and float(inv_mult) != 1.0:
        i_df = sim_tables["inventory"]
        if target_part:
            mask = i_df["part_id"].astype(str) == str(target_part)
        else:
            mask = pd.Series(True, index=i_df.index)
        i_df.loc[mask, "on_hand"] = (i_df.loc[mask, "on_hand"].astype(float) * max(0.0, float(inv_mult))).round().astype(int)
        i_df.loc[mask, "reserved_qty"] = i_df.loc[mask, ["reserved_qty", "on_hand"]].min(axis=1)

    if bool(scenario_spec.get("expedite", False)):
        t0 = pd.Timestamp(as_of_date)
        fast_eta = (t0 + pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        i_df = sim_tables["inventory"]
        v_df = sim_tables["vendors"]
        if target_part:
            mask_po = (i_df["part_id"].astype(str) == str(target_part)) & (i_df["open_po_qty"] > 0)
            i_df.loc[mask_po, "open_po_eta_date"] = fast_eta
            p_match = sim_tables["parts"][sim_tables["parts"]["part_id"].astype(str) == str(target_part)]
            vids = set(p_match["vendor_id"].astype(str))
            v_mask = v_df["vendor_id"].astype(str).isin(vids)
            v_df.loc[v_mask, "lead_time_mean_days"] = (v_df.loc[v_mask, "lead_time_mean_days"].astype(float) * 0.5).clip(lower=1.0)
        else:
            mask_po = i_df["open_po_qty"] > 0
            i_df.loc[mask_po, "open_po_eta_date"] = fast_eta
            v_df["lead_time_mean_days"] = (v_df["lead_time_mean_days"].astype(float) * 0.5).clip(lower=1.0)


def simulate_scenario(
    baseline_tables: dict[str, pd.DataFrame],
    scenario_spec: dict[str, Any],
    as_of_date: str = config.AS_OF_DATE,
    weights: dict[str, float] | None = None,
    crew_hours_limit: float = config.CREW_HOURS_LIMIT,
) -> dict[str, Any]:
    """Run baseline vs deep-copied scenario simulation without ever mutating baseline_tables."""
    sim_tables = {name: df.copy(deep=True) for name, df in baseline_tables.items()}
    _apply_scenario_overrides(sim_tables, scenario_spec, as_of_date=as_of_date)

    assumed_horizons = scenario_spec.get("assumed_horizons")
    before = run_engine_pipeline(
        baseline_tables,
        as_of_date=as_of_date,
        weights=weights,
        crew_hours_limit=crew_hours_limit,
    )
    after = run_engine_pipeline(
        sim_tables,
        as_of_date=as_of_date,
        weights=weights,
        crew_hours_limit=crew_hours_limit,
        assumed_horizons=assumed_horizons,
    )

    # Optional order_qty_override post-adjustment on 'after'
    qty_override = scenario_spec.get("order_qty_override")
    if qty_override is not None:
        after_df = after["scored_proc_df"].copy()
        if isinstance(qty_override, dict):
            for pid, q_val in qty_override.items():
                m = after_df["part_id"] == str(pid)
                if m.any():
                    after_df.loc[m, "suggested_order_qty"] = int(q_val)
                    after_df.loc[m, "estimated_cost"] = (
                        int(q_val) * after_df.loc[m, "unit_cost"].fillna(0.0)
                    ).round(2)
        elif scenario_spec.get("part_id"):
            m = after_df["part_id"] == str(scenario_spec["part_id"])
            if m.any():
                after_df.loc[m, "suggested_order_qty"] = int(qty_override)
                after_df.loc[m, "estimated_cost"] = (
                    int(qty_override) * after_df.loc[m, "unit_cost"].fillna(0.0)
                ).round(2)
        after["scored_proc_df"] = after_df
        after["procurement_recommendations"] = build_procurement_recommendations(after_df)
        after["kpis"] = compute_kpis(
            after_df,
            after["maint_alloc_df"],
            sim_tables["assets"],
            sim_tables["inventory"],
            sim_tables["parts"],
            after["asset_health_df"],
            as_of_date=as_of_date,
        )

    b_map = {r["part_id"]: r for r in before["procurement_recommendations"]}
    a_map = {r["part_id"]: r for r in after["procurement_recommendations"]}

    newly_critical_parts: list[dict[str, Any]] = []
    part_deltas: list[dict[str, Any]] = []
    for pid in sorted(set(b_map) | set(a_map)):
        br = b_map.get(pid, {})
        ar = a_map.get(pid, {})
        b_tier = br.get("tier")
        a_tier = ar.get("tier")
        b_sp = br.get("shortage_probability")
        a_sp = ar.get("shortage_probability")
        sp_delta = round(a_sp - b_sp, 4) if (b_sp is not None and a_sp is not None) else None

        delta_row = {
            "part_id": pid,
            "part_name": ar.get("part_name", br.get("part_name", pid)),
            "before_tier": b_tier,
            "after_tier": a_tier,
            "before_priority_score": br.get("priority_score"),
            "after_priority_score": ar.get("priority_score"),
            "before_shortage_probability": b_sp,
            "after_shortage_probability": a_sp,
            "shortage_probability_delta": sp_delta,
            "before_suggested_qty": br.get("suggested_order_qty"),
            "after_suggested_qty": ar.get("suggested_order_qty"),
            "before_lead_time_gap": br.get("lead_time_gap"),
            "after_lead_time_gap": ar.get("lead_time_gap"),
            "before_estimated_cost": br.get("estimated_cost"),
            "after_estimated_cost": ar.get("estimated_cost"),
        }
        part_deltas.append(delta_row)

        escalated = (a_tier == "Order now" and b_tier != "Order now") or (
            sp_delta is not None and sp_delta >= 0.15
        )
        if escalated:
            newly_critical_parts.append(delta_row)

    bm_map = {r["asset_id"]: r for r in before["maintenance_recommendations"]}
    am_map = {r["asset_id"]: r for r in after["maintenance_recommendations"]}
    affected_assets: list[dict[str, Any]] = []
    for aid in sorted(set(bm_map) | set(am_map)):
        bm = bm_map.get(aid)
        am = am_map.get(aid)
        if bm is None or am is None or (
            bm.get("availability_status") != am.get("availability_status")
            or bm.get("maintenance_priority_score") != am.get("maintenance_priority_score")
        ):
            affected_assets.append(
                {
                    "asset_id": aid,
                    "before_status": bm.get("availability_status") if bm else None,
                    "after_status": am.get("availability_status") if am else None,
                    "before_priority_score": bm.get("maintenance_priority_score") if bm else None,
                    "after_priority_score": am.get("maintenance_priority_score") if am else None,
                }
            )

    b_probs = [r["shortage_probability"] for r in before["procurement_recommendations"] if r["shortage_probability"] is not None]
    a_probs = [r["shortage_probability"] for r in after["procurement_recommendations"] if r["shortage_probability"] is not None]
    avg_sp_before = round(sum(b_probs) / len(b_probs), 4) if b_probs else 0.0
    avg_sp_after = round(sum(a_probs) / len(a_probs), 4) if a_probs else 0.0

    bk = before["kpis"]
    ak = after["kpis"]
    deltas = {
        "shortage_count_delta": ak["shortage_count"] - bk["shortage_count"],
        "order_now_count_delta": ak["order_now_count"] - bk["order_now_count"],
        "downtime_exposure_delta": round(ak["downtime_cost_exposure"] - bk["downtime_cost_exposure"], 2),
        "total_order_spend_delta": round(ak["total_suggested_order_spend"] - bk["total_suggested_order_spend"], 2),
        "avg_shortage_prob_before": avg_sp_before,
        "avg_shortage_prob_after": avg_sp_after,
        "avg_shortage_prob_delta": round(avg_sp_after - avg_sp_before, 4),
    }

    return {
        "scenario_id": scenario_spec.get("id", "CUSTOM"),
        "description": scenario_spec.get("description", "Custom what-if simulation"),
        "as_of_date": as_of_date,
        "before": {
            "kpis": bk,
            "procurement": before["procurement_recommendations"],
            "maintenance": before["maintenance_recommendations"],
        },
        "after": {
            "kpis": ak,
            "procurement": after["procurement_recommendations"],
            "maintenance": after["maintenance_recommendations"],
        },
        "deltas": deltas,
        "newly_critical_parts": newly_critical_parts,
        "affected_assets": affected_assets,
        "part_deltas": part_deltas,
    }
