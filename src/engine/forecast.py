"""Intermittent demand forecasting (Croston-SBA), load & risk uplift, and WAPE benchmark (METHODOLOGY Section 2)."""

from __future__ import annotations

from typing import Any, Sequence
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
import config
from src.engine.classification import last_complete_month


def croston_sba(
    series: Sequence[float] | pd.Series,
    alpha: float = config.CROSTON_ALPHA,
    min_nonzero: int = 2,
) -> dict[str, Any]:
    """Syntetos-Boylan Approximation for intermittent demand, distinguishing zero_demand from no_history."""
    vals = [float(x) for x in series if pd.notna(x)]
    n = len(vals)
    warnings: list[str] = []

    if n == 0:
        return {
            "monthly_forecast": None,
            "method": "no_history",
            "zero_demand": False,
            "history_months": 0,
            "nonzero_months": 0,
            "warnings": ["no_history"],
        }

    if n <= 2:
        warnings.append("low_confidence_history")

    nonzero_vals = [v for v in vals if v > 0.0]
    nz_count = len(nonzero_vals)

    if nz_count == 0:
        return {
            "monthly_forecast": 0.0,
            "method": "zero_demand",
            "zero_demand": True,
            "history_months": n,
            "nonzero_months": 0,
            "warnings": warnings,
        }

    if nz_count < min_nonzero:
        tail = vals[-12:]
        return {
            "monthly_forecast": float(np.mean(tail)),
            "method": "mean_fallback",
            "zero_demand": False,
            "history_months": n,
            "nonzero_months": nz_count,
            "warnings": warnings + ["few_nonzero_months_mean_fallback"],
        }

    z = 0.0
    p = 1.0
    q = 1
    initialized = False
    for y in vals:
        if y > 0.0:
            if not initialized:
                z = y
                p = float(q)
                initialized = True
            else:
                z = z + alpha * (y - z)
                p = p + alpha * (q - p)
            q = 1
        else:
            q += 1

    monthly_fc = (1.0 - alpha / 2.0) * (z / max(p, config.EPSILON))
    return {
        "monthly_forecast": float(max(0.0, monthly_fc)),
        "method": "croston_sba",
        "zero_demand": False,
        "history_months": n,
        "nonzero_months": nz_count,
        "warnings": warnings,
    }


