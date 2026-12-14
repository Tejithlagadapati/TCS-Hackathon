"""Procurement and maintenance prioritization scoring, emergency overrides, and tiering (METHODOLOGY Sections 7-8)."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
import config


def _normalize_procurement_weights(weights: dict[str, float] | None) -> dict[str, float]:
    if not weights:
        return dict(config.PROCUREMENT_WEIGHTS)

    mapped = {
        "criticality": float(weights.get("criticality", weights.get("w_ved", config.PROCUREMENT_WEIGHTS["criticality"]))),
        "stockout": float(weights.get("stockout", weights.get("w_stock", config.PROCUREMENT_WEIGHTS["stockout"]))),
        "failure": float(weights.get("failure", weights.get("w_risk", config.PROCUREMENT_WEIGHTS["failure"]))),
        "lead_time": float(weights.get("lead_time", weights.get("w_cost", config.PROCUREMENT_WEIGHTS["lead_time"]))),
    }
    mapped = {k: max(0.0, v) for k, v in mapped.items()}
    total = sum(mapped.values())
    if total <= config.EPSILON:
        return dict(config.PROCUREMENT_WEIGHTS)
    return {k: v / total for k, v in mapped.items()}


def _normalize_maintenance_weights(weights: dict[str, float] | None) -> dict[str, float]:
    if not weights:
        return dict(config.MAINTENANCE_WEIGHTS)
    mapped = {
        "sensor_anomaly": max(0.0, float(weights.get("sensor_anomaly", config.MAINTENANCE_WEIGHTS["sensor_anomaly"]))),
        "asset_criticality": max(0.0, float(weights.get("asset_criticality", config.MAINTENANCE_WEIGHTS["asset_criticality"]))),
        "error_score": max(0.0, float(weights.get("error_score", config.MAINTENANCE_WEIGHTS["error_score"]))),
    }
    total = sum(mapped.values())
    if total <= config.EPSILON:
        return dict(config.MAINTENANCE_WEIGHTS)
    return {k: v / total for k, v in mapped.items()}


def score_procurement(
    inventory_timing_df: pd.DataFrame,
    classification_df: pd.DataFrame,
    parts_df: pd.DataFrame,
    vendors_df: pd.DataFrame,
    part_asset_map_df: pd.DataFrame,
    asset_health_df: pd.DataFrame,
    assets_df: pd.DataFrame,
    forecast_df: pd.DataFrame | None = None,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Compute procurement priority scores (0-100), E1/E2/E3 overrides, tiers, and mitigation actions."""
    w = _normalize_procurement_weights(weights)

    cls_map = {str(r["part_id"]): r for _, r in classification_df.iterrows()} if not classification_df.empty else {}
    part_map = {str(r["part_id"]): r for _, r in parts_df.iterrows()} if not parts_df.empty else {}
    fc_map = {str(r["part_id"]): r for _, r in forecast_df.iterrows()} if (forecast_df is not None and not forecast_df.empty) else {}

    asset_crit_map = {
        int(r["asset_id"]): float(config.ASSET_CRITICALITY_WEIGHTS.get(str(r["criticality"]), config.UNKNOWN_RISK))
        for _, r in assets_df.iterrows()
    }
    asset_risk_map = {
        int(r["asset_id"]): float(r["failure_risk_index"])
        for _, r in asset_health_df.iterrows()
    }

    linked_by_part: dict[str, list[int]] = {}
    if part_asset_map_df is not None and not part_asset_map_df.empty:
        for pid, grp in part_asset_map_df.groupby("part_id"):
            linked_by_part[str(pid)] = sorted(grp["asset_id"].astype(int).unique().tolist())

    rows: list[dict[str, Any]] = []
    for _, inv in inventory_timing_df.iterrows():
        pid = str(inv["part_id"])
        p_row = part_map.get(pid)
        c_row = cls_map.get(pid)
        f_row = fc_map.get(pid)

        pname = str(p_row["part_name"]) if p_row is not None else pid
        ved = str(c_row["ved_class"]) if c_row is not None else str(p_row.get("ved_class", "E") if p_row is not None else "E")
        ved_weight = float(c_row["ved_weight"]) if c_row is not None else float(config.VED_WEIGHTS.get(ved, 0.6))
        abc = str(c_row["abc_class"]) if c_row is not None else "B"
        fsn = str(c_row["fsn_class"]) if c_row is not None else "S"

        warnings: list[str] = list(inv.get("data_quality_warnings", []))
        if c_row is not None:
            for cw in c_row.get("data_quality_warnings", []):
                if cw not in warnings:
                    warnings.append(cw)
        if f_row is not None:
            for fw in f_row.get("data_quality_warnings", []):
                if fw not in warnings:
                    warnings.append(fw)

        linked_aids = linked_by_part.get(pid, [])
        exposed_count = len(linked_aids)
        if linked_aids:
            max_asset_crit = max(asset_crit_map.get(a, config.UNKNOWN_RISK) for a in linked_aids)
            part_failure_risk = max(asset_risk_map.get(a, config.UNKNOWN_RISK) for a in linked_aids)
        else:
            max_asset_crit = float(config.UNKNOWN_RISK)
            part_failure_risk = float(config.UNKNOWN_RISK)
            if "no_asset_mapping" not in warnings:
                warnings.append("no_asset_mapping")

        criticality_score = 0.6 * ved_weight + 0.4 * max_asset_crit

        d_adj = float(f_row["d_adj"]) if (f_row is not None and pd.notna(f_row.get("d_adj"))) else None
        inv_missing = bool(inv.get("inventory_missing", False))
        stock_gap = float(inv["stock_gap"]) if pd.notna(inv.get("stock_gap")) else None
        q_rep = int(inv.get("Q_rep", 0))
        t_f = float(inv["T_f"]) if pd.notna(inv.get("T_f")) else None
        repair_shortfall = float(inv["repair_shortfall"]) if pd.notna(inv.get("repair_shortfall")) else None
        maint_gap = float(inv["maintenance_gap"]) if pd.notna(inv.get("maintenance_gap")) else None

        # Depletion risk
        if inv_missing or d_adj is None:
            dep_risk = float(config.UNKNOWN_RISK)
            if "depletion_risk_unknown" not in warnings:
                warnings.append("depletion_risk_unknown")
        elif d_adj == 0.0:
            dep_risk = 0.0
        elif stock_gap is not None:
            dep_risk = float(np.clip(1.0 - stock_gap / float(config.S_SAFE), 0.0, 1.0))
        else:
            dep_risk = float(config.UNKNOWN_RISK)

        # Repair risk
        if q_rep == 0:
            rep_risk = 0.0
        elif inv_missing or t_f is None:
            rep_risk = float(config.UNKNOWN_RISK)
            if "unknown_repair_timing_or_inventory" not in warnings:
                warnings.append("unknown_repair_timing_or_inventory")
        elif repair_shortfall is not None and repair_shortfall == 0.0:
            rep_risk = 0.0
        elif maint_gap is not None:
            rep_risk = float(np.clip(1.0 - maint_gap / float(config.S_SAFE), 0.0, 1.0))
        else:
            rep_risk = float(config.UNKNOWN_RISK)

        stockout_risk = max(dep_risk, rep_risk)

        L = float(inv["lead_time_mean_days"])
        on_time_rate = float(inv["on_time_rate"])
        lead_time_risk = float(np.clip((L / float(config.L_REF)) * (1.0 + (1.0 - on_time_rate)), 0.0, 1.0))

        raw_score = 100.0 * (
            w["criticality"] * criticality_score
            + w["stockout"] * stockout_risk
            + w["failure"] * part_failure_risk
            + w["lead_time"] * lead_time_risk
        )

        override_rules: list[str] = []
        floors: list[float] = []
        available_now = float(inv["available_now"]) if pd.notna(inv.get("available_now")) else None

        if bool(inv.get("e1_triggered", False)):
            override_rules.append("E1")
            floors.append(float(config.OVERRIDE_FLOORS["E1"]))

        if maint_gap is not None and maint_gap < 0.0 and t_f is not None and t_f <= float(config.IMMINENT_DAYS):
            override_rules.append("E2")
            floors.append(float(config.OVERRIDE_FLOORS["E2"]))

        if stock_gap is not None and stock_gap < 0.0 and ved in ("V", "E") and d_adj is not None and d_adj > 0.0:
            override_rules.append("E3")
            floors.append(float(config.OVERRIDE_FLOORS["E3"]))

        priority_score = round(max([raw_score] + floors), 2)

        need_to_order = bool(inv.get("need_to_order", False))
        qty_raw = inv.get("suggested_order_qty")
        qty = int(qty_raw) if pd.notna(qty_raw) else None
        excess_qty = float(inv["excess_qty"]) if pd.notna(inv.get("excess_qty")) else 0.0

        # Tier precedence + sufficient-stock guard
        if qty is not None and qty > 0 and (len(override_rules) > 0 or (need_to_order and priority_score >= 70.0)):
            tier = "Order now"
        elif qty is not None and qty > 0 and need_to_order and priority_score >= 45.0:
            tier = "Order this week"
        elif excess_qty > 0.0 and ved != "V" and not need_to_order:
            tier = "Overstock review"
        else:
            tier = "Monitor"

        lead_time_gap = float(inv["lead_time_gap"]) if pd.notna(inv.get("lead_time_gap")) else None
        po_late = bool(inv.get("po_late", False))
        po_overdue = bool(inv.get("po_overdue", False))
        urgent_mitigation = bool(
            (lead_time_gap is not None and lead_time_gap < 0.0) or po_late or po_overdue
        )

        mitigation_actions: list[str] = []
        if po_overdue:
            mitigation_actions.append("Escalate overdue open PO with vendor immediately")
        elif po_late:
            mitigation_actions.append("Expedite open PO delivery or arrange interim stock transfer")
        if lead_time_gap is not None and lead_time_gap < 0.0:
            mitigation_actions.append("Evaluate air-freight expedite or substitute vendor due to negative lead-time gap")
        if "E1" in override_rules:
            mitigation_actions.append("Zero available vital spare: verify warehouse count and fast-track replenishment")
        if tier == "Overstock review":
            mitigation_actions.append("Pause replenishment and evaluate return-to-vendor or inter-plant reallocation")

        score_breakdown = {
            "criticality_score": round(criticality_score, 4),
            "stockout_risk": round(stockout_risk, 4),
            "failure_risk": round(part_failure_risk, 4),
            "lead_time_risk": round(lead_time_risk, 4),
            "raw_score": round(raw_score, 2),
            "weights_used": w,
        }

        row_dict = inv.to_dict()
        row_dict.update(
            {
                "part_name": pname,
                "ved_class": ved,
                "abc_class": abc,
                "fsn_class": fsn,
                "unit_cost": float(p_row["unit_cost"]) if (p_row is not None and pd.notna(p_row.get("unit_cost"))) else None,
                "repair_hours": float(p_row["repair_hours"]) if (p_row is not None and pd.notna(p_row.get("repair_hours"))) else 0.0,
                "repair_qty": int(p_row["repair_qty"]) if (p_row is not None and pd.notna(p_row.get("repair_qty"))) else 1,
                "d_base": f_row.get("d_base") if f_row is not None else None,
                "d_load_uplift": f_row.get("d_load_uplift") if f_row is not None else None,
                "d_risk_uplift": f_row.get("d_risk_uplift") if f_row is not None else None,
                "d_adj": d_adj,
                "p50_demand": f_row.get("p50_demand") if f_row is not None else None,
                "p90_demand": f_row.get("p90_demand") if f_row is not None else None,
                "spike_flag": bool(f_row.get("spike_flag", False)) if f_row is not None else False,
                "load_factor": float(f_row.get("load_factor", 1.0)) if f_row is not None else 1.0,
                "exposed_assets_count": exposed_count,
                "exposed_asset_ids": linked_aids,
                "criticality_score": round(criticality_score, 4),
                "stockout_risk": round(stockout_risk, 4),
                "failure_risk": round(part_failure_risk, 4),
                "lead_time_risk": round(lead_time_risk, 4),
                "raw_priority_score": round(raw_score, 2),
                "priority_score": priority_score,
                "score_breakdown": score_breakdown,
                "override_rules": override_rules,
                "tier": tier,
                "urgent_mitigation_flag": urgent_mitigation,
                "mitigation_actions": mitigation_actions,
                "data_quality_warnings": warnings,
            }
        )
        rows.append(row_dict)

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(by=["priority_score", "part_id"], ascending=[False, True]).reset_index(drop=True)


