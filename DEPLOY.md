# Deploy and Wire Up: Dashboard API + Gold Pipeline

This guide covers deploying the Dashboard API Lambda, the metadata-to-silver and gold-consolidation Lambdas, running the pipeline to populate the gold table, and pointing the frontend at the API.

## 1. Prerequisites

- **AWS CLI** configured (profile or env vars) with permissions to create/update Lambdas, API Gateway, DynamoDB, S3, and IAM as needed.
- **Gold DynamoDB table** and **posted_date_index GSI** must exist before the Dashboard API or gold consolidation can be used. See [DYNAMODB_GSI_SETUP.md](DYNAMODB_GSI_SETUP.md) (section “Gold Table: posted_date_index”) for:
  - Creating the table `regintel_warning_letters_gold` (partition key: `warning_letter_url_id`, String).
  - Creating the GSI `posted_date_index` (partition key `gsi_pk`, sort key `posted_date`).

## 2. One-time API and Dashboard setup

Run these once per environment (e.g. dev/prod).

### RAG + API Gateway

```bash
./setup-rag-api.sh
```

This creates (or reuses) the API Gateway **FDA-RAG-Chatbot-API**, the **regintel_rag_chatbot** Lambda, and routes `/chat` and `/letters`. Note the API URL printed at the end (e.g. `https://<api-id>.execute-api.us-east-1.amazonaws.com/prod`).

### Dashboard API

```bash
./setup-dashboard-api.sh
```

This creates the **fda_dashboard_api** Lambda, IAM role, and wires **/api** and **/api/{proxy+}** on the same API Gateway to that Lambda. The Dashboard endpoints are:

- `GET /api/letters` — list letters (paginated, filterable)
- `GET /api/letters/{id}` — letter detail
- `GET /api/analytics/summary` — counts

## 3. Metadata-to-silver and gold-consolidation Lambdas

These Lambdas must exist in AWS with the correct **IAM** and **environment variables** before deployment or invocation.

### Create the Lambdas (if they do not exist)

Create two Lambda functions in the AWS Console (or CLI):

| Function name                     | Runtime   | Handler                 |
|-----------------------------------|-----------|--------------------------|
| `regintel_wl_metadata_to_silver` | Python 3.11 | `lambda_function.lambda_handler` |
| `regintel_wl_gold_consolidation`  | Python 3.11 | `lambda_function.lambda_handler` |

For each:

1. **Execution role** must allow:
   - **metadata_to_silver:** S3 read (bronze prefix), S3 write (silver path); CloudWatch Logs.
   - **gold_consolidation:** S3 read (all silver paths used by gold consolidation); DynamoDB write to `regintel_warning_letters_gold`; CloudWatch Logs.
2. **Layers:** Attach the AWS managed layer **AWSSDKPandas-Python311** (e.g. `arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:25`) so pandas/pyarrow are available.
3. **Environment variables:**
   - **metadata_to_silver:** `S3_BUCKET_NAME` (required). Optional: `S3_WL_EXTRACTED_METADATA_BRONZE_PATH`, `S3_WL_EXTRACTED_METADATA_SILVER_PATH`.
   - **gold_consolidation:** `S3_BUCKET_NAME` (required), `DYNAMO_DB_GOLD_TABLE` (default `regintel_warning_letters_gold`). Optional: `S3_WL_INFO_SILVER_PATH`, `S3_WL_EXTRACTED_METADATA_SILVER_PATH`, `S3_WL_LLM_SILVER_PATH` (see `src/fda_warning_letters_gold_consolidation/lambda_function.py`).

After the functions exist, **deploy code** via GitHub Actions (see below) or by building the zip and running `aws lambda update-function-code`.

## 4. Deploy Lambda code (CI or manual)

Pushing to `main`/`master` triggers deployment for changed paths:

| Paths changed                                      | Workflow                          | Lambda updated                    |
|----------------------------------------------------|------------------------------------|-----------------------------------|
| `src/fda_dashboard_api/**`                    | `deploy-dashboard-api.yml`         | `fda_dashboard_api`          |
| `src/fda_warning_letters_metadata_to_silver/**`    | `deploy-wl-metadata-to-silver.yml` | `regintel_wl_metadata_to_silver`  |
| `src/fda_warning_letters_gold_consolidation/**`   | `deploy-wl-gold-consolidation.yml`| `regintel_wl_gold_consolidation`  |

Required GitHub secrets: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`.

To deploy manually: build the deployment package (e.g. copy from the workflow), then:

```bash
aws lambda update-function-code \
  --function-name <FUNCTION_NAME> \
  --zip-file fileb://<path-to-deployment-package.zip> \
  --region us-east-1
```

## 5. Run the pipeline to populate gold

Run **metadata_to_silver** then **gold_consolidation** so the gold table is filled (or refreshed):

```bash
./scripts/run_gold_pipeline.sh
```

Optional env: `AWS_REGION`, `LAMBDA_METADATA_TO_SILVER`, `LAMBDA_GOLD_CONSOLIDATION`.

You can also invoke the Lambdas on a schedule (e.g. EventBridge rule) or run them once after each upstream pipeline run.

## 6. Point the frontend to the API

Set the frontend base URL to your deployed API (same base for RAG and Dashboard):

1. In the project root, ensure the API URL is set. Example for local dev:
   - Create or edit `frontend/.env.local`:
   ```bash
   VITE_API_BASE_URL=https://<your-api-id>.execute-api.us-east-1.amazonaws.com/prod
   ```
2. Rebuild/run the frontend:
   ```bash
   cd frontend && npm install && npm run dev
   ```

The app will use:

- `GET /letters` and `POST /chat` for the RAG chatbot.
- `GET /api/letters`, `GET /api/letters/:id`, `GET /api/analytics/summary` for the dashboard.

## Summary checklist

- [x] Gold table `regintel_warning_letters_gold` exists with GSI `posted_date_index` (see [DYNAMODB_GSI_SETUP.md](DYNAMODB_GSI_SETUP.md)).
- [x] Ran `./setup-rag-api.sh` (RAG + API Gateway).
- [x] Ran `./setup-dashboard-api.sh` (Dashboard Lambda + /api routes).
- [x] Created `regintel_wl_metadata_to_silver` and `regintel_wl_gold_consolidation` with correct IAM, layer, and env vars (if not already present).
- [x] Deployed all Lambda code (push to main or manual update-function-code).
- [x] Ran `./scripts/run_gold_pipeline.sh` at least once to populate gold.
- [x] Set `VITE_API_BASE_URL` in `frontend/.env.local` and started the frontend.

**Last Verified**: 2026-03-13

## Current Lambda Status (AWS)

| Lambda | Status | Last Modified |
|--------|--------|---------------|
| `regintel_wl_llm_enrichment` | ✅ Active | - |
| `regintel_wl_llm_data_to_silver` | ✅ Active | - |
| `regintel_wl_gold_consolidation` | ✅ Active | 2026-03-10 |
| `regintel_rag_chatbot` | ✅ Active | 2026-02-08 |
| `regintel_wl_chunking` | ✅ Active | 2026-03-13 |
| `fda_dashboard_api` | ✅ Active | 2026-03-01 |

## Current DynamoDB Status

| Table | Status | Item Count |
|-------|--------|------------|
| `regintel_warning_letters_gold` | ✅ Active | 100 |
| `regintel_warning_letters_tracking` | ✅ Active | - |
