"""Deduplicated heuristic downtime exposure and plant-level KPIs (METHODOLOGY Section 10)."""

from __future__ import annotations

from typing import Any
import pandas as pd
import config


def compute_kpis(
    scored_proc_df: pd.DataFrame,
    maint_alloc_df: pd.DataFrame,
    assets_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    parts_df: pd.DataFrame,
    asset_health_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
) -> dict[str, Any]:
    """Compute deduplicated asset-level heuristic downtime exposure, shortage counts, and inventory value."""
    asset_cost_map = dict(zip(assets_df["asset_id"].astype(int), assets_df["downtime_cost_per_hr"].astype(float)))
    asset_max_exposure: dict[int, float] = {}
    exposure_warnings: list[str] = []

    shortfall_rows = scored_proc_df[
        (scored_proc_df["lead_time_gap"].notna() & (scored_proc_df["lead_time_gap"] < 0))
        | (scored_proc_df["repair_shortfall"].notna() & (scored_proc_df["repair_shortfall"] > 0))
        | (scored_proc_df["tier"] == "Order now")
    ]

    for _, row in shortfall_rows.iterrows():
        repair_hours = float(row["repair_hours"]) if pd.notna(row.get("repair_hours")) else 0.0
        L = float(row["lead_time_mean_days"]) if pd.notna(row.get("lead_time_mean_days")) else float(config.DEFAULT_LEAD_TIME_DAYS)
        t_f = float(row["T_f"]) if pd.notna(row.get("T_f")) else None
        if t_f is None:
            hrs_exposed = repair_hours
            msg = f"{row['part_id']}: unknown T_f, using repair_hours only for exposure"
            if msg not in exposure_warnings:
                exposure_warnings.append(msg)
        else:
            hrs_exposed = repair_hours + max(0.0, L - t_f) * float(config.OPERATING_HOURS_PER_DAY)

        # Attribute exposure to driver asset (or exposed assets if driver is None) once per asset via max()
        driver = row.get("driver_asset_id")
        target_aids = [int(driver)] if pd.notna(driver) else list(row.get("exposed_asset_ids", []))
        for aid in target_aids:
            rate = asset_cost_map.get(int(aid), 0.0)
            exp_val = rate * hrs_exposed
            if exp_val > asset_max_exposure.get(int(aid), 0.0):
                asset_max_exposure[int(aid)] = exp_val

    total_downtime_exposure = round(float(sum(asset_max_exposure.values())), 2)

    # Inventory value from latest snapshot <= as_of_date
    inv = inventory_df[inventory_df["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"])
    latest_inv = inv.groupby("part_id", as_index=False).last()
    inv_valued = latest_inv.merge(parts_df[["part_id", "unit_cost"]], on="part_id", how="left")
    total_inventory_value = round(float((inv_valued["on_hand"] * inv_valued["unit_cost"].fillna(0.0)).sum()), 2)

    capital_tied_up_overstock = round(
        float(scored_proc_df["capital_tied_up"].fillna(0.0).sum()), 2
    )
    total_suggested_spend = round(
        float(
            scored_proc_df.loc[
                scored_proc_df["tier"].isin(["Order now", "Order this week"]),
                "estimated_cost",
            ].fillna(0.0).sum()
        ),
        2,
    )

    order_now_count = int((scored_proc_df["tier"] == "Order now").sum())
    order_this_week_count = int((scored_proc_df["tier"] == "Order this week").sum())
    overstock_count = int((scored_proc_df["tier"] == "Overstock review").sum())
    shortage_count = int(
        (
            (scored_proc_df["lead_time_gap"].notna() & (scored_proc_df["lead_time_gap"] < 0))
            | (scored_proc_df["e1_triggered"].astype(bool))
        ).sum()
    )

    blocked_maint = int((maint_alloc_df["availability_status"] == "Blocked").sum()) if not maint_alloc_df.empty else 0
    constrained_maint = int((maint_alloc_df["availability_status"] == "Constrained").sum()) if not maint_alloc_df.empty else 0
    ready_maint = int((maint_alloc_df["availability_status"] == "Ready").sum()) if not maint_alloc_df.empty else 0
    deferred_maint = int((maint_alloc_df["availability_status"] == "Deferred: crew hours").sum()) if not maint_alloc_df.empty else 0

    assets_at_risk = (
        int((asset_health_df["failure_risk_index"] >= config.RISK_ACTIVE).sum())
        if asset_health_df is not None and not asset_health_df.empty
        else len(maint_alloc_df)
    )

    return {
        "as_of_date": as_of_date,
        "downtime_cost_exposure": total_downtime_exposure,
        "downtime_exposure_label": "Heuristic downtime cost exposure if flagged shortfalls materialize",
        "exposed_asset_count": len(asset_max_exposure),
        "total_inventory_value": total_inventory_value,
        "capital_tied_up_overstock": capital_tied_up_overstock,
        "total_suggested_order_spend": total_suggested_spend,
        "order_now_count": order_now_count,
        "order_this_week_count": order_this_week_count,
        "overstock_count": overstock_count,
        "shortage_count": shortage_count,
        "assets_at_risk_count": assets_at_risk,
        "ready_maintenance_count": ready_maint,
        "constrained_maintenance_count": constrained_maint,
        "blocked_maintenance_count": blocked_maint,
        "deferred_maintenance_count": deferred_maint,
        "exposure_warnings": exposure_warnings,
    }
