"""SQLite persistence for human-in-the-loop planner overrides and audit logs."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

import config

DEFAULT_DB_PATH = getattr(config, "SQLITE_DB_PATH", config.ROOT_DIR / "data" / "planner_state.db")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS planner_overrides (
    part_id TEXT PRIMARY KEY,
    action TEXT NOT NULL CHECK (action IN ('approve', 'reject', 'edit')),
    edited_qty INTEGER,
    reason TEXT NOT NULL,
    planner_name TEXT NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS override_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('approve', 'reject', 'edit')),
    edited_qty INTEGER,
    reason TEXT NOT NULL,
    planner_name TEXT NOT NULL,
    timestamp TEXT NOT NULL
);
"""


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    return Path(getattr(config, "SQLITE_DB_PATH", DEFAULT_DB_PATH))


def _open_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    resolved = _resolve_db_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str | None = None) -> Path:
    """Initialize SQLite tables for planner overrides and audit log."""
    resolved = _resolve_db_path(db_path)
    with closing(_open_connection(resolved)) as conn:
        conn.executescript(_SCHEMA_SQL)
        conn.commit()
    return resolved


def save_override(
    part_id: str,
    action: str,
    edited_qty: int | None = None,
    reason: str = "",
    planner_name: str = "Lead Planner",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist an override decision and append to the immutable audit log."""
    if action not in {"approve", "reject", "edit"}:
        raise ValueError(f"Unsupported override action: {action}")
    if action == "edit" and edited_qty is None:
        raise ValueError("edited_qty is required when action='edit'")
    if edited_qty is not None and edited_qty < 0:
        raise ValueError("edited_qty must be >= 0")

    init_db(db_path)
    ts = datetime.now(timezone.utc).isoformat()
    clean_reason = reason.strip() or f"Planner marked {action}"
    clean_planner = planner_name.strip() or "Lead Planner"

    with closing(_open_connection(db_path)) as conn:
        conn.execute(
            """
            INSERT INTO planner_overrides (part_id, action, edited_qty, reason, planner_name, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(part_id) DO UPDATE SET
                action = excluded.action,
                edited_qty = excluded.edited_qty,
                reason = excluded.reason,
                planner_name = excluded.planner_name,
                timestamp = excluded.timestamp
            """,
            (part_id, action, edited_qty, clean_reason, clean_planner, ts),
        )
        conn.execute(
            """
            INSERT INTO override_audit_log (part_id, action, edited_qty, reason, planner_name, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (part_id, action, edited_qty, clean_reason, clean_planner, ts),
        )
        conn.commit()

    return {
        "part_id": part_id,
        "action": action,
        "edited_qty": edited_qty,
        "reason": clean_reason,
        "planner_name": clean_planner,
        "timestamp": ts,
    }


def get_overrides_map(db_path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Return active overrides keyed by part_id."""
    init_db(db_path)
    with closing(_open_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT part_id, action, edited_qty, reason, planner_name, timestamp FROM planner_overrides"
        ).fetchall()
    return {row["part_id"]: dict(row) for row in rows}


def get_audit_log(limit: int = 50, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return recent override audit entries newest-first."""
    init_db(db_path)
    with closing(_open_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT id, part_id, action, edited_qty, reason, planner_name, timestamp
            FROM override_audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_override_metrics(
    total_actionable: int = 0, db_path: Path | str | None = None
) -> dict[str, Any]:
    """Compute planner decision counts and override rate metrics."""
    init_db(db_path)
    with closing(_open_connection(db_path)) as conn:
        rows = conn.execute("SELECT action FROM planner_overrides").fetchall()
        audit_count_row = conn.execute("SELECT COUNT(*) AS cnt FROM override_audit_log").fetchone()

    approved = sum(1 for r in rows if r["action"] == "approve")
    rejected = sum(1 for r in rows if r["action"] == "reject")
    edited = sum(1 for r in rows if r["action"] == "edit")
    total_decisions = len(rows)
    override_rate = round((rejected + edited) / total_decisions, 4) if total_decisions > 0 else 0.0
    coverage_rate = (
        round(total_decisions / total_actionable, 4) if total_actionable > 0 else 0.0
    )

    return {
        "total_actionable": int(total_actionable),
        "total_decisions": total_decisions,
        "approved_count": approved,
        "rejected_count": rejected,
        "edited_count": edited,
        "override_rate": override_rate,
        "coverage_rate": coverage_rate,
        "audit_log_count": int(audit_count_row["cnt"]) if audit_count_row else 0,
    }


def clear_overrides(db_path: Path | str | None = None) -> None:
    """Clear active overrides and audit log (primarily for isolated testing)."""
    init_db(db_path)
    with closing(_open_connection(db_path)) as conn:
        conn.execute("DELETE FROM planner_overrides")
        conn.execute("DELETE FROM override_audit_log")
        conn.commit()
