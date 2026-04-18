"""
RegIntel Product Master Writer Lambda

Reads normalized product Parquet from silver/products/{letter_id}.parquet,
upserts each product into the regintel_products DynamoDB table (aggregating
across all warning letters), and updates the gold table record with denormalized
product arrays for fast dashboard filtering.

Trigger: records with status = 'products_normalized'
Output:  regintel_products DynamoDB table + regintel_warning_letters_gold updates
Next status: products_master_written
"""
import hashlib
import io
import json
import os
import boto3
import pandas as pd
from datetime import datetime
from decimal import Decimal

SILVER_PRODUCTS_PREFIX = 'silver/products'
PRODUCTS_TABLE = 'regintel_products'
GOLD_TABLE = 'regintel_warning_letters_gold'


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


def read_silver_parquet(s3_client, bucket_name, warning_letter_id):
    """Read the normalized product Parquet from silver/products/{letter_id}.parquet."""
    key = f"{SILVER_PRODUCTS_PREFIX}/{warning_letter_id}.parquet"
    try:
        resp = s3_client.get_object(Bucket=bucket_name, Key=key)
        df = pd.read_parquet(io.BytesIO(resp['Body'].read()))
        print(f"  Read {len(df)} normalized product rows from {key}")
        return df
    except Exception as e:
        print(f"  Could not read silver Parquet for {warning_letter_id}: {e}")
        return None


def make_product_id(row):
    """
    Build a stable (product_id, product_id_type) pair using the best available identifier.

    Priority:
      1. product_ndc   — approved drug product; most specific
      2. unii          — FDA substance identifier; covers unapproved compounds
      3. rxcui         — clinical drug name
      4. pubchem_cid   — chemical identity fallback
      5. k_number      — 510(k) cleared device
      6. device_id     — UDI device identifier
      7. synthetic     — sha256 of lowercased product_name_raw (truly unresolved)
    """
    norm_raw = row.get('normalized_json')
    norm = json.loads(norm_raw) if norm_raw else {}

    ndc = row.get('product_ndc')
    if ndc:
        return f"ndc:{ndc}", 'ndc'

    unii = row.get('unii') or norm.get('unii')
    if unii:
        return f"unii:{unii}", 'unii'

    rxcui_raw = row.get('rxcui') or '[]'
    rxcui_list = json.loads(rxcui_raw) if isinstance(rxcui_raw, str) else (rxcui_raw or [])
    if rxcui_list:
        return f"rxcui:{rxcui_list[0]}", 'rxcui'

    pubchem_cid = norm.get('pubchem_cid')
    if pubchem_cid:
        return f"pubchem:{pubchem_cid}", 'pubchem_cid'

    k_number = norm.get('k_number')
    if k_number:
        return f"510k:{k_number}", 'k_number'

    device_id = norm.get('device_identifier')
    if device_id:
        return f"udi:{device_id}", 'device_id'

    raw = (row.get('product_name_raw') or '').strip().lower()
    h = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f"synthetic:{h}", 'synthetic'


def _str_set(values):
    """Return a non-empty set of non-None strings, or None if nothing to add."""
    cleaned = {str(v) for v in values if v is not None and str(v).strip()}
    return cleaned if cleaned else None


