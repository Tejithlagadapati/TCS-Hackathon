"""Build synthetic supply-side, consumption, schedule, notes, and scenario tables."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import config


def build_vendors() -> pd.DataFrame:
    """Create vendors.csv with lead times, variability, on_time_rate, and min_order_qty."""
    rows = [
        ("VND-01", "Apex Industrial Bearings", 14.0, 4.5, 0.86, 5),
        ("VND-02", "SealTech Fluid Systems", 9.0, 2.0, 0.94, 4),
        ("VND-03", "VoltCore Automation", 21.0, 7.0, 0.78, 2),
        ("VND-04", "HydroFlow Components", 18.0, 5.5, 0.82, 3),
        ("VND-05", "General MRO Supply", 4.0, 1.0, 0.98, 10),
    ]
    return pd.DataFrame(
        rows,
        columns=["vendor_id", "vendor_name", "lead_time_mean_days", "lead_time_std_days", "on_time_rate", "min_order_qty"],
    )


def build_parts_and_aliases() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create parts.csv (with VED class, repair_hours, repair_qty, is_generic) and part_aliases.csv."""
    spec = [
        ("PRT-101", "Bearing 6205-2RS", "comp1", "model1", 85.0, "VND-01", "V", 3.5, 1, False, ["Bearing 6205", "6205 BRG", "Ball bearing 6205-2RS"]),
        ("PRT-102", "Spindle Bearing SKF-7206", "comp1", "model2", 240.0, "VND-01", "V", 4.5, 1, False, ["SKF 7206 Bearing", "7206 Spindle BRG"]),
        ("PRT-103", "Servo Bearing NSK-6004", "comp1", "model3", 62.0, "VND-01", "E", 2.5, 1, False, ["NSK 6004", "6004-ZZ Bearing"]),
        ("PRT-104", "Thrust Bearing FAG-51105", "comp1", "model4", 110.0, "VND-01", "E", 3.0, 1, False, ["FAG 51105", "Thrust BRG 51105"]),
        ("PRT-201", "Hydraulic Seal Kit HSK-40", "comp2", "model1", 145.0, "VND-02", "V", 3.0, 1, False, ["Hyd Seal Kit 40", "HSK-40 Seal"]),
        ("PRT-202", "Rotary Shaft Seal 45x62", "comp2", "model2", 55.0, "VND-02", "V", 2.0, 1, False, ["Shaft Seal 45x62", "Oil Seal 45-62-8"]),
        ("PRT-203", "Viton O-Ring Pack V-12", "comp2", "model3", 28.0, "VND-02", "D", 1.5, 1, True, ["Viton O-Ring V12", "O-Ring Kit V12"]),
        ("PRT-204", "Pneumatic Valve Seal PVS-8", "comp2", "model4", 48.0, "VND-02", "E", 2.0, 1, False, ["Valve Seal PVS8", "Pneumatic Seal PVS-8"]),
        ("PRT-301", "24V Power Supply PSU-240", "comp3", "model1", 310.0, "VND-03", "V", 2.5, 1, False, ["PSU 24V 240W", "24VDC Power Supply"]),
        ("PRT-302", "VFD Drive Module 5.5kW", "comp3", "model2", 890.0, "VND-03", "V", 5.0, 1, False, ["VFD 5.5kW", "Inverter Module 5.5kW"]),
        ("PRT-303", "Contactor Relay 40A", "comp3", "model3", 75.0, "VND-03", "E", 1.5, 1, True, ["Relay 40A", "40A Contactor"]),
        ("PRT-304", "PLC I/O Module DI-16", "comp3", "model4", 420.0, "VND-03", "V", 3.5, 1, False, ["PLC DI-16", "PLC IO Module 16"]),
        ("PRT-401", "Coolant Pump Impeller CPI-80", "comp4", "model1", 195.0, "VND-04", "V", 4.0, 1, False, ["Pump Impeller CPI80", "CPI-80 Rotor"]),
        ("PRT-402", "Pressure Relief Valve PRV-120", "comp4", "model2", 265.0, "VND-04", "V", 3.0, 1, False, ["PRV-120 Valve", "Relief Valve 120bar"]),
        ("PRT-403", "Gearbox Coupling Jaw-95", "comp4", "model3", 130.0, "VND-04", "E", 3.0, 1, False, ["Jaw Coupling 95", "Gearbox Coupler J95"]),
        ("PRT-404", "Drive Belt HTD-5M-850", "comp4", "model4", 36.0, "VND-04", "D", 1.5, 1, True, ["Belt HTD 5M 850", "Timing Belt 5M-850"]),
        ("PRT-501", "Panel Air Filter PAF-10", None, None, 18.0, "VND-05", "D", 0.5, 1, True, ["Air Filter PAF10", "Cabinet Filter 10"]),
        ("PRT-502", "Sight Glass Indicator SG-15", None, None, 24.0, "VND-05", "D", 0.5, 1, True, ["Sight Glass SG15", "Oil Level Glass 15"]),
    ]

    parts_rows, alias_rows = [], []
    for pid, name, comp, model, cost, vid, ved, hrs, rqty, is_gen, aliases in spec:
        parts_rows.append(
            {
                "part_id": pid,
                "part_name": name,
                "component": comp,
                "machine_model": model,
                "unit_cost": cost,
                "vendor_id": vid,
                "ved_class": ved,
                "repair_hours": hrs,
                "repair_qty": rqty,
                "is_generic": is_gen,
            }
        )
        for alias in [name] + aliases:
            alias_rows.append({"raw_name": alias, "part_id": pid})
    return pd.DataFrame(parts_rows), pd.DataFrame(alias_rows).drop_duplicates(subset=["raw_name"])


