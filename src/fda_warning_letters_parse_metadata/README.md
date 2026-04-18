# FDA Warning Letters Parse Metadata Lambda

## Overview

This AWS Lambda function extracts structured metadata from FDA warning letter text files stored in S3. It processes raw warning letter documents, identifies key sections, extracts metadata fields, and stores both cleaned text and structured metadata back to S3. The function also updates DynamoDB tracking records to reflect processing status.

## Purpose

- Parse FDA warning letter text files from S3
- Extract structured metadata (recipient, product, delivery method, issuing office, etc.)
- Validate document structure and text block ordering
- Store cleaned text content in S3 silver layer
- Save extracted metadata as Parquet files in S3 bronze layer
- Update DynamoDB tracking table with processing status

## Architecture Flow

```
1. Fetch records from DynamoDB (status = 'raw_files_stored')
   ↓
2. For each record:
   - Read raw text file from S3
   - Identify text block positions (delivery method, product, recipient, etc.)
   - Validate text block order
   - Extract structured metadata
   - Clean and store warning letter content to S3
   ↓
3. Aggregate all extracted data into DataFrame
   ↓
4. Save metadata as Parquet file to S3 bronze layer
   ↓
5. Update DynamoDB records with new status and S3 paths
```

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `DYNAMO_DB_TRACKING_TABLE` | DynamoDB table name for tracking warning letter processing status | Yes |
| `S3_BUCKET_NAME` | S3 bucket name for storing input/output files | Yes |

## Key Functions

### Core Processing Functions

- **`lambda_handler(event, context)`**: Main entry point that orchestrates the entire extraction process
- **`fetch_records_by_status(table, status_value)`**: Retrieves all DynamoDB records with a specific status (handles pagination)
- **`extract_s3_key(s3_path)`**: Extracts S3 key from either full URI (`s3://bucket/key`) or just the key

### Text Block Identification

- **`identify_text_block_positions(lines, text_block_identifier, case_sensitive)`**: Finds the position of text blocks in the document using substring or regex matching
- **`check_text_block_order(text_block_positions, text_block_dict, warning_letter_id)`**: Validates that text blocks appear in the expected sequential order

### Content Extraction Functions

- **`get_content_between_text_blocks(position_1, position_2, lines)`**: Extracts text content between two identified block positions
- **`get_delivery_method_content(content)`**: Parses delivery method and reference number
- **`get_product_content(content)`**: Extracts product information (returns list)
- **`get_recipient_content(content)`**: Extracts recipient details including:
  - Recipient name and title
  - Company name
  - Address lines
  - Country
  - Email addresses (supports markdown links and plain text)
- **`get_issuing_office_content(content)`**: Extracts issuing office name

### Utility Functions

- **`clean_line(line)`**: Removes markdown links and trims whitespace
- **`store_text_in_s3(s3_client, bucket_name, warning_letter_id, text_content)`**: Stores cleaned text to S3 silver layer
- **`save_to_parquet(s3_client, df, bucket_name, path)`**: Saves DataFrame as Parquet file to S3

## Text Block Structure

The function identifies the following text blocks in order:

1. **start_page**: "WARNING LETTER" (case-sensitive)
2. **delivery_method**: Regex pattern `(?i)delivery\s+method\s*:`
3. **product**: Regex pattern `(?i)product\s*:`
4. **recipient**: Regex pattern `(?i)recipient\s*:`
5. **issuing_office**: Regex pattern `(?i)issuing\s+office\s*:`
6. **start_wl_content**: Regex pattern `(?i)\*\*warning\s+letter\*\*`
7. **end_wl_content**: Regex pattern `(?i)sincerely`
8. **current_of_date**: Regex pattern `(?i)\*\s*##\s+content\s+current\s+as\s+of\s*:`
9. **feedback**: Regex pattern `(?i)\*\s*\[FDA\s+Archive\]\(/about-fda/about-website/fdagov-archive\)`

## Extracted Metadata Fields

The function extracts the following fields for each warning letter:

| Field | Type | Description |
|-------|------|-------------|
| `warning_letter_url_id` | string | Unique identifier for the warning letter |
| `order_valid` | boolean | Whether text blocks are in correct order |
| `delivery_method` | string | Method of delivery (e.g., "via email") |
| `reference_number` | string | Reference number from delivery method section |
| `product` | string | Pipe-separated list of products (e.g., "Product 1\|Product 2") |
| `recipient_name` | string | Name of the recipient |
| `recipient_title` | string | Title of the recipient |
| `company_name` | string | Company name |
| `address_lines` | string | Pipe-separated address lines |
| `country` | string | Country name |
| `emails` | string | Pipe-separated email addresses |
| `issuing_office` | string | FDA office that issued the warning letter |

## Data Quality Checks

### Order Validation

The function performs a data quality check to ensure text blocks appear in the expected sequential order. If blocks are out of order:
- `order_valid` is set to `False`
- All extracted metadata fields are set to `None`
- Warning messages are logged

## Input Requirements

### DynamoDB Record Structure

Each record must have:
- `warning_letter_url_id`: Unique identifier
- `status`: Must be `'raw_files_stored'` to be processed
- `text_s3_path` or `text_s3_key`: S3 location of raw text file (supports both full URI and key)

### S3 Text File Format

- UTF-8 encoded text files
- Contains structured sections with identifiable markers
- May include markdown formatting (links, bold text)

## Output Locations

### Cleaned Text Files
- **Path**: `silver/warning-letters/clean_text/{date}_{warning_letter_id}_cleaned.txt`
- **Content**: Cleaned warning letter content (between "**WARNING LETTER**" and "Sincerely")
- **Metadata**: Includes document_id, document_type, layer, format, uploaded_at

### Extracted Metadata
- **Path**: `bronze/warning-letters/extracted_metadata/{date}_warning_letter_extracted_metadata.parquet`
- **Format**: Parquet file containing all extracted metadata fields
- **Content**: DataFrame with one row per warning letter

### DynamoDB Updates

For each processed record, the function updates:
- `extracted_metadata_s3_path`: Full S3 URI to the Parquet metadata file
- `cleaned_text_s3_path`: Full S3 URI to the cleaned text file
- `status`: Updated to `'extracted_metadata_stored'`

## Dependencies

```python
boto3          # AWS SDK for Python
pandas         # Data manipulation
pyarrow        # Parquet file support
```

## Error Handling

- Missing `warning_letter_url_id`: Record is skipped with warning
- Missing S3 key/path: Record is skipped with warning
- Invalid text block order: Metadata extraction skipped, fields set to None
- S3 errors: Exceptions are raised and logged
- DynamoDB update failures: Counted and logged, processing continues

## Processing Logic

1. **Batch Processing**: Processes all records with status `'raw_files_stored'` in a single invocation
2. **Order Validation**: Only extracts metadata if text blocks are in correct order
3. **List Handling**: Multi-value fields (products, address_lines, emails) are stored as pipe-separated strings
4. **Markdown Cleaning**: Removes markdown link syntax `[text](url)` from extracted content
5. **Country Detection**: Supports 40+ countries for recipient and issuing office parsing

## Return Value

Returns HTTP 200 response with:
```json
{
  "statusCode": 200,
  "body": {
    "message": "Hello World!",
    "function_name": "<lambda_function_name>",
    "event_received": true
  }
}
```

## Notes

- The function processes records in memory and creates a single Parquet file per invocation
- All records share the same `extracted_metadata_s3_path` (points to the batch Parquet file)
- Individual `cleaned_text_s3_path` values are unique per warning letter
- The function uses pagination when scanning DynamoDB to handle large result sets
