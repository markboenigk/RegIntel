# RegIntel — FDA Regulatory Intelligence Platform

RegIntel automates the collection, enrichment, and analysis of FDA warning letters, turning a fragmented regulatory data source into a searchable intelligence feed with LLM-powered insights and an interactive chatbot.

---

## Features

- **Automated daily ingestion** — scrapes the FDA warning letter index and downloads full letter content on a schedule via AWS Step Functions
- **Multi-layer LLM enrichment** — GPT-4o-mini extracts executive summaries, violation breakdowns, regulatory citations (CFR/FD&C Act), and corrective actions from each letter
- **Product intelligence layer** — identifies product mentions and normalizes them against openFDA, RxNorm, and PubChem for cross-letter product analysis
- **Intelligence feed** — filterable dashboard showing all letters with KPIs, product type filters, and trend data
- **Letter detail view** — tabbed breakdown of violations, citations, corrective actions, and raw content
- **Ask RegIna chatbot** — conversational Q&A over individual letter content using full-text context stuffing (no vector database required)
- **Analytics view** — time-series trends and aggregated regulatory insights

---

## Architecture

```mermaid
flowchart TD
    FDA["FDA.gov\nWarning Letters Index"] -->|daily scrape| FETCH

    subgraph Pipeline["AWS Lambda Pipeline (Step Functions)"]
        FETCH["fda_fetch_wl_website_data\nScrape letter listings"]
        DOWNLOAD["fda_warning_letters_download\nDownload letter HTML"]
        PARSE["fda_warning_letters_parse_metadata\nExtract metadata + clean text"]
        LLM["fda_warning_letters_llm_enrichment\nGPT-4o-mini extraction"]
        SILVER["Silver consolidation\n(metadata, info, LLM)"]
        GOLD["fda_warning_letters_gold_consolidation\nWrite to DynamoDB gold table"]
        PRODUCTS["Product Intelligence\n(extract → normalize → backfill)"]
    end

    FETCH --> DOWNLOAD --> PARSE --> LLM --> SILVER --> GOLD
    GOLD --> PRODUCTS

    subgraph Storage["AWS Storage"]
        S3_BRONZE["S3 Bronze\nRaw HTML, CSVs, JSON, Parquet"]
        S3_SILVER["S3 Silver\nCleaned analytical datasets"]
        DYNAMO["DynamoDB Gold Table\nregintel_warning_letters_gold"]
    end

    PARSE --> S3_BRONZE
    LLM --> S3_BRONZE
    SILVER --> S3_SILVER
    GOLD --> DYNAMO

    subgraph API["API Layer (API Gateway + Lambda)"]
        DASH_API["fda_dashboard_api\nGET /api/letters, /api/analytics"]
        CHAT_API["fda_rag_chatbot\nPOST /chat · GET /letters"]
    end

    DYNAMO --> DASH_API
    DYNAMO --> CHAT_API

    subgraph Frontend["Vue 3 SPA (Vercel)"]
        FEED["Intelligence Feed\n+ Filters + KPIs"]
        DETAIL["Letter Detail\nViolations · Citations · Actions"]
        ANALYTICS["Analytics\nTrends + Aggregates"]
        CHATBOT["Ask RegIna\nConversational Q&A"]
    end

    DASH_API --> FEED
    DASH_API --> DETAIL
    DASH_API --> ANALYTICS
    CHAT_API --> CHATBOT
```

---

## Pipeline Stages

| Lambda | Input | Output | Data Layer |
|--------|-------|--------|------------|
| `fda_fetch_wl_website_data` | FDA warning letter index page | Listing CSV per batch | Bronze (S3) |
| `fda_warning_letters_download` | DynamoDB tracking table (status: `new`) | Raw HTML/text per letter | Bronze (S3) |
| `fda_warning_letters_parse_metadata` | Raw HTML files | Metadata + cleaned text parquet | Bronze (S3) |
| `fda_warning_letters_metadata_to_silver` | Bronze metadata parquet files | Consolidated metadata parquet | Silver (S3) |
| `fda_warning_letters_info_to_silver` | Bronze listing CSVs | Consolidated info parquet | Silver (S3) |
| `fda_warning_letters_llm_enrichment` | Cleaned letter text | Summaries, insights, citations, violations (parquet) | Bronze (S3) |
| `fda_warning_letters_llm_to_silver` | Bronze LLM parquet files | Consolidated LLM enrichment parquet | Silver (S3) |
| `fda_warning_letters_gold_consolidation` | All silver sources | Denormalized gold records | DynamoDB |
| `fda_wl_product_extraction` | Gold letter text | Product mentions JSON per letter | Bronze (S3) |
| `fda_wl_product_normalization` | Product mentions | Normalized product records (openFDA/RxNorm/PubChem) | Silver (S3) |
| `fda_wl_product_master_writer` | Silver product records | Product master table + gold backfill | DynamoDB |

