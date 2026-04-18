# RegIntel Backend - CLAUDE.md

## What this is

This `src` directory contains the backend services for RegIntel, primarily AWS Lambda functions and supporting scripts for:

- ingesting FDA warning letter data,
- transforming it through bronze/silver/gold data layers,
- enriching records with LLM outputs,
- normalizing products, and
- serving dashboard/chat API endpoints.

Most services communicate through S3 objects and DynamoDB status transitions.

---

## Top-Level Backend Structure

```
src/
├── fda_fetch_wl_website_data/              # Scrape FDA warning letter listing table -> raw CSV in S3 bronze
├── fda_warning_letters_download/           # Download individual warning letter pages -> HTML/text in S3 bronze
├── fda_warning_letters_parse_metadata/     # Parse downloaded text into structured metadata + cleaned letter text
├── fda_warning_letters_metadata_to_silver/ # Incremental bronze->silver consolidation for extracted metadata
├── fda_warning_letters_info_to_silver/     # Incremental bronze->silver consolidation for listing/info CSVs
├── fda_warning_letters_llm_enrichment/     # LLM extraction (summaries, insights, citations) from cleaned text
├── fda_warning_letters_llm_to_silver/      # Consolidate LLM bronze outputs into single LLM silver dataset
├── fda_warning_letters_gold_consolidation/ # Join silver datasets and write denormalized gold records
├── fda_wl_product_extraction/         # LLM product extraction from cleaned letters -> bronze/products JSON
├── fda_wl_product_normalization/      # Resolve extracted products via openFDA/RxNorm/PubChem -> silver/products
├── fda_wl_product_master_writer/      # Upsert product master table + attach denormalized product data to gold
├── fda_dashboard_api/                 # REST API for frontend dashboard/analytics from DynamoDB gold
└── fda_rag_chatbot/                        # Chat API endpoints (`/letters`, `/chat`) and retrieval/generation logic
```

---

## Data Layers and Pipeline Shape

### Storage Layers

- `bronze/`: raw or first-pass outputs (CSV/HTML/text/parquet/json).
- `silver/`: cleaned, deduplicated, incrementally maintained analytical datasets.
- `gold`: denormalized records in DynamoDB for fast API access.

### Core Warning Letter Flow (high level)

1. Fetch warning letter index data from FDA website.
2. Download individual warning letter content.
3. Parse metadata + produce cleaned text.
4. Build silver datasets (`info` and `extracted_metadata`).
5. Run LLM enrichment and consolidate to LLM silver.
6. Consolidate silver sources into gold table for API use.

### Product Intelligence Sub-Flow

1. Extract products from cleaned letter text (`products_extracted`).
2. Normalize products against external sources (`products_normalized`).
3. Upsert product master and backfill gold with product arrays (`products_master_written`).

---

## Folder-by-Folder Notes

### `fda_fetch_wl_website_data`

- Scrapes the FDA warning letters table (`datatable`) and converts rows to structured records.
- Writes dated raw CSV outputs to S3 bronze paths.

### `fda_warning_letters_download`

- Pulls records by status from tracking DynamoDB.
- Downloads letter HTML, converts to text, stores both in S3 bronze, and updates tracking fields/status.

### `fda_warning_letters_parse_metadata`

- Parses downloaded letter text blocks (delivery method, recipient, issuing office, body boundaries).
- Emits extracted metadata parquet and cleaned text files; advances records for downstream enrichment.

### `fda_warning_letters_metadata_to_silver`

- Reads bronze extracted-metadata parquet files and merges with existing silver snapshot.
- Uses `_processing_state.json` to process only new/modified files and archives each silver snapshot.

### `fda_warning_letters_info_to_silver`

- Incrementally consolidates bronze CSV warning-letter info into a deduplicated silver parquet.
- Normalizes key fields and mirrors selected fields/status into the tracking DynamoDB table.

### `fda_warning_letters_llm_enrichment`

- Processes records that have cleaned text ready for enrichment.
- Produces three bronze outputs (summaries, structured insights, citations) and tracks per-output completion flags.

### `fda_warning_letters_llm_to_silver`

- Joins the three LLM bronze outputs by `warning_letter_url_id`.
- Maintains a consolidated LLM silver parquet with incremental/state-based reprocessing support.

### `fda_warning_letters_gold_consolidation`

- Loads silver datasets, joins them, and writes denormalized items to the DynamoDB gold table.
- Acts as the primary final consolidation step for dashboard consumption.

### `fda_wl_product_extraction`

- Uses LLM prompts to extract structured product mentions per letter.
- Writes per-letter JSON payloads to `bronze/products/{letter_id}.json` and advances status.

### `fda_wl_product_normalization`

- Resolves extracted products via `openfda_client.py` (and fallback sources) into canonical identifiers/attributes.
- Writes per-letter normalized parquet files under `silver/products/`.

### `fda_wl_product_master_writer`

- Reads normalized product parquet files, computes stable product IDs, and upserts a cross-letter product master table.
- Also updates gold records with denormalized product attributes for filtering and analysis.

### `fda_dashboard_api`

- Lambda-backed REST API over DynamoDB gold for:
  - `/api/letters`,
  - `/api/letters/{id}`,
  - `/api/analytics/summary`,
  - `/api/analytics/extended`,
  - `/api/analytics/subjects`.
- Includes local server scripts for frontend integration/testing.

### `fda_rag_chatbot`

- Chat-focused Lambda exposing `/letters` and `/chat`.
- Contains retrieval/generation helpers and prompt templates for letter question-answering flows.

---

## Common Service Pattern (Across Folders)

Most backend service folders follow a consistent layout:

- `lambda_function.py`: main Lambda entry point and orchestration logic.
- `run_local.py` (or local runner): invokes Lambda logic locally for development/testing.
- `requirements.txt`: Python dependencies for the module.
- `README.md`: service-specific architecture, env vars, and usage notes.
- optional `deploy.sh` + `iam/`: packaging/deployment and IAM policy artifacts.

---

## Shared Backend Conventions

- **Status-driven orchestration:** Lambdas pick work items by `status` via DynamoDB GSI (commonly `status-index`).
- **Incremental processing:** silver builders keep `_processing_state.json` to skip unchanged source files.
- **S3-first contracts:** services communicate using S3 URIs/keys persisted on tracking records.
- **Batch + idempotency mindset:** many processors merge/dedup by `warning_letter_url_id` to support safe reruns.
- **Environment-driven config:** table names, bucket names, and prefixes come from env vars with sane defaults.

---

## Local Development Notes

- Use the repo virtual environment for Python commands:
  - `.venv/bin/python ...`
- Typical local pattern:
  1. set `.env` vars (AWS resources, API keys),
  2. run a service folder's `run_local.py`,
  3. inspect S3/DynamoDB outputs and status progression.

