# Convert Parquet to CSV Utility

This utility script (`parquet_to_csv.py`) converts parquet files (summaries, structured insights, and citations) to CSV format for local inspection.

## Usage

### Convert All Types (Latest from S3)

```bash
python parquet_to_csv.py --type all --source s3
```

This will:
- Read the latest parquet files from S3
- Convert summaries, insights, and citations to CSV
- Save them in the current directory

### Convert Specific Type

```bash
# Convert only summaries
python parquet_to_csv.py --type summaries --source s3

# Convert only insights
python parquet_to_csv.py --type insights --source s3

# Convert only citations
python parquet_to_csv.py --type citations --source s3
```

### Convert Specific Date

```bash
# Convert files from a specific date
python parquet_to_csv.py --type all --source s3 --date 2026-01-25
```

### Convert from Local Parquet Files

```bash
# Convert summaries from local file
python parquet_to_csv.py --type summaries --source local --local-file ./path/to/summaries.parquet

# Convert all types from local files
python parquet_to_csv.py --type all --source local \
  --local-file ./summaries.parquet
```

Note: For local files, you'll need to run the command separately for each type.

### Specify Output Directory

```bash
python parquet_to_csv.py --type all --source s3 --output-dir ./csv_exports
```

### Use Specific S3 Key

```bash
python parquet_to_csv.py --type summaries --source s3 \
  --s3-key bronze/warning-letters/summaries/2026-01-25_warning_letter_summaries.parquet
```

## Environment Variables

The script uses the following environment variables (from `.env` file):

- `S3_BUCKET_NAME` - S3 bucket name (required if using S3 source)

You can also override by using `--bucket` argument:

```bash
python parquet_to_csv.py --type all --source s3 --bucket my-bucket-name
```

## Examples

### Example 1: Quick inspection of latest data

```bash
cd src/fda_warning_letters_llm_enrichment
python parquet_to_csv.py --type all --source s3
```

This creates:
- `summaries_latest.csv`
- `structured_insights_latest.csv`
- `citations_latest.csv`

### Example 2: Convert specific date to custom directory

```bash
python parquet_to_csv.py --type all --source s3 \
  --date 2026-01-25 \
  --output-dir ./exports/2026-01-25
```

### Example 3: Convert only citations from S3

```bash
python parquet_to_csv.py --type citations --source s3
```

## Output Files

The script creates CSV files with the following naming:

- **From S3 (latest)**: `{type}_latest.csv`
- **From S3 (specific date)**: `{type}_{date}.csv`
- **From local**: `{type}.csv`

Where `{type}` is one of:
- `summaries`
- `structured_insights`
- `citations`

## Columns in Output

### Summaries CSV
- `warning_letter_url_id`
- `executive_summary`
- `key_violations_summary` (pipe-delimited)
- `compliance_requirements_summary` (pipe-delimited)
- `risk_assessment_summary`
- `summary_generated_at`

### Structured Insights CSV
- `warning_letter_url_id`
- `company_name`
- `letter_date`
- `basis_for_violation`
- `violations` (pipe-delimited)
- `response_deadline`
- `required_actions` (pipe-delimited)
- `potential_enforcement_actions` (pipe-delimited)
- `structured_insights_generated_at`

### Citations CSV
- `warning_letter_url_id`
- `cfr_citations` (pipe-delimited)
- `fdc_act_citations` (JSON string)
- `fdc_act_sections` (pipe-delimited)
- `fdc_act_full_citations` (pipe-delimited)
- `usc_citations` (pipe-delimited)
- `other_regulatory_references` (pipe-delimited)
- `citations_generated_at`

## Requirements

The script requires:
- `boto3` - AWS SDK
- `pandas` - Data manipulation
- `pyarrow` - Parquet file support
- `python-dotenv` - Environment variable loading

All dependencies should be in `requirements.txt`.
