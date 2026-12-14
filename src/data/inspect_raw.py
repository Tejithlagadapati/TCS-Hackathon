"""Inspect raw Microsoft Azure Predictive Maintenance (PdM) CSV files."""

from __future__ import annotations

from pathlib import Path
import pandas as pd

EXPECTED_RAW_FILES = {
    "PdM_machines.csv": ["machineID", "model", "age"],
    "PdM_errors.csv": ["datetime", "machineID", "errorID"],
    "PdM_failures.csv": ["datetime", "machineID", "failure"],
    "PdM_maint.csv": ["datetime", "machineID", "comp"],
    "PdM_telemetry.csv": ["datetime", "machineID", "volt", "rotate", "pressure", "vibration"],
}


def inspect_raw_pdm(raw_dir: Path) -> dict[str, dict]:
    """Verify raw Azure PdM files exist and return row counts, columns, and date ranges."""
    summary: dict[str, dict] = {}
    for fname, expected_cols in EXPECTED_RAW_FILES.items():
        path = raw_dir / fname
        if not path.exists():
            raise FileNotFoundError(f"Missing raw PdM file: {path}")
        if fname == "PdM_telemetry.csv":
            df = pd.read_csv(path, usecols=["datetime", "machineID"])
            cols = pd.read_csv(path, nrows=0).columns.tolist()
        else:
            df = pd.read_csv(path)
            cols = df.columns.tolist()

        missing_cols = [c for c in expected_cols if c not in cols]
        if missing_cols:
            raise ValueError(f"{fname} missing expected columns: {missing_cols}")

        info: dict = {"rows": int(len(df)), "columns": cols}
        if "datetime" in df.columns:
            info["min_date"] = str(df["datetime"].min())
            info["max_date"] = str(df["datetime"].max())
        summary[fname] = info
    return summary
