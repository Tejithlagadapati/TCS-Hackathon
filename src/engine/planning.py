"""Shared-stock allocation, crew-hour scheduling, and cost-aware procurement budget planning (METHODOLOGY Sections 9 & 13)."""

from __future__ import annotations

from typing import Any
import pandas as pd
import config
from src.engine.risk import get_provisional_targets


def allocate_shared_stock_and_crew(
    maintenance_scores_df: pd.DataFrame,
    assets_df: pd.DataFrame,
    parts_df: pd.DataFrame,
    part_asset_map_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    replacements_df: pd.DataFrame | None = None,
    failures_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
    crew_hours_limit: float = config.CREW_HOURS_LIMIT,
    risk_active: float = config.RISK_ACTIVE,
) -> pd.DataFrame:
    """Allocate shared available_now stock and CREW_HOURS_LIMIT greedily by maintenance_priority_score."""
    t0 = pd.Timestamp(as_of_date)

    active = maintenance_scores_df[maintenance_scores_df["failure_risk_index"] >= risk_active].copy()
    if active.empty:
        return pd.DataFrame(
            columns=[
                "asset_id",
                "line_id",
                "model",
                "criticality",
                "downtime_cost_per_hr",
                "failure_risk_index",
                "maintenance_priority_score",
                "est_days_to_failure",
                "suggested_inspection_target",
                "provisional_part_id",
                "provisional_part_name",
                "provisional_required_qty",
                "allocated_qty",
                "estimated_crew_hours",
                "availability_status",
                "scheduled",
                "scheduling_constraint_reason",
                "data_quality_warnings",
            ]
        )

    active = active.sort_values(
        by=["maintenance_priority_score", "asset_id"], ascending=[False, True]
    ).reset_index(drop=True)

    targets_df = get_provisional_targets(
        assets_df=assets_df,
        replacements_df=replacements_df,
        failures_df=failures_df,
        part_asset_map_df=part_asset_map_df,
        parts_df=parts_df,
        as_of_date=as_of_date,
    )
    active = active.merge(targets_df, on="asset_id", how="left")

    # Build available_now and PO ETA lookup from inventory <= as_of_date
    inv = inventory_df[inventory_df["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"])
    avail_pool: dict[str, int] = {}
    po_info: dict[str, tuple[float, float | None]] = {}
    for pid, grp in inv.groupby("part_id"):
        row = grp.iloc[-1]
        pid_str = str(pid)
        avail_pool[pid_str] = max(0, int(row["on_hand"]) - int(row["reserved_qty"]))
        po_qty = float(row["open_po_qty"]) if pd.notna(row.get("open_po_qty")) else 0.0
        eta_days: float | None = None
        if po_qty > 0.0 and pd.notna(row.get("open_po_eta_date")):
            eta_dt = pd.Timestamp(row["open_po_eta_date"])
            eta_days = float(config.OVERDUE_PO_DELAY_DAYS) if eta_dt < t0 else float((eta_dt - t0).days)
        po_info[pid_str] = (po_qty, eta_days)

    # Pass 1: Allocate shared stock strictly in priority order
    pass1_rows: list[dict[str, Any]] = []
    for _, r in active.iterrows():
        row_dict = r.to_dict()
        warnings = list(row_dict.get("data_quality_warnings", []))
        ppid = row_dict.get("provisional_part_id")
        req_qty = row_dict.get("provisional_required_qty")
        t_f = row_dict.get("est_days_to_failure")

        if pd.isna(ppid) or ppid is None:
            if "required parts unknown" not in warnings:
                warnings.append("required parts unknown")
            row_dict["allocated_qty"] = 0
            row_dict["availability_status"] = "Constrained"
            row_dict["scheduling_constraint_reason"] = "required parts unknown"
            row_dict["scheduled"] = False
            row_dict["data_quality_warnings"] = warnings
            pass1_rows.append(row_dict)
            continue

        pid_str = str(ppid)
        req_q = int(req_qty) if pd.notna(req_qty) else 1

        if pid_str not in avail_pool:
            if "inventory_unknown" not in warnings:
                warnings.append("inventory_unknown")
            row_dict["allocated_qty"] = 0
            row_dict["availability_status"] = "Constrained"
            row_dict["scheduling_constraint_reason"] = "inventory unknown for provisional part"
            row_dict["scheduled"] = False
            row_dict["data_quality_warnings"] = warnings
            pass1_rows.append(row_dict)
            continue

        rem = avail_pool[pid_str]
        if rem >= req_q:
            avail_pool[pid_str] = rem - req_q
            row_dict["allocated_qty"] = req_q
            row_dict["availability_status"] = "Ready"
            row_dict["scheduling_constraint_reason"] = None
        elif rem > 0:
            avail_pool[pid_str] = 0
            row_dict["allocated_qty"] = rem
            row_dict["availability_status"] = "Constrained"
            row_dict["scheduling_constraint_reason"] = f"partial stock allocated ({rem}/{req_q})"
        else:
            po_qty, eta_days = po_info.get(pid_str, (0.0, None))
            if po_qty > 0.0 and eta_days is not None and pd.notna(t_f) and eta_days <= float(t_f):
                row_dict["allocated_qty"] = 0
                row_dict["availability_status"] = "Constrained"
                row_dict["scheduling_constraint_reason"] = "open PO arrives before estimated failure window"
            else:
                row_dict["allocated_qty"] = 0
                row_dict["availability_status"] = "Blocked"
                row_dict["scheduling_constraint_reason"] = "Blocked: part unavailable"

        row_dict["scheduled"] = False
        row_dict["data_quality_warnings"] = warnings
        pass1_rows.append(row_dict)

    # Pass 2: Greedy crew-hour scheduling only for Ready activities
    rem_hours = float(crew_hours_limit)
    for row_dict in pass1_rows:
        if row_dict["availability_status"] != "Ready":
            continue
        hrs = float(row_dict["estimated_crew_hours"]) if pd.notna(row_dict.get("estimated_crew_hours")) else 0.0
        if rem_hours >= hrs:
            rem_hours -= hrs
            row_dict["scheduled"] = True
        else:
            row_dict["availability_status"] = "Deferred: crew hours"
            row_dict["scheduled"] = False
            row_dict["scheduling_constraint_reason"] = "Deferred: crew hours"

    out = pd.DataFrame(pass1_rows)
    out.attrs["remaining_crew_hours"] = round(rem_hours, 2)
    out.attrs["crew_hours_limit"] = float(crew_hours_limit)
    return out


