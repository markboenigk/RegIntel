"""
Local citation extraction comparison: two-pass (new) vs single-pass (old).

Reads cleaned warning letter text from a folder (default: repo cleaned_warning_letter_example/),
runs both extraction paths per file, and writes a comparison report for quick review of
recall and classification.

Usage (from repo root, with .venv):
  .venv/bin/python src/fda_warning_letters_llm_enrichment/compare_citations_local.py
  .venv/bin/python src/fda_warning_letters_llm_enrichment/compare_citations_local.py --input-dir ./cleaned_warning_letter_example --output ./citation_comparison

From src/fda_warning_letters_llm_enrichment:
  .venv/bin/python compare_citations_local.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Ensure package imports work when run from repo root or from this directory
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

# Load .env from repo root if present
_repo_root = _SCRIPT_DIR.parent.parent
_dotenv = _repo_root / ".env"
if _dotenv.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_dotenv)
    except ImportError:
        pass


def _count_cfr(citations: dict | None) -> int:
    if not citations:
        return 0
    c = citations.get("cfr_citations")
    return len(c) if isinstance(c, list) else 0


def _count_fdc(citations: dict | None) -> int:
    if not citations:
        return 0
    c = citations.get("fdc_act_citations")
    return len(c) if isinstance(c, list) else 0


def _count_usc(citations: dict | None) -> int:
    if not citations:
        return 0
    c = citations.get("usc_citations")
    return len(c) if isinstance(c, list) else 0


def _citation_summary(citations: dict | None) -> dict:
    if not citations:
        return {"cfr": 0, "fdc_act": 0, "usc": 0}
    return {
        "cfr": _count_cfr(citations),
        "fdc_act": _count_fdc(citations),
        "usc": _count_usc(citations),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare old vs new citation extraction on local text files")
    parser.add_argument(
        "--input-dir",
        type=str,
        default=str(_repo_root / "cleaned_warning_letter_example"),
        help="Directory containing cleaned .txt warning letter files",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(_SCRIPT_DIR / "citation_comparison_report"),
        help="Base path for output files (no extension)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Max number of files to process (0 = all)",
    )
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    if not input_dir.is_dir():
        print(f"Input directory not found: {input_dir}")
        sys.exit(1)

    txt_files = sorted(input_dir.glob("*.txt"))
    if not txt_files:
        print(f"No .txt files in {input_dir}")
        sys.exit(0)

    if args.limit:
        txt_files = txt_files[: args.limit]

    # Lazy import so dotenv can load first
    from lambda_function import call_llm_extraction, extract_citations

    base_out = Path(args.output)
    base_out.parent.mkdir(parents=True, exist_ok=True)

    results = []
    for path in txt_files:
        name = path.name
        print(f"Processing: {name}")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            print(f"  Skip (read error): {e}")
            results.append({"file": name, "error": str(e), "old": None, "new": None})
            continue

        old_citations = call_llm_extraction(text, "citation_extraction.yaml", "citation extraction (old)")
        new_citations = extract_citations(text)

        old_summary = _citation_summary(old_citations)
        new_summary = _citation_summary(new_citations)

        results.append({
            "file": name,
            "old_summary": old_summary,
            "new_summary": new_summary,
            "old": old_citations,
            "new": new_citations,
        })
        print(f"  Old: CFR={old_summary['cfr']} FD&C={old_summary['fdc_act']} USC={old_summary['usc']}")
        print(f"  New: CFR={new_summary['cfr']} FD&C={new_summary['fdc_act']} USC={new_summary['usc']}")

    # Write full JSON report (omit full text to keep small)
    report = {
        "input_dir": str(input_dir),
        "files_processed": len(results),
        "results": [
            {
                "file": r["file"],
                "old_summary": r.get("old_summary"),
                "new_summary": r.get("new_summary"),
                "old": r.get("old"),
                "new": r.get("new"),
                "error": r.get("error"),
            }
            for r in results
        ],
    }
    json_path = base_out.with_suffix(".json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\nWrote: {json_path}")

    # Short text summary
    lines = [
        "Citation extraction comparison (old single-pass vs new two-pass)",
        f"Input: {input_dir}",
        f"Files: {len(results)}",
        "",
    ]
    for r in results:
        lines.append(f"  {r['file']}")
        if r.get("error"):
            lines.append(f"    Error: {r['error']}")
        else:
            o, n = r.get("old_summary"), r.get("new_summary")
            if o and n:
                lines.append(f"    Old  CFR={o['cfr']} FD&C={o['fdc_act']} USC={o['usc']}")
                lines.append(f"    New  CFR={n['cfr']} FD&C={n['fdc_act']} USC={n['usc']}")
    txt_path = base_out.with_suffix(".txt")
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote: {txt_path}")


if __name__ == "__main__":
    main()
