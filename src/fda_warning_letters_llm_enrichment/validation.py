"""
Validation helpers for LLM extraction outputs.

These checks are intentionally lightweight and deterministic:
- Verify key extracted values appear in source text
- Filter out citations that are not supported by source text
- Attach per-field flags for downstream confidence handling
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional


DATE_INPUT_FORMATS = [
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
]


def _safe_str(value: Any) -> str:
    return "" if value is None else str(value)


def _contains_insensitive(haystack: str, needle: str) -> bool:
    return needle.lower() in haystack.lower()


def _parse_date(date_str: Any) -> Optional[datetime]:
    value = _safe_str(date_str).strip()
    if not value:
        return None

    for fmt in DATE_INPUT_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _candidate_date_strings(date_str: Any) -> List[str]:
    parsed = _parse_date(date_str)
    if parsed is None:
        # Fall back to the raw extracted value.
        raw = _safe_str(date_str).strip()
        return [raw] if raw else []

    return [
        parsed.strftime("%Y-%m-%d"),
        parsed.strftime("%m/%d/%Y"),
        parsed.strftime("%m/%d/%y"),
        parsed.strftime("%B %-d, %Y"),
        parsed.strftime("%b %-d, %Y"),
        parsed.strftime("%B %d, %Y"),
        parsed.strftime("%b %d, %Y"),
    ]


def _extract_city_state(address: str) -> List[str]:
    # Typical pattern: "Street, City, ST 12345"
    parts = [p.strip() for p in address.split(",") if p.strip()]
    tokens: List[str] = []
    if len(parts) >= 2:
        tokens.append(parts[-2])  # city
        state_match = re.search(r"\b([A-Z]{2})\b", parts[-1])
        if state_match:
            tokens.append(state_match.group(1))
    return tokens


def _extract_cfr_token(value: Any) -> Optional[str]:
    text = _safe_str(value)
    if not text:
        return None
    # Examples: 211.192, 58.31(f), 211
    match = re.search(r"\b\d{1,3}(?:\.\d+)?(?:\([a-zA-Z0-9]+\))*\b", text)
    return match.group(0) if match else None


def _extract_section_token(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        section = _safe_str(value.get("section")).strip()
        return section or None

    text = _safe_str(value)
    if not text:
        return None

    # Handle forms like "Sec. 301(a)" or "section 505"
    sec_match = re.search(r"(?:sec\.?|section)\s*([0-9]{1,4}(?:\([a-zA-Z0-9]+\))*)", text, flags=re.IGNORECASE)
    if sec_match:
        return sec_match.group(1)

    plain_match = re.search(r"\b[0-9]{1,4}(?:\([a-zA-Z0-9]+\))*\b", text)
    return plain_match.group(0) if plain_match else None


def _extract_usc_token(value: Any) -> Optional[str]:
    text = _safe_str(value)
    if not text:
        return None

    # Capture title/section from forms like "21 U.S.C. 321"
    usc_match = re.search(r"\b(\d+\s*U\.?S\.?C\.?\s*[0-9A-Za-z().-]+)\b", text, flags=re.IGNORECASE)
    if usc_match:
        return usc_match.group(1)

    # Fallback to section-like token
    sec_match = re.search(r"\b[0-9]{2,4}(?:\([a-zA-Z0-9]+\))?\b", text)
    return sec_match.group(0) if sec_match else None


def _field_status(ok: bool, detail: str) -> Dict[str, Any]:
    return {"verified": bool(ok), "detail": detail}


def validate_core_facts(extracted: Dict[str, Any], raw_text: str) -> Dict[str, Any]:
    """Validate core facts against raw text and return flags."""
    validated = dict(extracted or {})
    checks: Dict[str, Dict[str, Any]] = {}
    flags: List[str] = []

    intro_text = _safe_str(raw_text)[:500]
    full_text = _safe_str(raw_text)

    company_name = _safe_str(validated.get("company_name")).strip()
    if company_name:
        company_ok = _contains_insensitive(intro_text, company_name)
        if not company_ok and len(company_name.split()) > 1:
            # Try first significant token pair as fallback.
            pair = " ".join(company_name.split()[:2])
            company_ok = _contains_insensitive(intro_text, pair)
        checks["company_name"] = _field_status(company_ok, "company name appears in letter header region")
        if not company_ok:
            flags.append("company_name_not_found_near_header")

    for date_field in ("letter_date", "inspection_start_date", "inspection_end_date"):
        raw_value = validated.get(date_field)
        if raw_value:
            candidates = _candidate_date_strings(raw_value)
            date_ok = any(c and _contains_insensitive(full_text, c) for c in candidates)
            checks[date_field] = _field_status(date_ok, "date appears in source text")
            if not date_ok:
                flags.append(f"{date_field}_not_found_in_text")

    facility_address = _safe_str(validated.get("facility_address")).strip()
    if facility_address:
        address_tokens = _extract_city_state(facility_address)
        address_ok = bool(address_tokens) and all(_contains_insensitive(full_text, token) for token in address_tokens)
        checks["facility_address"] = _field_status(address_ok, "city/state tokens appear in source text")
        if not address_ok:
            flags.append("facility_address_city_state_not_found")

    confidence = "high" if not flags else "low"
    return {
        "validated_data": validated,
        "validation_flags": {
            "overall_confidence": confidence,
            "flags": flags,
            "field_checks": checks,
        },
    }


def validate_citations(extracted: Dict[str, Any], raw_text: str) -> Dict[str, Any]:
    """Validate citations against raw text; removes unsupported citations."""
    validated = dict(extracted or {})
    checks: Dict[str, Dict[str, Any]] = {}
    flags: List[str] = []
    source = _safe_str(raw_text).lower()

    cfr_in = validated.get("cfr_citations", []) or []
    cfr_out: List[str] = []
    dropped_cfr = 0
    for citation in cfr_in:
        token = _extract_cfr_token(citation)
        if token and token.lower() in source:
            cfr_out.append(citation)
        else:
            dropped_cfr += 1
    validated["cfr_citations"] = cfr_out
    if dropped_cfr:
        flags.append(f"cfr_citations_removed:{dropped_cfr}")
    checks["cfr_citations"] = _field_status(dropped_cfr == 0, "each CFR token appears in source text")

    fdc_in = validated.get("fdc_act_citations", []) or []
    fdc_out: List[Any] = []
    dropped_fdc = 0
    for citation in fdc_in:
        token = _extract_section_token(citation)
        if token and token.lower() in source:
            fdc_out.append(citation)
        else:
            dropped_fdc += 1
    validated["fdc_act_citations"] = fdc_out
    if dropped_fdc:
        flags.append(f"fdc_act_citations_removed:{dropped_fdc}")
    checks["fdc_act_citations"] = _field_status(dropped_fdc == 0, "each FD&C section token appears in source text")

    usc_in = validated.get("usc_citations", []) or []
    usc_out: List[str] = []
    dropped_usc = 0
    for citation in usc_in:
        token = _extract_usc_token(citation)
        if token and token.lower() in source:
            usc_out.append(citation)
        else:
            dropped_usc += 1
    validated["usc_citations"] = usc_out
    if dropped_usc:
        flags.append(f"usc_citations_removed:{dropped_usc}")
    checks["usc_citations"] = _field_status(dropped_usc == 0, "each USC token appears in source text")

    confidence = "high" if not flags else "medium"
    return {
        "validated_data": validated,
        "validation_flags": {
            "overall_confidence": confidence,
            "flags": flags,
            "field_checks": checks,
        },
    }


def validate_violations(extracted: Dict[str, Any], raw_text: str) -> Dict[str, Any]:
    """Validate violations list by checking a key phrase or citation appears in source text."""
    validated = dict(extracted or {})
    checks: Dict[str, Dict[str, Any]] = {}
    flags: List[str] = []
    source = _safe_str(raw_text).lower()

    violations = validated.get("violations", []) or []
    unverified_indexes: List[int] = []

    for idx, violation in enumerate(violations):
        text = _safe_str(violation)
        # Prefer regulation-like tokens; fallback to longest phrase chunk.
        reg_tokens = re.findall(r"\b\d{1,3}(?:\.\d+)?(?:\([a-zA-Z0-9]+\))*\b", text)
        keyword_hit = any(token.lower() in source for token in reg_tokens)
        if not keyword_hit:
            words = [w for w in re.findall(r"[A-Za-z]{5,}", text.lower()) if w not in {"which", "their", "there", "under", "shall"}]
            keyword_hit = any(w in source for w in words[:5])
        if not keyword_hit:
            unverified_indexes.append(idx)

    is_verified = len(unverified_indexes) == 0
    checks["violations"] = _field_status(is_verified, "at least one key violation token found in source text")
    if not is_verified:
        flags.append(f"unverified_violations_indexes:{unverified_indexes}")

    confidence = "high" if not flags else "low"
    return {
        "validated_data": validated,
        "validation_flags": {
            "overall_confidence": confidence,
            "flags": flags,
            "field_checks": checks,
        },
    }
