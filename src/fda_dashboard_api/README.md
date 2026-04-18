# RegIntel Dashboard API Lambda

Reads from the DynamoDB gold table (`regintel_warning_letters_gold`) and exposes REST endpoints for the frontend dashboard.

## Endpoints

- **GET /api/letters** — List letters (paginated). Query params: `page_size`, `next_token`, `company_name`, `issuing_office`, `date_from`, `date_to`, `subject` (or `violation_category`). Uses GSI `posted_date_index` (sort by `posted_date`, newest first).
- **GET /api/letters/{id}** — Full detail for one letter by `warning_letter_url_id`.
- **GET /api/analytics/summary** — Counts: `total_letters`, `recent_30d`, `repeat_offenders`, `top_violations`, `distinct_subjects`, `by_company`, `by_issuing_office` (scan + in-memory aggregate).
- **GET /api/analytics/subjects** — Distinct `subject` values for violation-category filter dropdown.

## Prerequisites

- Gold table must exist and have GSI **posted_date_index** (partition key `gsi_pk`, sort key `posted_date`). See [DYNAMODB_GSI_SETUP.md](../../DYNAMODB_GSI_SETUP.md).

## Environment

- `DYNAMO_DB_GOLD_TABLE` — Default: `regintel_warning_letters_gold`
- `AWS_REGION` — Optional; default `us-east-1`

## Local run (CLI one-off)

From repo root with `.venv` activated:

```bash
# List letters (page_size=5)
.venv/bin/python src/fda_dashboard_api/run_local.py list

# Letter detail (replace with real id)
.venv/bin/python src/fda_dashboard_api/run_local.py detail <warning_letter_url_id>

# Analytics summary
.venv/bin/python src/fda_dashboard_api/run_local.py summary
```

Set `DYNAMO_DB_GOLD_TABLE` in `.env` at repo root (or export it). Optional: `pip install python-dotenv` for loading `.env`.

## Testing the website locally

1. **Start the Dashboard API** (reads from DynamoDB; ensure AWS credentials and gold table exist):
   ```bash
   .venv/bin/python src/fda_dashboard_api/run_local_server.py
   ```
   Server runs at `http://127.0.0.1:5001` (override with `DASHBOARD_API_PORT`).

2. **Start the frontend** (in another terminal):
   ```bash
   cd frontend && npm run dev
   ```
   Vite proxies `/api` to the local server by default. Open **http://localhost:3000/** for the dashboard.

3. To use a deployed API instead of the local server, set in `frontend/.env` or when starting Vite:
   ```bash
   VITE_API_PROXY_TARGET=https://your-api-id.execute-api.us-east-1.amazonaws.com/prod
   ```
   (Or set `VITE_API_BASE_URL` in the frontend to the full API root and the proxy is not used.)

## Deployment

- **One-time setup**: Run `./setup-dashboard-api.sh` from repo root to create IAM role, Lambda, and wire `/api` and `/api/{proxy+}` on the existing FDA-RAG-Chatbot-API.
- **CI**: Pushes to `main` that touch `src/fda_dashboard_api/**` trigger [deploy-dashboard-api.yml](../../.github/workflows/deploy-dashboard-api.yml), which updates the Lambda code only.

## IAM

Lambda role needs: `dynamodb:Query`, `dynamodb:GetItem`, `dynamodb:Scan` on the gold table and its index `posted_date_index`.