def _compute_part_load_factors(
    parts_df: pd.DataFrame,
    production_schedule_df: pd.DataFrame | None,
    part_asset_map_df: pd.DataFrame | None,
    assets_df: pd.DataFrame | None,
    as_of_date: str,
) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Compute asset-count-weighted planned production load factor per part clipped to [0.5, 1.5]."""
    factors: dict[str, float] = {}
    warnings_map: dict[str, list[str]] = {}

    if (
        production_schedule_df is None
        or production_schedule_df.empty
        or part_asset_map_df is None
        or part_asset_map_df.empty
        or assets_df is None
        or assets_df.empty
    ):
        for pid in parts_df["part_id"].astype(str):
            factors[pid] = 1.0
            warnings_map[pid] = ["missing_schedule_or_mapping_load_factor_1"]
        return factors, warnings_map

    t0 = pd.Timestamp(as_of_date)
    t_future_end = t0 + pd.Timedelta(days=30)
    t_base_start = t0 - pd.Timedelta(weeks=52)

    sched = production_schedule_df.copy()
    sched["wk_dt"] = pd.to_datetime(sched["week_start"])

    line_factors: dict[str, float] = {}
    line_missing_upcoming: set[str] = set()
    for line_id, grp in sched.groupby("line_id"):
        upcoming = grp[(grp["wk_dt"] > t0) & (grp["wk_dt"] <= t_future_end)]
        if upcoming.empty:
            # Also include a week starting exactly on t0 if future weeks not separately listed
            upcoming = grp[(grp["wk_dt"] >= t0) & (grp["wk_dt"] <= t_future_end)]
        if upcoming.empty:
            line_factors[str(line_id)] = 1.0
            line_missing_upcoming.add(str(line_id))
            continue

        hist = grp[(grp["wk_dt"] >= t_base_start) & (grp["wk_dt"] <= t0)]
        baseline = float(hist["load_pct"].mean()) if not hist.empty else float(config.DEFAULT_BASELINE_LOAD)
        if baseline <= config.EPSILON:
            baseline = float(config.DEFAULT_BASELINE_LOAD)
        raw_factor = float(upcoming["load_pct"].mean()) / baseline
        line_factors[str(line_id)] = float(np.clip(raw_factor, config.LOAD_FACTOR_MIN, config.LOAD_FACTOR_MAX))

    pam_assets = part_asset_map_df[["part_id", "asset_id"]].drop_duplicates().merge(
        assets_df[["asset_id", "line_id"]], on="asset_id", how="left"
    )

    for pid in parts_df["part_id"].astype(str):
        linked = pam_assets[pam_assets["part_id"] == pid]
        if linked.empty:
            factors[pid] = 1.0
            warnings_map[pid] = ["no_linked_assets_load_factor_1"]
            continue

        line_vals: list[float] = []
        w_list: list[str] = []
        for lid in linked["line_id"].dropna().astype(str):
            if lid in line_missing_upcoming and "missing_upcoming_schedule" not in w_list:
                w_list.append("missing_upcoming_schedule")
            line_vals.append(line_factors.get(lid, 1.0))

        factors[pid] = float(np.mean(line_vals)) if line_vals else 1.0
        warnings_map[pid] = w_list

    return factors, warnings_map


def forecast_parts(
    parts_df: pd.DataFrame,
    consumption_monthly_df: pd.DataFrame,
    production_schedule_df: pd.DataFrame | None = None,
    part_asset_map_df: pd.DataFrame | None = None,
    assets_df: pd.DataFrame | None = None,
    asset_health_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
    risk_horizon_days: int = config.RISK_UPLIFT_HORIZON_DAYS,
) -> pd.DataFrame:
    """Forecast daily/monthly spare-part demand with load adjustment, risk-driven uplift, P50/P90, and spike flags."""
    last_month = last_complete_month(as_of_date)

    cons = consumption_monthly_df.copy()
    if not cons.empty:
        cons["month_dt"] = pd.to_datetime(cons["month"])
        cons = cons[cons["month_dt"] <= last_month].sort_values(["part_id", "month_dt"])
    else:
        cons["month_dt"] = pd.Series(dtype="datetime64[ns]")

    load_factors, load_warnings = _compute_part_load_factors(
        parts_df, production_schedule_df, part_asset_map_df, assets_df, as_of_date
    )

    # Pre-index risk by asset_id for risk-driven demand uplift
    asset_risk_map: dict[int, float] = {}
    if asset_health_df is not None and not asset_health_df.empty:
        asset_risk_map = dict(
            zip(asset_health_df["asset_id"].astype(int), asset_health_df["failure_risk_index"].astype(float))
        )

    linked_assets_by_part: dict[str, list[int]] = {}
    if part_asset_map_df is not None and not part_asset_map_df.empty:
        for pid, grp in part_asset_map_df.groupby("part_id"):
            linked_assets_by_part[str(pid)] = sorted(grp["asset_id"].astype(int).unique().tolist())

    rows: list[dict[str, Any]] = []
    for _, part in parts_df.sort_values("part_id").iterrows():
        pid = str(part["part_id"])
        repair_qty = int(part["repair_qty"]) if pd.notna(part.get("repair_qty")) else 1
        p_cons = cons[cons["part_id"] == pid].sort_values("month_dt")
        series = p_cons["qty"].tolist() if not p_cons.empty else []

        sba = croston_sba(series)
        monthly_fc = sba["monthly_forecast"]
        warnings = list(sba["warnings"]) + list(load_warnings.get(pid, []))
        lf = float(load_factors.get(pid, 1.0))

        # Risk-driven uplift across linked assets at elevated risk (>= RISK_ACTIVE)
        risk_uplift = 0.0
        for aid in linked_assets_by_part.get(pid, []):
            r_a = asset_risk_map.get(aid, 0.0)
            if r_a >= config.RISK_ACTIVE:
                risk_uplift += (r_a * repair_qty) / float(risk_horizon_days)

        if monthly_fc is None:
            d_base = None
            d_load_uplift = None
            d_risk_uplift = None
            d_adj = None
            sigma_m = None
            sigma_d = None
            p50_demand = None
            p90_demand = None
            spike_flag = False
        else:
            d_base = float(monthly_fc) / float(config.DAYS_PER_MONTH)
            d_load_uplift = d_base * (lf - 1.0)
            d_risk_uplift = float(risk_uplift)
            d_adj = max(0.0, d_base * lf + d_risk_uplift)

            tail_12 = [float(x) for x in series[-12:]]
            if len(tail_12) >= 6:
                sigma_m = float(np.std(tail_12, ddof=1))
            else:
                sigma_m = float(config.DEFAULT_CV * float(monthly_fc))
                warnings.append("insufficient_months_for_sigma")
            sigma_d = float(sigma_m / np.sqrt(config.DAYS_PER_MONTH))

            p50_demand = float(d_adj * config.DAYS_PER_MONTH)
            p90_demand = float(max(0.0, p50_demand + 1.28155 * sigma_m))

            if len(series) >= 3 and series[-1] > 0:
                prior_mean = float(np.mean(series[:-1]))
                spike_flag = bool(series[-1] > config.SPIKE_RATIO_THRESHOLD * max(1.0, prior_mean))
            else:
                spike_flag = False

        rows.append(
            {
                "part_id": pid,
                "forecast_method": sba["method"],
                "zero_demand": sba["zero_demand"],
                "history_months": sba["history_months"],
                "nonzero_months": sba["nonzero_months"],
                "monthly_forecast_base": round(monthly_fc, 4) if monthly_fc is not None else None,
                "load_factor": round(lf, 4),
                "d_base": round(d_base, 6) if d_base is not None else None,
                "d_load_uplift": round(d_load_uplift, 6) if d_load_uplift is not None else None,
                "d_risk_uplift": round(d_risk_uplift, 6) if d_risk_uplift is not None else None,
                "d_adj": round(d_adj, 6) if d_adj is not None else None,
                "sigma_m": round(sigma_m, 4) if sigma_m is not None else None,
                "sigma_d": round(sigma_d, 6) if sigma_d is not None else None,
                "p50_demand": round(p50_demand, 4) if p50_demand is not None else None,
                "p90_demand": round(p90_demand, 4) if p90_demand is not None else None,
                "spike_flag": spike_flag,
                "data_quality_warnings": warnings,
            }
        )

    out = pd.DataFrame(rows).sort_values("part_id").reset_index(drop=True)
    out.attrs["benchmark"] = evaluate_forecast_models(parts_df, consumption_monthly_df, as_of_date=as_of_date)
    return out


def evaluate_forecast_models(
    parts_df: pd.DataFrame,
    consumption_monthly_df: pd.DataFrame,
    as_of_date: str = config.AS_OF_DATE,
    eval_months: int = 3,
) -> dict[str, Any]:
    """Compare rolling-origin WAPE of Croston-SBA vs Naive Mean and Ridge across last eval_months."""
    last_month = last_complete_month(as_of_date)
    if consumption_monthly_df.empty:
        return {"eval_months": 0, "croston_sba_wape": None, "naive_mean_wape": None, "ridge_wape": None}

    cons = consumption_monthly_df.copy()
    cons["month_dt"] = pd.to_datetime(cons["month"])
    cons = cons[cons["month_dt"] <= last_month].sort_values(["part_id", "month_dt"])

    unique_months = sorted(cons["month_dt"].unique())
    if len(unique_months) < 6 + eval_months:
        return {"eval_months": 0, "croston_sba_wape": None, "naive_mean_wape": None, "ridge_wape": None}

    eval_cutoffs = unique_months[-eval_months:]
    actuals: list[float] = []
    sba_preds: list[float] = []
    naive_preds: list[float] = []
    ridge_preds: list[float] = []

    # Train Ridge strictly on lagged features from months < cutoff
    for cutoff in eval_cutoffs:
        train_x: list[list[float]] = []
        train_y: list[float] = []
        for pid in parts_df["part_id"].astype(str):
            p_hist = cons[(cons["part_id"] == pid) & (cons["month_dt"] < cutoff)].sort_values("month_dt")["qty"].tolist()
            for idx in range(3, len(p_hist)):
                train_x.append([float(p_hist[idx - 1]), float(p_hist[idx - 2]), float(p_hist[idx - 3]), float(np.mean(p_hist[:idx]))])
                train_y.append(float(p_hist[idx]))

        ridge = Ridge(alpha=1.0)
        ridge_ready = len(train_x) >= 10
        if ridge_ready:
            ridge.fit(np.array(train_x), np.array(train_y))

        for pid in parts_df["part_id"].astype(str):
            p_hist = cons[(cons["part_id"] == pid) & (cons["month_dt"] < cutoff)].sort_values("month_dt")["qty"].tolist()
            act_row = cons[(cons["part_id"] == pid) & (cons["month_dt"] == cutoff)]
            if act_row.empty or len(p_hist) < 3:
                continue
            y_true = float(act_row["qty"].iloc[0])
            fc = croston_sba(p_hist)["monthly_forecast"]
            sba_p = float(fc) if fc is not None else 0.0
            naive_p = float(np.mean(p_hist[-6:]))
            if ridge_ready:
                feat = np.array([[float(p_hist[-1]), float(p_hist[-2]), float(p_hist[-3]), float(np.mean(p_hist))]])
                ridge_p = float(max(0.0, ridge.predict(feat)[0]))
            else:
                ridge_p = naive_p

            actuals.append(y_true)
            sba_preds.append(sba_p)
            naive_preds.append(naive_p)
            ridge_preds.append(ridge_p)

    denom = float(np.sum(np.abs(actuals)))
    if denom <= config.EPSILON:
        return {"eval_months": eval_months, "croston_sba_wape": None, "naive_mean_wape": None, "ridge_wape": None}

    return {
        "eval_months": eval_months,
        "croston_sba_wape": round(float(np.sum(np.abs(np.array(actuals) - np.array(sba_preds))) / denom), 4),
        "naive_mean_wape": round(float(np.sum(np.abs(np.array(actuals) - np.array(naive_preds))) / denom), 4),
        "ridge_wape": round(float(np.sum(np.abs(np.array(actuals) - np.array(ridge_preds))) / denom), 4),
    }