def score_maintenance(
    assets_df: pd.DataFrame,
    asset_health_df: pd.DataFrame,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Compute asset-level maintenance priority score (0-100) completely independent of part availability."""
    w = _normalize_maintenance_weights(weights)
    merged = assets_df[["asset_id", "model", "age", "line_id", "criticality", "downtime_cost_per_hr"]].merge(
        asset_health_df.drop(columns=["model", "age", "line_id", "criticality", "downtime_cost_per_hr"], errors="ignore"),
        on="asset_id",
        how="left",
    )

    scores: list[float] = []
    for _, row in merged.iterrows():
        sa = float(row["sensor_anomaly"]) if pd.notna(row.get("sensor_anomaly")) else float(config.UNKNOWN_RISK)
        es = float(row["error_score"]) if pd.notna(row.get("error_score")) else float(config.UNKNOWN_RISK)
        crit = str(row.get("criticality", "B"))
        ac_w = float(config.ASSET_CRITICALITY_WEIGHTS.get(crit, config.UNKNOWN_RISK))
        score = 100.0 * (w["sensor_anomaly"] * sa + w["asset_criticality"] * ac_w + w["error_score"] * es)
        scores.append(round(float(score), 2))

    merged["maintenance_priority_score"] = scores
    return merged.sort_values(
        by=["maintenance_priority_score", "asset_id"], ascending=[False, True]
    ).reset_index(drop=True)
