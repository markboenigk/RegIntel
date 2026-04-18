"""
Local test runner for the product normalization logic.

Reads bronze/products JSON files from disk and runs resolve_product() directly —
no S3, no DynamoDB, no Lambda invocation.

Setup:
    # Download bronze JSON files from S3 first:
    aws s3 sync s3://regintel-platform/bronze/products/ /tmp/regintel_bronze_products/ --region us-east-1

    # Install dependencies:
    pip install requests

Usage:
    cd src/fda_wl_product_normalization
    python run_local.py --bronze-dir /tmp/regintel_bronze_products

    # Single letter:
    python run_local.py --bronze-dir /tmp/regintel_bronze_products --letter agebox-inc-718252-12192025

    # Show full normalized JSON:
    python run_local.py --bronze-dir /tmp/regintel_bronze_products --verbose

Environment:
    OPENFDA_API_KEY  — optional; increases rate limit from 40/min to 240/min
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from openfda_client import resolve_product

# ---------------------------------------------------------------------------
# Known company names for test letters — used for Tier 2 matching.
# If a letter_id is not listed, company_name falls back to an empty string
# (Tier 2 is skipped, Tier 3 used instead).
# ---------------------------------------------------------------------------
COMPANY_NAMES = {
    "agebox-inc-718252-12192025":                                    "AgeBox Inc",
    "kath-khemicals-llc-711699-09222025":                            "Kath Khemicals LLC",
    "catalent-indiana-llc-718189-11202025":                          "Catalent Indiana LLC",
    "medinatura-new-mexico-inc-716025-12102025":                     "MediNatura",
    "fulijaya-manufacturing-sdn-bhd-719172-01142026":                "Fulijaya Manufacturing",
    "darmerica-llc-716152-12082025":                                 "DarMerica LLC",
    "unomedical-device-sa-de-cv-719428-01082026":                    "UnoMedical Device",
    "microvascular-tissue-inc-710860-12032025":                      "Microvascular Tissue Inc",
    "taizhou-kangping-medical-science-and-technology-co-ltd-711081-10092025": "Taizhou Kangping Medical",
    "qianjiang-kingphar-medical-material-co-ltd-716715-10032025":    "Qianjiang Kingphar Medical",
    "black-sheep-egg-company-llc-718802-02122026":                   "Black Sheep Egg Company",
    "zip-foods-importers-inc-713379-01162026":                       "Zip Foods Importers",
    "carolina-seafood-inc-710510-08212025":                          "Carolina Seafood Inc",
    "guangdong-renhe-guozhuang-biotechnology-co-ltd-719045-12162025": "Guangdong Renhe Guozhuang Biotechnology",
    "aspen-aesthetics-dba-fifty-410-721481-02202026":                "Aspen Aesthetics",
    "24hrdoc-inc-dba-24hrdoc-717984-02202026":                       "24HRdoc Inc",
    "you-suck-vapes-716275-11132025":                                "You Suck Vapes",
    "vape-shop-719435-12042025":                                     "Vape Shop",
    "bertrand-p-cole-do-723495-02022026":                            "Bertrand P Cole DO",
    "albertsons-companies-incorporated-720465-12122025":             "Albertsons Companies",
}

# Product types that will always be unresolved (by design — openFDA has no coverage)
UNRESOLVABLE_TYPES = {"cosmetic", "food", "other"}


def run_letter(letter_path, api_key, verbose=False):
    letter_id = Path(letter_path).stem
    company_name = COMPANY_NAMES.get(letter_id, "")

    print(f"\n{'─' * 70}")
    print(f"LETTER: {letter_id}")
    if company_name:
        print(f"  Company: {company_name}")

    try:
        data = json.loads(Path(letter_path).read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ERROR reading file: {e}")
        return {"id": letter_id, "total": 0, "resolved": 0, "unresolved": 0, "error": True}

    products = data.get("products") or []

    if not products:
        print("  No products — skipping normalization (empty letter)")
        return {"id": letter_id, "total": 0, "resolved": 0, "unresolved": 0, "error": False}

    print(f"  {len(products)} product(s) to resolve")

    resolved = 0
    unresolved = 0
    tier_counts = {}
    has_resolvable = any(
        p.get("product_type", "other") not in UNRESOLVABLE_TYPES
        for p in products
    )

    for product in products:
        name = (product.get("product_name_raw") or "")[:60]
        ptype = product.get("product_type", "?")

        result = resolve_product(product, company_name, api_key=api_key or None)

        norm = result.get("normalized")
        if norm:
            resolved += 1
            tier = result.get("match_tier")
            conf = result.get("match_confidence", "?")
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
            generic = norm.get("generic_name") or norm.get("device_name") or ""
            labeler = norm.get("labeler_name") or norm.get("company_name") or ""
            ndc = norm.get("product_ndc") or ""
            detail_parts = [p for p in [generic, labeler, ndc] if p]
            detail = " | ".join(detail_parts) if detail_parts else "matched"
            print(f"  [T{tier}/{conf}] ({ptype}) {name}")
            print(f"           → {detail}")
            if verbose:
                print(f"           FULL: {json.dumps(norm, indent=10)}")
        else:
            unresolved += 1
            reason = result.get("unresolved_reason", "unknown")
            expected_miss = ptype in UNRESOLVABLE_TYPES
            marker = "(expected)" if expected_miss else "[WARN]"
            print(f"  [unresolved {marker}] ({ptype}) {name}")
            print(f"           reason: {reason}")

    tier_summary = ", ".join(f"T{t}×{n}" for t, n in sorted(tier_counts.items()) if t is not None)
    print(f"  Summary: {resolved}/{len(products)} resolved" + (f" [{tier_summary}]" if tier_summary else ""))

    return {
        "id": letter_id,
        "total": len(products),
        "resolved": resolved,
        "unresolved": unresolved,
        "tier_counts": tier_counts,
        "has_resolvable_products": has_resolvable,
        "error": False,
    }


def main():
    parser = argparse.ArgumentParser(description="Run product normalization locally against bronze JSON files")
    parser.add_argument("--bronze-dir", default="/tmp/regintel_bronze_products",
                        help="Directory containing bronze .json files (default: /tmp/regintel_bronze_products)")
    parser.add_argument("--letter", help="Run a single letter by filename stem (no .json extension)")
    parser.add_argument("--verbose", action="store_true", help="Show full normalized JSON for each matched product")
    args = parser.parse_args()

    api_key = os.getenv("OPENFDA_API_KEY")
    if api_key:
        print(f"Using openFDA API key (higher rate limit)")
    else:
        print("No OPENFDA_API_KEY set — rate limited to ~40 req/min")

    bronze_dir = Path(args.bronze_dir)
    if not bronze_dir.exists():
        print(f"ERROR: bronze directory not found: {bronze_dir}")
        print("  Download files first:")
        print("  aws s3 sync s3://regintel-platform/bronze/products/ /tmp/regintel_bronze_products/ --region us-east-1")
        sys.exit(1)

    if args.letter:
        letter_files = list(bronze_dir.glob(f"{args.letter}.json"))
    else:
        letter_files = sorted(bronze_dir.glob("*.json"))

    if not letter_files:
        print(f"No JSON files found in {bronze_dir}")
        sys.exit(1)

    print(f"\nRunning normalization on {len(letter_files)} letter(s)...")

    results = []
    for lf in letter_files:
        r = run_letter(lf, api_key, verbose=args.verbose)
        results.append(r)

    # Summary table
    print(f"\n{'═' * 70}")
    print("SUMMARY")
    print(f"{'═' * 70}")

    total_products = sum(r["total"] for r in results)
    total_resolved = sum(r["resolved"] for r in results)
    total_unresolved = sum(r["unresolved"] for r in results)
    errors = sum(1 for r in results if r.get("error"))

    print(f"  Letters: {len(results)} | Errors: {errors}")
    print(f"  Products: {total_products} total | {total_resolved} resolved | {total_unresolved} unresolved")
    if total_products:
        pct = int(100 * total_resolved / total_products)
        print(f"  Resolution rate: {pct}%")
    print()

    for r in results:
        if r.get("error"):
            icon = "✗"
            detail = "FILE ERROR"
        elif r["total"] == 0:
            icon = "–"
            detail = "0 products"
        elif r["resolved"] == r["total"]:
            icon = "✓"
            detail = f"{r['resolved']}/{r['total']} resolved"
        elif r["resolved"] > 0:
            icon = "~"
            detail = f"{r['resolved']}/{r['total']} resolved"
        elif not r.get("has_resolvable_products"):
            icon = "–"
            detail = f"0/{r['total']} (all unsupported types)"
        else:
            # 0 resolved AND has drug/device products — possible client bug or genuinely unresolvable
            icon = "!"
            detail = f"0/{r['total']} resolved"

        tier_str = ""
        if r.get("tier_counts"):
            tier_str = " [" + ", ".join(f"T{t}×{n}" for t, n in sorted(r["tier_counts"].items()) if t is not None) + "]"

        print(f"  [{icon}] {r['id'][:55]:<55} {detail}{tier_str}")

    # Exit 1 if any letter has drug/device products but 0% resolution (possible client bug).
    # Letters where ALL products are food/other/cosmetic are expected misses — don't flag them.
    problem_letters = [
        r for r in results
        if not r.get("error") and r["total"] > 0 and r["resolved"] == 0
        and r.get("has_resolvable_products", False)
    ]
    if problem_letters:
        print(f"\n[!] {len(problem_letters)} letter(s) with resolvable products but 0 matched — check client logic")
        sys.exit(1)


if __name__ == "__main__":
    main()
