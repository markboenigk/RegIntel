"""
RegIntel Product Normalization Lambda

Reads per-letter product extraction JSON from bronze/products/{letter_id}.json,
resolves each product against openFDA NDC / UDI / Classification APIs,
and writes normalized results to silver/products/{letter_id}.parquet.

Trigger: records with status = 'products_extracted'
Output:  s3://bucket/silver/products/{letter_id}.parquet
Next status: products_normalized
"""
import json
import os
import io
import boto3
import pandas as pd
from datetime import datetime

from openfda_client import resolve_product

BRONZE_PRODUCTS_PREFIX = 'bronze/products'
SILVER_PRODUCTS_PREFIX = 'silver/products'


def fetch_records_by_status(table, status_value):
    """Query the tracking table GSI for all records at the given status."""
    items = []
    try:
        response = table.query(
            IndexName='status-index',
            KeyConditionExpression='#status = :sv',
            ExpressionAttributeNames={'#status': 'status'},
            ExpressionAttributeValues={':sv': status_value}
        )
        items.extend(response['Items'])
        while 'LastEvaluatedKey' in response:
            response = table.query(
                IndexName='status-index',
                KeyConditionExpression='#status = :sv',
                ExpressionAttributeNames={'#status': 'status'},
                ExpressionAttributeValues={':sv': status_value},
                ExclusiveStartKey=response['LastEvaluatedKey']
            )
            items.extend(response['Items'])
        print(f"Found {len(items)} records with status '{status_value}'")
        return items
    except Exception as e:
        print(f"Error fetching records by status: {e}")
        return []


def read_bronze_json(s3_client, bucket_name, warning_letter_id):
    """Read the extracted product JSON from bronze/products/{letter_id}.json."""
    key = f"{BRONZE_PRODUCTS_PREFIX}/{warning_letter_id}.json"
    try:
        resp = s3_client.get_object(Bucket=bucket_name, Key=key)
        return json.loads(resp['Body'].read().decode('utf-8'))
    except Exception as e:
        print(f"  Could not read bronze JSON for {warning_letter_id}: {e}")
        return None


def write_silver_parquet(s3_client, bucket_name, warning_letter_id, normalized_rows):
    """
    Write normalized product records as a flat Parquet file.
    Each row is one product. The 'normalized' dict is JSON-serialised into a string column.
    """
    key = f"{SILVER_PRODUCTS_PREFIX}/{warning_letter_id}.parquet"

    rows = []
    for r in normalized_rows:
        row = {
            'letter_id': warning_letter_id,
            'product_name_raw': r.get('product_name_raw'),
            'product_type_extracted': r.get('product_type_extracted'),
            'match_tier': r.get('match_tier'),
            'match_confidence': r.get('match_confidence'),
            'match_source': r.get('match_source'),
            'normalized_json': json.dumps(r.get('normalized')) if r.get('normalized') else None,
            'unresolved_reason': r.get('unresolved_reason'),
            'normalized_at': datetime.utcnow().isoformat()
        }
        # Flatten top-level normalized fields for easy querying
        norm = r.get('normalized') or {}
        row['product_ndc'] = norm.get('product_ndc')
        row['generic_name'] = norm.get('generic_name')
        row['brand_name_normalized'] = norm.get('brand_name')
        row['labeler_name'] = norm.get('labeler_name')
        row['product_type_normalized'] = norm.get('product_type')
        row['dosage_form'] = norm.get('dosage_form')
        row['route'] = json.dumps(norm.get('route') or [])
        row['pharm_class_epc'] = json.dumps(norm.get('pharm_class_epc') or [])
        row['pharm_class_moa'] = json.dumps(norm.get('pharm_class_moa') or [])
        row['rxcui'] = json.dumps(norm.get('rxcui') or [])
        row['unii'] = norm.get('unii')
        row['substance_class'] = norm.get('substance_class')
        row['application_number'] = norm.get('application_number')
        rows.append(row)

    df = pd.DataFrame(rows) if rows else pd.DataFrame()

    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine='pyarrow')
    s3_client.put_object(
        Bucket=bucket_name,
        Key=key,
        Body=buf.getvalue(),
        ContentType='application/parquet'
    )
    uri = f"s3://{bucket_name}/{key}"
    print(f"  Wrote {uri} ({len(rows)} rows)")
    return uri


