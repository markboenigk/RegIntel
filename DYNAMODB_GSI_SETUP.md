# DynamoDB GSI Setup Instructions

## Overview
This document describes the Global Secondary Index (GSI) required for efficient status-based queries in the RegIntel warning letters tracking table.

## Required GSI Configuration

### GSI Details
- **Index Name:** `status-index`
- **Partition Key:** `status` (String)
- **Projection Type:** ALL (includes all attributes)
- **Provisioned Capacity:** Match table settings (or use On-Demand)

### Why This GSI is Required
The Lambda functions query DynamoDB records by status value (e.g., `info_ingested`, `raw_files_stored`, `extracted_metadata_stored`). Without a GSI, the code must scan the entire table and filter on the client side, which:
- Consumes read capacity units for EVERY item in the table
- Increases Lambda execution time and costs
- Wastes ~99% of read units when only a small subset of records match the status

With the GSI, queries only read items matching the specific status value, reducing costs by ~99%.

## Setup Methods

### Option 1: AWS Console (Easiest)

1. Open the AWS DynamoDB console
2. Navigate to your table: `regintel_warning_letters_tracking`
3. Go to the **Indexes** tab
4. Click **Create index**
5. Configure the index:
   - **Partition key:** `status` (type: String)
   - **Index name:** `status-index`
   - **Attribute projections:** All
6. Click **Create index**
7. Wait for the index to become **ACTIVE** (may take several minutes)

### Option 2: AWS CLI

```bash
aws dynamodb update-table \
    --table-name regintel_warning_letters_tracking \
    --attribute-definitions AttributeName=status,AttributeType=S \
    --global-secondary-index-updates \
    '[{
        "Create": {
            "IndexName": "status-index",
            "KeySchema": [
                {
                    "AttributeName": "status",
                    "KeyType": "HASH"
                }
            ],
            "Projection": {
                "ProjectionType": "ALL"
            },
            "ProvisionedThroughput": {
                "ReadCapacityUnits": 5,
                "WriteCapacityUnits": 5
            }
        }
    }]'
```

**Note:** If your table uses On-Demand billing, omit the `ProvisionedThroughput` section.

### Option 3: CloudFormation/Terraform

If you manage infrastructure as code, add the GSI to your DynamoDB table definition:

#### CloudFormation Example:
```yaml
GlobalSecondaryIndexes:
  - IndexName: status-index
    KeySchema:
      - AttributeName: status
        KeyType: HASH
    Projection:
      ProjectionType: ALL
    ProvisionedThroughput:
      ReadCapacityUnits: 5
      WriteCapacityUnits: 5
```

#### Terraform Example:
```hcl
resource "aws_dynamodb_table" "tracking_table" {
  name = "regintel_warning_letters_tracking"
  
  global_secondary_index {
    name            = "status-index"
    hash_key        = "status"
    projection_type = "ALL"
    read_capacity   = 5
    write_capacity  = 5
  }
}
```

## Verification

After creating the GSI, verify it's active:

```bash
aws dynamodb describe-table \
    --table-name regintel_warning_letters_tracking \
    --query 'Table.GlobalSecondaryIndexes[?IndexName==`status-index`]'
```

You should see output showing the index status as `ACTIVE`.

## Impact on Lambda Functions

The following Lambda functions have been updated to use this GSI:
- `fda_warning_letters_download` - Queries for records with status = `info_ingested`
- `fda_warning_letters_parse_metadata` - Queries for records with status = `raw_files_stored`
- `fda_warning_letters_llm_enrichment` - Queries for records with status = `extracted_metadata_stored`

**IMPORTANT:** The Lambda functions will fail with a `ValidationException` if the GSI does not exist. Create the GSI before deploying the updated Lambda code.

## Cost Considerations

### Before GSI (Scan Operation)
- For 10,000 items with 100 matching status: **10,000 read units consumed**
- For 50,000 items with 500 matching status: **50,000 read units consumed**

### After GSI (Query Operation)
- For 10,000 items with 100 matching status: **~100 read units consumed** (99% reduction)
- For 50,000 items with 500 matching status: **~500 read units consumed** (99% reduction)

### GSI Storage Costs
The GSI will duplicate all table data, effectively doubling storage costs. However, this is typically a small cost compared to the read capacity savings.

## Rollback Plan

If you need to remove the GSI:

```bash
aws dynamodb update-table \
    --table-name regintel_warning_letters_tracking \
    --global-secondary-index-updates \
    '[{
        "Delete": {
            "IndexName": "status-index"
        }
    }]'
```

Then revert the Lambda functions to use `table.scan()` instead of `table.query()`.

---

## Gold Table: posted_date_index (Dashboard API)

The Dashboard API Lambda lists letters from the gold table sorted by `posted_date`. This requires a GSI on `regintel_warning_letters_gold`.

### GSI Details
- **Table:** `regintel_warning_letters_gold`
- **Index Name:** `posted_date_index`
- **Partition Key:** `gsi_pk` (String) — gold consolidation writes `"ALL"` for every item
- **Sort Key:** `posted_date` (String) — use ISO date format `YYYY-MM-DD` for correct sort and range queries
- **Projection Type:** ALL

### Why This GSI is Required
The Dashboard API queries all letters in one partition (`gsi_pk = 'ALL'`) ordered by `posted_date` (newest first by default) and optionally filters by date range via `KeyConditionExpression`. Without the GSI, the Lambda would have to scan the entire table and sort in memory.

### Prerequisites
- The gold table must exist. Create it manually or via IaC if needed (partition key: `warning_letter_url_id` (String)).
- Gold consolidation Lambda must write both `gsi_pk = 'ALL'` and `posted_date` (string, e.g. `YYYY-MM-DD`) on each item.

### Option 1: AWS Console

1. Open the AWS DynamoDB console
2. Navigate to the table: `regintel_warning_letters_gold`
3. Go to the **Indexes** tab
4. Click **Create index**
5. Configure:
   - **Partition key:** `gsi_pk` (String)
   - **Sort key:** `posted_date` (String)
   - **Index name:** `posted_date_index`
   - **Attribute projections:** All
6. Click **Create index** and wait for status **ACTIVE**

### Option 2: AWS CLI

```bash
aws dynamodb update-table \
    --table-name regintel_warning_letters_gold \
    --attribute-definitions \
        AttributeName=gsi_pk,AttributeType=S \
        AttributeName=posted_date,AttributeType=S \
    --global-secondary-index-updates \
    '[{
        "Create": {
            "IndexName": "posted_date_index",
            "KeySchema": [
                {"AttributeName": "gsi_pk", "KeyType": "HASH"},
                {"AttributeName": "posted_date", "KeyType": "RANGE"}
            ],
            "Projection": {"ProjectionType": "ALL"}
        }
    }]'
```

If the table uses On-Demand billing, no ProvisionedThroughput is needed. If provisioned, add something like:
`"ProvisionedThroughput": {"ReadCapacityUnits": 5, "WriteCapacityUnits": 5}` inside the `"Create"` block.

### Verification

```bash
aws dynamodb describe-table \
    --table-name regintel_warning_letters_gold \
    --query 'Table.GlobalSecondaryIndexes[?IndexName==`posted_date_index`]'
```

### Impact
- **fda_dashboard_api** Lambda uses this index for `GET /api/letters` (paginated, sort by posted_date, optional date range). Create the GSI before deploying or invoking the Dashboard API.
