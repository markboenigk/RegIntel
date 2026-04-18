# RegIntel — Architecture Deep Dive

## 1. Medallion Data Architecture (Bronze → Silver → Gold)

RegIntel organizes data into three layers, each with a distinct contract:

```
FDA.gov  →  Bronze (S3)  →  Silver (S3)  →  Gold (DynamoDB)
              raw             clean           queryable
           immutable        deduplicated     denormalized
```

**Bronze** — Every Lambda writes its raw output here. Files are never modified after writing; each run appends a new timestamped file. This makes reruns safe and preserves a full audit trail.

**Silver** — Consolidation Lambdas read all Bronze files for a given data type, deduplicate by `warning_letter_url_id`, and write a single cleaned analytical dataset. An incremental state file (`_processing_state.json`) tracks which Bronze files have already been incorporated, so reruns skip unchanged files.

**Gold** — `fda_warning_letters_gold_consolidation` joins all Silver datasets on `warning_letter_url_id` and writes denormalized records to DynamoDB. DynamoDB is chosen here for its single-millisecond read latency and ability to serve the dashboard API under production load without a connection pool or warm-up.

---

## 2. Status-Driven Pipeline

Every letter in the system has a `status` field in the DynamoDB tracking table. Each Lambda polls a GSI on that field to find work:

```
new → downloaded → parsed → llm_ready → llm_enriched → gold_written → products_extracted → normalized
```

This pattern decouples every service:
- Services can be restarted independently without coordination
- Failed letters can be reset to a prior status for reprocessing
- The pipeline is horizontally scalable — multiple Lambda instances can process items with the same status concurrently
- Step Functions orchestrates the daily ingest by invoking each Lambda in sequence; each Lambda processes all items at its current status before returning

---

## 3. LLM Enrichment Design

`fda_warning_letters_llm_enrichment` sends each cleaned letter text to OpenAI GPT-4o-mini with a structured extraction prompt. It extracts five data types in a single call:

| Extraction | Fields |
|-----------|--------|
| Summary | Executive summary, severity assessment, key takeaways |
| Regulatory intel | Primary regulations cited, enforcement history context |
| Structured insights | Violation categories, root causes |
| Citations | CFR section references, FD&C Act references (normalized) |
| Violations | Specific violation descriptions, associated products |

Each type is stored as a separate parquet file in Bronze, enabling individual re-enrichment without re-running the entire LLM step.

---

## 4. Product Intelligence Layer

Three Lambdas form a separate sub-pipeline that runs after gold consolidation:

**`fda_wl_product_extraction`** — Sends letter text to GPT-4o-mini with a product extraction prompt. Returns a list of product mentions with names, types, and context.

**`fda_wl_product_normalization`** — Resolves each extracted product against three external databases with tiered fallback:

```
1. openFDA API   →  exact/fuzzy match by product name + type
2. RxNorm API    →  drug product normalization (RxCUI lookup)
3. PubChem API   →  chemical compound normalization
```

Each match result is stored with a `match_source` and `match_confidence` field, allowing downstream filtering by normalization quality.

**`fda_wl_product_master_writer`** — Aggregates normalized product records into a cross-letter product master table and backfills the gold DynamoDB table with denormalized product arrays. This enables the frontend's product type filter without a JOIN.

---

## 5. Chatbot Architecture: Full-Text Context Stuffing

The chatbot (`fda_rag_chatbot`) deliberately avoids a vector database. Instead, it retrieves the full cleaned text of the selected letter from DynamoDB and includes it in every request to GPT-4o-mini.

**Why this works:** FDA warning letters are typically 2,000–8,000 tokens. GPT-4o-mini's 128k context window handles the full letter plus conversation history comfortably. The trade-off is a ~10–30 second response time, which is acceptable for this use case. The 120-second frontend timeout is set accordingly.

**Multi-turn context:** The frontend `chatStore` (Pinia) maintains conversation history per letter. On each request, the full history is sent to the backend and included in the LLM prompt, enabling genuine multi-turn conversations without server-side session state.

**Dual-mode chatbot state:** `ChatPanel.vue` is used in two contexts:

```
/chat route (standalone)   →  chatStore.globalHistory
/letters/:id (embedded)    →  chatStore.letterHistories[letterId]
```

A single Pinia store manages both without duplicating component logic.

---

## 6. Frontend State Architecture

The Vue 3 frontend follows a strict separation:

| Layer | Responsibility |
|-------|---------------|
| `views/` | Page composition, route-level data fetching |
| `components/` | Reusable UI — `ChatPanel.vue`, `LetterSelector.vue` |
| `composables/` | Business logic — `useApi`, `useChat`, `useAnalytics` |
| `stores/chatStore.js` | Shared conversation state (Pinia) |

All HTTP calls go through a single Axios instance in `composables/useApi.js`. This means the API base URL, timeout, and error handling are configured in one place. No view or component calls Axios directly.

---

## 7. CI/CD: One Workflow Per Lambda

Each of the 13 backend Lambdas has its own GitHub Actions workflow in `.github/workflows/`. Workflows trigger on push to `main` when files in their respective `src/<service>/` directory change, using AWS path filters. This means:

- A change to `fda_rag_chatbot/` deploys only that Lambda
- All Lambda deployments use `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` stored in GitHub Secrets — no credentials are ever in the repository
- The CI workflow (`ci.yml`) runs flake8 and bandit on every PR for lint and security scanning

---

## 8. Infrastructure Setup

No Terraform or CDK is used. AWS resources were set up via:

1. `setup-rag-api.sh` — creates the API Gateway, chatbot Lambda, IAM role, and wires the `/chat` and `/letters` endpoints
2. `setup-dashboard-api.sh` — adds the dashboard Lambda and `/api` proxy resource to the same API Gateway
3. `DYNAMODB_GSI_SETUP.md` — DynamoDB table and GSI creation commands
4. `.aws/stepfunctions/` — Step Functions state machine definition and IAM policy templates

This approach was chosen to keep the infrastructure visible and understandable without requiring a separate IaC toolchain.