def build_part_asset_map(assets_df: pd.DataFrame, parts_df: pd.DataFrame) -> pd.DataFrame:
    """Create many-to-many part_asset_map.csv with qty_per_asset >= repair_qty."""
    rows = []
    model_parts = parts_df[parts_df["machine_model"].notna()]
    for _, asset in assets_df.iterrows():
        aid = int(asset["asset_id"])
        model = str(asset["model"])
        matched = model_parts[model_parts["machine_model"] == model]
        for _, p in matched.iterrows():
            qty_installed = max(int(p["repair_qty"]), 2 if p["component"] in ("comp1", "comp2") else 1)
            rows.append({"part_id": p["part_id"], "asset_id": aid, "qty_per_asset": qty_installed})
        # Shared generic / cross-model parts
        if model in ("model2", "model3"):
            rows.append({"part_id": "PRT-101", "asset_id": aid, "qty_per_asset": 2})
        if model in ("model1", "model4"):
            rows.append({"part_id": "PRT-202", "asset_id": aid, "qty_per_asset": 2})
    return pd.DataFrame(rows).drop_duplicates(subset=["part_id", "asset_id"]).reset_index(drop=True)


def build_consumption_monthly(
    replacements_df: pd.DataFrame, assets_df: pd.DataFrame, parts_df: pd.DataFrame, as_of_date: str
) -> pd.DataFrame:
    """Aggregate replacements up to last complete month <= as_of_date with zero-padded history for every part."""
    t0 = pd.Timestamp(as_of_date)
    # Last complete month at or before t0
    if t0.is_month_end:
        last_month = t0.to_period("M").to_timestamp()
    else:
        last_month = (t0.to_period("M") - 1).to_timestamp()

    rep = replacements_df.copy()
    rep["dt"] = pd.to_datetime(rep["datetime"])
    rep = rep[rep["dt"] <= t0 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)]
    rep["month"] = rep["dt"].dt.to_period("M").dt.to_timestamp()
    rep = rep[rep["month"] <= last_month]

    rep = rep.merge(assets_df[["asset_id", "model"]], on="asset_id", how="left")
    part_lookup = parts_df[parts_df["component"].notna() & parts_df["machine_model"].notna()][
        ["part_id", "component", "machine_model", "repair_qty"]
    ].rename(columns={"machine_model": "model"})

    rep = rep.merge(part_lookup, on=["component", "model"], how="inner")
    monthly = rep.groupby(["part_id", "month"], as_index=False)["repair_qty"].sum().rename(columns={"repair_qty": "qty"})

    min_month = pd.Timestamp(rep["month"].min()) if not rep.empty else pd.Timestamp("2014-06-01")
    all_months = pd.date_range(min_month, last_month, freq="MS")
    full_idx = pd.MultiIndex.from_product([parts_df["part_id"].tolist(), all_months], names=["part_id", "month"])
    padded = monthly.set_index(["part_id", "month"]).reindex(full_idx, fill_value=0).reset_index()
    padded["month"] = padded["month"].dt.strftime("%Y-%m-%d")
    padded["qty"] = padded["qty"].astype(int)
    return padded.sort_values(["part_id", "month"]).reset_index(drop=True)


