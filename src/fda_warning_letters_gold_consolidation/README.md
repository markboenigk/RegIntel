# FDA Warning Letters Gold Consolidation Lambda

Reads all 7 silver parquet sources from S3, joins on `warning_letter_url_id`, and writes denormalized records to the DynamoDB gold table. Runs independently of the main pipeline status chain.

## Execution: local vs Lambda

- **Local:** Run `run_local.py` (uses your `.env`, AWS credentials, and machine). It calls the same `lambda_handler` in `lambda_function.py` that the Lambda runs. Any gold table updates from this flow are from local execution, not from the Lambda.
- **AWS Lambda:** The function `regintel_wl_gold_consolidation` exists in AWS. When invoked there, it uses the Lambda’s IAM role and environment (e.g. `S3_BUCKET_NAME`, `DYNAMO_DB_GOLD_TABLE`). Same code and same S3/DynamoDB resources; execution is in AWS.

## AWS

- **Function name:** `regintel_wl_gold_consolidation`
- **ARN:** `arn:aws:lambda:us-east-1:<YOUR_AWS_ACCOUNT_ID>:function:regintel_wl_gold_consolidation`
- **Runtime:** Python 3.11 (code-only zip; Lambda uses a layer for pandas/pyarrow)

## Environment (Lambda or .env)

- `S3_BUCKET_NAME` — bucket containing silver paths
- `DYNAMO_DB_GOLD_TABLE` — e.g. `regintel_warning_letters_gold`
- Optional path overrides: `S3_WL_INFO_SILVER_PATH`, `S3_WL_EXTRACTED_METADATA_SILVER_PATH`, `S3_WL_LLM_SILVER_PATH` (defaults in code if unset)

## Lambda IAM (AWS)

The Lambda execution role must have:
- **S3:** `GetObject` on `arn:aws:s3:::S3_BUCKET_NAME/silver/*` (or the bucket used for silver paths).
- **DynamoDB:** `PutItem`, `BatchWriteItem` on the gold table.
- **Pandas:** Attach layer `arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:25` (or equivalent). Set timeout (e.g. 300s) and env vars `S3_BUCKET_NAME`, `DYNAMO_DB_GOLD_TABLE` in the Lambda configuration.

## Deploy (code-only)

From this directory:

```bash
rm -f deployment-package.zip
zip -q deployment-package.zip lambda_function.py
aws lambda update-function-code \
  --function-name regintel_wl_gold_consolidation \
  --zip-file fileb://deployment-package.zip \
  --region us-east-1
```

## Invoke in AWS

One-off:

```bash
aws lambda invoke \
  --function-name regintel_wl_gold_consolidation \
  --region us-east-1 \
  --payload '{}' \
  --cli-binary-format raw-in-base64-out \
  /tmp/gold-out.json && cat /tmp/gold-out.json
```

Or use the pipeline script (step 2 invokes this Lambda):

```bash
./scripts/run_gold_pipeline.sh
```

## Run locally

From repo root (use `.venv`):

```bash
.venv/bin/python src/fda_warning_letters_gold_consolidation/run_local.py
```

Requires `.env` with `S3_BUCKET_NAME`, `DYNAMO_DB_GOLD_TABLE`, and AWS credentials.
