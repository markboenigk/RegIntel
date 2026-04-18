# FDA Warning Letters Info to Silver Lambda

## Overview

This AWS Lambda function incrementally processes FDA warning letter information from the bronze layer (CSV files) and transforms it into the silver layer (Parquet format). It implements intelligent incremental processing that only handles new or modified files, tracks processing state, deduplicates records, and maintains data quality through cleaning and standardization.

## Purpose

- Process CSV files from S3 bronze layer incrementally (only new/modified files)
- Transform data from CSV to Parquet format for better performance
- Deduplicate records based on `warning_letter_url_id`
- Clean and standardize data (whitespace, case, missing values)
- Merge new data with existing silver layer data
- Create archive copies of silver layer snapshots
- Update DynamoDB tracking table with processed records

## Architecture Flow

```
1. Identify new/modified bronze CSV files (using processing state)
   ↓
2. Read new bronze CSV files from S3
   ↓
3. Read existing silver Parquet file (if exists)
   ↓
4. Merge new data with existing silver data
   ↓
5. Deduplicate merged data (keep most recent version)
   ↓
6. Clean and standardize data
   ↓
7. Save to silver layer:
   - Main file: fda_warning_letters_silver.parquet
   - Archive: archive/YYYY/MM/DD/silver_TIMESTAMP.parquet
   ↓
8. Update processing state file in S3
   ↓
9. Write to DynamoDB tracking table
```

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `S3_BUCKET_NAME` | S3 bucket name for bronze and silver layers | Yes |
| `S3_WL_INFO_BRONZE_PATH` | S3 path prefix for bronze layer CSV files | Yes |
| `S3_WL_INFO_SILVER_PATH` | S3 path prefix for silver layer Parquet files | Yes |

## Key Functions

### File Management

- **`list_bronze_files(s3_client, bucket_name, bronze_path)`**: Lists all CSV files in bronze layer (excludes state file)
- **`read_csv_from_s3(s3_client, bucket_name, key)`**: Reads a single CSV file from S3 into pandas DataFrame
- **`read_existing_silver(s3_client, bucket_name, silver_path)`**: Reads existing silver Parquet file from S3

### Incremental Processing

- **`get_processing_state(s3_client, bucket_name, silver_path)`**: Loads processing state JSON from S3 to track processed files
- **`update_processing_state(s3_client, bucket_name, silver_path, processed_files)`**: Updates processing state file with newly processed files
- **`get_new_bronze_files(s3_client, bucket_name, bronze_path, silver_path)`**: Identifies files that are new or have been modified since last processing
- **`read_new_bronze_files(s3_client, bucket_name, new_files)`**: Reads only new/modified CSV files and combines them

### Data Processing

- **`merge_with_existing(df_new, df_existing)`**: Combines new data with existing silver data
- **`deduplicate_data(df)`**: Removes duplicate records based on `warning_letter_url_id`, keeping most recent version
- **`clean_data(df)`**: Cleans and standardizes data:
  - Strips whitespace from string columns
  - Converts company names to uppercase
  - Handles missing values in non-critical fields
  - Sorts by `letter_issue_date` (most recent first)

### Storage

- **`save_to_silver(s3_client, df, bucket_name, silver_path)`**: Saves DataFrame as Parquet to:
  - Main file: `fda_warning_letters_silver.parquet`
  - Archive copy: `archive/YYYY/MM/DD/silver_YYYYMMDD_HHMMSS.parquet`
- **`write_to_tracking_table(df, table, columns_to_write)`**: Writes specific columns to DynamoDB tracking table, preserving existing status if updated by another process

## Processing State Tracking

The function maintains a state file (`_processing_state.json`) in the silver layer path to track:
- Which files have been processed
- When each file was last processed
- File modification timestamps
- File sizes

This enables incremental processing:
- New files are automatically detected
- Modified files are re-processed if changed after last processing
- Unchanged files are skipped

### State File Structure

```json
{
  "processed_files": {
    "bronze/path/file1.csv": {
      "last_processed": "2026-01-25T10:30:00",
      "last_modified": "2026-01-25T09:00:00",
      "size": 12345
    }
  },
  "last_updated": "2026-01-25T10:30:00"
}
```

## Deduplication Logic

- **Key Field**: `warning_letter_url_id` (uniquely identifies a warning letter)
- **Strategy**: When duplicates are found, keeps the record with the most recent `source_last_modified` timestamp
- **Result**: Ensures each warning letter appears only once in the silver layer

## Data Cleaning Operations

1. **Whitespace Removal**: Strips leading/trailing whitespace from all string columns
2. **Company Name Standardization**: Converts `company_name` to uppercase for consistency
3. **Missing Value Handling**: 
   - `response_letter`: Filled with "Not Available" if missing
   - `closeout_letter`: Filled with "Not Available" if missing
4. **Date Normalization**: Converts `posted_date` and `letter_issue_date` to timezone-naive date objects
5. **Sorting**: Orders records by `letter_issue_date` (most recent first)

## Input Requirements

### Bronze Layer CSV Files