def build_inventory(
    parts_df: pd.DataFrame, consumption_df: pd.DataFrame, vendors_df: pd.DataFrame, as_of_date: str, rng: np.random.Generator
) -> pd.DataFrame:
    """Create inventory.csv snapshot as of as_of_date with realistic shortages, late POs, and overstock."""
    t0 = pd.Timestamp(as_of_date)
    v_lt = dict(zip(vendors_df["vendor_id"], vendors_df["lead_time_mean_days"]))
    demand_sum = consumption_df.groupby("part_id")["qty"].sum().to_dict()
    n_months = max(1, consumption_df["month"].nunique())

    rows = []
    for _, p in parts_df.iterrows():
        pid = p["part_id"]
        ved = p["ved_class"]
        lt = float(v_lt[p["vendor_id"]])
        monthly_avg = demand_sum.get(pid, 0) / n_months
        daily_avg = monthly_avg / config.DAYS_PER_MONTH

        min_stock = max(int(p["repair_qty"]) if ved == "V" else 1, int(np.ceil(daily_avg * lt * 0.5)))
        max_stock = max(min_stock * 3, int(np.ceil(daily_avg * (lt + 45))) + 4)

        if pid in ("PRT-101", "PRT-302"):
            on_hand = 0
            reserved = 0
            po_qty = int(rng.integers(6, 12))
            po_eta = (t0 + pd.Timedelta(days=int(rng.integers(12, 20)))).strftime("%Y-%m-%d")
        elif pid in ("PRT-201", "PRT-401", "PRT-402"):
            on_hand = int(rng.integers(1, max(2, min_stock)))
            reserved = min(on_hand, 1)
            po_qty = int(rng.integers(5, 10))
            po_eta = (t0 - pd.Timedelta(days=3)).strftime("%Y-%m-%d") if pid == "PRT-401" else (t0 + pd.Timedelta(days=5)).strftime("%Y-%m-%d")
        elif ved == "D":
            on_hand = max_stock + int(rng.integers(20, 45))
            reserved = 0
            po_qty = 0
            po_eta = None
        else:
            on_hand = int(rng.integers(min_stock + 2, max_stock))
            reserved = min(on_hand, int(rng.integers(0, 2)))
            po_qty = 0
            po_eta = None

        rows.append(
            {
                "part_id": pid,
                "on_hand": on_hand,
                "reserved_qty": reserved,
                "min_stock": min_stock,
                "max_stock": max_stock,
                "open_po_qty": po_qty,
                "open_po_eta_date": po_eta,
                "as_of_date": as_of_date,
            }
        )
    return pd.DataFrame(rows)


def build_production_schedule(assets_df: pd.DataFrame, as_of_date: str, rng: np.random.Generator) -> pd.DataFrame:
    """Create weekly load_pct (0-150) schedule across historical and upcoming weeks known at t0."""
    t0 = pd.Timestamp(as_of_date)
    start_wk = (t0 - pd.Timedelta(weeks=52)).to_period("W-MON").start_time
    lines = sorted(assets_df["line_id"].unique())
    rows = []
    for line in lines:
        for w in range(60):
            wk = start_wk + pd.Timedelta(weeks=w)
            is_future_rush = wk > t0 and line in ("L1_Machining", "L2_Assembly") and w in (53, 54, 55)
            load = round(float(rng.uniform(105, 130) if is_future_rush else rng.uniform(62, 85)), 1)
            rows.append({"line_id": line, "week_start": wk.strftime("%Y-%m-%d"), "load_pct": load})
    return pd.DataFrame(rows)