---

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| **Backend** | Python 3.11, AWS Lambda, AWS Step Functions |
| **Storage** | Amazon S3 (Bronze/Silver), Amazon DynamoDB (Gold) |
| **API** | Amazon API Gateway (REST), AWS Lambda |
| **LLM** | OpenAI GPT-4o-mini |
| **Product normalization** | openFDA API, RxNorm API, PubChem API |
| **Frontend** | Vue 3 (Composition API), Pinia, Vue Router 4, Vite 5 |
| **Styling** | Tailwind CSS |
| **Deployment** | Vercel (frontend), GitHub Actions → AWS Lambda (backend) |
| **Orchestration** | AWS Step Functions (daily ingest schedule) |

---

## Repository Structure

```
.
├── src/                         # Backend Lambda functions
│   ├── fda_fetch_wl_website_data/
│   ├── fda_warning_letters_download/
│   ├── fda_warning_letters_parse_metadata/
│   ├── fda_warning_letters_metadata_to_silver/
│   ├── fda_warning_letters_info_to_silver/
│   ├── fda_warning_letters_llm_enrichment/
│   ├── fda_warning_letters_llm_to_silver/
│   ├── fda_warning_letters_gold_consolidation/
│   ├── fda_wl_product_extraction/
│   ├── fda_wl_product_normalization/
│   ├── fda_wl_product_master_writer/
│   ├── fda_dashboard_api/
│   └── fda_rag_chatbot/
├── frontend/                    # Vue 3 SPA
│   └── src/
│       ├── views/               # Page-level components
│       ├── components/          # Reusable components (ChatPanel, LetterSelector)
│       ├── composables/         # useApi, useChat, useAnalytics
│       ├── stores/              # chatStore (Pinia)
│       └── router/
├── .github/workflows/           # GitHub Actions — one workflow per Lambda
├── .aws/                        # IAM policy templates + Step Functions config
├── scripts/                     # One-off backfill and analysis scripts
├── docs/                        # Additional architecture documentation
├── setup-dashboard-api.sh       # One-time AWS setup: dashboard Lambda + API Gateway
├── setup-rag-api.sh             # One-time AWS setup: chatbot Lambda + API Gateway
├── DYNAMODB_GSI_SETUP.md        # DynamoDB index setup instructions
├── .env.example                 # Required environment variables (template)
└── frontend/.env.local.example  # Frontend env vars (template)
```

For deep dives:
- Backend architecture and service patterns → [`src/BACKEND.md`](src/BACKEND.md)
- Frontend architecture and component patterns → [`frontend/FRONTEND.md`](frontend/FRONTEND.md)
- Architecture design decisions → [`ARCHITECTURE.md`](ARCHITECTURE.md)

---

## Quick Start

### Prerequisites

- AWS account with CLI configured (`aws configure`)
- OpenAI API key
- Python 3.11, Node.js 18+
- GitHub repository with Actions secrets: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`

### 1. AWS Resources

```bash
# Create DynamoDB tables and GSIs (see DYNAMODB_GSI_SETUP.md)

# Set up API Gateway + Lambda for the chatbot endpoint
./setup-rag-api.sh

# Set up API Gateway + Lambda for the dashboard endpoint
./setup-dashboard-api.sh
```

### 2. Environment

```bash
cp .env.example .env
# Fill in: OPENAI_API_KEY, S3_BUCKET_NAME, and DynamoDB table names

cp frontend/.env.local.example frontend/.env.local
# Fill in: VITE_API_BASE_URL (from setup-rag-api.sh output)
```

### 3. Deploy Lambda Functions

Push to `main` — GitHub Actions deploys each Lambda automatically via its workflow in `.github/workflows/`.

### 4. Frontend

```bash
cd frontend
npm install
npm run dev        # local dev at localhost:3000
npm run build      # production build (deploy to Vercel)
```

### 5. Run the Pipeline

The Step Functions state machine (`Regintel_Daily_Ingest`) runs on a daily schedule. To trigger manually:

```bash
aws stepfunctions start-execution \
  --state-machine-arn arn:aws:states:us-east-1:<YOUR_AWS_ACCOUNT_ID>:stateMachine:Regintel_Daily_Ingest
```

---

## Design Highlights

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for full design rationale. Key decisions:

- **Medallion architecture** — Bronze → Silver → Gold separation keeps raw data immutable while enabling incremental processing
- **Status-driven pipeline** — DynamoDB GSI on `status` field decouples every Lambda; each service picks up work independently
- **Full-text context stuffing** — chatbot sends the entire letter text to GPT-4o-mini instead of building a vector database, giving higher-quality answers at the cost of a longer API call
- **Incremental silver builders** — `_processing_state.json` per service tracks processed files, enabling safe reruns without reprocessing unchanged data