def upsert_product(products_table, product_id, product_id_type, row, warning_letter_id, letter_date):
    """
    Upsert one product into regintel_products using ADD for sets and counters
    and SET if_not_exists for first_seen_date.
    """
    norm_raw = row.get('normalized_json')
    norm = json.loads(norm_raw) if norm_raw else {}

    # Collect set values to add
    brand_names = _str_set([norm.get('brand_name'), row.get('brand_name_normalized')])
    dosage_forms = _str_set([norm.get('dosage_form'), row.get('dosage_form')])
    routes_raw = row.get('route') or '[]'
    routes = _str_set(json.loads(routes_raw) if isinstance(routes_raw, str) else routes_raw)
    epc_raw = row.get('pharm_class_epc') or '[]'
    pharm_class_epc = _str_set(json.loads(epc_raw) if isinstance(epc_raw, str) else epc_raw)
    moa_raw = row.get('pharm_class_moa') or '[]'
    pharm_class_moa = _str_set(json.loads(moa_raw) if isinstance(moa_raw, str) else moa_raw)
    rxcui_raw = row.get('rxcui') or '[]'
    rxcui = _str_set(json.loads(rxcui_raw) if isinstance(rxcui_raw, str) else rxcui_raw)
    manufacturers = _str_set([norm.get('labeler_name'), norm.get('company_name')])

    # Build UpdateExpression parts
    set_parts = []
    add_parts = []
    expr_names = {}
    expr_values = {}

    # Always-set scalar fields
    set_parts.append('product_type = :pt')
    expr_values[':pt'] = (row.get('product_type_extracted') or 'unresolved').lower()

    set_parts.append('product_id_type = :idtype')
    expr_values[':idtype'] = product_id_type

    set_parts.append('match_source = :msrc')
    expr_values[':msrc'] = str(row.get('match_source') or 'unresolved')

    generic = norm.get('generic_name') or norm.get('device_name') or norm.get('device_description')
    if generic:
        set_parts.append('generic_name = :gn')
        expr_values[':gn'] = str(generic)

    unii = row.get('unii') or norm.get('unii')
    if unii:
        set_parts.append('unii = :unii')
        expr_values[':unii'] = str(unii)

    substance_class = row.get('substance_class') or norm.get('substance_class')
    if substance_class:
        set_parts.append('substance_class = :sc')
        expr_values[':sc'] = str(substance_class)

    app_num = norm.get('application_number')
    if app_num:
        set_parts.append('application_number = :appnum')
        expr_values[':appnum'] = str(app_num)

    # first_seen_date: only set if not already present
    if letter_date:
        set_parts.append('first_seen_date = if_not_exists(first_seen_date, :fsd)')
        set_parts.append('last_seen_date = :lsd')
        expr_values[':fsd'] = str(letter_date)
        expr_values[':lsd'] = str(letter_date)

    # ADD: StringSet fields — each is guarded so we only add non-empty sets
    set_field_map = {
        'brand_names': brand_names,
        'dosage_forms': dosage_forms,
        'routes': routes,
        'pharm_class_epc': pharm_class_epc,
        'pharm_class_moa': pharm_class_moa,
        'rxcui': rxcui,
        'manufacturers': manufacturers,
        'warning_letter_ids': {warning_letter_id},
    }
    for attr, val_set in set_field_map.items():
        if val_set:
            add_parts.append(f"{attr} :_{attr}")
            expr_values[f':_{attr}'] = val_set

    # ADD: numeric counter
    add_parts.append('warning_letter_count :one')
    expr_values[':one'] = Decimal(1)

    update_expr = ''
    if set_parts:
        update_expr += 'SET ' + ', '.join(set_parts)
    if add_parts:
        update_expr += (' ' if update_expr else '') + 'ADD ' + ', '.join(add_parts)

    kwargs = {
        'Key': {'product_id': product_id},
        'UpdateExpression': update_expr,
        'ExpressionAttributeValues': expr_values,
    }
    if expr_names:
        kwargs['ExpressionAttributeNames'] = expr_names
    products_table.update_item(**kwargs)


def upsert_products_from_df(products_table, df, warning_letter_id, letter_date):
    """Upsert all normalized products for a single warning letter. Returns list of product_ids."""
    product_ids = []
    for _, row in df.iterrows():
        row_dict = row.to_dict()
        pid, pid_type = make_product_id(row_dict)
        try:
            upsert_product(products_table, pid, pid_type, row_dict, warning_letter_id, letter_date)
            product_ids.append(pid)
            print(f"    Upserted {pid}")
        except Exception as e:
            print(f"    Failed to upsert {pid}: {e}")
            product_ids.append(pid)  # Still include in gold update
    return product_ids


