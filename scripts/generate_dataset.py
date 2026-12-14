"""Build the integrated Spare Parts Demand & Maintenance Prioritization dataset.

Combines real Microsoft Azure Predictive Maintenance (PdM) CSVs in the workspace
with a deterministic, anchored synthetic business layer (inventory, vendors, lead
times, messy duplicate part names, work orders, technician notes, production
schedules, and OEM manual chunks).

Raw PdM_*.csv files are never modified. All generated outputs are written to
./data/ with explicit `data_origin` lineage.
"""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pandas as pd

SEED = 42
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data"


def build_assets(machines_df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Enrich real PdM_machines with production line, criticality, and downtime cost."""
    lines = [
        ("Line 1 - Machining", 0.35),
        ("Line 2 - Assembly", 0.30),
        ("Line 3 - Packaging", 0.20),
        ("Line 4 - Utilities", 0.15),
    ]
    line_names = [x[0] for x in lines]
    line_probs = [x[1] for x in lines]

    records = []
    for _, row in machines_df.iterrows():
        mid = int(row["machineID"])
        model = str(row["model"])
        age = int(row["age"])

        line = rng.choice(line_names, p=line_probs)
        # Higher criticality for Line 1/2 and older or model3/model4 bottleneck assets
        if line in ("Line 1 - Machining", "Line 2 - Assembly") and (model in ("model3", "model4") or age >= 12):
            crit = "High"
            crit_score = 3
            downtime_cost = int(rng.integers(2800, 5500))
        elif line == "Line 4 - Utilities" or age >= 8:
            crit = "Medium"
            crit_score = 2
            downtime_cost = int(rng.integers(1200, 2700))
        else:
            crit = "Low"
            crit_score = 1
            downtime_cost = int(rng.integers(450, 1150))

        records.append(
            {
                "machineID": mid,
                "asset_name": f"AST-{model.upper()}-{mid:03d}",
                "model": model,
                "age_years": age,
                "production_line": line,
                "criticality": crit,
                "criticality_score": crit_score,
                "downtime_cost_per_hour_usd": downtime_cost,
                "operating_hours_per_day": int(rng.choice([16, 20, 24], p=[0.25, 0.35, 0.40])),
                "data_origin": "real_PdM_machines+synthetic_enrichment",
            }
        )
    return pd.DataFrame(records)


def build_parts_and_aliases() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create canonical spare parts (mapped to comp1-comp4 + slow movers) and messy aliases."""
    parts_spec = [
        # comp1: Bearings & Spindle mechanical
        ("PRT-101", "comp1", "Bearing 6205-2RS", "Bearings", "High", 85.0, 2000, ["Bearing 6205", "6205 BRG", "Ball bearing 6205-2RS", "BRG-6205-RS"]),
        ("PRT-102", "comp1", "Spindle Bearing SKF-7206", "Bearings", "High", 240.0, 2400, ["SKF 7206 Bearing", "7206 Spindle BRG", "Angular Contact 7206"]),
        ("PRT-103", "comp1", "Servo Bearing NSK-6004", "Bearings", "Medium", 62.0, 2200, ["NSK 6004", "6004-ZZ Bearing", "Servo BRG 6004"]),
        ("PRT-104", "comp1", "Thrust Bearing FAG-51105", "Bearings", "Medium", 110.0, 2600, ["FAG 51105", "Thrust BRG 51105", "51105 Axial Bearing"]),
        # comp2: Seals & Hydraulics
        ("PRT-201", "comp2", "Hydraulic Seal Kit HSK-40", "Seals", "High", 145.0, 1800, ["Hyd Seal Kit 40", "HSK-40 Seal", "Hydraulic Piston Seal 40"]),
        ("PRT-202", "comp2", "Rotary Shaft Seal 45x62", "Seals", "High", 55.0, 1600, ["Shaft Seal 45x62", "Oil Seal 45-62-8", "Rotary Seal 45x62"]),
        ("PRT-203", "comp2", "Viton O-Ring Pack V-12", "Seals", "Low", 28.0, 1500, ["Viton O-Ring V12", "O-Ring Kit V12", "Fluorocarbon O-Ring Pack"]),
        ("PRT-204", "comp2", "Pneumatic Valve Seal PVS-8", "Seals", "Medium", 48.0, 1900, ["Valve Seal PVS8", "Pneumatic Seal PVS-8", "Air Valve Gasket PVS8"]),
        # comp3: Electrical & Control
        ("PRT-301", "comp3", "24V Power Supply PSU-240", "Electrical", "High", 310.0, 4000, ["PSU 24V 240W", "24VDC Power Supply", "MeanWell PSU-240"]),
        ("PRT-302", "comp3", "VFD Drive Module 5.5kW", "Electrical", "High", 890.0, 5000, ["VFD 5.5kW", "Variable Freq Drive 5.5", "Inverter Module 5.5kW"]),
        ("PRT-303", "comp3", "Contactor Relay 40A", "Electrical", "Medium", 75.0, 3500, ["Relay 40A", "40A Contactor", "Motor Contactor 40A"]),
        ("PRT-304", "comp3", "PLC I/O Module DI-16", "Electrical", "High", 420.0, 4500, ["PLC DI-16", "Digital Input Card 16ch", "PLC IO Module 16"]),
        # comp4: Pumps, Valves, Power Transmission
        ("PRT-401", "comp4", "Coolant Pump Impeller CPI-80", "Pumps & Valves", "High", 195.0, 2200, ["Pump Impeller CPI80", "Coolant Impeller 80", "CPI-80 Rotor"]),
        ("PRT-402", "comp4", "Pressure Relief Valve PRV-120", "Pumps & Valves", "High", 265.0, 2500, ["PRV-120 Valve", "Relief Valve 120bar", "Hydraulic PRV 120"]),
        ("PRT-403", "comp4", "Gearbox Coupling Jaw-95", "Transmission", "Medium", 130.0, 3000, ["Jaw Coupling 95", "Gearbox Coupler J95", "Flex Coupling 95"]),
        ("PRT-404", "comp4", "Drive Belt HTD-5M-850", "Transmission", "Low", 36.0, 1800, ["Belt HTD 5M 850", "Timing Belt 5M-850", "HTD-5M Drive Belt"]),
        # Slow-moving / low-priority parts (to demonstrate overstocking vs critical stockouts)
        ("PRT-501", "aux", "Panel Air Filter PAF-10", "Consumables", "Low", 18.0, 1200, ["Air Filter PAF10", "Cabinet Filter 10", "Panel Filter PAF-10"]),
        ("PRT-502", "aux", "Sight Glass Indicator SG-15", "Consumables", "Low", 24.0, 6000, ["Sight Glass SG15", "Oil Level Glass 15", "Level Indicator SG-15"]),
        ("PRT-503", "aux", "Grease Nipple Pack M6", "Consumables", "Low", 12.0, 5000, ["Grease Fitting M6", "Zerk Fitting M6", "M6 Grease Nipples"]),
        ("PRT-504", "aux", "Safety Guard Latch SGL-2", "Hardware", "Low", 42.0, 6000, ["Guard Latch SGL2", "Door Latch SGL-2", "Safety Interlock Latch"]),
    ]

    parts_rows = []
    alias_rows = []
    for pid, comp, name, cat, crit, cost, interval_h, aliases in parts_spec:
        parts_rows.append(
            {
                "part_id": pid,
                "comp_group": comp,
                "canonical_name": name,
                "category": cat,
                "part_criticality": crit,
                "unit_cost_usd": cost,
                "oem_replacement_interval_hours": interval_h,
                "data_origin": "synthetic_mapped_to_PdM_comp",
            }
        )
        # Include canonical name + messy variants
        for idx, alias in enumerate([name] + aliases):
            alias_rows.append(
                {
                    "alias_id": f"ALS-{pid}-{idx:02d}",
                    "raw_part_name": alias,
                    "canonical_part_id": pid,
                    "canonical_name": name,
                    "data_origin": "synthetic_entity_resolution",
                }
            )
    return pd.DataFrame(parts_rows), pd.DataFrame(alias_rows)


def build_asset_part_bom(assets_df: pd.DataFrame, parts_df: pd.DataFrame) -> pd.DataFrame:
    """Map each machine model to specific canonical parts per comp1-comp4."""
    model_comp_map = {
        "model1": {"comp1": "PRT-101", "comp2": "PRT-201", "comp3": "PRT-301", "comp4": "PRT-401"},
        "model2": {"comp1": "PRT-102", "comp2": "PRT-202", "comp3": "PRT-302", "comp4": "PRT-402"},
        "model3": {"comp1": "PRT-103", "comp2": "PRT-203", "comp3": "PRT-303", "comp4": "PRT-403"},
        "model4": {"comp1": "PRT-104", "comp2": "PRT-204", "comp3": "PRT-304", "comp4": "PRT-404"},
    }
    # Shared high-wear parts also used across models
    extra_shared = {"model1": ["PRT-202"], "model2": ["PRT-101"], "model3": ["PRT-101", "PRT-401"], "model4": ["PRT-201", "PRT-301"]}

    rows = []
    for _, asset in assets_df.iterrows():
        mid = int(asset["machineID"])
        model = str(asset["model"])
        for comp, pid in model_comp_map[model].items():
            rows.append(
                {
                    "machineID": mid,
                    "model": model,
                    "comp_group": comp,
                    "part_id": pid,
                    "qty_installed": 2 if comp in ("comp1", "comp2") else 1,
                    "is_primary_for_comp": True,
                    "data_origin": "synthetic_bom",
                }
            )
        for pid in extra_shared[model]:
            comp = parts_df.loc[parts_df["part_id"] == pid, "comp_group"].iloc[0]
            rows.append(
                {
                    "machineID": mid,
                    "model": model,
                    "comp_group": comp,
                    "part_id": pid,
                    "qty_installed": 1,
                    "is_primary_for_comp": False,
                    "data_origin": "synthetic_bom",
                }
            )
    return pd.DataFrame(rows)


def build_vendors() -> pd.DataFrame:
    """Create vendor master with lead time variability and delay risk."""
    vendors = [
        ("VND-01", "Apex Industrial Bearings", "Bearings", 14, 4.5, 0.86, True, 1.35, "At Risk"),
        ("VND-02", "SealTech Fluid Systems", "Seals", 9, 2.0, 0.94, True, 1.25, "Normal"),
        ("VND-03", "VoltCore Automation", "Electrical", 21, 7.0, 0.78, True, 1.45, "Delayed"),
        ("VND-04", "HydroFlow Components", "Pumps & Valves", 18, 5.5, 0.82, True, 1.30, "At Risk"),
        ("VND-05", "General MRO Supply", "Consumables", 4, 1.0, 0.98, False, 1.00, "Normal"),
    ]
    return pd.DataFrame(
        vendors,
        columns=[
            "vendor_id",
            "vendor_name",
            "specialty",
            "avg_lead_time_days",
            "lead_time_std_days",
            "on_time_delivery_rate",
            "expedite_available",
            "expedite_cost_multiplier",
            "current_delay_risk",
        ],
    ).assign(data_origin="synthetic_vendors")


def build_work_orders(
    maint_df: pd.DataFrame,
    failures_df: pd.DataFrame,
    errors_df: pd.DataFrame,
    assets_df: pd.DataFrame,
    bom_df: pd.DataFrame,
    aliases_df: pd.DataFrame,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Anchor synthetic work orders & technician notes to real PdM maintenance & failure timestamps."""
    maint = maint_df.copy()
    maint["datetime"] = pd.to_datetime(maint["datetime"])
    failures = failures_df.copy()
    failures["datetime"] = pd.to_datetime(failures["datetime"])
    errors = errors_df.copy()
    errors["datetime"] = pd.to_datetime(errors["datetime"])

    # Fast lookup for failure match (same machineID, comp, within +-6 hours)
    failure_keys = set(zip(failures["machineID"], failures["failure"], failures["datetime"].dt.floor("D")))

    # Asset lookup
    asset_line = dict(zip(assets_df["machineID"], assets_df["production_line"]))
    # Primary BOM lookup: (machineID, comp) -> part_id
    primary_bom = bom_df[bom_df["is_primary_for_comp"]].set_index(["machineID", "comp_group"])["part_id"].to_dict()
    # Aliases per part
    part_aliases = aliases_df.groupby("canonical_part_id")["raw_part_name"].apply(list).to_dict()

    # Errors indexed by machineID for fast 48h lookback
    errors_by_machine = {
        mid: grp.sort_values("datetime") for mid, grp in errors.groupby("machineID")
    }

    note_templates = {
        "comp1": [
            "High vibration spike observed before shift handover; replaced {alias} and checked alignment.",
            "Audible bearing whine on spindle housing during load test; swapped {alias}, greased assembly.",
            "Preventive bearing inspection flagged rough rotation; installed new {alias}.",
        ],
        "comp2": [
            "Minor hydraulic weep near end-cap; replaced {alias} and pressure-tested circuit.",
            "Pressure drop alarm triggered mid-cycle; found worn seal lip, installed {alias}.",
            "Scheduled seal overhaul completed using {alias}; zero leaks post-run.",
        ],
        "comp3": [
            "Voltage fluctuation fault logged prior to trip; replaced {alias} and verified bus stability.",
            "Intermittent control fault on panel; swapped {alias}, cleared error code.",
            "Thermal trip on drive cabinet; inspected terminals and installed {alias}.",
        ],
        "comp4": [
            "Flow/pressure oscillation detected on feed line; replaced {alias} and bled system.",
            "Abnormal rotation torque and belt/coupling wear found; installed {alias}.",
            "Preventive replacement of {alias} per interval schedule; baseline restored.",
        ],
    }

    rows = []
    maint = maint.sort_values(["datetime", "machineID"]).reset_index(drop=True)
    for idx, row in maint.iterrows():
        dt = row["datetime"]
        mid = int(row["machineID"])
        comp = str(row["comp"])
        pid = primary_bom.get((mid, comp), "PRT-101")
        alias = str(rng.choice(part_aliases[pid]))
        is_fail = (mid, comp, dt.floor("D")) in failure_keys

        # Find most recent error within 48h prior
        prec_err = None
        if mid in errors_by_machine:
            m_err = errors_by_machine[mid]
            recent = m_err[(m_err["datetime"] <= dt) & (m_err["datetime"] >= dt - pd.Timedelta(hours=48))]
            if not recent.empty:
                prec_err = str(recent.iloc[-1]["errorID"])

        activity = "Corrective/Breakdown" if is_fail else "Preventive"
        qty = int(rng.choice([1, 2], p=[0.80, 0.20])) if comp in ("comp1", "comp2") else 1
        downtime_h = round(float(rng.uniform(3.5, 14.0) if is_fail else rng.uniform(0.8, 3.0)), 1)
        labor_cost = round(downtime_h * 95.0, 2)

        tpl = str(rng.choice(note_templates[comp]))
        note = tpl.format(alias=alias)
        if prec_err:
            note += f" Preceded by {prec_err}."

        rows.append(
            {
                "wo_id": f"WO-{idx + 1:04d}",
                "datetime": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "machineID": mid,
                "production_line": asset_line[mid],
                "comp_group": comp,
                "part_id": pid,
                "raw_part_name_entered": alias,
                "qty_consumed": qty,
                "activity_type": activity,
                "is_failure": is_fail,
                "preceding_error_id": prec_err if prec_err else "",
                "downtime_hours": downtime_h,
                "labor_cost_usd": labor_cost,
                "technician_note": note,
                "data_origin": "real_PdM_maint_failures_errors+synthetic_wo",
            }
        )
    return pd.DataFrame(rows)


def build_inventory_and_pos(
    parts_df: pd.DataFrame,
    vendors_df: pd.DataFrame,
    wo_df: pd.DataFrame,
    rng: np.random.Generator,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate current stock levels (with intentional critical shortages & low-priority overstock) and open POs."""
    cat_vendor = {
        **dict(zip(vendors_df["specialty"], vendors_df["vendor_id"])),
        "Transmission": "VND-04",
    }
    vendor_lt = dict(zip(vendors_df["vendor_id"], vendors_df["avg_lead_time_days"]))
    vendor_std = dict(zip(vendors_df["vendor_id"], vendors_df["lead_time_std_days"]))

    # Compute 2015 monthly demand per part from work orders
    wo_2015 = wo_df[wo_df["datetime"] >= "2015-01-01"]
    part_annual_demand = wo_2015.groupby("part_id")["qty_consumed"].sum().to_dict()

    inv_rows = []
    po_rows = []
    po_counter = 1

    # Snapshot date = end of dataset (2016-01-01)
    snapshot_date = pd.Timestamp("2016-01-01")

    for _, part in parts_df.iterrows():
        pid = part["part_id"]
        cat = part["category"]
        crit = part["part_criticality"]
        vid = cat_vendor.get(cat, "VND-05")
        lt_days = float(vendor_lt[vid])
        lt_std = float(vendor_std[vid])

        annual_d = float(part_annual_demand.get(pid, rng.integers(4, 18)))
        avg_daily_d = annual_d / 365.0
        sigma_d = max(0.15, avg_daily_d * 0.45)

        # ROP = (avg daily demand * lead time) + 1.65 * sigma_d * sqrt(lead time)
        safety_stock = int(np.ceil(1.65 * sigma_d * np.sqrt(lt_days)))
        rop = int(np.ceil(avg_daily_d * lt_days + safety_stock))

        # Engineer realistic pain points from problem statement:
        # Critical parts: several below ROP / near stockout; Low-priority parts: overstocked
        if crit == "High" and pid in ("PRT-101", "PRT-201", "PRT-302", "PRT-401", "PRT-402"):
            on_hand = max(1, int(rng.integers(1, max(2, rop // 2))))
        elif crit == "Low" or cat == "Consumables":
            on_hand = int(rop * rng.uniform(2.5, 4.5)) + int(rng.integers(15, 40))
        else:
            on_hand = int(rop * rng.uniform(0.7, 1.5))

        reserved = min(on_hand, int(rng.integers(0, 3))) if crit == "High" else 0
        available = on_hand - reserved
        status = "Critical Shortage Risk" if available <= safety_stock else ("Below Reorder Point" if available <= rop else ("Overstocked" if available > rop * 2.2 else "Healthy"))

        last_restock = (snapshot_date - pd.Timedelta(days=int(rng.integers(10, 140)))).strftime("%Y-%m-%d")

        inv_rows.append(
            {
                "part_id": pid,
                "vendor_id": vid,
                "on_hand_qty": on_hand,
                "reserved_qty": reserved,
                "available_qty": available,
                "safety_stock_qty": safety_stock,
                "reorder_point_qty": rop,
                "annual_historical_demand": int(annual_d),
                "avg_daily_demand": round(avg_daily_d, 3),
                "unit_cost_usd": part["unit_cost_usd"],
                "carrying_cost_pct_annual": 0.22,
                "last_restock_date": last_restock,
                "stock_status": status,
                "data_origin": "synthetic_inventory",
            }
        )

        # Create open POs for some below-ROP parts (including supplier delay scenarios)
        if status in ("Critical Shortage Risk", "Below Reorder Point") and rng.random() < 0.7:
            order_qty = max(5, int(np.ceil(avg_daily_d * 45)))
            order_dt = snapshot_date - pd.Timedelta(days=int(rng.integers(3, 15)))
            delay = int(rng.choice([0, 4, 9, 14], p=[0.35, 0.25, 0.25, 0.15]))
            expected_dt = order_dt + pd.Timedelta(days=int(lt_days))
            po_rows.append(
                {
                    "po_id": f"PO-2016-{po_counter:03d}",
                    "part_id": pid,
                    "vendor_id": vid,
                    "order_qty": order_qty,
                    "order_date": order_dt.strftime("%Y-%m-%d"),
                    "expected_delivery_date": expected_dt.strftime("%Y-%m-%d"),
                    "estimated_delay_days": delay,
                    "status": "Delayed" if delay > 0 else "In Transit",
                    "data_origin": "synthetic_purchase_orders",
                }
            )
            po_counter += 1

    return pd.DataFrame(inv_rows), pd.DataFrame(po_rows)


def build_production_schedule(assets_df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Create 8-week forward production schedule per line starting 2016-01-04."""
    lines = sorted(assets_df["production_line"].unique())
    start_week = pd.Timestamp("2016-01-04")
    rows = []
    for line in lines:
        for w in range(8):
            wk_start = (start_week + pd.Timedelta(weeks=w)).strftime("%Y-%m-%d")
            rush = bool(line in ("Line 1 - Machining", "Line 2 - Assembly") and w in (1, 2, 3))
            util = round(float(rng.uniform(0.88, 0.98) if rush else rng.uniform(0.68, 0.85)), 2)
            rows.append(
                {
                    "week_start": wk_start,
                    "production_line": line,
                    "scheduled_hours": int(round(168 * util)),
                    "utilization_pct": round(util * 100, 1),
                    "rush_order_flag": rush,
                    "demand_multiplier": round(1.25 if rush else 1.0, 2),
                    "data_origin": "synthetic_production_schedule",
                }
            )
    return pd.DataFrame(rows)


def build_telemetry_daily(telem_path: Path) -> pd.DataFrame:
    """Aggregate real hourly PdM_telemetry.csv into daily machine health features."""
    df = pd.read_csv(telem_path)
    df["date"] = pd.to_datetime(df["datetime"]).dt.strftime("%Y-%m-%d")
    daily = (
        df.groupby(["machineID", "date"], as_index=False)
        .agg(
            volt_mean=("volt", "mean"),
            volt_std=("volt", "std"),
            rotate_mean=("rotate", "mean"),
            rotate_min=("rotate", "min"),
            pressure_mean=("pressure", "mean"),
            pressure_max=("pressure", "max"),
            vibration_mean=("vibration", "mean"),
            vibration_max=("vibration", "max"),
        )
    )
    # Machine-level rolling/overall z-score on vibration & pressure as simple baseline risk signal
    for col in ("volt_mean", "rotate_mean", "pressure_mean", "vibration_mean"):
        m_mean = daily.groupby("machineID")[col].transform("mean")
        m_std = daily.groupby("machineID")[col].transform("std").replace(0, 1.0)
        daily[f"{col}_z"] = ((daily[col] - m_mean) / m_std).round(3)

    daily["anomaly_score"] = (
        daily[["volt_mean_z", "rotate_mean_z", "pressure_mean_z", "vibration_mean_z"]]
        .abs()
        .max(axis=1)
        .round(3)
    )
    num_cols = ["volt_mean", "volt_std", "rotate_mean", "rotate_min", "pressure_mean", "pressure_max", "vibration_mean", "vibration_max"]
    daily[num_cols] = daily[num_cols].round(2)
    daily["data_origin"] = "derived_from_real_PdM_telemetry"
    return daily


def build_oem_manuals() -> list[dict]:
    """Create structured OEM manual chunks for Hybrid RAG citations."""
    return [
        {
            "doc_id": "OEM-MAN-01",
            "title": "Industrial Spindle & Bearing Maintenance Manual (SKF/NSK/FAG)",
            "comp_group": "comp1",
            "section": "3.2 Vibration Thresholds & Replacement Intervals",
            "content": "Recommended replacement interval for spindle and radial ball bearings (6205-2RS, 7206, 6004, 51105) is 2,000-2,600 operating hours. Replace immediately if daily mean vibration exceeds 48 mm/s or peak vibration exceeds 60 mm/s, or if audible bearing whine is reported.",
            "data_origin": "synthetic_oem_manual",
        },
        {
            "doc_id": "OEM-MAN-02",
            "title": "Hydraulic & Pneumatic Sealing Systems Guide",
            "comp_group": "comp2",
            "section": "4.1 Seal Wear & Pressure Drop Diagnostics",
            "content": "Inspect hydraulic piston seals (HSK-40) and rotary shaft seals (45x62) every 1,600-1,900 operating hours. Pressure spikes above 125 bar or recurring pressure-drop alarms indicate lip wear; replace seal kits proactively to prevent fluid contamination.",
            "data_origin": "synthetic_oem_manual",
        },
        {
            "doc_id": "OEM-MAN-03",
            "title": "Cabinet Power, VFD & PLC Control Hardware Manual",
            "comp_group": "comp3",
            "section": "5.4 Electrical Faults & Bus Stability",
            "content": "24V power supplies (PSU-240) and 5.5kW VFD modules have a rated service life of 4,000-5,000 operating hours. Sustained voltage drift >195V or <145V requires immediate inspection of power supply capacitors, contactors (40A), and PLC DI-16 cards.",
            "data_origin": "synthetic_oem_manual",
        },
        {
            "doc_id": "OEM-MAN-04",
            "title": "Coolant Pumps, Relief Valves & Power Transmission Manual",
            "comp_group": "comp4",
            "section": "2.6 Impeller, Valve & Belt Service Schedule",
            "content": "Coolant pump impellers (CPI-80) and pressure relief valves (PRV-120) should be serviced every 2,200-2,500 hours. Drive belts (HTD-5M-850) require tension checks every 900 hours and replacement at 1,800 hours or upon rotation RPM drop below 350 RPM.",
            "data_origin": "synthetic_oem_manual",
        },
    ]


def main() -> None:
    rng = np.random.default_rng(SEED)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    machines_df = pd.read_csv(ROOT / "PdM_machines.csv")
    errors_df = pd.read_csv(ROOT / "PdM_errors.csv")
    failures_df = pd.read_csv(ROOT / "PdM_failures.csv")
    maint_df = pd.read_csv(ROOT / "PdM_maint.csv")

    assets_df = build_assets(machines_df, rng)
    parts_df, aliases_df = build_parts_and_aliases()
    bom_df = build_asset_part_bom(assets_df, parts_df)
    vendors_df = build_vendors()
    wo_df = build_work_orders(maint_df, failures_df, errors_df, assets_df, bom_df, aliases_df, rng)
    inv_df, po_df = build_inventory_and_pos(parts_df, vendors_df, wo_df, rng)
    sched_df = build_production_schedule(assets_df, rng)
    telem_daily_df = build_telemetry_daily(ROOT / "PdM_telemetry.csv")
    manuals = build_oem_manuals()

    outputs = {
        "assets.csv": assets_df,
        "spare_parts.csv": parts_df,
        "part_aliases.csv": aliases_df,
        "asset_part_bom.csv": bom_df,
        "vendors.csv": vendors_df,
        "inventory_stock.csv": inv_df,
        "open_purchase_orders.csv": po_df,
        "work_orders.csv": wo_df,
        "production_schedule.csv": sched_df,
        "telemetry_daily_features.csv": telem_daily_df,
    }

    manifest = {"seed": SEED, "tables": {}, "documents": {}}
    for fname, df in outputs.items():
        path = OUT_DIR / fname
        df.to_csv(path, index=False)
        manifest["tables"][fname] = {
            "rows": int(len(df)),
            "columns": list(df.columns),
            "data_origin": df["data_origin"].iloc[0] if "data_origin" in df.columns and len(df) > 0 else "mixed",
        }

    manuals_path = OUT_DIR / "oem_manuals.json"
    manuals_path.write_text(json.dumps(manuals, indent=2), encoding="utf-8")
    manifest["documents"]["oem_manuals.json"] = {"chunks": len(manuals), "data_origin": "synthetic_oem_manual"}

    (OUT_DIR / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Generated dataset in:", OUT_DIR)
    for fname, info in manifest["tables"].items():
        print(f"  {fname}: {info['rows']} rows")
    print(f"  oem_manuals.json: {len(manuals)} chunks")


if __name__ == "__main__":
    main()
