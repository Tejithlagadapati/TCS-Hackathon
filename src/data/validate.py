"""Strict validation and pre-validation cleaning for data/processed/ tables."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import config


class DataValidationError(ValueError):
    """Raised when processed tables violate schema, FK, range, or cutoff invariants."""


def _check_finite(df: pd.DataFrame, cols: list[str], table_name: str, allow_na: bool = False) -> None:
    for col in cols:
        series = pd.to_numeric(df[col], errors="coerce")
        if not allow_na and series.isna().any():
            raise DataValidationError(f"{table_name}.{col} has missing or non-numeric values")
        non_na = series.dropna()
        if not np.isfinite(non_na).all():
            raise DataValidationError(f"{table_name}.{col} contains non-finite values")


def _check_non_negative(df: pd.DataFrame, cols: list[str], table_name: str) -> None:
    for col in cols:
        if (df[col] < 0).any():
            raise DataValidationError(f"{table_name}.{col} contains negative values")


def validate_processed_dir(
    processed_dir: Path, as_of_date: str = config.AS_OF_DATE
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Clean exact duplicates, validate all data/processed/ tables, and return (tables, warnings)."""
    warnings: list[str] = []
    required_files = [
        "assets.csv",
        "health_daily.csv",
        "replacements.csv",
        "failures.csv",
        "parts.csv",
        "part_asset_map.csv",
        "part_aliases.csv",
        "vendors.csv",
        "inventory.csv",
        "consumption_monthly.csv",
        "production_schedule.csv",
        "notes.csv",
    ]
    for fname in required_files:
        if not (processed_dir / fname).exists():
            raise DataValidationError(f"Missing required processed file: {fname}")

    tables = {fname.replace(".csv", ""): pd.read_csv(processed_dir / fname) for fname in required_files}

    # Pre-validation cleaning: drop exact duplicate rows and report
    for name, df in list(tables.items()):
        n_before = len(df)
        deduped = df.drop_duplicates()
        if len(deduped) < n_before:
            warnings.append(f"Dropped {n_before - len(deduped)} exact duplicate rows in {name}")
            tables[name] = deduped.reset_index(drop=True)

    # Select latest inventory snapshot <= as_of_date (reject conflicting ties)
    inv = tables["inventory"]
    inv = inv[inv["as_of_date"] <= as_of_date].copy()
    if inv.empty:
        raise DataValidationError("inventory has no rows at or before AS_OF_DATE")
    latest_dates = inv.groupby("part_id")["as_of_date"].transform("max")
    inv = inv[inv["as_of_date"] == latest_dates].reset_index(drop=True)
    if inv["part_id"].duplicated().any():
        raise DataValidationError("inventory has conflicting duplicate snapshots on latest as_of_date")
    tables["inventory"] = inv

    assets = tables["assets"]
    health = tables["health_daily"]
    rep = tables["replacements"]
    fail = tables["failures"]
    parts = tables["parts"]
    pam = tables["part_asset_map"]
    aliases = tables["part_aliases"]
    vendors = tables["vendors"]
    cons = tables["consumption_monthly"]
    sched = tables["production_schedule"]
    notes = tables["notes"]

    # Primary key uniqueness
    pk_checks = [
        ("assets", assets, ["asset_id"]),
        ("health_daily", health, ["asset_id", "date"]),
        ("replacements", rep, ["asset_id", "datetime", "component"]),
        ("failures", fail, ["asset_id", "datetime", "component"]),
        ("parts", parts, ["part_id"]),
        ("part_asset_map", pam, ["part_id", "asset_id"]),
        ("part_aliases", aliases, ["raw_name"]),
        ("vendors", vendors, ["vendor_id"]),
        ("consumption_monthly", cons, ["part_id", "month"]),
        ("production_schedule", sched, ["line_id", "week_start"]),
        ("notes", notes, ["note_id"]),
    ]
    for name, df, pk in pk_checks:
        if df[pk].isna().any().any():
            raise DataValidationError(f"{name} has null primary key values in {pk}")
        if df.duplicated(subset=pk).any():
            raise DataValidationError(f"{name} has unresolved duplicate primary keys in {pk}")

    # Enum checks
    if not set(assets["criticality"]).issubset({"A", "B", "C"}):
        raise DataValidationError("assets.criticality must be in {A, B, C}")
    if not set(parts["ved_class"]).issubset({"V", "E", "D"}):
        raise DataValidationError("parts.ved_class must be in {V, E, D}")
    valid_comps = {"comp1", "comp2", "comp3", "comp4"}
    if not set(rep["component"]).issubset(valid_comps) or not set(fail["component"]).issubset(valid_comps):
        raise DataValidationError("replacements/failures component must be in {comp1..comp4}")

    # Foreign key checks
    asset_ids = set(assets["asset_id"])
    part_ids = set(parts["part_id"])
    vendor_ids = set(vendors["vendor_id"])
    line_ids = set(assets["line_id"])

    if not set(health["asset_id"]).issubset(asset_ids):
        raise DataValidationError("health_daily.asset_id references unknown asset")
    if not set(rep["asset_id"]).issubset(asset_ids) or not set(fail["asset_id"]).issubset(asset_ids):
        raise DataValidationError("replacements/failures asset_id references unknown asset")
    if not set(parts["vendor_id"]).issubset(vendor_ids):
        raise DataValidationError("parts.vendor_id references unknown vendor")
    if not set(pam["part_id"]).issubset(part_ids) or not set(pam["asset_id"]).issubset(asset_ids):
        raise DataValidationError("part_asset_map contains broken foreign key")
    if not set(aliases["part_id"]).issubset(part_ids):
        raise DataValidationError("part_aliases.part_id references unknown part")
    if not set(inv["part_id"]).issubset(part_ids):
        raise DataValidationError("inventory.part_id references unknown part")
    if not set(cons["part_id"]).issubset(part_ids):
        raise DataValidationError("consumption_monthly.part_id references unknown part")
    if not set(sched["line_id"]).issubset(line_ids):
        raise DataValidationError("production_schedule.line_id references unknown line_id")
    if not set(notes["asset_id"]).issubset(asset_ids):
        raise DataValidationError("notes.asset_id references unknown asset")

    # Numeric finite & range checks
    _check_finite(assets, ["age", "downtime_cost_per_hr"], "assets")
    _check_non_negative(assets, ["age", "downtime_cost_per_hr"], "assets")

    _check_finite(health, ["volt_mean", "rotate_mean", "pressure_mean", "vibration_mean"], "health_daily", allow_na=True)
    _check_finite(health, ["error_count_7d", "reading_count"], "health_daily")
    if not health["reading_count"].between(0, 24).all():
        raise DataValidationError("health_daily.reading_count must be between 0 and 24")
    _check_non_negative(health, ["error_count_7d"], "health_daily")

    _check_finite(parts, ["unit_cost", "repair_hours", "repair_qty"], "parts")
    _check_non_negative(parts, ["unit_cost", "repair_hours"], "parts")
    if (parts["repair_qty"] < 1).any():
        raise DataValidationError("parts.repair_qty must be >= 1")

    _check_finite(pam, ["qty_per_asset"], "part_asset_map")
    if (pam["qty_per_asset"] < 1).any():
        raise DataValidationError("part_asset_map.qty_per_asset must be >= 1")
    pam_check = pam.merge(parts[["part_id", "repair_qty"]], on="part_id", how="left")
    if (pam_check["repair_qty"] > pam_check["qty_per_asset"]).any():
        raise DataValidationError("part_asset_map violates repair_qty <= qty_per_asset")

    _check_finite(vendors, ["lead_time_mean_days", "lead_time_std_days", "on_time_rate", "min_order_qty"], "vendors")
    _check_non_negative(vendors, ["lead_time_mean_days", "lead_time_std_days"], "vendors")
    if not vendors["on_time_rate"].between(0, 1).all():
        raise DataValidationError("vendors.on_time_rate must be in [0, 1]")
    if (vendors["min_order_qty"] < 1).any():
        raise DataValidationError("vendors.min_order_qty must be >= 1")

    _check_finite(inv, ["on_hand", "reserved_qty", "min_stock", "max_stock", "open_po_qty"], "inventory")
    _check_non_negative(inv, ["on_hand", "reserved_qty", "min_stock", "max_stock", "open_po_qty"], "inventory")
    if (inv["reserved_qty"] > inv["on_hand"]).any():
        raise DataValidationError("inventory violates reserved_qty <= on_hand")
    if (inv["min_stock"] > inv["max_stock"]).any():
        raise DataValidationError("inventory violates min_stock <= max_stock")

    _check_finite(cons, ["qty"], "consumption_monthly")
    _check_non_negative(cons, ["qty"], "consumption_monthly")

    _check_finite(sched, ["load_pct"], "production_schedule")
    if not sched["load_pct"].between(0, 150).all():
        raise DataValidationError("production_schedule.load_pct must be in [0, 150]")

    if (notes["date"] > as_of_date).any():
        raise DataValidationError("notes contains entries after AS_OF_DATE")

    # Warnings for missing mappings or unknown PO ETA
    unmapped_parts = sorted(part_ids - set(pam["part_id"]))
    if unmapped_parts:
        warnings.append(f"Parts without asset mapping (warn only): {unmapped_parts}")
    unknown_eta = inv[(inv["open_po_qty"] > 0) & (inv["open_po_eta_date"].isna())]["part_id"].tolist()
    if unknown_eta:
        warnings.append(f"Open PO with unknown ETA: {unknown_eta}")

    return tables, warnings
