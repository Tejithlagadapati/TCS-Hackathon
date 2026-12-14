"""Schema-compliant procurement and maintenance recommendation builders with plain-language explanations."""

from __future__ import annotations

from typing import Any
import pandas as pd


def _val_or_none(v: Any) -> Any:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if pd.isna(v) if not isinstance(v, (list, dict, str, bool)) else False:
        return None
    return v


def build_procurement_recommendations(scored_proc_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert scored procurement DataFrame into structured recommendation dicts with human-readable reasons."""
    recs: list[dict[str, Any]] = []
    for _, r in scored_proc_df.iterrows():
        reasons: list[str] = []
        avail = _val_or_none(r.get("available_now"))
        d_adj = _val_or_none(r.get("d_adj"))
        doc = _val_or_none(r.get("days_of_cover"))
        rop = _val_or_none(r.get("reorder_point"))
        lt_gap = _val_or_none(r.get("lead_time_gap"))
        gap_type = str(r.get("gap_type", "none"))
        overrides = list(r.get("override_rules", []))
        sp = _val_or_none(r.get("shortage_probability"))
        excess = _val_or_none(r.get("excess_qty")) or 0.0

        if "E1" in overrides:
            reasons.append("Vital part has 0 available stock with linked operational assets and no imminent PO")
        if "E2" in overrides:
            reasons.append("Imminent asset failure window falls inside vendor lead time")
        if "E3" in overrides:
            reasons.append("Projected stockout occurs before vendor lead time completes")

        if avail is not None and rop is not None and avail < rop and r.get("need_to_order"):
            reasons.append(f"Available stock ({avail:.0f}) is below reorder point ({rop:.1f})")
        if lt_gap is not None and lt_gap < 0:
            reasons.append(f"Negative {gap_type.replace('_', ' ')} gap of {lt_gap:.1f} days")
        if doc is not None:
            reasons.append(f"Current cover is {doc:.1f} days at {d_adj:.2f} units/day adjusted demand")
        if sp is not None and sp >= 0.25:
            reasons.append(f"Monte Carlo shortage probability is {sp * 100:.1f}% over vendor lead time")
        if r.get("spike_flag"):
            reasons.append("Recent monthly consumption spiked >2x above historical average")
        if r.get("tier") == "Overstock review" and excess > 0:
            reasons.append(f"Excess stock of {excess:.0f} units above 180-day/max-stock threshold")
        if not reasons:
            reasons.append("Current stock and pipeline cover projected demand within lead time")

        recs.append(
            {
                "part_id": str(r["part_id"]),
                "part_name": str(r.get("part_name", r["part_id"])),
                "vendor_id": str(r.get("vendor_id", "")),
                "ved_class": str(r.get("ved_class", "E")),
                "abc_class": str(r.get("abc_class", "B")),
                "fsn_class": str(r.get("fsn_class", "S")),
                "tier": str(r["tier"]),
                "priority_score": float(r["priority_score"]),
                "score_breakdown": r.get("score_breakdown", {}),
                "available_stock": avail,
                "on_hand": _val_or_none(r.get("on_hand")),
                "reserved_qty": _val_or_none(r.get("reserved_qty")),
                "open_po_qty": _val_or_none(r.get("open_po_qty")),
                "po_eta_days": _val_or_none(r.get("po_eta_days")),
                "forecast_daily_demand": d_adj,
                "d_base": _val_or_none(r.get("d_base")),
                "d_load_uplift": _val_or_none(r.get("d_load_uplift")),
                "d_risk_uplift": _val_or_none(r.get("d_risk_uplift")),
                "p50_demand": _val_or_none(r.get("p50_demand")),
                "p90_demand": _val_or_none(r.get("p90_demand")),
                "spike_flag": bool(r.get("spike_flag", False)),
                "load_factor": float(r.get("load_factor", 1.0)),
                "days_of_cover": doc,
                "safety_stock": _val_or_none(r.get("safety_stock")),
                "reorder_point": rop,
                "stock_gap": _val_or_none(r.get("stock_gap")),
                "maintenance_gap": _val_or_none(r.get("maintenance_gap")),
                "lead_time_gap": lt_gap,
                "gap_type": gap_type,
                "need_to_order": bool(r.get("need_to_order", False)),
                "suggested_order_qty": int(r["suggested_order_qty"]) if pd.notna(r.get("suggested_order_qty")) else None,
                "estimated_cost": _val_or_none(r.get("estimated_cost")),
                "excess_qty": excess,
                "capital_tied_up": _val_or_none(r.get("capital_tied_up")),
                "shortage_probability": sp,
                "exposed_assets": {
                    "count": int(r.get("exposed_assets_count", 0)),
                    "asset_ids": list(r.get("exposed_asset_ids", [])),
                },
                "urgent_mitigation_flag": bool(r.get("urgent_mitigation_flag", False)),
                "reasons": reasons,
                "override_rules": overrides,
                "mitigation_actions": list(r.get("mitigation_actions", [])),
                "data_quality_warnings": list(r.get("data_quality_warnings", [])),
            }
        )
    return recs


def build_maintenance_recommendations(allocated_maint_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert maintenance scoring/allocation DataFrame into structured maintenance recommendation dicts."""
    recs: list[dict[str, Any]] = []
    for _, r in allocated_maint_df.iterrows():
        reasons: list[str] = []
        sa = _val_or_none(r.get("sensor_anomaly"))
        es = _val_or_none(r.get("error_score"))
        fri = float(r.get("failure_risk_index", 0.0))
        status = str(r.get("availability_status", "Ready"))
        target = _val_or_none(r.get("suggested_inspection_target"))
        part_id = _val_or_none(r.get("provisional_part_id"))
        top_factor = str(r.get("top_factor", ""))
        repeat_cnt = int(r.get("repeat_failure_count", 0))

        if sa is not None and sa >= 0.5:
            reasons.append(f"Elevated sensor drift detected ({top_factor})")
        elif r.get("telemetry_missing"):
            reasons.append("Telemetry missing or insufficient baseline; using unknown-risk fallback")

        if es is not None and es > 0:
            reasons.append(f"{int(r.get('error_count_7d', 0))} error events in last 7 days")
        if repeat_cnt >= 2:
            reasons.append(f"{repeat_cnt} historical/noted repeat failure events on record")
        if target:
            reasons.append(f"Provisional inspection target: {target} (most frequent historical failure on {r.get('model')})")
        if status != "Ready" and _val_or_none(r.get("scheduling_constraint_reason")):
            reasons.append(f"Scheduling constraint: {r['scheduling_constraint_reason']}")
        if not reasons:
            reasons.append(f"Heuristic failure-risk index {fri:.2f} within normal operating bounds")

        recs.append(
            {
                "asset_id": int(r["asset_id"]),
                "line_id": str(r.get("line_id", "")),
                "model": str(r.get("model", "")),
                "criticality": str(r.get("criticality", "B")),
                "downtime_cost_per_hr": float(r.get("downtime_cost_per_hr", 0.0)),
                "health_indicators": {
                    "sensor_anomaly": sa,
                    "error_score": es,
                    "error_count_7d": _val_or_none(r.get("error_count_7d")),
                    "failure_risk_index": fri,
                    "health_score": float(r.get("health_score", 100.0 * (1.0 - fri))),
                    "ml_failure_score": _val_or_none(r.get("ml_failure_score")),
                    "top_factor": top_factor,
                    "sensor_z_scores": r.get("sensor_z_scores", {}),
                },
                "maintenance_priority_score": float(r["maintenance_priority_score"]),
                "est_days_to_failure": _val_or_none(r.get("est_days_to_failure")),
                "suggested_inspection_target": target,
                "provisional_required_part": part_id,
                "provisional_required_part_name": _val_or_none(r.get("provisional_part_name")),
                "provisional_required_qty": int(r["provisional_required_qty"]) if pd.notna(r.get("provisional_required_qty")) else None,
                "allocated_qty": int(r["allocated_qty"]) if pd.notna(r.get("allocated_qty")) else 0,
                "estimated_crew_hours": float(r["estimated_crew_hours"]) if pd.notna(r.get("estimated_crew_hours")) else None,
                "availability_status": status,
                "scheduled": bool(r.get("scheduled", False)),
                "scheduling_constraint_reason": _val_or_none(r.get("scheduling_constraint_reason")),
                "repeat_failure_count": repeat_cnt,
                "reasons": reasons,
                "data_quality_warnings": list(r.get("data_quality_warnings", [])),
            }
        )
    return recs
