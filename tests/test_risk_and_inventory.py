"""Tests for src/engine/risk.py and src/engine/inventory.py."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import config
from src.engine.inventory import (
    compute_inventory_timing,
    compute_safety_stock,
    compute_stockout_day,
    monte_carlo_shortage_prob,
)
from src.engine.risk import score_asset_health, train_and_score_failure_ml


def _make_health_window(asset_id: int, as_of: str = "2015-10-31", n_days: int = 100, zero_std_volt: bool = False) -> pd.DataFrame:
    t0 = pd.Timestamp(as_of)
    dates = pd.date_range(t0 - pd.Timedelta(days=n_days - 1), t0, freq="D")
    rng = np.random.default_rng(100 + asset_id)
    rows = []
    for dt in dates:
        is_recent = dt > (t0 - pd.Timedelta(days=7))
        rows.append(
            {
                "asset_id": asset_id,
                "date": dt.strftime("%Y-%m-%d"),
                "volt_mean": 170.0 if zero_std_volt else float(170.0 + rng.normal(0, 2.0)),
                "rotate_mean": float(440.0 + rng.normal(0, 5.0)),
                "pressure_mean": float(100.0 + rng.normal(0, 2.0)),
                "vibration_mean": float((60.0 if (asset_id == 1 and is_recent) else 40.0) + rng.normal(0, 1.5)),
                "reading_count": 24,
                "error_count_7d": 4 if (asset_id == 1 and is_recent) else 0,
            }
        )
    return pd.DataFrame(rows)


def test_score_asset_health_missing_telemetry_and_zero_std():
    assets_df = pd.DataFrame(
        [
            {"asset_id": 1, "model": "model1", "age": 10, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 3000.0},
            {"asset_id": 2, "model": "model1", "age": 5, "line_id": "L1", "criticality": "B", "downtime_cost_per_hr": 1500.0},
            {"asset_id": 3, "model": "model2", "age": 4, "line_id": "L2", "criticality": "C", "downtime_cost_per_hr": 800.0},
        ]
    )
    hd1 = _make_health_window(1, zero_std_volt=True)
    # Asset 2 has low reading_count (< MIN_READINGS) -> telemetry_missing
    hd2 = _make_health_window(2)
    hd2["reading_count"] = 5
    # Asset 3 has future rows that must be ignored + no recent rows -> missing
    hd3 = _make_health_window(3)
    hd3["date"] = (pd.to_datetime(hd3["date"]) + pd.Timedelta(days=100)).dt.strftime("%Y-%m-%d")

    hd = pd.concat([hd1, hd2, hd3], ignore_index=True)
    ah = score_asset_health(assets_df, hd, as_of_date="2015-10-31").set_index("asset_id")

    assert "volt_mean:zero_std" in ah.loc[1, "data_quality_warnings"]
    assert ah.loc[1, "failure_risk_index"] > 0.7
    assert ah.loc[1, "est_days_to_failure"] is None or pd.isna(ah.loc[1, "est_days_to_failure"])

    assert bool(ah.loc[2, "telemetry_missing"]) is True
    assert pd.isna(ah.loc[2, "sensor_anomaly"])
    # Missing telemetry must NOT report health_score = 100
    assert ah.loc[2, "health_score"] < 100.0

    assert bool(ah.loc[3, "telemetry_missing"]) is True
    assert ah.loc[3, "failure_risk_index"] == pytest.approx(config.UNKNOWN_RISK)


def test_train_and_score_failure_ml_no_leakage():
    assets_df = pd.DataFrame(
        [{"asset_id": i, "model": "model1", "age": 5 + i, "line_id": "L1", "criticality": "A", "downtime_cost_per_hr": 2000.0} for i in range(1, 7)]
    )
    hd = pd.concat([_make_health_window(i, n_days=140) for i in range(1, 7)], ignore_index=True)
    failures_df = pd.DataFrame(
        [
            {"asset_id": 1, "datetime": "2015-08-15 06:00:00", "component": "comp1"},
            {"asset_id": 2, "datetime": "2015-09-10 06:00:00", "component": "comp1"},
            {"asset_id": 3, "datetime": "2015-09-20 06:00:00", "component": "comp1"},
            # Future failure after AS_OF_DATE
            {"asset_id": 4, "datetime": "2015-11-15 06:00:00", "component": "comp1"},
        ]
    )
    ml1 = train_and_score_failure_ml(assets_df, hd, failures_df, as_of_date="2015-10-31")
    assert len(ml1) == 6
    assert (ml1["ml_failure_score"].between(0.0, 1.0)).all()

    # Mutate future failure -> score at 2015-10-31 must remain identical
    failures_mut = pd.concat(
        [failures_df, pd.DataFrame([{"asset_id": 5, "datetime": "2015-11-20 06:00:00", "component": "comp1"}])],
        ignore_index=True,
    )
    ml2 = train_and_score_failure_ml(assets_df, hd, failures_mut, as_of_date="2015-10-31")
    pd.testing.assert_frame_equal(ml1, ml2)


def test_safety_stock_monte_carlo_and_inventory_edge_cases():
    ss_low_lt = compute_safety_stock(d_adj=1.0, sigma_d=0.5, lead_time_mean=10.0, lead_time_std=0.0, ved_class="V")
    ss_high_lt = compute_safety_stock(d_adj=1.0, sigma_d=0.5, lead_time_mean=10.0, lead_time_std=5.0, ved_class="V")
    assert ss_high_lt > ss_low_lt

    # Stockout day with early vs late PO
    t_early, late_flag_early = compute_stockout_day(available_now=5.0, d_adj=1.0, open_po_qty=10.0, po_eta_days=3.0)
    assert t_early == pytest.approx(15.0)
    assert late_flag_early is False

    t_late, late_flag_late = compute_stockout_day(available_now=5.0, d_adj=1.0, open_po_qty=10.0, po_eta_days=8.0)
    assert t_late == pytest.approx(5.0)
    assert late_flag_late is True

    # Monte Carlo shortage probability
    p_low_stock = monte_carlo_shortage_prob(1.0, d_adj=0.8, sigma_d=0.3, lead_time_mean=14.0, lead_time_std=4.0)
    p_high_stock = monte_carlo_shortage_prob(50.0, d_adj=0.8, sigma_d=0.3, lead_time_mean=14.0, lead_time_std=4.0)
    assert 0.0 <= p_high_stock < p_low_stock <= 1.0
    assert monte_carlo_shortage_prob(0.0, d_adj=None, sigma_d=None, lead_time_mean=14.0, lead_time_std=4.0) is None
    assert monte_carlo_shortage_prob(5.0, d_adj=0.0, sigma_d=0.0, lead_time_mean=14.0, lead_time_std=4.0) == 0.0

    # Full compute_inventory_timing edge cases
    parts_df = pd.DataFrame(
        [
            {"part_id": "P_MISS_INV", "vendor_id": "V1", "ved_class": "V", "unit_cost": 100.0, "repair_qty": 1},
            {"part_id": "P_OVERDUE", "vendor_id": "V1", "ved_class": "E", "unit_cost": 50.0, "repair_qty": 1},
            {"part_id": "P_UNK_ETA", "vendor_id": "V1", "ved_class": "V", "unit_cost": 50.0, "repair_qty": 1},
            {"part_id": "P_CAP_MOQ", "vendor_id": "V2", "ved_class": "D", "unit_cost": 20.0, "repair_qty": 1},
        ]
    )
    vendors_df = pd.DataFrame(
        [
            {"vendor_id": "V1", "lead_time_mean_days": 14.0, "lead_time_std_days": 3.0, "on_time_rate": 0.9, "min_order_qty": 5},
            {"vendor_id": "V2", "lead_time_mean_days": 10.0, "lead_time_std_days": 2.0, "on_time_rate": 0.95, "min_order_qty": 20},
        ]
    )
    inv_df = pd.DataFrame(
        [
            {"part_id": "P_OVERDUE", "on_hand": 2, "reserved_qty": 0, "min_stock": 2, "max_stock": 25, "open_po_qty": 5, "open_po_eta_date": "2015-10-25", "as_of_date": "2015-10-31"},
            {"part_id": "P_UNK_ETA", "on_hand": 2, "reserved_qty": 0, "min_stock": 4, "max_stock": 20, "open_po_qty": 10, "open_po_eta_date": None, "as_of_date": "2015-10-31"},
            {"part_id": "P_CAP_MOQ", "on_hand": 5, "reserved_qty": 0, "min_stock": 6, "max_stock": 10, "open_po_qty": 0, "open_po_eta_date": None, "as_of_date": "2015-10-31"},
        ]
    )
    fc_df = pd.DataFrame(
        [
            {"part_id": "P_MISS_INV", "d_adj": 0.5, "sigma_d": 0.2},
            {"part_id": "P_OVERDUE", "d_adj": 0.5, "sigma_d": 0.2},
            {"part_id": "P_UNK_ETA", "d_adj": 0.5, "sigma_d": 0.2},
            {"part_id": "P_CAP_MOQ", "d_adj": 0.5, "sigma_d": 0.2},
        ]
    )

    res = compute_inventory_timing(parts_df, inv_df, vendors_df, fc_df, as_of_date="2015-10-31").set_index("part_id")
    # Missing inventory never becomes 0 and suppresses purchase quantity
    assert bool(res.loc["P_MISS_INV", "inventory_missing"]) is True
    assert pd.isna(res.loc["P_MISS_INV", "available_now"])
    assert pd.isna(res.loc["P_MISS_INV", "suggested_order_qty"])

    # Overdue PO gets 7-day assumed delay
    assert bool(res.loc["P_OVERDUE", "po_overdue"]) is True
    assert res.loc["P_OVERDUE", "po_eta_days"] == pytest.approx(config.OVERDUE_PO_DELAY_DAYS)

    # Unknown ETA excluded from IP_L
    assert res.loc["P_UNK_ETA", "IP_L"] == pytest.approx(2.0)
    assert "unknown_po_eta" in res.loc["P_UNK_ETA", "data_quality_warnings"]

    # MOQ=20 exceeds cap=10-5=5 -> capped at 5 with approval flag
    assert res.loc["P_CAP_MOQ", "suggested_order_qty"] == 5
    assert "moq_exceeds_max_stock_cap_needs_approval" in res.loc["P_CAP_MOQ", "data_quality_warnings"]
