"""Strict numeric grounding verification for assistant responses."""

from __future__ import annotations

import math
import re
from typing import Any

# Matches standalone numbers, signed numbers not preceded by alphanumeric chars,
# comma-grouped numbers, and optional trailing '%'.
_NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9.])(-?\d+(?:,\d{3})*(?:\.\d+)?)(%)?"
)


def _extract_tokens(text: str) -> list[tuple[str, float, bool]]:
    """Return list of (raw_token, numeric_value, is_percent) from text."""
    tokens: list[tuple[str, float, bool]] = []
    if not text:
        return tokens
    for match in _NUM_TOKEN_RE.finditer(text):
        raw_num = match.group(1)
        is_pct = bool(match.group(2))
        cleaned = raw_num.replace(",", "")
        try:
            val = float(cleaned)
        except ValueError:
            continue
        if math.isfinite(val):
            raw_full = f"{raw_num}%" if is_pct else raw_num
            tokens.append((raw_full, val, is_pct))
    return tokens


def _collect_grounded_numbers(obj: Any, out: set[float]) -> None:
    """Recursively collect every numeric value appearing in tool results."""
    if obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        if math.isfinite(val):
            out.add(val)
            if val < 0:
                out.add(abs(val))
        return
    if isinstance(obj, str):
        for _, val, is_pct in _extract_tokens(obj):
            out.add(val)
            if val < 0:
                out.add(abs(val))
            if is_pct:
                out.add(val / 100.0)
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_grounded_numbers(v, out)
        return
    if isinstance(obj, (list, tuple, set)):
        for item in obj:
            _collect_grounded_numbers(item, out)
        return
    # Support Pydantic models or dataclasses if passed
    if hasattr(obj, "model_dump"):
        _collect_grounded_numbers(obj.model_dump(), out)
    elif hasattr(obj, "__dict__"):
        _collect_grounded_numbers(vars(obj), out)


def _matches_grounded(val: float, is_pct: bool, grounded: set[float]) -> bool:
    """Check whether val matches any grounded number (supporting float rounding & % scaling)."""
    candidates = [val]
    if is_pct:
        candidates.append(val / 100.0)

    for cand in candidates:
        for g in grounded:
            if math.isclose(cand, g, rel_tol=0.0, abs_tol=1e-9):
                return True
            # Allow standard decimal rounding (0..4 decimals) only when g is fractional
            if not math.isclose(g, round(g), rel_tol=0.0, abs_tol=1e-9):
                for decimals in (0, 1, 2, 3, 4):
                    if math.isclose(cand, round(g, decimals), rel_tol=0.0, abs_tol=1e-9):
                        return True
    return False


def verify_grounding(answer_text: str, tool_results: Any) -> tuple[bool, list[str]]:
    """Verify every numeric token in answer_text appears in tool_results.

    Returns (is_grounded, ungrounded_tokens).
    """
    tokens = _extract_tokens(answer_text)
    if not tokens:
        return True, []

    grounded: set[float] = set()
    _collect_grounded_numbers(tool_results, grounded)

    ungrounded: list[str] = []
    for raw_tok, val, is_pct in tokens:
        if not _matches_grounded(val, is_pct, grounded):
            if raw_tok not in ungrounded:
                ungrounded.append(raw_tok)

    return len(ungrounded) == 0, ungrounded
