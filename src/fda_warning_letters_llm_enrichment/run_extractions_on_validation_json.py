#!/usr/bin/env python3
"""
Run core_facts, violations, and regulatory_intel extractions on a validation_package JSON.
Uses full_text from the JSON; no DynamoDB/S3 needed. For testing prompt/schema changes.
Usage:
  From repo root (with .venv and .env):
    .venv/bin/python src/fda_warning_letters_llm_enrichment/run_extractions_on_validation_json.py
    .venv/bin/python src/fda_warning_letters_llm_enrichment/run_extractions_on_validation_json.py validation_package/agebox-inc-718252-12192025.json
"""
import json
import os
import sys
from pathlib import Path

# Ensure we can import from this package
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Load .env from repo root if present
repo_root = Path(__file__).resolve().parents[2]
env_path = repo_root / ".env"
if env_path.exists():
    from dotenv import load_dotenv
    load_dotenv(env_path)

from lambda_function import (
    extract_core_facts,
    extract_violations,
    extract_regulatory_intel,
    _deduplicate_violations,
)


def main() -> None:
    if len(sys.argv) > 1:
        json_path = Path(sys.argv[1])
    else:
        json_path = repo_root / "validation_package" / "agebox-inc-718252-12192025.json"

    if not json_path.exists():
        print(f"File not found: {json_path}")
        sys.exit(1)

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    full_text = data.get("full_text")
    wl_id = data.get("warning_letter_url_id", json_path.stem)
    if not full_text:
        print("No 'full_text' in JSON. Run build_validation_package.py --fetch-text to populate.")
        sys.exit(1)

    print(f"Testing extractions for: {wl_id}")
    print("=" * 60)

    # 1) Core facts (company name 4-step lookup, etc.)
    print("\n--- Core facts ---")
    try:
        core = extract_core_facts(full_text)
        if core:
            print(json.dumps(core, indent=2))
        else:
            print("(extraction returned None)")
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

    # 2) Violations (structured array, severity, overall_case_severity, testing_scope_failures, dedup)
    print("\n--- Violations ---")
    try:
        viol = extract_violations(full_text)
        if viol:
            raw_list = viol.get("violations") or []
            deduped = _deduplicate_violations(raw_list)
            out = {**viol, "violations": deduped}
            print(json.dumps(out, indent=2))
        else:
            print("(extraction returned None)")
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

    # 3) Regulatory intel (is_repeat_violation, is_repeat_483_observation, management_failure_indicators, fda_response_tone)
    print("\n--- Regulatory intelligence ---")
    try:
        intel = extract_regulatory_intel(full_text)
        if intel:
            print(json.dumps(intel, indent=2))
        else:
            print("(extraction returned None)")
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

    print("\n" + "=" * 60)
    print("Done.")


if __name__ == "__main__":
    main()
