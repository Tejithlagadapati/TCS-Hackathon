"""Build real processed tables from untouched Azure PdM CSVs."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import config


def build_assets(machines_df: pd.DataFrame, seed: int = config.RNG_SEED) -> pd.DataFrame:
    """Create assets.csv from PdM_machines with deterministic line_id, criticality {A,B,C}, and downtime cost."""
    rng = np.random.default_rng(seed)
    lines = ["L1_Machining", "L2_Assembly", "L3_Packaging", "L4_Utilities"]
    probs = [0.35, 0.30, 0.20, 0.15]

    rows = []
    for _, r in machines_df.sort_values("machineID").iterrows():
        aid = int(r["machineID"])
        model = str(r["model"])
        age = int(r["age"])
        line_id = str(rng.choice(lines, p=probs))
        if line_id in ("L1_Machining", "L2_Assembly") and (model in ("model3", "model4") or age >= 12):
            crit = "A"
            cost = round(float(rng.integers(2800, 5500)), 2)
        elif line_id == "L4_Utilities" or age >= 8:
            crit = "B"
            cost = round(float(rng.integers(1200, 2700)), 2)
        else:
            crit = "C"
            cost = round(float(rng.integers(450, 1150)), 2)
        rows.append(
            {
                "asset_id": aid,
                "model": model,
                "age": age,
                "line_id": line_id,
                "criticality": crit,
                "downtime_cost_per_hr": cost,
            }
        )
    return pd.DataFrame(rows)


def build_health_daily(telem_df: pd.DataFrame, errors_df: pd.DataFrame, assets_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate hourly telemetry to daily asset health with reading_count (0-24) and error_count_7d."""
    t = telem_df.copy()
    t["dt"] = pd.to_datetime(t["datetime"])
    t["date"] = t["dt"].dt.strftime("%Y-%m-%d")

    daily = (
        t.groupby(["machineID", "date"], as_index=False)
        .agg(
            volt_mean=("volt", "mean"),
            rotate_mean=("rotate", "mean"),
            pressure_mean=("pressure", "mean"),
            vibration_mean=("vibration", "mean"),
            reading_count=("volt", "count"),
        )
        .rename(columns={"machineID": "asset_id"})
    )
    daily["reading_count"] = daily["reading_count"].clip(0, 24).astype(int)
    for col in ("volt_mean", "rotate_mean", "pressure_mean", "vibration_mean"):
        daily[col] = daily[col].round(4)

    # Compute rolling 7-day error count per asset using only errors <= date
    err = errors_df.copy()
    err["date"] = pd.to_datetime(err["datetime"]).dt.strftime("%Y-%m-%d")
    err_daily = (
        err.groupby(["machineID", "date"], as_index=False)
        .size()
        .rename(columns={"machineID": "asset_id", "size": "err_cnt"})
    )

    all_dates = sorted(daily["date"].unique())
    full_idx = pd.MultiIndex.from_product(
        [sorted(assets_df["asset_id"].unique()), all_dates], names=["asset_id", "date"]
    )
    err_grid = (
        err_daily.set_index(["asset_id", "date"])
        .reindex(full_idx, fill_value=0)
        .sort_index()
    )
    err_grid["error_count_7d"] = (
        err_grid.groupby(level=0)["err_cnt"]
        .transform(lambda s: s.rolling(window=7, min_periods=1).sum())
        .astype(int)
    )

    merged = daily.merge(
        err_grid[["error_count_7d"]].reset_index(),
        on=["asset_id", "date"],
        how="left",
    )
    merged["error_count_7d"] = merged["error_count_7d"].fillna(0).astype(int)
    return merged.sort_values(["asset_id", "date"]).reset_index(drop=True)


def build_replacements_and_failures(
    maint_df: pd.DataFrame, failures_df: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build replacements.csv and failures.csv (subset of replacements) with deduplicated PKs."""
    fail = failures_df.rename(columns={"machineID": "asset_id", "failure": "component"}).copy()
    fail["datetime"] = pd.to_datetime(fail["datetime"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    fail = fail[["asset_id", "datetime", "component"]].drop_duplicates().sort_values(["asset_id", "datetime", "component"])

    maint = maint_df.rename(columns={"machineID": "asset_id", "comp": "component"}).copy()
    maint["datetime"] = pd.to_datetime(maint["datetime"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    maint = maint[["asset_id", "datetime", "component"]].drop_duplicates()

    # Ensure failures are strictly a subset of replacements
    fail_keys = set(zip(fail["asset_id"], fail["datetime"], fail["component"]))
    combined = pd.concat([maint, fail], ignore_index=True).drop_duplicates(
        subset=["asset_id", "datetime", "component"]
    )
    combined["is_failure"] = [
        (int(a), dt, c) in fail_keys
        for a, dt, c in zip(combined["asset_id"], combined["datetime"], combined["component"])
    ]
    combined = combined.sort_values(["asset_id", "datetime", "component"]).reset_index(drop=True)
    return combined, fail.reset_index(drop=True)


def build_real_tables(
    raw_dir: Path, out_dir: Path, seed: int = config.RNG_SEED
) -> dict[str, pd.DataFrame]:
    """Read raw PdM CSVs from raw_dir and write core real processed tables to out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    machines_df = pd.read_csv(raw_dir / "PdM_machines.csv")
    errors_df = pd.read_csv(raw_dir / "PdM_errors.csv")
    failures_df = pd.read_csv(raw_dir / "PdM_failures.csv")
    maint_df = pd.read_csv(raw_dir / "PdM_maint.csv")
    telem_df = pd.read_csv(raw_dir / "PdM_telemetry.csv")

    assets = build_assets(machines_df, seed=seed)
    health_daily = build_health_daily(telem_df, errors_df, assets)
    replacements, failures = build_replacements_and_failures(maint_df, failures_df)

    tables = {
        "assets": assets,
        "health_daily": health_daily,
        "replacements": replacements,
        "failures": failures,
    }
    for name, df in tables.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)
    return tables
