"""
Local test runner for the product extraction LLM logic.

Runs the call_llm() function directly — no S3, no DynamoDB, no Lambda invocation.
Requires OPENAI_API_KEY to be set in your environment.

Usage:
    cd src/fda_wl_product_extraction
    OPENAI_API_KEY=sk-... python run_local.py

    # Run a single test by name:
    python run_local.py --test drug_single

    # Show raw JSON output for each test:
    python run_local.py --verbose
"""
import argparse
import json
import os
import sys
from pathlib import Path

# Make the Lambda module importable from this directory
sys.path.insert(0, str(Path(__file__).parent))
from lambda_function import call_llm, EMBEDDED_PROMPT
from openai import OpenAI

# ---------------------------------------------------------------------------
# Test case definitions
# ---------------------------------------------------------------------------

TEST_CASES = [
    {
        "name": "drug_single",
        "description": "Single drug with clear generic name, dosage form, and strength",
        "letter_text": """\
WARNING LETTER

Dear Mr. John Smith, Chief Executive Officer:

The U.S. Food and Drug Administration (FDA) inspected your drug manufacturing facility,
Aurobindo Pharma Limited, FEI 3003527834, at Plot Number 4, Maitri Vihar, Bhavani Nagar,
Hyderabad, India from January 10 to January 25, 2024.

This warning letter summarizes significant violations of current good manufacturing
practice (CGMP) regulations for finished pharmaceuticals.

Your firm manufactures Metformin Hydrochloride Tablets USP, 500 mg and 1000 mg.
The inspection revealed that your firm failed to establish laboratory controls
that include the establishment of scientifically sound and appropriate specifications
and test procedures for Metformin Hydrochloride Tablets USP, 500 mg.

Lot numbers 24A001 through 24A050 of Metformin Hydrochloride Tablets USP, 500 mg,
were found to fail dissolution testing per USP specifications.

Sincerely,
Francis Godwin
Director, Office of Manufacturing Quality
""",
        "assertions": [
            ("len(products) >= 1", "Should extract at least one product"),
            ("any(p.get('product_type') == 'drug' for p in products)", "Product type should be drug"),
            ("any('metformin' in (p.get('generic_name') or '').lower() for p in products)", "Should extract metformin as generic name"),
            ("any((p.get('dosage_form') or '').lower() in ('tablet', 'tablets') for p in products)", "Should extract tablet as dosage form"),
            ("any('500' in (p.get('strength') or '') for p in products)", "Should capture 500mg strength"),
        ]
    },
    {
        "name": "drug_multiple",
        "description": "Multiple drugs of different types and strengths in one letter",
        "letter_text": """\
WARNING LETTER

Dear Ms. Jane Doe, President:

FDA inspected your pharmaceutical manufacturing facility, Generic Pharma Inc., FEI 1234567,
located at 100 Industrial Drive, Hyderabad, India from March 5 to March 19, 2024.

Your firm manufactures the following drug products:
  - Amoxicillin Capsules USP (250 mg and 500 mg)
  - Amoxicillin and Clavulanate Potassium Tablets USP (875 mg/125 mg)
  - Lisinopril Tablets USP (5 mg, 10 mg, 20 mg, and 40 mg)

During the inspection, investigators found that your firm failed to conduct required
identity testing of Amoxicillin active pharmaceutical ingredient (API) prior to use
in manufacturing.

Out-of-specification results were observed for Lisinopril Tablets USP, 10 mg,
Lot 24B042, with dissolution failures at the 30-minute time point.

Sincerely,
Francis Godwin
""",
        "assertions": [
            ("len(products) >= 3", "Should extract at least 3 products"),
            ("any('amoxicillin' in (p.get('generic_name') or '').lower() for p in products)", "Should find amoxicillin"),
            ("any('lisinopril' in (p.get('generic_name') or '').lower() for p in products)", "Should find lisinopril"),
            ("all(p.get('product_type') == 'drug' for p in products)", "All should be type drug"),
        ]
    },
    {
        "name": "device_letter",
        "description": "Medical device letter — model number, no generic drug name",
        "letter_text": """\
WARNING LETTER

Dear Mr. Robert Johnson, President:

The U.S. Food and Drug Administration (FDA) conducted an inspection of your medical device
manufacturing facility, MedDevice Corp., located at 500 Innovation Drive, Minneapolis, MN 55401,
from February 12 to February 28, 2024.

Your firm manufactures the XR-500 Infusion Pump System and the FlexTube disposable
infusion tubing sets (catalog numbers FT-250, FT-500, and FT-1000).

The inspection found significant deviations from the Quality System Regulation (21 CFR Part 820).
Specifically, your firm's design controls for the XR-500 Infusion Pump are inadequate.
Complaint files reviewed during the inspection identified 14 reports of unintended
free-flow with the Model XR-500 Infusion Pump.

Sincerely,
Director, Office of Medical Device Quality Operations
""",
        "assertions": [
            ("len(products) >= 1", "Should extract at least one product"),
            ("any(p.get('product_type') == 'device' for p in products)", "Product type should be device"),
            ("any('xr-500' in (p.get('brand_name') or '').lower() or 'xr-500' in (p.get('product_name_raw') or '').lower() for p in products)", "Should capture XR-500 model"),
        ]
    },
    {
        "name": "no_products",
        "description": "Website/labeling violation — no physical products to extract",
        "letter_text": """\
WARNING LETTER

Dear Mr. David Chen, Owner:

This is to advise you that the Food and Drug Administration (FDA) has reviewed your
website at www.vitalhealthsolutions.com and has determined that the products promoted
on this website are drugs under section 201(g)(1) of the Federal Food, Drug, and
Cosmetic Act (FD&C Act).

Your website makes the following claims that cause these articles to be drugs:
 - "Cures type 2 diabetes naturally"
 - "Clinically proven to reverse insulin resistance"
 - "FDA-cleared formula eliminates the need for medication"

These claims are not supported by clinical evidence. Your firm has not received
approval from FDA for any drug products. The services and programs promoted on your
website have not been evaluated by FDA.

Sincerely,
Center for Drug Evaluation and Research
""",
        "assertions": [
            ("isinstance(products, list)", "Should return a list (even if empty)"),
            ("len(products) == 0", "Should return empty list — no specific products mentioned"),
        ]
    },
    {
        "name": "brand_name_only",
        "description": "Letter references brand name without stating the generic name",
        "letter_text": """\
WARNING LETTER

Dear Ms. Patricia White, Vice President Regulatory Affairs:

FDA has reviewed reports submitted to your firm and has determined that Glucophage XR
750 mg extended-release tablets, distributed by Bristol-Myers Squibb Company, may be
misbranded.

The labeling for Glucophage XR 750 mg fails to include the required patient medication
guide. Your firm failed to make the medication guide available to patients at the time
of dispensing as required by 21 CFR 208.24(b).

Additionally, Glucophage XR 500 mg tablets were distributed with incorrect expiration
date information on the carton.

Sincerely,
Office of Compliance
""",
        "assertions": [
            ("len(products) >= 1", "Should extract at least one product"),
            ("any('glucophage' in (p.get('brand_name') or '').lower() or 'glucophage' in (p.get('product_name_raw') or '').lower() for p in products)", "Should capture Glucophage brand name"),
            ("any(p.get('product_type') in ('drug', None) for p in products)", "Product type should be drug or inferable"),
        ]
    },
    {
        "name": "ndc_code_present",
        "description": "Letter explicitly states an NDC code (rare but high-value for Tier 1 matching)",
        "letter_text": """\
WARNING LETTER

Dear Mr. Thomas Brown, President:

This letter concerns a drug product manufactured by your firm that FDA has determined
is adulterated within the meaning of section 501(a)(2)(B) of the FD&C Act.

Specifically, Clarithromycin Extended-Release Tablets USP, 500 mg,
NDC 0074-3799-60, Lot Number 24C018, Expiration Date 08/2026,
manufactured at your facility and distributed in the United States,
failed dissolution testing at the 12-hour time point.

Additionally, Azithromycin Tablets USP, 250 mg, NDC 0093-7149-56,
Lot 24D007, failed microbial limits testing.

Your firm must immediately cease distribution of these products.

Sincerely,
Center for Drug Evaluation and Research
""",
        "assertions": [
            ("len(products) >= 2", "Should extract at least 2 products"),
            ("any(p.get('ndc_code') is not None for p in products)", "Should extract NDC code when explicitly stated"),
            ("any('0074-3799-60' in (p.get('ndc_code') or '') for p in products)", "Should capture the specific NDC 0074-3799-60"),
            ("any('clarithromycin' in (p.get('generic_name') or '').lower() for p in products)", "Should extract clarithromycin generic name"),
        ]
    },
]

# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def run_test(openai_client, prompt_template, test_case, verbose=False):
    name = test_case["name"]
    description = test_case["description"]
    letter_text = test_case["letter_text"]
    assertions = test_case["assertions"]

    print(f"\n{'─' * 60}")
    print(f"TEST: {name}")
    print(f"  {description}")

    products = call_llm(openai_client, prompt_template, letter_text, f"test_{name}")

    if products is None:
        print("  RESULT: FAIL — call_llm() returned None (LLM error)")
        return False

    if verbose:
        print(f"  RAW OUTPUT ({len(products)} products):")
        print(json.dumps(products, indent=4))

    passed = True
    for expr, label in assertions:
        try:
            result = eval(expr)
            status = "PASS" if result else "FAIL"
            if not result:
                passed = False
            print(f"  [{status}] {label}")
            if not result and not verbose:
                # Show what we actually got on failure
                print(f"         Products extracted: {json.dumps(products, indent=2)}")
        except Exception as e:
            print(f"  [ERROR] {label}: {e}")
            passed = False

    return passed


def load_prompt(prompt_path):
    try:
        text = Path(prompt_path).read_text()
        print(f"Loaded prompt from {prompt_path}")
        return text
    except FileNotFoundError:
        print(f"Prompt file not found at {prompt_path}, using embedded fallback")
        return EMBEDDED_PROMPT


