"""Tests for src/engine/scoring.py, recommendations.py, planning.py, and kpis.py."""

from __future__ import annotations

import pandas as pd
import pytest

from src.engine.classification import classify_parts
from src.engine.forecast import forecast_parts
from src.engine.inventory import compute_inventory_timing
from src.engine.kpis import compute_kpis
from src.engine.planning import allocate_shared_stock_and_crew, plan_procurement_budget
from src.engine.recommendations import (
    build_maintenance_recommendations,
    build_procurement_recommendations,
)
from src.engine.scoring import score_maintenance, score_procurement


def _build_scoring_fixture():
    assets_df = pd.DataFrame(
        [
            {"asset_id": 1, "model": "model1", "age": 12, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 4000.0},
            {"asset_id": 2, "model": "model1", "age": 10, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 3000.0},
        ]
    )
    parts_df = pd.DataFrame(
        [
            {"part_id": "P_E1", "part_name": "Vital Out", "component": "comp1", "machine_model": "model1", "unit_cost": 100.0, "vendor_id": "V1", "ved_class": "V", "repair_hours": 4.0, "repair_qty": 1, "is_generic": False},
            {"part_id": "P_SUFF", "part_name": "Vital Ample", "component": "comp2", "machine_model": "model1", "unit_cost": 100.0, "vendor_id": "V1", "ved_class": "V", "repair_hours": 2.0, "repair_qty": 1, "is_generic": False},
            {"part_id": "P_OVER", "part_name": "Desirable Excess", "component": "comp3", "machine_model": "model1", "unit_cost": 50.0, "vendor_id": "V1", "ved_class": "D", "repair_hours": 1.0, "repair_qty": 1, "is_generic": True},
        ]
    )
    vendors_df = pd.DataFrame(
        [{"vendor_id": "V1", "vendor_name": "V1", "lead_time_mean_days": 14.0, "lead_time_std_days": 3.0, "on_time_rate": 0.9, "min_order_qty": 4}]
    )
    pam_df = pd.DataFrame(
        [
            {"part_id": "P_E1", "asset_id": 1, "qty_per_asset": 2},
            {"part_id": "P_E1", "asset_id": 2, "qty_per_asset": 2},
            {"part_id": "P_SUFF", "asset_id": 1, "qty_per_asset": 2},
            {"part_id": "P_OVER", "asset_id": 2, "qty_per_asset": 1},
        ]
    )
    inv_df = pd.DataFrame(
        [
            {"part_id": "P_E1", "on_hand": 0, "reserved_qty": 0, "min_stock": 2, "max_stock": 20, "open_po_qty": 0, "open_po_eta_date": None, "as_of_date": "2015-10-31"},
            {"part_id": "P_SUFF", "on_hand": 40, "reserved_qty": 0, "min_stock": 2, "max_stock": 50, "open_po_qty": 0, "open_po_eta_date": None, "as_of_date": "2015-10-31"},
            {"part_id": "P_OVER", "on_hand": 80, "reserved_qty": 0, "min_stock": 2, "max_stock": 10, "open_po_qty": 0, "open_po_eta_date": None, "as_of_date": "2015-10-31"},
        ]
    )
    months = pd.date_range("2015-01-01", "2015-10-01", freq="MS").strftime("%Y-%m-%d").tolist()
    cons_df = pd.DataFrame(
        [{"part_id": pid, "month": m, "qty": 2 if pid != "P_OVER" else 1} for pid in parts_df["part_id"] for m in months]
    )
    ah_df = pd.DataFrame(
        [
            {"asset_id": 1, "model": "model1", "age": 12, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 4000.0, "sensor_anomaly": 0.9, "error_score": 0.8, "error_count_7d": 4, "failure_risk_index": 0.87, "health_score": 13.0, "telemetry_missing": False, "est_days_to_failure": 5.0, "top_factor": "vibration_mean", "sensor_z_scores": {}, "repeat_failure_count": 2, "data_quality_warnings": []},
            {"asset_id": 2, "model": "model1", "age": 10, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 3000.0, "sensor_anomaly": 0.7, "error_score": 0.4, "error_count_7d": 2, "failure_risk_index": 0.61, "health_score": 39.0, "telemetry_missing": False, "est_days_to_failure": 10.0, "top_factor": "vibration_mean", "sensor_z_scores": {}, "repeat_failure_count": 1, "data_quality_warnings": []},
        ]
    )
    rep_df = pd.DataFrame(
        [
            {"asset_id": 1, "datetime": "2015-06-01 06:00:00", "component": "comp1", "is_failure": True},
            {"asset_id": 2, "datetime": "2015-07-01 06:00:00", "component": "comp1", "is_failure": True},
        ]
    )
    return assets_df, parts_df, vendors_df, pam_df, inv_df, cons_df, ah_df, rep_df