def build_notes(replacements_df: pd.DataFrame, as_of_date: str, rng: np.random.Generator) -> pd.DataFrame:
    """Create technician notes strictly for events <= as_of_date."""
    t0_end = pd.Timestamp(as_of_date) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    rep = replacements_df.copy()
    rep["dt"] = pd.to_datetime(rep["datetime"])
    rep = rep[rep["dt"] <= t0_end].sort_values(["dt", "asset_id"]).tail(400).reset_index(drop=True)

    tpls = {
        "comp1": "Bearing noise/vibration spike noted on inspection; replaced {comp} assembly.",
        "comp2": "Seal weep and pressure drop observed; swapped {comp} seal kit and pressure-tested.",
        "comp3": "Control/voltage fault tripped breaker; replaced {comp} module and verified bus.",
        "comp4": "Pump/transmission flow oscillation; replaced {comp} unit and checked alignment.",
    }
    rows = []
    for i, r in rep.iterrows():
        comp = str(r["component"])
        rows.append(
            {
                "note_id": f"NOTE-{i + 1:04d}",
                "asset_id": int(r["asset_id"]),
                "date": r["dt"].strftime("%Y-%m-%d"),
                "text": tpls[comp].format(comp=comp) + (" Breakdown repair." if r["is_failure"] else " Preventive."),
            }
        )
    return pd.DataFrame(rows)


def build_scenarios() -> list[dict]:
    """Four isolated demo scenarios stored as deep-copy overrides."""
    return [
        {
            "id": "SCN-01",
            "description": "Vendor VND-01 lead time doubles (+14 days) on Bearing 6205-2RS",
            "part_id": "PRT-101",
            "asset_id": None,
            "overrides": {"vendors": {"VND-01": {"lead_time_mean_days": 28.0}}},
        },
        {
            "id": "SCN-02",
            "description": "Production surge (135% load) on L1_Machining over next 4 weeks",
            "part_id": None,
            "asset_id": None,
            "overrides": {"production_schedule": {"L1_Machining": {"load_pct": 135.0}}},
        },
        {
            "id": "SCN-03",
            "description": "Emergency inventory write-off on Hydraulic Seal Kit (on_hand=0)",
            "part_id": "PRT-201",
            "asset_id": None,
            "overrides": {"inventory": {"PRT-201": {"on_hand": 0, "reserved_qty": 0}}},
        },
        {
            "id": "SCN-04",
            "description": "Asset 5 criticality escalated to A during peak shift",
            "part_id": None,
            "asset_id": 5,
            "overrides": {"assets": {"5": {"criticality": "A"}}},
        },
    ]


def build_synthetic_tables(
    real_tables: dict[str, pd.DataFrame],
    out_dir: Path,
    as_of_date: str = config.AS_OF_DATE,
    seed: int = config.RNG_SEED,
    source_label: str = "azure_pdm",
) -> dict[str, pd.DataFrame]:
    """Generate and save all synthetic processed tables and provenance/scenarios JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    assets_df = real_tables["assets"]
    replacements_df = real_tables["replacements"]

    vendors = build_vendors()
    parts, part_aliases = build_parts_and_aliases()
    part_asset_map = build_part_asset_map(assets_df, parts)
    consumption_monthly = build_consumption_monthly(replacements_df, assets_df, parts, as_of_date)
    inventory = build_inventory(parts, consumption_monthly, vendors, as_of_date, rng)
    production_schedule = build_production_schedule(assets_df, as_of_date, rng)
    notes = build_notes(replacements_df, as_of_date, rng)

    syn_tables = {
        "vendors": vendors,
        "parts": parts,
        "part_aliases": part_aliases,
        "part_asset_map": part_asset_map,
        "consumption_monthly": consumption_monthly,
        "inventory": inventory,
        "production_schedule": production_schedule,
        "notes": notes,
    }
    for name, df in syn_tables.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)

    scenarios = build_scenarios()
    (out_dir / "scenarios.json").write_text(json.dumps(scenarios, indent=2), encoding="utf-8")

    provenance = {
        "source": source_label,
        "generated_tables": sorted(syn_tables.keys()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (out_dir / "provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    return syn_tables
