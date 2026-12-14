"""Synthetic fallback generator when raw Azure PdM CSVs are unavailable."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import config
from src.data.build_synthetic_tables import build_synthetic_tables


def generate_synthetic_fallback(
    out_dir: Path, as_of_date: str = config.AS_OF_DATE, seed: int = config.RNG_SEED
) -> dict[str, pd.DataFrame]:
    """Generate a schema-compatible processed dataset with planted drift & failures."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    models = ["model1", "model2", "model3", "model4"]
    lines = ["L1_Machining", "L2_Assembly", "L3_Packaging", "L4_Utilities"]
    assets = pd.DataFrame(
        [
            {
                "asset_id": i,
                "model": models[i % 4],
                "age": int(rng.integers(1, 18)),
                "line_id": lines[i % 4],
                "criticality": "A" if i % 3 == 0 else ("B" if i % 3 == 1 else "C"),
                "downtime_cost_per_hr": float(rng.integers(800, 4500)),
            }
            for i in range(1, 25)
        ]
    )

    dates = pd.date_range("2015-06-01", "2015-11-30", freq="D")
    health_rows = []
    rep_rows = []
    fail_rows = []

    for aid in assets["asset_id"]:
        for d in dates:
            drift = 15.0 if (aid in (1, 5) and "2015-10-20" <= d.strftime("%Y-%m-%d") <= "2015-10-31") else 0.0
            health_rows.append(
                {
                    "asset_id": aid,
                    "date": d.strftime("%Y-%m-%d"),
                    "volt_mean": round(float(rng.normal(170, 8)), 3),
                    "rotate_mean": round(float(rng.normal(440, 25)), 3),
                    "pressure_mean": round(float(rng.normal(100 + drift * 0.6, 6)), 3),
                    "vibration_mean": round(float(rng.normal(40 + drift, 4)), 3),
                    "error_count_7d": int(3 if drift > 0 else rng.integers(0, 2)),
                    "reading_count": 24,
                }
            )
        # Plant historical replacements and failures
        for comp in ("comp1", "comp2", "comp3", "comp4"):
            dt = f"2015-{int(rng.integers(6, 11)):02d}-{int(rng.integers(1, 28)):02d} 06:00:00"
            is_f = bool(rng.random() < 0.3)
            rep_rows.append({"asset_id": aid, "datetime": dt, "component": comp, "is_failure": is_f})
            if is_f:
                fail_rows.append({"asset_id": aid, "datetime": dt, "component": comp})

    # Plant post-cutoff failure for backtest evaluation
    rep_rows.append({"asset_id": 1, "datetime": "2015-11-08 06:00:00", "component": "comp1", "is_failure": True})
    fail_rows.append({"asset_id": 1, "datetime": "2015-11-08 06:00:00", "component": "comp1"})

    real_tables = {
        "assets": assets,
        "health_daily": pd.DataFrame(health_rows),
        "replacements": pd.DataFrame(rep_rows).drop_duplicates(subset=["asset_id", "datetime", "component"]),
        "failures": pd.DataFrame(fail_rows).drop_duplicates(subset=["asset_id", "datetime", "component"]),
    }
    for name, df in real_tables.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)

    build_synthetic_tables(real_tables, out_dir, as_of_date=as_of_date, seed=seed, source_label="synthetic")
    return real_tables
