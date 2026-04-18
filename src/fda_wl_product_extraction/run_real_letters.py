"""
Real-letter test runner for the product extraction LLM logic.

Downloads cleaned warning letter text from disk (pre-downloaded) and runs
call_llm() directly — no S3, no DynamoDB, no Lambda invocation.

Usage:
    cd src/fda_wl_product_extraction
    OPENAI_API_KEY=sk-... python run_real_letters.py --letters-dir /tmp/regintel_test_letters

    # Show full JSON for each letter:
    python run_real_letters.py --letters-dir /tmp/regintel_test_letters --verbose

    # Run a single letter by filename stem:
    python run_real_letters.py --letters-dir /tmp/regintel_test_letters --letter catalent-indiana-llc-718189-11202025
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from lambda_function import call_llm, EMBEDDED_PROMPT
from openai import OpenAI

# ---------------------------------------------------------------------------
# Expected product type hints — used to flag surprising results
# ---------------------------------------------------------------------------
EXPECTED_TYPES = {
    # pharma / biologics
    "catalent-indiana-llc-718189-11202025":                          {"drug"},
    "medinatura-new-mexico-inc-716025-12102025":                     {"drug"},
    "fulijaya-manufacturing-sdn-bhd-719172-01142026":                {"drug", "device"},
    "qianjiang-kingphar-medical-material-co-ltd-716715-10032025":    {"device"},
    "darmerica-llc-716152-12082025":                                 {"drug"},
    # medical devices
    "unomedical-device-sa-de-cv-719428-01082026":                    {"device"},
    "microvascular-tissue-inc-710860-12032025":                      {"biologic"},  # mVASC is a human tissue-derived biological product (unlicensed BLA)
    "taizhou-kangping-medical-science-and-technology-co-ltd-711081-10092025": {"device"},
    # food / dietary supplements
    "black-sheep-egg-company-llc-718802-02122026":                   {"food"},
    "zip-foods-importers-inc-713379-01162026":                       {"food"},
    "carolina-seafood-inc-710510-08212025":                          {"food"},
    "agebox-inc-718252-12192025":                                    {"drug"},  # FDA treats ibutamoren-containing products as unapproved new drugs
    "kath-khemicals-llc-711699-09222025":                            {"drug", "dietary_supplement"},
    # cosmetic / compounded / website enforcement
    "guangdong-renhe-guozhuang-biotechnology-co-ltd-719045-12162025": {"cosmetic"},
    "aspen-aesthetics-dba-fifty-410-721481-02202026":                {"drug"},
    "24hrdoc-inc-dba-24hrdoc-717984-02202026":                       {"drug"},
    # vape / tobacco
    "you-suck-vapes-716275-11132025":                                {"other"},
    "vape-shop-719435-12042025":                                     {"other"},
    # clinical / misc (may return empty or redacted)
    "bertrand-p-cole-do-723495-02022026":                            set(),   # (b)(4) redacted
    "albertsons-companies-incorporated-720465-12122025":             {"food"},
}

PRODUCT_TYPE_VALID = {"drug", "device", "biologic", "dietary_supplement", "cosmetic", "food", "other"}


def check_product(p, issues):
    """Validate a single extracted product dict; append issue strings to `issues`."""
    if not isinstance(p, dict):
        issues.append("product is not a dict")
        return

    raw = p.get("product_name_raw")
    if not raw or not str(raw).strip():
        issues.append("missing product_name_raw")

    ptype = p.get("product_type")
    if ptype not in PRODUCT_TYPE_VALID:
        issues.append(f"invalid product_type: {ptype!r}")


def run_letter(openai_client, prompt_template, letter_path, verbose=False):
    letter_id = Path(letter_path).stem
    expected = EXPECTED_TYPES.get(letter_id)

    print(f"\n{'─' * 70}")
    print(f"LETTER: {letter_id}")
    if expected is not None:
        hint = ", ".join(sorted(expected)) if expected else "(expect empty)"
        print(f"  Expected type(s): {hint}")

    text = Path(letter_path).read_text(encoding="utf-8")
    products = call_llm(openai_client, prompt_template, text, letter_id)

    if products is None:
        print("  RESULT: ERROR — call_llm() returned None")
        return {"id": letter_id, "status": "error", "products": []}

    issues = []
    for p in products:
        check_product(p, issues)

    # Check expected types if we have hints
    if expected is not None and expected:
        extracted_types = {p.get("product_type") for p in products if isinstance(p, dict)}
        overlap = expected & extracted_types
        if not overlap and products:
            issues.append(f"no expected type found; got {sorted(extracted_types)}")

    status = "WARN" if issues else "OK"

    # Summary line
    type_counts = {}
    for p in products:
        t = p.get("product_type", "unknown") if isinstance(p, dict) else "invalid"
        type_counts[t] = type_counts.get(t, 0) + 1
    type_summary = ", ".join(f"{t}×{n}" for t, n in sorted(type_counts.items())) or "none"

    print(f"  [{status}] {len(products)} product(s) extracted — {type_summary}")

    for issue in issues:
        print(f"  [WARN] {issue}")

    if verbose or issues:
        for i, p in enumerate(products, 1):
            name = p.get("product_name_raw", "?")[:60]
            ptype = p.get("product_type", "?")
            generic = p.get("generic_name") or ""
            brand = p.get("brand_name") or ""
            form = p.get("dosage_form") or ""
            strength = p.get("strength") or ""
            ndc = p.get("ndc_code") or ""
            detail = " | ".join(filter(None, [generic, brand, form, strength, ndc]))
            print(f"    [{i}] ({ptype}) {name}" + (f" → {detail}" if detail else ""))

    return {"id": letter_id, "status": status, "products": products, "issues": issues}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--letters-dir", default="/tmp/regintel_test_letters",
                        help="Directory containing .txt letter files")
    parser.add_argument("--letter", help="Run a single letter by filename stem")
    parser.add_argument("--verbose", action="store_true", help="Show all extracted products")
    parser.add_argument("--prompt", default="prompts/product_extraction_v1.txt")
    args = parser.parse_args()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: OPENAI_API_KEY not set")
        sys.exit(1)

    # Load prompt
    prompt_path = Path(args.prompt)
    if prompt_path.exists():
        prompt_template = prompt_path.read_text()
        print(f"Loaded prompt from {prompt_path}")
    else:
        prompt_template = EMBEDDED_PROMPT
        print("Using embedded prompt fallback")

    openai_client = OpenAI(api_key=api_key)

    letters_dir = Path(args.letters_dir)
    if args.letter:
        letter_files = list(letters_dir.glob(f"{args.letter}.txt"))
    else:
        letter_files = sorted(letters_dir.glob("*.txt"))

    if not letter_files:
        print(f"No letter files found in {letters_dir}")
        sys.exit(1)

    print(f"\nRunning extraction on {len(letter_files)} letter(s)...")

    results = []
    for lf in letter_files:
        r = run_letter(openai_client, prompt_template, lf, verbose=args.verbose)
        results.append(r)

    # Summary
    print(f"\n{'═' * 70}")
    print("SUMMARY")
    print(f"{'═' * 70}")
    ok = sum(1 for r in results if r["status"] == "ok" or r["status"] == "OK")
    warn = sum(1 for r in results if r["status"] == "WARN")
    err = sum(1 for r in results if r["status"] == "error")
    total_products = sum(len(r["products"]) for r in results)

    print(f"  Letters: {len(results)} total | {ok} OK | {warn} WARN | {err} ERROR")
    print(f"  Total products extracted: {total_products}")
    print()

    for r in results:
        icon = {"OK": "✓", "WARN": "!", "error": "✗"}.get(r["status"], "?")
        n = len(r["products"])
        warn_str = " ← " + "; ".join(r.get("issues", [])) if r.get("issues") else ""
        print(f"  [{icon}] {r['id'][:55]:<55} {n:>2} product(s){warn_str}")

    if warn + err > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