- **Format**: CSV files with UTF-8 encoding
- **Location**: S3 path specified by `S3_WL_INFO_BRONZE_PATH`
- **Required Columns**: 
  - `warning_letter_url_id` (primary key)
  - `company_name`
  - `subject`
  - `warning_letter_url`
  - `posted_date`
  - `letter_issue_date`
- **Optional Columns**: `response_letter`, `closeout_letter`, and others

### Date Column Handling

The function normalizes date columns (`posted_date`, `letter_issue_date`) to:
- Timezone-aware datetime (UTC) during processing
- Timezone-naive date objects for storage
- Prevents timezone mixing issues when merging data

## Output Locations

### Main Silver File
- **Path**: `{S3_WL_INFO_SILVER_PATH}/fda_warning_letters_silver.parquet`
- **Format**: Parquet
- **Content**: Complete deduplicated and cleaned dataset
- **Update**: Overwritten on each successful run

### Archive Files
- **Path**: `{S3_WL_INFO_SILVER_PATH}/archive/YYYY/MM/DD/silver_YYYYMMDD_HHMMSS.parquet`
- **Format**: Parquet
- **Content**: Snapshot of silver layer at processing time
- **Purpose**: Historical record for audit and recovery

### Processing State File
- **Path**: `{S3_WL_INFO_SILVER_PATH}/_processing_state.json`
- **Format**: JSON
- **Content**: Tracking information for processed files

## DynamoDB Updates

The function writes the following columns to the tracking table (`regintel_warning_letters_tracking`):

| Column | Description |
|--------|-------------|
| `warning_letter_url_id` | Primary key |
| `company_name` | Company name (uppercase) |
| `subject` | Warning letter subject |
| `warning_letter_url` | URL to warning letter |
| `posted_date` | Date warning letter was posted |
| `letter_issue_date` | Date warning letter was issued |
| `source_last_modified` | Last modified timestamp of source file |
| `status` | Processing status (set to `'info_ingested'`) |

### Status Preservation

The function preserves existing status in DynamoDB if it has been updated by another process:
- If existing status is not `'info_ingested'`, it is preserved
- Only sets status to `'info_ingested'` if no other status exists

## Metadata Columns Added

During processing, the function adds metadata columns:

- **`source_file`**: S3 key of the source CSV file
- **`source_last_modified`**: Last modified timestamp of source file
- **`processed_at`**: ISO timestamp when record was processed

## Dependencies

```python
boto3          # AWS SDK for Python
pandas         # Data manipulation
pyarrow        # Parquet file support
```

## Error Handling

- **Missing Environment Variables**: Raises `ValueError` with descriptive message
- **S3 Read Errors**: Logs error and returns empty DataFrame (graceful degradation)
- **Processing State Errors**: Falls back to empty state (treats all files as new)
- **Date Parsing Errors**: Uses `errors='coerce'` to handle invalid dates gracefully
- **DynamoDB Errors**: Logs warnings but continues processing other records

## Return Value

### Success Response

```json
{
  "statusCode": 200,
  "body": {
    "message": "Silver layer processing completed successfully",
    "new_files_processed": 5,
    "new_records": 150,
    "existing_records": 1000,
    "total_records_after_merge": 1150,
    "final_silver_records": 1100,
    "duplicates_removed": 50,
    "s3_upload": {
      "success": true,
      "bucket": "bucket-name",
      "main_file": "silver/path/fda_warning_letters_silver.parquet",
      "archive_file": "silver/path/archive/2026/01/25/silver_20260125_103000.parquet",
      "record_count": 1100,
      "size_mb": 2.5,
      "format": "parquet"
    },
    "timestamp": "2026-01-25T10:30:00"
  }
}
```

### No New Files Response

```json
{
  "statusCode": 200,
  "body": {
    "message": "No new bronze files to process",
    "record_count": 0,
    "timestamp": "2026-01-25T10:30:00"
  }
}
```

### Error Response

```json
{
  "statusCode": 500,
  "body": {
    "error": "Error message",
    "message": "Silver layer processing failed",
    "timestamp": "2026-01-25T10:30:00"
  }
}
```

## Processing Steps

The lambda handler executes 9 sequential steps:

1. **Identify New Files**: Compares bronze files against processing state
2. **Read New Files**: Loads new/modified CSV files from S3
3. **Read Existing Silver**: Loads current silver Parquet file (if exists)
4. **Merge Data**: Combines new and existing data
5. **Deduplicate**: Removes duplicates, keeping most recent
6. **Clean Data**: Standardizes and cleans data
7. **Save to Silver**: Writes main file and archive copy
8. **Update State**: Records processed files in state file
9. **Update DynamoDB**: Writes records to tracking table

## Notes

- **Incremental Processing**: Only processes files that are new or have been modified, making it efficient for large datasets
- **Idempotent**: Can be run multiple times safely; state tracking prevents reprocessing unchanged files
- **Archive Strategy**: Creates timestamped archive copies for historical tracking and recovery
- **Batch Processing**: Processes all new files in a single invocation
- **Timezone Handling**: Normalizes all dates to UTC then removes timezone to avoid mixing issues
- **Memory Efficient**: Processes files one at a time and uses in-memory buffers for Parquet conversion
