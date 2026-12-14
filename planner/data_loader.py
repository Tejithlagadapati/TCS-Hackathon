"""Data loading and part-name entity resolution for the Maintenance Planner."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@dataclass
class PlannerData:
    """Container for all structured tables and OEM manual documents."""

    assets: pd.DataFrame
    spare_parts: pd.DataFrame
    part_aliases: pd.DataFrame
    asset_part_bom: pd.DataFrame
    vendors: pd.DataFrame
    inventory_stock: pd.DataFrame
    open_purchase_orders: pd.DataFrame
    work_orders: pd.DataFrame
    production_schedule: pd.DataFrame
    telemetry_daily: pd.DataFrame
    oem_manuals: list[dict]


def load_planner_data(data_dir: Path | str = DEFAULT_DATA_DIR) -> PlannerData:
    """Load all generated planner tables and OEM manual chunks from data_dir."""
    d = Path(data_dir)
    wo = pd.read_csv(d / "work_orders.csv")
    wo["datetime"] = pd.to_datetime(wo["datetime"])
    wo["preceding_error_id"] = wo["preceding_error_id"].fillna("")

    telem = pd.read_csv(d / "telemetry_daily_features.csv")
    telem["date"] = pd.to_datetime(telem["date"])

    sched = pd.read_csv(d / "production_schedule.csv")
    sched["week_start"] = pd.to_datetime(sched["week_start"])

    manuals = json.loads((d / "oem_manuals.json").read_text(encoding="utf-8"))

    return PlannerData(
        assets=pd.read_csv(d / "assets.csv"),
        spare_parts=pd.read_csv(d / "spare_parts.csv"),
        part_aliases=pd.read_csv(d / "part_aliases.csv"),
        asset_part_bom=pd.read_csv(d / "asset_part_bom.csv"),
        vendors=pd.read_csv(d / "vendors.csv"),
        inventory_stock=pd.read_csv(d / "inventory_stock.csv"),
        open_purchase_orders=pd.read_csv(d / "open_purchase_orders.csv"),
        work_orders=wo,
        production_schedule=sched,
        telemetry_daily=telem,
        oem_manuals=manuals,
    )


class PartEntityResolver:
    """Deduplicates messy spare-part names using exact match + char n-gram TF-IDF similarity."""

    def __init__(self, part_aliases: pd.DataFrame) -> None:
        self.aliases = part_aliases.copy()
        self.aliases["norm"] = self.aliases["raw_part_name"].str.strip().str.lower()
        self._exact = dict(
            zip(
                self.aliases["norm"],
                zip(self.aliases["canonical_part_id"], self.aliases["canonical_name"]),
            )
        )
        self._vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
        self._matrix = self._vectorizer.fit_transform(self.aliases["norm"])

    def resolve(self, raw_name: str, min_similarity: float = 0.35) -> dict:
        """Resolve a messy or partial part name to its canonical part_id and confidence."""
        norm = (raw_name or "").strip().lower()
        if not norm:
            return {"raw_name": raw_name, "canonical_part_id": None, "canonical_name": None, "confidence": 0.0, "method": "empty"}

        if norm in self._exact:
            pid, cname = self._exact[norm]
            return {"raw_name": raw_name, "canonical_part_id": pid, "canonical_name": cname, "confidence": 1.0, "method": "exact"}

        vec = self._vectorizer.transform([norm])
        sims = cosine_similarity(vec, self._matrix)[0]
        best_idx = int(np.argmax(sims))
        best_score = float(sims[best_idx])
        if best_score < min_similarity:
            return {"raw_name": raw_name, "canonical_part_id": None, "canonical_name": None, "confidence": round(best_score, 3), "method": "unmatched"}

        row = self.aliases.iloc[best_idx]
        return {
            "raw_name": raw_name,
            "canonical_part_id": str(row["canonical_part_id"]),
            "canonical_name": str(row["canonical_name"]),
            "confidence": round(best_score, 3),
            "method": "tfidf_similarity",
        }
