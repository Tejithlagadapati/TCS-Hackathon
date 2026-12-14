"""Asset health scoring, provisional failure targets, and ML failure-risk baseline (METHODOLOGY Sections 3-4)."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, roc_auc_score
import config

SENSORS = ["volt_mean", "rotate_mean", "pressure_mean", "vibration_mean"]


def _unknown(val: float | None, warnings: list[str], reason: str) -> float:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        if reason not in warnings:
            warnings.append(reason)
        return float(config.UNKNOWN_RISK)
    return float(val)


def _compute_historical_horizon_map(
    assets_df: pd.DataFrame,
    health_daily_df: pd.DataFrame,
    failures_df: pd.DataFrame,
    as_of_date: str,
    window_days: int = config.EVAL_WINDOW_DAYS,
) -> dict[int, float | None]:
    """Compute conditional median days-to-failure by risk bin using only data <= t0 - window_days."""
    t0 = pd.Timestamp(as_of_date)
    t0_end = t0 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    max_snapshot = t0 - pd.Timedelta(days=window_days)

    if health_daily_df.empty or failures_df is None or failures_df.empty:
        return {}

    hd = health_daily_df.copy()
    hd["dt"] = pd.to_datetime(hd["date"])
    hd = hd[hd["dt"] <= max_snapshot].copy()
    if hd.empty:
        return {}

    fail = failures_df.copy()
    fail["dt"] = pd.to_datetime(fail["datetime"])
    fail = fail[fail["dt"] <= t0_end].sort_values(["asset_id", "dt"])
    if fail.empty:
        return {}

    # Sample weekly snapshots in [min + 30d, max_snapshot] to avoid slow per-day loops
    min_dt = hd["dt"].min() + pd.Timedelta(days=30)
    if min_dt > max_snapshot:
        return {}
    snap_dates = pd.date_range(min_dt, max_snapshot, freq="7D")

    # Fast lookup of failures per asset
    fail_by_asset: dict[int, list[pd.Timestamp]] = {}
    for aid, grp in fail.groupby("asset_id"):
        fail_by_asset[int(aid)] = grp["dt"].tolist()

    # Precompute simple rolling 7d error & sensor score per asset snapshot
    records: list[dict[str, Any]] = []
    hd_valid = hd[hd["reading_count"] >= config.MIN_READINGS]
    for aid, grp in hd_valid.groupby("asset_id"):
        aid_int = int(aid)
        g = grp.sort_values("dt")
        dts = g["dt"].to_numpy()
        err_map = dict(zip(hd[hd["asset_id"] == aid_int]["dt"], hd[hd["asset_id"] == aid_int]["error_count_7d"]))
        asset_fails = fail_by_asset.get(aid_int, [])

        for snap in snap_dates:
            base_mask = (g["dt"] >= snap - pd.Timedelta(days=config.BASELINE_START_DAYS)) & (
                g["dt"] <= snap - pd.Timedelta(days=config.BASELINE_END_DAYS)
            )
            rec_mask = (g["dt"] > snap - pd.Timedelta(days=config.RECENT_DAYS)) & (g["dt"] <= snap)
            base_df = g.loc[base_mask]
            rec_df = g.loc[rec_mask]

            z_vals: list[float] = []
            if len(base_df) >= config.MIN_BASELINE_DAYS and len(rec_df) >= 1:
                for s in SENSORS:
                    b_s = base_df[s].dropna()
                    r_s = rec_df[s].dropna()
                    if len(b_s) >= config.MIN_BASELINE_DAYS and len(r_s) >= 1:
                        sd = float(b_s.std(ddof=1))
                        if sd > config.EPSILON:
                            z_vals.append(abs((float(r_s.mean()) - float(b_s.mean())) / sd))
            sa = float(np.clip(max(z_vals) / config.Z_FULL, 0.0, 1.0)) if z_vals else config.UNKNOWN_RISK
            err_val = err_map.get(snap, np.nan)
            es = float(np.clip(float(err_val) / config.ERR_FULL, 0.0, 1.0)) if pd.notna(err_val) else config.UNKNOWN_RISK
            risk = config.HEALTH_WEIGHT_SENSOR * sa + config.HEALTH_WEIGHT_ERROR * es

            # Next failure in (snap, snap + window_days]
            snap_end = snap + pd.Timedelta(days=window_days) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
            next_fail_ts = None
            for ft in asset_fails:
                if snap < ft <= snap_end:
                    next_fail_ts = ft
                    break
            days_to_fail = ((next_fail_ts - snap).total_seconds() / 86400.0) if next_fail_ts is not None else None
            records.append(
                {
                    "asset_id": aid_int,
                    "risk": risk,
                    "has_fail": next_fail_ts is not None,
                    "fail_key": (aid_int, next_fail_ts) if next_fail_ts is not None else None,
                    "days_to_fail": days_to_fail,
                }
            )

    if not records:
        return {}
    rdf = pd.DataFrame(records)
    bins = np.linspace(0.0, 1.0, 5)
    rdf["bin"] = pd.cut(rdf["risk"], bins=bins, include_lowest=True)

    bin_horizon: dict[Any, float | None] = {}
    for b, bgrp in rdf.groupby("bin", observed=False):
        n_total = len(bgrp)
        pos = bgrp[bgrp["has_fail"]]
        n_events = int(pos["fail_key"].nunique())
        rate = float(len(pos) / n_total) if n_total > 0 else 0.0
        if n_events >= config.MIN_EVENTS and rate >= config.EVIDENCE_RATE and not pos.empty:
            bin_horizon[b] = round(float(pos["days_to_fail"].median()), 1)
        else:
            bin_horizon[b] = None

    return {"bins": bins, "bin_horizon": bin_horizon}


def get_provisional_targets(
    assets_df: pd.DataFrame,
    replacements_df: pd.DataFrame | None = None,
    failures_df: pd.DataFrame | None = None,
    part_asset_map_df: pd.DataFrame | None = None,
    parts_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
) -> pd.DataFrame:
    """Determine each asset's provisional inspection target (top-1 failed component on its model <= t0)."""
    t0_end = pd.Timestamp(as_of_date) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

    # Identify historical failures <= as_of_date
    hist_fail = pd.DataFrame(columns=["asset_id", "component"])
    if failures_df is not None and not failures_df.empty:
        f = failures_df.copy()
        f["dt"] = pd.to_datetime(f["datetime"])
        hist_fail = f[f["dt"] <= t0_end][["asset_id", "component"]]
    elif replacements_df is not None and not replacements_df.empty:
        r = replacements_df.copy()
        r["dt"] = pd.to_datetime(r["datetime"])
        r = r[(r["dt"] <= t0_end) & (r["is_failure"].astype(bool))]
        hist_fail = r[["asset_id", "component"]]

    model_top_comp: dict[str, str] = {}
    if not hist_fail.empty:
        merged = hist_fail.merge(assets_df[["asset_id", "model"]], on="asset_id", how="left")
        counts = (
            merged.groupby(["model", "component"], as_index=False)
            .size()
            .sort_values(["model", "size", "component"], ascending=[True, False, True])
        )
        for model_name, grp in counts.groupby("model"):
            model_top_comp[str(model_name)] = str(grp.iloc[0]["component"])

    pam_parts = None
    if part_asset_map_df is not None and parts_df is not None and not part_asset_map_df.empty:
        pam_parts = part_asset_map_df.merge(
            parts_df[["part_id", "part_name", "component", "repair_qty", "repair_hours"]],
            on="part_id",
            how="left",
        ).sort_values("part_id")

    rows: list[dict[str, Any]] = []
    for _, asset in assets_df.sort_values("asset_id").iterrows():
        aid = int(asset["asset_id"])
        model = str(asset["model"])
        target_comp = model_top_comp.get(model)
        req_part_id = None
        req_part_name = None
        req_qty = None
        req_hours = None

        if target_comp is not None and pam_parts is not None:
            cand = pam_parts[(pam_parts["asset_id"] == aid) & (pam_parts["component"] == target_comp)]
            if not cand.empty:
                first = cand.iloc[0]
                req_part_id = str(first["part_id"])
                req_part_name = str(first["part_name"])
                req_qty = int(first["repair_qty"])
                req_hours = float(first["repair_hours"])

        rows.append(
            {
                "asset_id": aid,
                "suggested_inspection_target": target_comp,
                "provisional_part_id": req_part_id,
                "provisional_part_name": req_part_name,
                "provisional_required_qty": req_qty,
                "estimated_crew_hours": req_hours,
            }
        )
    return pd.DataFrame(rows)