def update_gold_table(gold_table, warning_letter_id, df, product_ids):
    """
    Add product summary arrays to the existing gold table record.
    These enable dashboard filtering without a separate join.
    """
    def _col(col):
        return df[col] if col in df.columns else pd.Series(dtype=str)

    product_types = list({r for r in _col('product_type_extracted').dropna().astype(str).tolist()})

    pharm_classes = []
    for val in _col('pharm_class_epc').dropna():
        try:
            classes = json.loads(val) if isinstance(val, str) else val
            pharm_classes.extend(classes)
        except Exception:
            pass
    pharm_classes = list(dict.fromkeys(pharm_classes))

    generic_names = list(dict.fromkeys(
        gn for gn in _col('generic_name').dropna().astype(str).tolist() if gn.strip()
    ))

    gold_table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression=(
            'SET product_ids = :pids,'
            ' product_types = :ptypes,'
            ' pharm_classes = :pclasses,'
            ' product_names_normalized = :pnames,'
            ' products_written_at = :ts'
        ),
        ExpressionAttributeValues={
            ':pids': product_ids,
            ':ptypes': product_types,
            ':pclasses': pharm_classes,
            ':pnames': generic_names,
            ':ts': datetime.utcnow().isoformat()
        }
    )
    print(f"  Updated gold table: {len(product_ids)} product_ids, {len(generic_names)} generic names")


def mark_written(table, warning_letter_id, product_ids_count):
    """Advance tracking record to products_master_written."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression=(
            'SET #status = :status,'
            ' products_master_written_count = :count,'
            ' products_master_written_at = :ts'
        ),
        ExpressionAttributeNames={'#status': 'status'},
        ExpressionAttributeValues={
            ':status': 'products_master_written',
            ':count': product_ids_count,
            ':ts': datetime.utcnow().isoformat()
        }
    )


def mark_error(table, warning_letter_id, error_msg):
    """Log error without advancing status."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression='SET products_master_error = :err, products_master_error_at = :ts',
        ExpressionAttributeValues={
            ':err': str(error_msg)[:1000],
            ':ts': datetime.utcnow().isoformat()
        }
    )


def lambda_handler(event, context):
    bucket_name = os.getenv('S3_BUCKET_NAME')
    dynamo_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE', 'regintel_warning_letters_tracking')
    products_table_name = os.getenv('PRODUCTS_TABLE', PRODUCTS_TABLE)
    gold_table_name = os.getenv('GOLD_TABLE', GOLD_TABLE)
    batch_size = int(event.get('batch_size', os.getenv('BATCH_SIZE', '20')))

    if not bucket_name:
        raise ValueError('S3_BUCKET_NAME is required')

    s3_client = boto3.client('s3')
    dynamodb = boto3.resource('dynamodb', region_name=os.getenv('AWS_DEFAULT_REGION', 'us-east-1'))
    tracking_table = dynamodb.Table(dynamo_table_name)
    products_table = dynamodb.Table(products_table_name)
    gold_table = dynamodb.Table(gold_table_name)

    records = fetch_records_by_status(tracking_table, 'products_normalized')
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

        letter_date = item.get('letter_date') or item.get('posted_date') or item.get('letter_issue_date')
        print(f"\nWriting {warning_letter_id}")

        df = read_silver_parquet(s3_client, bucket_name, warning_letter_id)
        if df is None:
            mark_error(tracking_table, warning_letter_id, 'Could not read silver Parquet')
            failed += 1
            continue

        try:
            product_ids = upsert_products_from_df(products_table, df, warning_letter_id, letter_date)
            update_gold_table(gold_table, warning_letter_id, df, product_ids)
            mark_written(tracking_table, warning_letter_id, len(product_ids))
            print(f"  Completed: {len(product_ids)} product(s)")
            processed += 1
        except Exception as e:
            print(f"  Error: {e}")
            mark_error(tracking_table, warning_letter_id, str(e))
            failed += 1

    print(f"\nDone — processed={processed}, failed={failed}")
    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'Product master write complete',
            'processed': processed,
            'failed': failed,
            'timestamp': datetime.utcnow().isoformat()
        })
    }
