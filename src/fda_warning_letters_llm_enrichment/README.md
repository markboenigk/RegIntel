# FDA Warning Letters LLM Enrichment Lambda

This Lambda function processes FDA warning letters and enriches them with LLM-generated summaries, structured insights, and citation extractions.

## Overview

Processes warning letters from DynamoDB with status `'extracted_metadata_stored'` and generates:
1. **Summaries** - Executive summaries, key violations, compliance requirements, risk assessments
2. **Structured Insights** - Company info, violations, deadlines, required actions
3. **Citations** - CFR, FD&C Act, U.S.C., and other regulatory citations

## Phase 1 Fixes (Implemented)

### Bug Fixes
- ✅ Removed hardcoded `[:1]` limit (line 582)
- ✅ Added configurable `batch_size` from event parameter
- ✅ Fixed status overwriting - now tracks individual completion per extraction type
- ✅ Added proper return statement with processing summary

### Status Tracking
Records now track three completion flags:
- `summaries_complete` - Boolean flag for summary generation
- `structured_insights_complete` - Boolean flag for structured extraction
- `citations_complete` - Boolean flag for citation extraction

Final status `'llm_enrichment_complete'` is only set when **all three** extractions succeed.

## Input

### DynamoDB
- **Table**: `regintel_warning_letters_tracking`
- **Filter**: `status = 'extracted_metadata_stored'`
- **Required Field**: `cleaned_text_s3_path`

### Event Parameters
```json
{
  "batch_size": 10  // Optional, defaults to 10
}
```

## Output

### S3 Bronze Layer
Three separate parquet files:

1. **Summaries**
   - Path: `bronze/warning-letters/summaries/{date}_warning_letter_summaries.parquet`
   - Fields: `executive_summary`, `key_violations_summary`, `compliance_requirements_summary`, `risk_assessment_summary`

2. **Structured Insights**
   - Path: `bronze/warning-letters/structured_insights/{date}_warning_letter_structured_insights.parquet`
   - Fields: `company_name`, `letter_date`, `violations`, `response_deadline`, `required_actions`, etc.

3. **Citations**
   - Path: `bronze/warning-letters/citations/{date}_warning_letter_citations.parquet`
   - Fields: `cfr_citations`, `fdc_act_citations`, `usc_citations`, `other_regulatory_references`

### DynamoDB Updates
Individual completion flags:
```
summaries_complete: true/false
summaries_s3_path: s3://...
summaries_generated_at: ISO timestamp

structured_insights_complete: true/false
structured_insights_s3_path: s3://...
structured_insights_generated_at: ISO timestamp

citations_complete: true/false
citations_s3_path: s3://...
citations_generated_at: ISO timestamp
```

Final status (only when all three complete):
```
status: 'llm_enrichment_complete'
llm_enrichment_completed_at: ISO timestamp
```

## Lambda Configuration

### Environment Variables
- `S3_BUCKET_NAME` - S3 bucket for data storage
- `DYNAMO_DB_TRACKING_TABLE` - DynamoDB tracking table name
- `OPENAI_API_KEY` - OpenAI API key for LLM calls

### Recommended Settings
- Memory: 512 MB
- Timeout: 300s (5 minutes)
- Runtime: Python 3.11

### Lambda Layers
- AWS SDK Pandas Layer (includes pandas + pyarrow)

## Local Testing

1. Create `.env` file with environment variables:
```bash
S3_BUCKET_NAME=your-bucket-name
DYNAMO_DB_TRACKING_TABLE=regintel_warning_letters_tracking
OPENAI_API_KEY=sk-...
```

2. Create `test_event.json`:
```json
{
  "batch_size": 2
}
```

3. Run locally:
```bash
cd src/fda_warning_letters_llm_enrichment
python run_local.py
```

## Deployment

Automatically deployed via GitHub Actions on push to main:
- Workflow: `.github/workflows/deploy-wl-llm-enrichment.yml`
- Lambda Name: `regintel_wl_llm_enrichment`

Manual deployment:
```bash
./deploy.sh
```

## Cost Estimates

Based on 100 warning letters/month:
- OpenAI API (GPT-4o-mini): ~$1.20/month
- Lambda execution: ~$0.05/month
- S3 storage: ~$0.02/month
- **Total**: ~$1.27/month

## Next Steps

After Phase 1 completion:
- **Phase 1.5**: Create `fda_warning_letters_llm_to_silver` Lambda to consolidate the 3 bronze outputs into a single silver parquet file
- **Phase 2**: Gold layer consolidation (join silver layers, create RAG chunks, FAISS index)
- **Phase 3**: RAG query Lambda for Q&A

## Monitoring

Check CloudWatch Logs for:
- Processing summary in return value
- Individual extraction completion status
- Failed record tracking
- S3 paths for output files