def main():
    parser = argparse.ArgumentParser(description='Run product extraction tests locally')
    parser.add_argument('--test', help='Run a single test by name')
    parser.add_argument('--verbose', action='store_true', help='Show full JSON output for each test')
    parser.add_argument('--prompt', default='prompts/product_extraction_v1.txt',
                        help='Path to prompt file (default: prompts/product_extraction_v1.txt)')
    args = parser.parse_args()

    api_key = os.getenv('OPENAI_API_KEY')
    if not api_key:
        print("ERROR: OPENAI_API_KEY environment variable not set.")
        print("  Set it with: export OPENAI_API_KEY=sk-...")
        sys.exit(1)

    prompt_template = load_prompt(args.prompt)
    openai_client = OpenAI(api_key=api_key)

    tests_to_run = TEST_CASES
    if args.test:
        tests_to_run = [t for t in TEST_CASES if t["name"] == args.test]
        if not tests_to_run:
            available = [t["name"] for t in TEST_CASES]
            print(f"Unknown test '{args.test}'. Available: {available}")
            sys.exit(1)

    print(f"Running {len(tests_to_run)} test(s)...")

    results = []
    for test_case in tests_to_run:
        passed = run_test(openai_client, prompt_template, test_case, verbose=args.verbose)
        results.append((test_case["name"], passed))

    print(f"\n{'═' * 60}")
    print("SUMMARY")
    print(f"{'═' * 60}")
    passed_count = sum(1 for _, p in results if p)
    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] {name}")
    print(f"\n{passed_count}/{len(results)} tests passed")

    if passed_count < len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
