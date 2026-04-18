# Product Normalization Strategy

## Why This Exists

Warning letters name products in free-form prose. The LLM extraction step (Lambda 1)
pulls out `product_name_raw`, `generic_name`, `brand_name`, etc. — but these are raw
strings, not structured identifiers. Without normalization, you cannot:

- Cross-reference with FAERS adverse event reports
- Match against FDA recall databases
- Link to clinical trial data (ClinicalTrials.gov)
- Aggregate "how many letters mention metformin" across different spellings

This Lambda resolves raw product strings to authoritative identifiers (NDC, RxCUI,
PubChem CID, 510(k) number) using a tiered fallback strategy.

---

## The Spelling Problem

LLMs occasionally misspell drug names during extraction — e.g., "iburamoren" instead
of "ibutamoren". An exact-match API query on a misspelled name returns nothing, silently
dropping a resolvable product.

**Fix applied at two layers:**

1. **Extraction prompt** (`prompts/product_extraction_v1.txt`): instructs the LLM to use
   the official INN spelling or return `null` rather than guess. Null is better than a
   misspelling because the normalization client can still try `product_name_raw` as a
   fallback, while a confident misspelling blocks all tier lookups.

2. **RxNorm pre-normalization** (`openfda_client.py`): before any openFDA lookup, every
   `generic_name` is sent to the RxNorm approximate-match endpoint. RxNorm returns the
   canonical INN spelling + RxCUI with a confidence score (0-100). Corrections with
   score ≥ 60 are accepted and the corrected name is used for all downstream tier
   searches. This catches both LLM misspellings and common synonym variations.

---

## Resolution Tiers

### Drugs / Biologics / Dietary Supplements

All three product types route through the same drug normalization path because biologics
and dietary supplements both have NDC records when FDA-approved, and RxNorm/PubChem
cover unapproved variants.

| Tier | Data source | Query | Confidence | Notes |
|------|-------------|-------|-----------|-------|
| Pre  | RxNorm approximate | `approximateTerm?term={generic_name}` | — | Spelling correction only; not a match tier |
| 1    | openFDA NDC | `product_ndc:"{ndc_code}"` | high | Only when NDC explicitly in letter |
| 2    | openFDA NDC | `generic_name + manufacturer_name` | high | Tier 2 + company scoping |
| 3    | openFDA NDC | `generic_name` only | medium/low | medium if 1 result, low if multiple |
| 4    | openFDA NDC | `brand_name` | medium | |
| 5    | openFDA NDC | `product_name_raw` as generic_name | low | When extraction returns no generic/brand |
| 6    | RxNorm drugs | `drugs?name={name}` | low | Covers approved drugs not in NDC, compounded drug ingredients |
| 7    | PubChem | `compound/name/{name}` | low | Last resort for unapproved/research compounds (e.g., ibutamoren/MK-677) |

**What stays unresolved:** Unlicensed biologics (no BLA) and compounded drugs where
even the constituent ingredients aren't searchable by name. These are documented in
`unresolved_reason` and are expected non-matches.

### Devices

| Tier | Data source | Query | Confidence |
|------|-------------|-------|-----------|
| 1 | openFDA UDI | `brand_name:"{brand_name}"` | high |
| 2 | openFDA Classification | `device_name:"{generic_name}"` | medium |
| 3 | openFDA 510(k) | `device_name:"{name}"` | medium |
| 4 | openFDA PMA | `generic_name:"{name}"` | high |
| 5 | All of the above | Using `product_name_raw` | low | Fallback when brand/generic null |

**What stays unresolved:** Class I exempt devices that never filed a 510(k), niche
devices (e.g., chest binders) not listed in GUDID/UDI, and foreign devices that
haven't sought FDA clearance. These are typically the reason the warning letter was
issued in the first place.

### Unsupported Types

`food`, `cosmetic`, `other` (tobacco/vape) — no FDA product database covers these.
Resolution is skipped and `unresolved_reason` is set. The pipeline still advances
to the next status — unresolved is not a failure for these types.

---

## Output Fields

Normalized products land in `silver/products/{letter_id}.parquet` with these key fields:

| Field | Source |
|-------|--------|
| `product_ndc` | openFDA NDC tiers 1-5 |
| `generic_name` | openFDA NDC or RxNorm |
| `rxcui` | openFDA NDC openfda.rxcui + RxNorm pre-step |
| `pharm_class_epc` | openFDA NDC openfda.pharm_class_epc |
| `pubchem_cid` | PubChem tier 7 only |
| `inchikey` | PubChem tier 7 only |
| `k_number` | 510(k) tier 3 |
| `match_tier` | Which tier resolved it (1-7 for drugs, 1-5 for devices) |
| `match_confidence` | high / medium / low |
| `match_source` | openfda_ndc / rxnorm / pubchem / openfda_udi / openfda_510k / etc. |

---

## Rate Limits

| API | Limit | Enforced by |
|-----|-------|------------|
| openFDA (no key) | 40 req/min | 0.26s sleep in `_get()` |
| openFDA (with key) | 240 req/min | same sleep |
| RxNorm | ~20 req/sec (public) | 0.1s sleep |
| PubChem | 5 req/sec (public) | 0.2s sleep |

Set `OPENFDA_API_KEY` env var to use the higher openFDA rate limit.
RxNorm and PubChem keys are not required.

---

## Files

```
src/fda_wl_product_normalization/
  lambda_function.py          — Lambda handler; reads bronze, writes silver parquet
  openfda_client.py           — All resolution logic (tiers, API calls, field extractors)
  run_local.py                — Local test runner; reads bronze JSONs from disk
  NORMALIZATION_STRATEGY.md   — This file
  requirements.txt            — boto3, requests, pandas, pyarrow
  deploy.sh                   — Build + deploy to AWS Lambda
  iam/
    lambda_execution_policy.json
    trust-lambda.json

src/fda_wl_product_extraction/
  prompts/product_extraction_v1.txt  — LLM extraction prompt (INN spelling rule here)
```