def score_asset_health(
    assets_df: pd.DataFrame,
    health_daily_df: pd.DataFrame,
    replacements_df: pd.DataFrame | None = None,
    failures_df: pd.DataFrame | None = None,
    notes_features_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
    estimate_horizon: bool = False,
    assumed_horizons: dict[int, float] | None = None,
) -> pd.DataFrame:
    """Compute sensor z-scores, error scores, heuristic failure_risk_index, and health_score <= as_of_date."""
    t0 = pd.Timestamp(as_of_date)
    t0_end = t0 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    rec_start = t0 - pd.Timedelta(days=config.RECENT_DAYS - 1)
    base_start = t0 - pd.Timedelta(days=config.BASELINE_START_DAYS)
    base_end = t0 - pd.Timedelta(days=config.BASELINE_END_DAYS)

    hd = health_daily_df.copy()
    if not hd.empty:
        hd["dt"] = pd.to_datetime(hd["date"])
        hd = hd[hd["dt"] <= t0].copy()
    else:
        hd["dt"] = pd.Series(dtype="datetime64[ns]")

    hist_fail_counts: dict[int, int] = {}
    if failures_df is not None and not failures_df.empty:
        f = failures_df.copy()
        f["dt"] = pd.to_datetime(f["datetime"])
        f = f[f["dt"] <= t0_end]
        hist_fail_counts = f.groupby("asset_id").size().to_dict()

    notes_repeat_map: dict[int, int] = {}
    if notes_features_df is not None and not notes_features_df.empty and "asset_id" in notes_features_df.columns:
        col = "repeat_failure_count" if "repeat_failure_count" in notes_features_df.columns else None
        if col:
            notes_repeat_map = dict(zip(notes_features_df["asset_id"].astype(int), notes_features_df[col].astype(int)))

    horizon_info: dict[str, Any] = {}
    if estimate_horizon and failures_df is not None:
        horizon_info = _compute_historical_horizon_map(assets_df, health_daily_df, failures_df, as_of_date)

    rows: list[dict[str, Any]] = []
    for _, asset in assets_df.sort_values("asset_id").iterrows():
        aid = int(asset["asset_id"])
        crit = str(asset["criticality"])
        crit_weight = float(config.ASSET_CRITICALITY_WEIGHTS.get(crit, config.UNKNOWN_RISK))
        warnings: list[str] = []

        ahd = hd[hd["asset_id"] == aid]
        ahd_valid = ahd[ahd["reading_count"] >= config.MIN_READINGS]

        base_df = ahd_valid[(ahd_valid["dt"] >= base_start) & (ahd_valid["dt"] <= base_end)]
        rec_df = ahd_valid[(ahd_valid["dt"] >= rec_start) & (ahd_valid["dt"] <= t0)]

        z_scores: dict[str, float | None] = {}
        abs_z_valid: list[tuple[str, float, float]] = []

        for sensor in SENSORS:
            b_vals = base_df[sensor].dropna() if not base_df.empty else pd.Series(dtype=float)
            r_vals = rec_df[sensor].dropna() if not rec_df.empty else pd.Series(dtype=float)

            if len(b_vals) < config.MIN_BASELINE_DAYS or len(r_vals) < 1:
                z_scores[sensor] = None
                warnings.append(f"{sensor}:insufficient_baseline_or_recent")
                continue

            std_base = float(b_vals.std(ddof=1))
            if not np.isfinite(std_base) or std_base <= config.EPSILON:
                z_scores[sensor] = None
                warnings.append(f"{sensor}:zero_std")
                continue

            z_val = (float(r_vals.mean()) - float(b_vals.mean())) / std_base
            z_scores[sensor] = round(float(z_val), 4)
            abs_z_valid.append((sensor, abs(float(z_val)), float(z_val)))

        if abs_z_valid:
            top_sensor_tuple = max(abs_z_valid, key=lambda x: x[1])
            sensor_anomaly: float | None = float(np.clip(top_sensor_tuple[1] / config.Z_FULL, 0.0, 1.0))
            telemetry_missing = False
            top_factor = f"{top_sensor_tuple[0]} (z={top_sensor_tuple[2]:+.2f})"
        else:
            sensor_anomaly = None
            telemetry_missing = True
            warnings.append("telemetry_missing")
            top_factor = "telemetry_missing"

        # Error score: latest row in recent window (<= t0)
        rec_all = ahd[(ahd["dt"] >= rec_start) & (ahd["dt"] <= t0)].sort_values("dt")
        if rec_all.empty or pd.isna(rec_all.iloc[-1].get("error_count_7d")):
            error_count_7d = None
            error_score: float | None = None
            warnings.append("error_data_missing")
        else:
            error_count_7d = int(rec_all.iloc[-1]["error_count_7d"])
            error_score = float(np.clip(error_count_7d / config.ERR_FULL, 0.0, 1.0))
            if error_score > (sensor_anomaly or 0.0) and error_count_7d > 0:
                top_factor = f"error_count_7d={error_count_7d}"

        sa_eff = _unknown(sensor_anomaly, warnings, "sensor_anomaly_unknown")
        es_eff = _unknown(error_score, warnings, "error_score_unknown")
        failure_risk_index = float(
            np.clip(config.HEALTH_WEIGHT_SENSOR * sa_eff + config.HEALTH_WEIGHT_ERROR * es_eff, 0.0, 1.0)
        )
        health_score = float(100.0 * (1.0 - failure_risk_index))

        est_dtf: float | None = None
        if assumed_horizons and aid in assumed_horizons:
            est_dtf = float(assumed_horizons[aid])
        elif horizon_info and horizon_info.get("bin_horizon"):
            bins = horizon_info["bins"]
            bin_idx = pd.cut([failure_risk_index], bins=bins, include_lowest=True)[0]
            est_dtf = horizon_info["bin_horizon"].get(bin_idx)

        repeat_cnt = int(notes_repeat_map.get(aid, hist_fail_counts.get(aid, 0)))

        rows.append(
            {
                "asset_id": aid,
                "model": str(asset["model"]),
                "age": int(asset["age"]),
                "line_id": str(asset["line_id"]),
                "criticality": crit,
                "criticality_weight": crit_weight,
                "downtime_cost_per_hr": float(asset["downtime_cost_per_hr"]),
                "sensor_anomaly": round(sensor_anomaly, 4) if sensor_anomaly is not None else None,
                "error_count_7d": error_count_7d,
                "error_score": round(error_score, 4) if error_score is not None else None,
                "failure_risk_index": round(failure_risk_index, 4),
                "health_score": round(health_score, 2),
                "telemetry_missing": telemetry_missing,
                "est_days_to_failure": est_dtf,
                "top_factor": top_factor,
                "sensor_z_scores": z_scores,
                "repeat_failure_count": repeat_cnt,
                "data_quality_warnings": warnings,
            }
        )

    return pd.DataFrame(rows).sort_values("asset_id").reset_index(drop=True)