def test_scoring_overrides_sufficient_stock_guard_and_independence():
    assets_df, parts_df, vendors_df, pam_df, inv_df, cons_df, ah_df, rep_df = _build_scoring_fixture()
    cls_df = classify_parts(parts_df, cons_df, as_of_date="2015-10-31")
    fc_df = forecast_parts(parts_df, cons_df, None, pam_df, assets_df, ah_df, as_of_date="2015-10-31")
    inv_t = compute_inventory_timing(parts_df, inv_df, vendors_df, fc_df, ah_df, pam_df, rep_df, None, as_of_date="2015-10-31")
    scored = score_procurement(inv_t, cls_df, parts_df, vendors_df, pam_df, ah_df, assets_df, fc_df).set_index("part_id")

    # E1 fires on P_E1 (vital, available_now=0)
    assert "E1" in scored.loc["P_E1", "override_rules"]
    assert scored.loc["P_E1", "priority_score"] >= 90.0
    assert scored.loc["P_E1", "tier"] == "Order now"

    # Sufficient-stock guard: P_SUFF linked to unhealthy Asset 1 must NOT trigger purchase
    assert scored.loc["P_SUFF", "suggested_order_qty"] == 0
    assert scored.loc["P_SUFF", "tier"] == "Monitor"

    # Overstock review on D class excess
    assert scored.loc["P_OVER", "tier"] == "Overstock review"

    # Configurable weights work
    scored_custom = score_procurement(
        inv_t, cls_df, parts_df, vendors_df, pam_df, ah_df, assets_df, fc_df,
        weights={"w_ved": 0.1, "w_stock": 0.7, "w_risk": 0.1, "w_cost": 0.1},
    )
    assert len(scored_custom) == 3

    # Maintenance priority is independent of inventory stock
    m_base = score_maintenance(assets_df, ah_df)
    assert m_base.iloc[0]["asset_id"] == 1
    assert m_base.iloc[0]["maintenance_priority_score"] > m_base.iloc[1]["maintenance_priority_score"]

    # Recommendations builders
    proc_recs = build_procurement_recommendations(scored.reset_index())
    assert all("reasons" in r and len(r["reasons"]) >= 1 for r in proc_recs)


def test_shared_stock_allocation_crew_limits_budget_and_kpis():
    assets_df, parts_df, vendors_df, pam_df, inv_df, cons_df, ah_df, rep_df = _build_scoring_fixture()
    # Give P_E1 only 1 unit on_hand -> Asset 1 gets Ready, Asset 2 gets Blocked (no double allocation)
    inv_one = inv_df.copy()
    inv_one.loc[inv_one["part_id"] == "P_E1", "on_hand"] = 1

    m_scores = score_maintenance(assets_df, ah_df)
    alloc = allocate_shared_stock_and_crew(
        m_scores, assets_df, parts_df, pam_df, inv_one, rep_df, None, as_of_date="2015-10-31", crew_hours_limit=10.0
    ).set_index("asset_id")
    assert alloc.loc[1, "availability_status"] == "Ready"
    assert alloc.loc[1, "allocated_qty"] == 1
    assert alloc.loc[2, "availability_status"] == "Blocked"
    assert alloc.loc[2, "allocated_qty"] == 0

    # Tight crew hours (2h < 4h repair_hours) -> Deferred: crew hours
    alloc_tight = allocate_shared_stock_and_crew(
        m_scores, assets_df, parts_df, pam_df, inv_one, rep_df, None, as_of_date="2015-10-31", crew_hours_limit=2.0
    ).set_index("asset_id")
    assert alloc_tight.loc[1, "availability_status"] == "Deferred: crew hours"

    # Unmapped asset parts -> warning, never Blocked
    pam_empty = pam_df[pam_df["part_id"] == "NONE"].copy()
    alloc_unmapped = allocate_shared_stock_and_crew(
        m_scores, assets_df, parts_df, pam_empty, inv_one, rep_df, None, as_of_date="2015-10-31"
    )
    assert (alloc_unmapped["availability_status"] != "Blocked").all()
    assert all("required parts unknown" in w for w in alloc_unmapped["data_quality_warnings"])

    maint_recs = build_maintenance_recommendations(alloc.reset_index())
    assert len(maint_recs) == 2

    # Budget planner & deduplicated KPIs
    cls_df = classify_parts(parts_df, cons_df, as_of_date="2015-10-31")
    fc_df = forecast_parts(parts_df, cons_df, None, pam_df, assets_df, ah_df, as_of_date="2015-10-31")
    inv_t = compute_inventory_timing(parts_df, inv_df, vendors_df, fc_df, ah_df, pam_df, rep_df, None, as_of_date="2015-10-31")
    scored = score_procurement(inv_t, cls_df, parts_df, vendors_df, pam_df, ah_df, assets_df, fc_df)

    b_plan = plan_procurement_budget(scored, budget=100.0)
    assert b_plan["allocated_spend"] <= 100.0
    assert len(b_plan["deferred_items"]) >= 1

    kpis = compute_kpis(scored, alloc.reset_index(), assets_df, inv_df, parts_df, ah_df)
    assert kpis["downtime_cost_exposure"] >= 0.0
    assert "Heuristic" in kpis["downtime_exposure_label"]