def plan_procurement_budget(
    scored_proc_df: pd.DataFrame,
    budget: float | None = None,
    holding_cost_rate: float = config.HOLDING_COST_RATE,
    order_fixed_cost: float = config.ORDER_FIXED_COST,
    expedite_premium_rate: float = config.EXPEDITE_PREMIUM_RATE,
) -> dict[str, Any]:
    """Greedy procurement budget allocation over 'Order now' then 'Order this week' with holding/order/expedite costs."""
    tier_rank = {"Order now": 0, "Order this week": 1}
    cand = scored_proc_df[
        scored_proc_df["tier"].isin(["Order now", "Order this week"])
        & scored_proc_df["suggested_order_qty"].notna()
        & (scored_proc_df["suggested_order_qty"] > 0)
        & scored_proc_df["estimated_cost"].notna()
    ].copy()

    if cand.empty:
        return {
            "budget": budget,
            "allocated_spend": 0.0,
            "remaining_budget": budget,
            "total_ordering_cost": 0.0,
            "total_expedite_cost": 0.0,
            "total_holding_cost": 0.0,
            "funded_items": [],
            "deferred_items": [],
            "risk_reduction_pct": 0.0,
        }

    cand["_tier_rank"] = cand["tier"].map(tier_rank)
    cand = cand.sort_values(
        by=["_tier_rank", "priority_score", "part_id"],
        ascending=[True, False, True],
    )

    remaining_budget = float(budget) if budget is not None else None
    allocated_spend = 0.0
    total_order_cost = 0.0
    total_expedite_cost = 0.0
    total_holding_cost = 0.0
    funded_items: list[dict[str, Any]] = []
    deferred_items: list[dict[str, Any]] = []
    total_priority_mass = float(cand["priority_score"].sum())
    funded_priority_mass = 0.0

    for _, row in cand.iterrows():
        est_cost = float(row["estimated_cost"])
        qty = int(row["suggested_order_qty"])
        unit_cost = float(row["unit_cost"]) if pd.notna(row.get("unit_cost")) else 0.0
        avail = float(row["available_now"]) if pd.notna(row.get("available_now")) else 0.0
        urgent = bool(row.get("urgent_mitigation_flag", False))

        fixed_cost = float(order_fixed_cost)
        expedite_cost = round(est_cost * float(expedite_premium_rate), 2) if urgent else 0.0
        holding_cost = round((avail + 0.5 * qty) * unit_cost * float(holding_cost_rate), 2)

        item_summary = {
            "part_id": str(row["part_id"]),
            "part_name": str(row.get("part_name", row["part_id"])),
            "tier": str(row["tier"]),
            "priority_score": float(row["priority_score"]),
            "suggested_order_qty": qty,
            "estimated_cost": round(est_cost, 2),
            "order_fixed_cost": round(fixed_cost, 2),
            "expedite_cost": expedite_cost,
            "annual_holding_cost": holding_cost,
            "total_acquisition_cost": round(est_cost + fixed_cost + expedite_cost, 2),
            "shortage_probability": float(row["shortage_probability"]) if pd.notna(row.get("shortage_probability")) else None,
        }

        if remaining_budget is None or est_cost <= remaining_budget + config.EPSILON:
            if remaining_budget is not None:
                remaining_budget = max(0.0, remaining_budget - est_cost)
            allocated_spend += est_cost
            total_order_cost += fixed_cost
            total_expedite_cost += expedite_cost
            total_holding_cost += holding_cost
            funded_priority_mass += float(row["priority_score"])
            funded_items.append(item_summary)
        else:
            item_summary["deferral_reason"] = "exceeds remaining budget"
            deferred_items.append(item_summary)

    risk_reduction_pct = (
        round(100.0 * funded_priority_mass / total_priority_mass, 2)
        if total_priority_mass > 0.0
        else 0.0
    )

    return {
        "budget": budget,
        "allocated_spend": round(allocated_spend, 2),
        "remaining_budget": round(remaining_budget, 2) if remaining_budget is not None else None,
        "total_ordering_cost": round(total_order_cost, 2),
        "total_expedite_cost": round(total_expedite_cost, 2),
        "total_holding_cost": round(total_holding_cost, 2),
        "funded_items": funded_items,
        "deferred_items": deferred_items,
        "risk_reduction_pct": risk_reduction_pct,
    }
