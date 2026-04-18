"""
Entity resolution helpers for LLM-to-silver processing.

Primary strategy:
1) Use FEI number as authoritative grouping key when available.
2) For records without FEI, apply fuzzy matching against known canonical names.
"""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Dict, Optional

import pandas as pd


FUZZY_MATCH_THRESHOLD = 0.9


def _clean_name(name: Optional[str]) -> str:
    if name is None:
        return ""
    value = str(name).strip()
    if not value:
        return ""
    value = re.sub(r"[^\w\s]", " ", value.lower())
    value = re.sub(r"\b(incorporated|inc|corp|corporation|llc|ltd|co|company)\b", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _pick_most_common_name(series: pd.Series) -> Optional[str]:
    names = [str(x).strip() for x in series.dropna().tolist() if str(x).strip()]
    if not names:
        return None
    counts = Counter(names)
    return counts.most_common(1)[0][0]


def _best_fuzzy_match(target: str, canonical_map: Dict[str, str]) -> Optional[str]:
    if not target or not canonical_map:
        return None

    best_name = None
    best_score = 0.0
    for normalized, canonical in canonical_map.items():
        score = SequenceMatcher(None, target, normalized).ratio()
        if score > best_score:
            best_score = score
            best_name = canonical

    if best_score >= FUZZY_MATCH_THRESHOLD:
        return best_name
    return None


def resolve_company_names(core_facts_df: pd.DataFrame, regulatory_intel_df: pd.DataFrame) -> pd.DataFrame:
    """
    Resolve company-name variants and add canonical_company_name.

    - FEI-based canonicalization when FEI can be linked by warning_letter_url_id
    - Fuzzy fallback for records without FEI
    """
    if core_facts_df is None or core_facts_df.empty:
        return core_facts_df

    output_df = core_facts_df.copy()
    if "canonical_company_name" not in output_df.columns:
        output_df["canonical_company_name"] = None

    if "company_name" not in output_df.columns or "warning_letter_url_id" not in output_df.columns:
        return output_df

    # Build warning_letter_url_id -> FEI mapping from regulatory intelligence.
    fei_map_df = pd.DataFrame(columns=["warning_letter_url_id", "facility_fei_number"])
    if (
        regulatory_intel_df is not None
        and not regulatory_intel_df.empty
        and "warning_letter_url_id" in regulatory_intel_df.columns
        and "facility_fei_number" in regulatory_intel_df.columns
    ):
        fei_map_df = (
            regulatory_intel_df[["warning_letter_url_id", "facility_fei_number"]]
            .dropna(subset=["warning_letter_url_id"])
            .copy()
        )
        fei_map_df["warning_letter_url_id"] = fei_map_df["warning_letter_url_id"].astype(str)
        fei_map_df["facility_fei_number"] = fei_map_df["facility_fei_number"].astype(str).str.strip()
        fei_map_df = fei_map_df.drop_duplicates(subset=["warning_letter_url_id"], keep="last")

    output_df["warning_letter_url_id"] = output_df["warning_letter_url_id"].astype(str)
    output_df = output_df.merge(fei_map_df, on="warning_letter_url_id", how="left")

    # 1) FEI-anchored canonicalization.
    known_canonical_by_normalized: Dict[str, str] = {}
    has_fei = output_df["facility_fei_number"].notna() & (output_df["facility_fei_number"].astype(str).str.strip() != "")
    for fei, group in output_df[has_fei].groupby("facility_fei_number"):
        canonical = _pick_most_common_name(group["company_name"])
        if canonical:
            group_idx = group.index
            output_df.loc[group_idx, "canonical_company_name"] = canonical
            normalized = _clean_name(canonical)
            if normalized:
                known_canonical_by_normalized[normalized] = canonical

    # 2) Fuzzy fallback for non-FEI records.
    no_fei_idx = output_df[~has_fei].index
    for idx in no_fei_idx:
        raw_name = output_df.at[idx, "company_name"]
        if pd.isna(raw_name):
            continue

        company_name = str(raw_name).strip()
        if not company_name:
            continue

        normalized = _clean_name(company_name)
        if not normalized:
            output_df.at[idx, "canonical_company_name"] = company_name
            continue

        match = _best_fuzzy_match(normalized, known_canonical_by_normalized)
        if match:
            output_df.at[idx, "canonical_company_name"] = match
        else:
            output_df.at[idx, "canonical_company_name"] = company_name
            known_canonical_by_normalized[normalized] = company_name

    # Keep output schema lean; FEI came from join helper.
    if "facility_fei_number" in output_df.columns:
        output_df = output_df.drop(columns=["facility_fei_number"])

    return output_df
