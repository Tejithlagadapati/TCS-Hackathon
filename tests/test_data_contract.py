"""Tests for config, raw Azure PdM inspection, data/processed contract, and validation."""

from __future__ import annotations

import json
from pathlib import Path
import pandas as pd
import pytest

import config
from src.data.inspect_raw import inspect_raw_pdm
from src.data.build_real_tables import build_real_tables
from src.data.build_synthetic_tables import build_synthetic_tables
from src.data.synthetic_fallback import generate_synthetic_fallback
from src.data.validate import DataValidationError, validate_processed_dir


def test_config_and_raw_inspection():
    assert config.AS_OF_DATE == "2015-10-31"
    assert config.RNG_SEED == 42
    summary = inspect_raw_pdm(Path("."))
    assert summary["PdM_machines.csv"]["rows"] == 100
    assert summary["PdM_failures.csv"]["rows"] == 761
    assert summary["PdM_telemetry.csv"]["rows"] == 876100


def test_synthetic_fallback_and_validation(tmp_path: Path):
    generate_synthetic_fallback(tmp_path, as_of_date="2015-10-31", seed=42)
    tables, warnings = validate_processed_dir(tmp_path, as_of_date="2015-10-31")
    assert (tables["notes"]["date"] <= "2015-10-31").all()
    assert (tables["inventory"]["reserved_qty"] <= tables["inventory"]["on_hand"]).all()
    assert (tables["inventory"]["min_stock"] <= tables["inventory"]["max_stock"]).all()
    assert (tables["health_daily"]["reading_count"].between(0, 24)).all()
    prov = json.loads((tmp_path / "provenance.json").read_text(encoding="utf-8"))
    assert prov["source"] == "synthetic"
    assert any("without asset mapping" in w for w in warnings)


def test_validation_rejects_negative_qty_and_future_notes(tmp_path: Path):
    generate_synthetic_fallback(tmp_path, as_of_date="2015-10-31", seed=42)
    inv = pd.read_csv(tmp_path / "inventory.csv")
    inv.loc[0, "on_hand"] = -1
    inv.to_csv(tmp_path / "inventory.csv", index=False)
    with pytest.raises(DataValidationError):
        validate_processed_dir(tmp_path, as_of_date="2015-10-31")

    # Restore inventory and test future note rejection
    generate_synthetic_fallback(tmp_path, as_of_date="2015-10-31", seed=42)
    notes = pd.read_csv(tmp_path / "notes.csv")
    notes.loc[0, "date"] = "2015-11-15"
    notes.to_csv(tmp_path / "notes.csv", index=False)
    with pytest.raises(DataValidationError):
        validate_processed_dir(tmp_path, as_of_date="2015-10-31")


def test_real_plus_synthetic_processed_build(tmp_path: Path):
    real = build_real_tables(Path("."), tmp_path, seed=42)
    build_synthetic_tables(real, tmp_path, as_of_date="2015-10-31", seed=42, source_label="azure_pdm")
    tables, _ = validate_processed_dir(tmp_path, as_of_date="2015-10-31")
    assert len(tables["assets"]) == 100
    assert (tables["consumption_monthly"]["month"] <= "2015-10-01").all()
    assert (tables["notes"]["date"] <= "2015-10-31").all()
