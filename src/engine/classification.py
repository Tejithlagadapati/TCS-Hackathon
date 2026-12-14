"""ABC, VED, and FSN spare-part classification (METHODOLOGY Section 1)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import config


def last_complete_month(as_of_date: str) -> pd.Timestamp:
    """Return the month-start timestamp of the last complete month at or before as_of_date."""
    t0 = pd.Timestamp(as_of_date)
    if t0.is_month_end:
        return t0.to_period("M").to_timestamp()
    return (t0.to_period("M") - 1).to_timestamp()


def classify_parts(
    parts_df: pd.DataFrame,
    consumption_monthly_df: pd.DataFrame,
    as_of_date: str = config.AS_OF_DATE,
) -> pd.DataFrame:
    """Classify parts by ABC (value), VED (criticality), and FSN (velocity) strictly <= as_of_date."""
    last_month = last_complete_month(as_of_date)
    window_start = (last_month.to_period("M") - 11).to_timestamp()
    recent_3m_cutoff = (last_month.to_period("M") - 2).to_timestamp()

    cons = consumption_monthly_df.copy()
    if not cons.empty:
        cons["month_dt"] = pd.to_datetime(cons["month"])
        cons = cons[cons["month_dt"] <= last_month].copy()
    else:
        cons["month_dt"] = pd.Series(dtype="datetime64[ns]")

    rows: list[dict] = []
    for _, part in parts_df.sort_values("part_id").iterrows():
        pid = str(part["part_id"])
        pname = str(part.get("part_name", pid))
        unit_cost = float(part["unit_cost"]) if pd.notna(part.get("unit_cost")) else 0.0
        warnings: list[str] = []

        raw_ved = part.get("ved_class")
        if pd.isna(raw_ved) or str(raw_ved).strip() not in config.VED_WEIGHTS:
            ved = "E"
            warnings.append("invalid_or_missing_ved_defaulted_E")
        else:
            ved = str(raw_ved).strip()
        ved_weight = float(config.VED_WEIGHTS[ved])

        part_cons = cons[cons["part_id"] == pid].sort_values("month_dt")
        last_12 = part_cons[part_cons["month_dt"] >= window_start]
        n_months = int(len(last_12))

        if n_months == 0:
            annual_qty = 0.0
            annual_value = 0.0
            active_share = 0.0
            fsn = "N"
            warnings.append("abc_insufficient_history")
            eligible_abc = False
        else:
            qty_sum = float(last_12["qty"].sum())
            if n_months < 3:
                annual_qty = qty_sum * (12.0 / n_months)
                annual_value = annual_qty * unit_cost
                warnings.append("abc_insufficient_history")
                eligible_abc = False
            elif n_months < 12:
                annual_qty = qty_sum * (12.0 / n_months)
                annual_value = annual_qty * unit_cost
                eligible_abc = True
            else:
                annual_qty = qty_sum
                annual_value = annual_qty * unit_cost
                eligible_abc = True

            nonzero = last_12[last_12["qty"] > 0]
            active_share = float(len(nonzero) / n_months)
            if qty_sum <= 0 or nonzero.empty:
                fsn = "N"
            else:
                last_demand_month = nonzero["month_dt"].max()
                if active_share >= 0.5 and last_demand_month >= recent_3m_cutoff:
                    fsn = "F"
                else:
                    fsn = "S"

        rows.append(
            {
                "part_id": pid,
                "part_name": pname,
                "ved_class": ved,
                "ved_weight": ved_weight,
                "fsn_class": fsn,
                "annual_usage_qty": round(annual_qty, 4),
                "annual_value": round(annual_value, 4),
                "history_months": n_months,
                "active_month_share": round(active_share, 4),
                "is_slow_vital": bool(ved == "V" and fsn in ("S", "N")),
                "_eligible_abc": eligible_abc,
                "data_quality_warnings": warnings,
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        df["abc_class"] = pd.Series(dtype="object")
        return df.drop(columns=["_eligible_abc"])

    # Assign ABC on eligible items sorted by annual_value descending, tie-break part_id ascending
    df["abc_class"] = "B"
    eligible_mask = df["_eligible_abc"]
    eligible_df = df[eligible_mask].sort_values(
        by=["annual_value", "part_id"], ascending=[False, True]
    )
    total_val = float(eligible_df["annual_value"].sum())

    abc_map: dict[str, str] = {}
    cum_val = 0.0
    for _, row in eligible_df.iterrows():
        pid = row["part_id"]
        val = float(row["annual_value"])
        if val <= 0.0 or total_val <= 0.0:
            abc_map[pid] = "C"
            continue
        cum_before = cum_val / total_val
        if cum_before < config.ABC_THRESHOLDS[0]:
            abc_map[pid] = "A"
        elif cum_before < config.ABC_THRESHOLDS[1]:
            abc_map[pid] = "B"
        else:
            abc_map[pid] = "C"
        cum_val += val

    for idx, row in df.iterrows():
        if row["_eligible_abc"]:
            df.at[idx, "abc_class"] = abc_map[row["part_id"]]
        else:
            df.at[idx, "abc_class"] = "B"

    return df.drop(columns=["_eligible_abc"]).sort_values("part_id").reset_index(drop=True)
