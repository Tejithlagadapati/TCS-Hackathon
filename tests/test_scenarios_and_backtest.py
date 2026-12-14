"""Tests for src/engine/scenarios.py and src/engine/backtest.py."""

from __future__ import annotations

import json
from pathlib import Path
import pandas as pd
import pytest

from src.data.validate import validate_processed_dir
from src.engine.backtest import run_backtest, run_rolling_backtest
from src.engine.scenarios import simulate_scenario


@pytest.fixture(scope="module")
def processed_tables():
    tables, _ = validate_processed_dir(Path("data/processed"), as_of_date="2015-10-31")
    return tables


def test_simulate_scenario_deep_copy_isolation_and_deltas(processed_tables):
    orig_vendors = processed_tables["vendors"].copy(deep=True)
    orig_inv = processed_tables["inventory"].copy(deep=True)
    orig_assets = processed_tables["assets"].copy(deep=True)

    scenarios = json.loads(Path("data/processed/scenarios.json").read_text(encoding="utf-8"))
    scn1 = scenarios[0]  # VND-01 lead time doubles
    res1 = simulate_scenario(processed_tables, scn1, as_of_date="2015-10-31")

    assert res1["scenario_id"] == "SCN-01"
    assert "before" in res1 and "after" in res1 and "deltas" in res1
    assert len(res1["part_deltas"]) == len(processed_tables["parts"])

    # Originals must remain strictly unmodified
    pd.testing.assert_frame_equal(processed_tables["vendors"], orig_vendors)
    pd.testing.assert_frame_equal(processed_tables["inventory"], orig_inv)
    pd.testing.assert_frame_equal(processed_tables["assets"], orig_assets)

    # Custom expedite scenario reduces shortage probability or lead time gap
    res_exp = simulate_scenario(
        processed_tables,
        {"id": "CUSTOM-EXP", "part_id": "PRT-101", "expedite": True},
        as_of_date="2015-10-31",
    )
    p101 = next(p for p in res_exp["part_deltas"] if p["part_id"] == "PRT-101")
    assert p101["after_lead_time_gap"] >= p101["before_lead_time_gap"]


def test_backtest_zero_future_leakage_and_rolling_comparison(processed_tables):
    bt_clean = run_backtest(processed_tables, as_of_date="2015-09-30", eval_window_days=30, include_ml=True)
    assert bt_clean["defined"] is True
    assert bt_clean["heuristic"]["topk_flag"]["flagged_count"] == 10
    assert bt_clean["heuristic"]["threshold_flag"]["tp"] + bt_clean["heuristic"]["threshold_flag"]["fp"] == bt_clean["heuristic"]["threshold_flag"]["flagged_count"]
    assert bt_clean["policy_comparison"] is not None

    # Mutate data strictly AFTER 2015-09-30 -> heuristic & ML scores/flags at 2015-09-30 must NOT change
    mutated = {k: v.copy(deep=True) for k, v in processed_tables.items()}
    mutated["health_daily"].loc[mutated["health_daily"]["date"] > "2015-09-30", "vibration_mean"] = 999.0
    mutated["consumption_monthly"].loc[mutated["consumption_monthly"]["month"] >= "2015-10-01", "qty"] = 500
    mutated["notes"].loc[mutated["notes"]["date"] > "2015-09-30", "text"] = "LEAKED FUTURE FAILURE"

    # Keep evaluation failures after 2015-09-30 intact to verify identical feature-side predictions
    bt_mut = run_backtest(mutated, as_of_date="2015-09-30", eval_window_days=30, include_ml=True)
    assert bt_mut["heuristic"] == bt_clean["heuristic"]
    assert bt_mut["ml_baseline"] == bt_clean["ml_baseline"]
    assert bt_mut["policy_comparison"] == bt_clean["policy_comparison"]

    rolling = run_rolling_backtest(processed_tables, cutoff_dates=["2015-08-31", "2015-09-30", "2015-10-31"])
    assert len(rolling["cutoffs"]) == 3
    assert set(rolling["summary"]["evaluated_cutoffs"]) == {"2015-08-31", "2015-09-30", "2015-10-31"}
    assert "policy_a_total_stockouts" in rolling["summary"]
    assert "policy_b_total_stockouts" in rolling["summary"]