def train_and_score_failure_ml(
    assets_df: pd.DataFrame,
    health_daily_df: pd.DataFrame,
    failures_df: pd.DataFrame,
    as_of_date: str = config.AS_OF_DATE,
    horizon_days: int = config.EVAL_WINDOW_DAYS,
    eval_stride_days: int = 7,
) -> pd.DataFrame:
    """Train HistGradientBoostingClassifier strictly on <= as_of_date rolling features and score assets."""
    t0 = pd.Timestamp(as_of_date)
    t0_end = t0 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

    fallback_df = assets_df[["asset_id"]].sort_values("asset_id").copy()
    fallback_df["ml_failure_score"] = float(config.UNKNOWN_RISK)
    fallback_df["ml_model_trained"] = False
    fallback_df["ml_auc_val"] = None
    fallback_df["ml_pr_auc_val"] = None

    if health_daily_df.empty or failures_df.empty:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "empty_inputs"}
        return fallback_df.reset_index(drop=True)

    hd = health_daily_df.copy()
    hd["dt"] = pd.to_datetime(hd["date"])
    hd = hd[hd["dt"] <= t0].sort_values(["asset_id", "dt"]).copy()
    if hd.empty:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "no_history_before_cutoff"}
        return fallback_df.reset_index(drop=True)

    fail = failures_df.copy()
    fail["dt"] = pd.to_datetime(fail["datetime"])
    fail = fail[fail["dt"] <= t0_end].sort_values(["asset_id", "dt"]).copy()

    # Build vectorized rolling features per asset strictly <= each date
    hd_feat = hd.copy()
    for s in SENSORS:
        grp = hd_feat.groupby("asset_id")[s]
        hd_feat[f"{s}_7d_mean"] = grp.transform(lambda x: x.rolling(7, min_periods=1).mean())
        hd_feat[f"{s}_30d_mean"] = grp.transform(lambda x: x.rolling(30, min_periods=5).mean())
        hd_feat[f"{s}_30d_std"] = grp.transform(lambda x: x.rolling(30, min_periods=5).std()).fillna(0.0)
        hd_feat[f"{s}_delta"] = hd_feat[f"{s}_7d_mean"] - hd_feat[f"{s}_30d_mean"]

    hd_feat = hd_feat.merge(assets_df[["asset_id", "age", "model"]], on="asset_id", how="left")
    hd_feat["model_code"] = hd_feat["model"].astype("category").cat.codes

    feature_cols = (
        [f"{s}_7d_mean" for s in SENSORS]
        + [f"{s}_30d_std" for s in SENSORS]
        + [f"{s}_delta" for s in SENSORS]
        + ["error_count_7d", "reading_count", "age", "model_code"]
    )

    max_train_snap = t0 - pd.Timedelta(days=horizon_days)
    min_train_snap = hd_feat["dt"].min() + pd.Timedelta(days=30)
    if min_train_snap >= max_train_snap:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "insufficient_history_for_horizon"}
        return fallback_df.reset_index(drop=True)

    snap_dates = set(pd.date_range(min_train_snap, max_train_snap, freq=f"{eval_stride_days}D"))
    snaps = hd_feat[hd_feat["dt"].isin(snap_dates)].copy()
    if snaps.empty:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "no_snapshot_dates"}
        return fallback_df.reset_index(drop=True)

    # Label strictly inside (d, d + horizon_days] where d + horizon_days <= t0
    fail_by_asset: dict[int, np.ndarray] = {}
    for aid, grp in fail.groupby("asset_id"):
        fail_by_asset[int(aid)] = grp["dt"].to_numpy(dtype="datetime64[ns]")

    labels: list[int] = []
    for aid, d_val in zip(snaps["asset_id"], snaps["dt"]):
        fts = fail_by_asset.get(int(aid))
        if fts is None or len(fts) == 0:
            labels.append(0)
            continue
        d_np = np.datetime64(d_val)
        d_end_np = np.datetime64(d_val + pd.Timedelta(days=horizon_days) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1))
        has_fail = bool(np.any((fts > d_np) & (fts <= d_end_np)))
        labels.append(1 if has_fail else 0)
    snaps["label"] = labels

    unique_dates = sorted(snaps["dt"].unique())
    if len(unique_dates) < 4 or snaps["label"].nunique() < 2:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "insufficient_positive_classes"}
        return fallback_df.reset_index(drop=True)

    split_idx = max(1, int(len(unique_dates) * 0.75))
    train_dates = set(unique_dates[:split_idx])
    val_dates = set(unique_dates[split_idx:])

    train_df = snaps[snaps["dt"].isin(train_dates)]
    val_df = snaps[snaps["dt"].isin(val_dates)]
    if train_df["label"].nunique() < 2:
        fallback_df.attrs["metrics"] = {"trained": False, "reason": "single_class_in_train"}
        return fallback_df.reset_index(drop=True)

    clf = HistGradientBoostingClassifier(
        random_state=config.RNG_SEED,
        max_depth=4,
        max_iter=80,
        learning_rate=0.08,
        min_samples_leaf=20,
    )
    clf.fit(train_df[feature_cols], train_df["label"])

    val_auc = None
    val_pr_auc = None
    if not val_df.empty and val_df["label"].nunique() == 2:
        val_probs = clf.predict_proba(val_df[feature_cols])[:, 1]
        val_auc = round(float(roc_auc_score(val_df["label"], val_probs)), 4)
        val_pr_auc = round(float(average_precision_score(val_df["label"], val_probs)), 4)

    # Refit on all eligible training snapshots <= max_train_snap before scoring t0
    clf.fit(snaps[feature_cols], snaps["label"])

    # Score latest row <= t0 for each asset
    latest_rows = hd_feat.sort_values(["asset_id", "dt"]).groupby("asset_id", as_index=False).last()
    score_df = assets_df[["asset_id"]].sort_values("asset_id").merge(latest_rows, on="asset_id", how="left")

    probs = np.full(len(score_df), float(config.UNKNOWN_RISK), dtype=float)
    valid_mask = score_df["dt"].notna()
    if valid_mask.any():
        probs[valid_mask.to_numpy()] = clf.predict_proba(score_df.loc[valid_mask, feature_cols])[:, 1]

    out = pd.DataFrame(
        {
            "asset_id": score_df["asset_id"].astype(int),
            "ml_failure_score": np.round(probs, 4),
            "ml_model_trained": True,
            "ml_auc_val": val_auc,
            "ml_pr_auc_val": val_pr_auc,
        }
    ).sort_values("asset_id").reset_index(drop=True)
    out.attrs["metrics"] = {
        "trained": True,
        "train_samples": int(len(train_df)),
        "val_samples": int(len(val_df)),
        "positive_rate_train": round(float(train_df["label"].mean()), 4),
        "val_roc_auc": val_auc,
        "val_pr_auc": val_pr_auc,
    }
    return out
