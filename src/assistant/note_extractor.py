"""Structured feature extraction from technician maintenance notes (<= AS_OF_DATE)."""

from __future__ import annotations

import os
import re
from collections import defaultdict
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

import config


class NoteExtractionOutput(BaseModel):
    """Schema for structured extraction from a single technician note."""

    failure_mode: str = Field(
        description="Normalized failure mode such as bearing_wear, seal_leak, electrical_fault, pump_flow_issue, or general_maintenance."
    )
    part_hint: str | None = Field(
        default=None,
        description="Component group (comp1..comp4) or specific part_id/name hinted by the note.",
    )
    severity: Literal["low", "medium", "high", "critical"] = Field(
        default="medium",
        description="Operational severity inferred from symptom and repair type.",
    )
    root_cause: str = Field(
        default="wear_and_aging",
        description="Concise normalized root cause such as lubrication_wear, pressure_fatigue, voltage_instability, misalignment, or wear_and_aging.",
    )


class ExtractedNoteFeature(NoteExtractionOutput):
    """Extracted note record bound to note_id, asset_id, and cutoff-verified date."""

    note_id: str
    asset_id: int
    date: str
    is_breakdown: bool = False


_COMP_RE = re.compile(r"\b(comp[1-4])\b", re.I)
_PART_ID_RE = re.compile(r"\b(PRT-\d+)\b", re.I)

_FAILURE_MODE_RULES: list[tuple[str, tuple[str, ...], str | None]] = [
    ("bearing_wear", ("bearing", "vibration", "whine", "spindle", "comp1"), "comp1"),
    ("seal_leak", ("seal", "weep", "leak", "pressure drop", "o-ring", "comp2"), "comp2"),
    ("electrical_fault", ("voltage", "volt", "breaker", "trip", "control", "vfd", "plc", "psu", "relay", "comp3"), "comp3"),
    ("pump_flow_issue", ("pump", "flow", "oscillation", "impeller", "valve", "belt", "transmission", "alignment", "comp4"), "comp4"),
]


def _extract_single_offline(text: str) -> tuple[NoteExtractionOutput, bool]:
    """Deterministic regex/keyword extractor for technician maintenance notes."""
    lower = (text or "").lower()
    is_breakdown = any(kw in lower for kw in ("breakdown", "emergency", "unplanned", "failure", "failed", "seized"))

    # Failure mode & component hint
    failure_mode = "general_maintenance"
    inferred_comp: str | None = None
    for mode, keywords, comp_default in _FAILURE_MODE_RULES:
        if any(kw in lower for kw in keywords):
            failure_mode = mode
            inferred_comp = comp_default
            break

    part_match = _PART_ID_RE.search(text or "")
    comp_match = _COMP_RE.search(text or "")
    if part_match:
        part_hint: str | None = part_match.group(1).upper()
    elif comp_match:
        part_hint = comp_match.group(1).lower()
    else:
        part_hint = inferred_comp

    # Severity heuristic
    if any(kw in lower for kw in ("critical", "catastrophic", "fire", "smoke", "emergency", "seized")):
        severity: Literal["low", "medium", "high", "critical"] = "critical"
    elif is_breakdown or any(kw in lower for kw in ("tripped", "repeated", "severe", "failure")):
        severity = "high"
    elif any(kw in lower for kw in ("spike", "drop", "weep", "oscillation", "noise", "drift", "wear")):
        severity = "medium"
    else:
        severity = "low"

    if "vibration" in lower or "whine" in lower or "bearing" in lower:
        root_cause = "lubrication_or_bearing_fatigue"
    elif "pressure" in lower or "weep" in lower or "leak" in lower or "seal" in lower:
        root_cause = "seal_degradation_pressure_fatigue"
    elif "voltage" in lower or "breaker" in lower or "trip" in lower or "vfd" in lower:
        root_cause = "electrical_bus_instability"
    elif "alignment" in lower or "oscillation" in lower or "flow" in lower or "impeller" in lower:
        root_cause = "flow_or_shaft_misalignment"
    else:
        root_cause = "wear_and_aging"

    return (
        NoteExtractionOutput(
            failure_mode=failure_mode,
            part_hint=part_hint,
            severity=severity,
            root_cause=root_cause,
        ),
        is_breakdown,
    )


