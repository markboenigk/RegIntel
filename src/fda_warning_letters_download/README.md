# FDA Warning Letters Download Lambda

## Overview

This AWS Lambda function downloads HTML content from FDA warning letter web pages, converts it to plain text, and stores both formats in S3 bronze layer. It processes records from DynamoDB tracking table and updates them with S3 paths and processing status.

## Purpose

- Download HTML content from FDA warning letter pages
- Convert HTML to plain text using html2text
- Store both HTML and text versions in S3 bronze layer
- Update DynamoDB tracking table with S3 paths and status

## Architecture Flow

```
1. Fetch records from DynamoDB (status = 'info_ingested')
   ↓
2. For each record:
   - Download HTML from FDA website
   - Convert HTML to plain text
   - Store HTML in S3 bronze/html layer
   - Store text in S3 bronze/text layer
   - Update DynamoDB with S3 paths
   ↓
3. Return processing summary with success/error counts
```

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `DYNAMO_DB_TRACKING_TABLE` | DynamoDB table name for tracking warning letter processing | Yes |
| `S3_BUCKET_NAME` | S3 bucket name for storing HTML and text files | Yes |

## Key Functions

### Core Functions

- **`lambda_handler(event, context)`**: Main entry point that orchestrates the download and storage process
- **`fetch_records_by_status(table, status_value)`**: Retrieves all DynamoDB records with a specific status (handles pagination)
- **`fetch_warning_letter_page(url)`**: Downloads HTML content from FDA website with proper headers
- **`store_html_in_s3(s3_client, bucket_name, warning_letter_id, html_content)`**: Stores raw HTML in S3 bronze layer
- **`store_text_in_s3(s3_client, bucket_name, warning_letter_id, text_content)`**: Stores converted text in S3 bronze layer

## Processing Logic

### Input Status
- Processes records with status: `'info_ingested'`

### Output Status
- Updates status to: `'raw_files_stored'`

### URL Construction
- Constructs full URL by prepending `https://www.fda.gov/` to `warning_letter_url` from DynamoDB

## HTML to Text Conversion

Uses `html2text` library with configuration:
- **Links**: Preserved (not ignored)
- **Images**: Ignored
- **Output**: Plain text with markdown-style formatting

## S3 Storage Structure

### HTML Files
- **Path**: `bronze/warning-letters/html/{date}_{warning_letter_id}.html`
- **Content-Type**: `text/html`
- **Metadata**: document_id, document_type, layer, format, uploaded_at

### Text Files
- **Path**: `bronze/warning-letters/text/{date}_{warning_letter_id}.txt`
- **Content-Type**: `text/plain`
- **Metadata**: document_id, document_type, layer, format, uploaded_at

## DynamoDB Updates

For each successfully processed record, updates:
- `html_s3_path`: Full S3 URI to HTML file
- `text_s3_path`: Full S3 URI to text file
- `bronze_file_stored_at`: ISO timestamp when files were stored
- `status`: Updated to `'raw_files_stored'`

## Error Handling

- **HTTP Errors**: Raises exception if page fetch fails (timeout: 30 seconds)
- **S3 Errors**: Raises exception if storage fails
- **Individual Failures**: Errors are logged but don't stop processing of other records
- **Error Tracking**: All errors are collected and returned in response

## HTTP Request Configuration

Uses browser-like headers to avoid blocking:
- **User-Agent**: Chrome browser user agent
- **Accept**: HTML/XML content types
- **Accept-Language**: English (US)
- **Connection**: Keep-alive
- **Timeout**: 30 seconds

## Dependencies

```python
boto3          # AWS SDK for Python
requests       # HTTP library for downloading pages
html2text      # HTML to text conversion
```

## Return Value

### Success Response

```json
{
  "statusCode": 200,
  "body": {
    "status": "success",
    "summary": {
      "total_records_found": 10,
      "processed_count": 10,
      "success_count": 9,
      "error_count": 1
    },
    "processed_items": [
      {
        "warning_letter_id": "example-id",
        "html_s3_path": "s3://bucket/bronze/warning-letters/html/2026-01-25_example-id.html",
        "text_s3_path": "s3://bucket/bronze/warning-letters/text/2026-01-25_example-id.txt",
        "status": "raw_files_stored"
      }
    ],
    "errors": [
      {
        "warning_letter_id": "failed-id",
        "error": "Error message"
      }
    ],
    "timestamp": "2026-01-25T10:30:00"
  }
}
```

## Processing Statistics

The function tracks and returns:
- **total_records_found**: Total records with status 'info_ingested'
- **processed_count**: Number of records attempted
- **success_count**: Number of successfully processed records
- **error_count**: Number of failed records

## Notes

- **Batch Processing**: Processes all records with status 'info_ingested' in a single invocation
- **Idempotent**: Can be run multiple times; only processes records with 'info_ingested' status
- **Error Resilience**: Individual record failures don't stop processing of other records
- **Date-based Organization**: Files are organized by date in S3 paths for easier management
- **Pagination Support**: Handles DynamoDB pagination when scanning large result sets