def mark_normalized(table, warning_letter_id, silver_s3_path, resolved_count, unresolved_count):
    """Advance tracking record to products_normalized."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression=(
            'SET #status = :status,'
            ' products_silver_s3_path = :s3path,'
            ' products_resolved_count = :resolved,'
            ' products_unresolved_count = :unresolved,'
            ' products_normalized_at = :ts'
        ),
        ExpressionAttributeNames={'#status': 'status'},
        ExpressionAttributeValues={
            ':status': 'products_normalized',
            ':s3path': silver_s3_path,
            ':resolved': resolved_count,
            ':unresolved': unresolved_count,
            ':ts': datetime.utcnow().isoformat()
        }
    )


def mark_error(table, warning_letter_id, error_msg):
    """Log error without advancing status (record retried next run)."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression='SET products_normalization_error = :err, products_normalization_error_at = :ts',
        ExpressionAttributeValues={
            ':err': str(error_msg)[:1000],
            ':ts': datetime.utcnow().isoformat()
        }
    )


def lambda_handler(event, context):
    bucket_name = os.getenv('S3_BUCKET_NAME')
    dynamo_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE', 'regintel_warning_letters_tracking')
    openfda_api_key = os.getenv('OPENFDA_API_KEY')  # Optional — higher rate limit with key
    batch_size = int(event.get('batch_size', os.getenv('BATCH_SIZE', '10')))

    if not bucket_name:
        raise ValueError('S3_BUCKET_NAME is required')

    s3_client = boto3.client('s3')
    dynamodb = boto3.resource('dynamodb', region_name=os.getenv('AWS_DEFAULT_REGION', 'us-east-1'))
    tracking_table = dynamodb.Table(dynamo_table_name)

    records = fetch_records_by_status(tracking_table, 'products_extracted')
    if not records:
        print("No records to process.")
        return {
            'statusCode': 200,
            'body': json.dumps({'message': 'No records to process', 'records_found': 0})
        }

    batch = records[:batch_size]
    print(f"Processing {len(batch)} of {len(records)} available records (batch_size={batch_size})")

    processed = failed = 0

    for item in batch:
        warning_letter_id = item.get('warning_letter_url_id')
        if not warning_letter_id:
            continue

        company_name = item.get('company_name') or ''
        print(f"\nNormalizing {warning_letter_id} (company: {company_name or 'unknown'})")

        bronze_data = read_bronze_json(s3_client, bucket_name, warning_letter_id)
        if bronze_data is None:
            mark_error(tracking_table, warning_letter_id, 'Could not read bronze JSON')
            failed += 1
            continue

        products = bronze_data.get('products') or []
        if not products:
            print(f"  No products to normalize — writing empty silver file")

        try:
            normalized_rows = []
            for product in products:
                print(f"  Resolving: {product.get('product_name_raw')}")
                result = resolve_product(product, company_name, api_key=openfda_api_key or None)
                normalized_rows.append(result)
                if result.get('normalized'):
                    print(f"    -> matched tier={result['match_tier']} confidence={result['match_confidence']}")
                else:
                    print(f"    -> unresolved: {result.get('unresolved_reason')}")

            resolved = sum(1 for r in normalized_rows if r.get('normalized'))
            unresolved = len(normalized_rows) - resolved

            silver_path = write_silver_parquet(s3_client, bucket_name, warning_letter_id, normalized_rows)
            mark_normalized(tracking_table, warning_letter_id, silver_path, resolved, unresolved)
            print(f"  Done: resolved={resolved}, unresolved={unresolved}")
            processed += 1

        except Exception as e:
            print(f"  Error for {warning_letter_id}: {e}")
            mark_error(tracking_table, warning_letter_id, str(e))
            failed += 1

    print(f"\nDone — processed={processed}, failed={failed}")
    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'Product normalization complete',
            'processed': processed,
            'failed': failed,
            'timestamp': datetime.utcnow().isoformat()
        })
    }