def _extract_unique_with_gemini(unique_texts: list[str]) -> dict[str, NoteExtractionOutput]:
    """Optional Gemini structured extraction cached by unique note text."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not unique_texts:
        return {}

    try:
        from google import genai
        from google.genai import types
    except Exception:
        return {}

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    client = genai.Client(api_key=api_key)
    results: dict[str, NoteExtractionOutput] = {}

    for text in unique_texts[:25]:  # Bound calls for latency safety
        try:
            prompt = (
                "Extract failure_mode (e.g. bearing_wear, seal_leak, electrical_fault, "
                "pump_flow_issue, general_maintenance), part_hint (comp1..comp4 or PRT-xxx), "
                "severity (low|medium|high|critical), and root_cause (concise snake_case cause) "
                "from this maintenance note.\n"
                f"Note: {text}"
            )
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=NoteExtractionOutput,
                    temperature=0.0,
                ),
            )
            parsed = NoteExtractionOutput.model_validate_json(resp.text or "{}")
            results[text] = parsed
        except Exception:
            continue
    return results


def extract_note_features(
    notes_df: pd.DataFrame,
    as_of_date: str = config.AS_OF_DATE,
    use_llm: bool = True,
) -> list[ExtractedNoteFeature]:
    """Extract structured features from notes strictly at or before as_of_date."""
    if notes_df is None or notes_df.empty:
        return []

    filtered = notes_df[notes_df["date"].astype(str) <= str(as_of_date)].copy()
    if filtered.empty:
        return []

    llm_cache: dict[str, NoteExtractionOutput] = {}
    if use_llm and os.getenv("GEMINI_API_KEY", "").strip():
        unique_texts = sorted(filtered["text"].dropna().astype(str).unique().tolist())
        llm_cache = _extract_unique_with_gemini(unique_texts)

    extracted: list[ExtractedNoteFeature] = []
    for row in filtered.itertuples(index=False):
        text = str(getattr(row, "text", ""))
        offline_out, is_breakdown = _extract_single_offline(text)
        out = llm_cache.get(text, offline_out)
        extracted.append(
            ExtractedNoteFeature(
                note_id=str(getattr(row, "note_id")),
                asset_id=int(getattr(row, "asset_id")),
                date=str(getattr(row, "date")),
                failure_mode=out.failure_mode,
                part_hint=out.part_hint,
                severity=out.severity,
                root_cause=out.root_cause,
                is_breakdown=is_breakdown,
            )
        )
    return extracted


def compute_repeat_failure_counts(
    features: list[ExtractedNoteFeature],
    parts_df: pd.DataFrame | None = None,
    part_asset_map_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Aggregate breakdown/high-severity note counts by asset, (asset, comp), and part_id."""
    by_asset_failure: dict[int, int] = defaultdict(int)
    by_asset_total: dict[int, int] = defaultdict(int)
    by_asset_comp: dict[tuple[int, str], int] = defaultdict(int)
    by_part: dict[str, int] = defaultdict(int)
    by_part_total: dict[str, int] = defaultdict(int)

    # Build lookup (asset_id, component) -> list[part_id]
    asset_comp_to_parts: dict[tuple[int, str], list[str]] = defaultdict(list)
    if parts_df is not None and not parts_df.empty and part_asset_map_df is not None and not part_asset_map_df.empty:
        merged = part_asset_map_df.merge(
            parts_df[["part_id", "component"]], on="part_id", how="left"
        )
        for row in merged.itertuples(index=False):
            comp = getattr(row, "component", None)
            if pd.notna(comp) and str(comp).strip():
                asset_comp_to_parts[(int(row.asset_id), str(comp).strip().lower())].append(
                    str(row.part_id)
                )

    for feat in features:
        is_fail = feat.is_breakdown or feat.severity in ("high", "critical")
        by_asset_total[feat.asset_id] += 1
        if is_fail:
            by_asset_failure[feat.asset_id] += 1

        hint = (feat.part_hint or "").strip()
        hint_lower = hint.lower()

        if hint.upper().startswith("PRT-"):
            part_id = hint.upper()
            by_part_total[part_id] += 1
            if is_fail:
                by_part[part_id] += 1
        elif hint_lower in ("comp1", "comp2", "comp3", "comp4"):
            if is_fail:
                by_asset_comp[(feat.asset_id, hint_lower)] += 1
            for pid in asset_comp_to_parts.get((feat.asset_id, hint_lower), []):
                by_part_total[pid] += 1
                if is_fail:
                    by_part[pid] += 1

    repeat_assets = {aid: cnt for aid, cnt in by_asset_failure.items() if cnt >= 2}
    repeat_parts = {pid: cnt for pid, cnt in by_part.items() if cnt >= 2}

    return {
        "total_notes_analyzed": len(features),
        "by_asset": dict(by_asset_failure),
        "by_asset_total_notes": dict(by_asset_total),
        "by_asset_component": {f"{k[0]}:{k[1]}": v for k, v in by_asset_comp.items()},
        "by_part": dict(by_part),
        "by_part_total_notes": dict(by_part_total),
        "repeat_assets": repeat_assets,
        "repeat_parts": repeat_parts,
        "extracted_features": [f.model_dump() for f in features],
    }
