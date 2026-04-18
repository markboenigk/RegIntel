# FDA Warning Letters LLM to Silver Lambda

This Lambda function consolidates the 3 bronze LLM enrichment outputs (summaries, structured insights, citations) into a single silver layer parquet file.

## Overview

**Phase 1.5** of the FDA Warning Letters pipeline:
- Reads 3 bronze parquet files from LLM enrichment
- Joins them on `warning_letter_url_id`
- Uses incremental processing (only processes new/modified files)
- Deduplicates records
- Outputs consolidated silver layer parquet

## Input

### Bronze Layer (S3)
Three separate parquet files:
1. **Summaries**: `bronze/warning-letters/summaries/{date}_warning_letter_summaries.parquet`
   - Fields: `executive_summary`, `key_violations_summary`, `compliance_requirements_summary`, `risk_assessment_summary`

2. **Structured Insights**: `bronze/warning-letters/structured_insights/{date}_warning_letter_structured_insights.parquet`
   - Fields: `company_name`, `letter_date`, `basis_for_violation`, `violations`, `response_deadline`, `required_actions`, `potential_enforcement_actions`

3. **Citations**: `bronze/warning-letters/citations/{date}_warning_letter_citations.parquet`
   - Fields: `cfr_citations`, `fdc_act_citations`, `fdc_act_sections`, `fdc_act_full_citations`, `usc_citations`, `other_regulatory_references`

### DynamoDB
- **Table**: `regintel_warning_letters_tracking`
- **Filter**: Records with status `'llm_enrichment_complete'`

## Processing Logic

1. **Incremental Processing**: Tracks which bronze files have been processed using `_processing_state.json`
2. **Latest Files**: Reads the most recent parquet from each bronze prefix
3. **Outer Join**: Joins all 3 dataframes on `warning_letter_url_id` (outer join to include all records)
4. **Merge with Existing**: Combines with existing silver data
5. **Deduplication**: Removes duplicates based on `warning_letter_url_id`, keeping most recent
6. **Metadata**: Adds `silver_processed_at` timestamp

## Output

### Silver Layer (S3)
**Main File**: `silver/warning-letters/llm_enrichment/fda_warning_letters_llm_enrichment_silver.parquet`

Contains all fields from the 3 bronze sources joined together:
- `warning_letter_url_id` (join key)
- Executive summary fields
- Structured insight fields
- Citation fields
- `silver_processed_at` (processing timestamp)

**Archive**: `silver/warning-letters/llm_enrichment/archive/YYYY/MM/DD/silver_{timestamp}.parquet`

### DynamoDB Updates
Updates status for all processed records:
```
status: 'llm_enrichment_silver_complete'
llm_enrichment_silver_at: ISO timestamp
```

## Lambda Configuration

### Environment Variables
- `S3_BUCKET_NAME` - S3 bucket name (required)
- `S3_WL_SUMMARIES_BRONZE_PATH` - Summaries prefix (default: `bronze/warning-letters/summaries`)
- `S3_WL_INSIGHTS_BRONZE_PATH` - Insights prefix (default: `bronze/warning-letters/structured_insights`)
- `S3_WL_CITATIONS_BRONZE_PATH` - Citations prefix (default: `bronze/warning-letters/citations`)
- `S3_WL_LLM_SILVER_PATH` - Silver output path (default: `silver/warning-letters/llm_enrichment`)
- `DYNAMO_DB_TRACKING_TABLE` - DynamoDB table (default: `regintel_warning_letters_tracking`)

### Recommended Settings
- Memory: 512 MB
- Timeout: 120s (2 minutes)
- Runtime: Python 3.11

### Lambda Layers
- AWS SDK Pandas Layer (includes pandas + pyarrow)

## Incremental Processing

Uses state tracking similar to `fda_info_to_silver`:
- Maintains `_processing_state.json` in silver layer
- Tracks processed files with timestamps
- Only processes new or modified bronze files
- Prevents reprocessing of unchanged data

## Reprocessing (Do Not Delete Silver)

When you re-run LLM enrichment (e.g. after prompt changes or resetting DynamoDB status), **you do not need to delete the silver layer**. This Lambda:

1. Detects **new or modified** bronze parquet files.
2. For each type, reads **all** bronze files under that prefix and the **existing** silver file.
3. **Merges** them (existing silver + all bronze), then **dedupes** by `warning_letter_url_id`, keeping the **newest** row (by `*_generated_at`).
4. Writes the result back to the silver parquet.

So reprocessed letters get new bronze rows; the next run of this Lambda includes those rows, and the merge/dedup step keeps the latest data per letter. Old silver rows for those letters are effectively replaced.

## Company Name: Complete Picture

Company name can come from two places:

- **Info pipeline** (`fda_warning_letters_info_to_silver`): writes `company_name` from FDA metadata into the **DynamoDB** tracking table.
- **LLM core_facts**: extracts company name from the letter text (address block, salutation, etc.); may return `"Not Stated"` when the letter does not state it clearly.

When building the **core_facts** silver file, this Lambda **backfills** `company_name` from DynamoDB whenever the LLM value is missing or `"Not Stated"`. So the silver layer has a complete company name (from FDA metadata) even when the letter text did not yield one.

## Local Testing

1. Create `.env` file:
```bash
S3_BUCKET_NAME=regintel-platform
DYNAMO_DB_TRACKING_TABLE=regintel_warning_letters_tracking
```

2. Run locally:
```bash
cd src/fda_warning_letters_llm_to_silver
python3 run_local.py
```

## Deployment

### CI/CD
Automatically deployed via GitHub Actions on push to main:
- Workflow: `.github/workflows/deploy-wl-llm-to-silver.yml`
- Lambda Name: `regintel_wl_llm_data_to_silver`

### Manual Trigger
Invoke manually via AWS Console or CLI:
```bash
aws lambda invoke \
  --function-name regintel_wl_llm_data_to_silver \
  --region us-east-1 \
  response.json
```

## Verification

Check outputs:
```bash
# Check silver layer file
aws s3 ls s3://$BUCKET/silver/warning-letters/llm_enrichment/

# Check DynamoDB status updates
aws dynamodb scan \
  --table-name regintel_warning_letters_tracking \
  --filter-expression "#s = :status" \
  --expression-attribute-names '{"#s":"status"}' \
  --expression-attribute-values '{":status":{"S":"llm_enrichment_silver_complete"}}' \
  --limit 5
```

Download and inspect:
```bash
aws s3 cp s3://$BUCKET/silver/warning-letters/llm_enrichment/fda_warning_letters_llm_enrichment_silver.parquet ./

python3 << 'EOF'
import pandas as pd
df = pd.read_parquet('fda_warning_letters_llm_enrichment_silver.parquet')
print(f"Records: {len(df)}")
print(f"Columns: {list(df.columns)}")
print(df.head())
EOF
```

## Cost Estimates

Based on 100 warning letters/month:
- Lambda execution: ~$0.02/month
- S3 storage: ~$0.01/month
- **Total**: ~$0.03/month

## Pipeline Flow

```
Bronze Layer (3 files)
  ├─ summaries/*.parquet
  ├─ structured_insights/*.parquet
  └─ citations/*.parquet
           ↓
  [This Lambda - Join & Consolidate]
           ↓
Silver Layer (1 file)
  └─ llm_enrichment/fda_warning_letters_llm_enrichment_silver.parquet
```

## Next Steps

After Phase 1.5:
- **Phase 2**: Gold layer consolidation (join basic info silver + LLM silver, create RAG chunks, FAISS index)
- **Phase 3**: RAG query Lambda for Q&A with Bedrock Claude 3 Haiku
