"""Part alias resolution using exact matching and TF-IDF char n-gram cosine similarity."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def _build_reference_corpus(
    part_aliases_df: pd.DataFrame,
    parts_df: pd.DataFrame | None = None,
) -> tuple[dict[str, tuple[str, str]], dict[str, str], list[str], list[str]]:
    """Build exact lookup tables and reference strings for TF-IDF similarity."""
    exact_alias: dict[str, tuple[str, str]] = {}
    part_names: dict[str, str] = {}
    corpus_texts: list[str] = []
    corpus_pids: list[str] = []

    if parts_df is not None and not parts_df.empty:
        for _, row in parts_df.sort_values("part_id").iterrows():
            pid = str(row["part_id"]).strip()
            pname = str(row["part_name"]).strip()
            part_names[pid] = pname
            exact_alias.setdefault(pname.lower(), (pid, "exact_part_name"))
            exact_alias.setdefault(pid.lower(), (pid, "exact_part_id"))
            corpus_texts.append(pname)
            corpus_pids.append(pid)

    if part_aliases_df is not None and not part_aliases_df.empty:
        for _, row in part_aliases_df.sort_values(["part_id", "raw_name"]).iterrows():
            raw = str(row["raw_name"]).strip()
            pid = str(row["part_id"]).strip()
            if not raw:
                continue
            exact_alias.setdefault(raw.lower(), (pid, "exact_alias"))
            corpus_texts.append(raw)
            corpus_pids.append(pid)

    return exact_alias, part_names, corpus_texts, corpus_pids


def match_part_name(
    query: str,
    part_aliases_df: pd.DataFrame,
    parts_df: pd.DataFrame | None = None,
    similarity_threshold: float = 0.55,
) -> dict[str, Any]:
    """Resolve a single raw part string to a canonical part_id."""
    exact_alias, part_names, corpus_texts, corpus_pids = _build_reference_corpus(
        part_aliases_df, parts_df
    )
    cleaned = str(query).strip()
    key = cleaned.lower()

    if key in exact_alias:
        pid, method = exact_alias[key]
        return {
            "raw_name": cleaned,
            "part_id": pid,
            "canonical_part_name": part_names.get(pid, pid),
            "method": method,
            "similarity": 1.0,
        }

    if not cleaned or not corpus_texts:
        return {
            "raw_name": cleaned,
            "part_id": None,
            "canonical_part_name": None,
            "method": "unresolved",
            "similarity": 0.0,
        }

    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), lowercase=True)
    ref_matrix = vectorizer.fit_transform(corpus_texts)
    q_vec = vectorizer.transform([cleaned])
    sims = cosine_similarity(q_vec, ref_matrix).ravel()

    best_idx = int(np.argmax(sims))
    best_sim = float(sims[best_idx])
    if best_sim >= similarity_threshold:
        pid = corpus_pids[best_idx]
        return {
            "raw_name": cleaned,
            "part_id": pid,
            "canonical_part_name": part_names.get(pid, pid),
            "method": "tfidf_cosine",
            "similarity": round(best_sim, 4),
        }

    return {
        "raw_name": cleaned,
        "part_id": None,
        "canonical_part_name": None,
        "method": "unresolved",
        "similarity": round(best_sim, 4),
    }


def resolve_part_aliases(
    records_df: pd.DataFrame,
    part_aliases_df: pd.DataFrame,
    parts_df: pd.DataFrame | None = None,
    name_col: str = "raw_name",
    similarity_threshold: float = 0.55,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Map messy/aliased part names in records_df to canonical part_ids."""
    out = records_df.copy(deep=True)
    if out.empty:
        out["part_id"] = pd.Series(dtype="object")
        out["canonical_part_name"] = pd.Series(dtype="object")
        out["alias_match_method"] = pd.Series(dtype="object")
        out["alias_similarity"] = pd.Series(dtype="float64")
        return out, []

    col = name_col
    if col not in out.columns:
        if "part_name" in out.columns:
            col = "part_name"
        elif "raw_name" in out.columns:
            col = "raw_name"
        else:
            raise KeyError(f"Column '{name_col}' not found in records_df")

    exact_alias, part_names, corpus_texts, corpus_pids = _build_reference_corpus(
        part_aliases_df, parts_df
    )

    vectorizer: TfidfVectorizer | None = None
    ref_matrix = None
    if corpus_texts:
        vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), lowercase=True)
        ref_matrix = vectorizer.fit_transform(corpus_texts)

    resolved_pids: list[str | None] = []
    resolved_names: list[str | None] = []
    methods: list[str] = []
    sims_out: list[float] = []
    report: list[dict[str, Any]] = []

    raw_values = out[col].fillna("").astype(str).tolist()
    unresolved_indices: list[int] = []
    unresolved_texts: list[str] = []

    for idx, raw_val in enumerate(raw_values):
        cleaned = raw_val.strip()
        key = cleaned.lower()
        if key in exact_alias:
            pid, method = exact_alias[key]
            resolved_pids.append(pid)
            resolved_names.append(part_names.get(pid, pid))
            methods.append(method)
            sims_out.append(1.0)
        else:
            resolved_pids.append(None)
            resolved_names.append(None)
            methods.append("unresolved")
            sims_out.append(0.0)
            if cleaned:
                unresolved_indices.append(idx)
                unresolved_texts.append(cleaned)

    if unresolved_indices and vectorizer is not None and ref_matrix is not None:
        q_matrix = vectorizer.transform(unresolved_texts)
        sim_matrix = cosine_similarity(q_matrix, ref_matrix)
        for row_i, orig_idx in enumerate(unresolved_indices):
            row_sims = sim_matrix[row_i]
            best_ref = int(np.argmax(row_sims))
            best_sim = float(row_sims[best_ref])
            sims_out[orig_idx] = round(best_sim, 4)
            if best_sim >= similarity_threshold:
                pid = corpus_pids[best_ref]
                resolved_pids[orig_idx] = pid
                resolved_names[orig_idx] = part_names.get(pid, pid)
                methods[orig_idx] = "tfidf_cosine"

    for raw_val, pid, cname, method, sim in zip(
        raw_values, resolved_pids, resolved_names, methods, sims_out
    ):
        report.append(
            {
                "raw_name": raw_val.strip(),
                "part_id": pid,
                "canonical_part_name": cname,
                "method": method,
                "similarity": sim,
            }
        )

    out["part_id"] = resolved_pids
    out["canonical_part_name"] = resolved_names
    out["alias_match_method"] = methods
    out["alias_similarity"] = sims_out
    return out, report
