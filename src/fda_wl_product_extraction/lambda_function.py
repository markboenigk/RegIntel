"""
RegIntel Product Extraction Lambda

Reads cleaned warning letter text from S3, extracts structured product information
via an LLM call, and writes per-letter JSON to bronze/products/{letter_id}.json.

Trigger: records with status = 'llm_enrichment_silver_complete'
Output:  s3://bucket/bronze/products/{letter_id}.json
Next status: products_extracted
"""
import json
import os
import boto3
from datetime import datetime
from openai import OpenAI


def _get_openai_api_key():
    """Return the OpenAI API key from Secrets Manager (preferred) or env var."""
    secret_arn = os.getenv('OPENAI_SECRET_ARN')
    if secret_arn:
        client = boto3.client('secretsmanager', region_name=os.getenv('AWS_DEFAULT_REGION', 'us-east-1'))
        secret = client.get_secret_value(SecretId=secret_arn)['SecretString']
        try:
            return json.loads(secret).get('api_key') or json.loads(secret).get('OPENAI_API_KEY')
        except Exception:
            return secret.strip()
    return os.getenv('OPENAI_API_KEY')

PROMPT_VERSION = 'product_extraction_v1'
BRONZE_PRODUCTS_PREFIX = 'bronze/products'

EMBEDDED_PROMPT = """\
You are a regulatory document analyst. Extract ALL products (drugs, devices, biologics,
or other FDA-regulated products) mentioned in this FDA warning letter.

For each product, extract:
- product_name_raw: The exact name as it appears in the letter
- product_type: One of: "drug", "device", "biologic", "dietary_supplement", "cosmetic", "food", "other"
  Use these definitions:
    "drug"              — prescription or OTC pharmaceutical (includes compounded drugs, unapproved new drugs, homeopathic drugs, and products FDA treats as drugs even if marketed as supplements)
    "device"            — medical device, diagnostic instrument, implant, or single-use medical supply
    "biologic"          — blood product, vaccine, tissue/cell-based product, or licensed biological
    "dietary_supplement"— vitamins, minerals, herbs, or botanical supplements NOT classified as a drug by FDA in the letter
    "cosmetic"          — skincare, haircare, or personal care products not regulated as drugs
    "food"              — food, beverage, infant formula, seafood, produce, dairy, or imported food products
    "other"             — tobacco, vape/e-cigarette products, or anything that doesn't fit above categories
- generic_name: Lowercase active ingredient using the official INN (International Nonproprietary Name), e.g., "metformin" from "Metformin HCl Tablets". If uncertain of the exact INN spelling, set to null rather than guessing — a misspelling is worse than null because it blocks downstream matching.
- brand_name: Trade/brand name if identifiable (e.g., "Glucophage"). Null if unknown.
- dosage_form: If mentioned (e.g., "tablet", "injection", "capsule"). Null if not mentioned.
- strength: If mentioned (e.g., "500mg", "10mg/mL"). Null if not mentioned.
- ndc_code: If explicitly mentioned in the letter (rare, but sometimes present). Null if not present.

IMPORTANT RULES:
- Skip any product whose name is redacted. In FDA letters, redacted text appears as "(b)(4)", "(b)(6)", or similar patterns. Do NOT extract "(b)(4)" or similar redaction placeholders as product names.
- If the letter mentions only that a facility makes "drug products" or "OTC products" without naming them, return an empty array.
- Do NOT invent products. Only extract what is explicitly named in the letter.
- Each distinct named product gets its own entry. If multiple strengths are listed for the same product name, create separate entries per strength.

Return a JSON object with a single key "products" whose value is an array of extracted
product objects. If no products are identifiable, return {"products": []}.

WARNING LETTER TEXT:
{cleaned_text}"""


def extract_s3_key(s3_path):
    """Return the S3 key from either a full s3:// URI or a bare key."""
    if not s3_path:
        return ''
    if s3_path.startswith('s3://'):
        path = s3_path[5:]
        slash = path.find('/')
        return path[slash + 1:] if slash != -1 else ''
    return s3_path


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


def load_prompt_template(s3_client, bucket_name, prompt_s3_key):
    """Load the extraction prompt from S3; fall back to the embedded version."""
    try:
        resp = s3_client.get_object(Bucket=bucket_name, Key=prompt_s3_key)
        template = resp['Body'].read().decode('utf-8')
        print(f"Loaded prompt from s3://{bucket_name}/{prompt_s3_key}")
        return template
    except Exception as e:
        print(f"Could not load prompt from S3 ({e}); using embedded fallback")
        return EMBEDDED_PROMPT


def call_llm(openai_client, prompt_template, cleaned_text, warning_letter_id):
    """
    Send cleaned text to GPT-4o-mini and return a list of extracted product dicts.
    Returns None on error (so the caller can mark the record as failed).
    Returns [] when no products are found (valid, letter advances to next stage).
    """
    prompt = prompt_template.replace('{cleaned_text}', cleaned_text)
    try:
        response = openai_client.chat.completions.create(
            model='gpt-4o-mini',
            messages=[
                {
                    'role': 'system',
                    'content': 'You are a regulatory document analyst. Always respond with valid JSON only.'
                },
                {'role': 'user', 'content': prompt}
            ],
            response_format={'type': 'json_object'},
            temperature=0.1,
            max_tokens=4096
        )
        content = response.choices[0].message.content
        parsed = json.loads(content)
        if isinstance(parsed, list):
            products = parsed
        elif isinstance(parsed, dict):
            products = parsed.get('products', [])
        else:
            products = []
        print(f"  Extracted {len(products)} product(s) from {warning_letter_id}")
        return products
    except Exception as e:
        print(f"  LLM error for {warning_letter_id}: {e}")
        return None


def write_bronze_json(s3_client, bucket_name, warning_letter_id, products):
    """Write extracted products to bronze/products/{letter_id}.json and return the S3 URI."""
    key = f"{BRONZE_PRODUCTS_PREFIX}/{warning_letter_id}.json"
    payload = {
        'letter_id': warning_letter_id,
        'extraction_timestamp': datetime.utcnow().isoformat() + 'Z',
        'prompt_version': PROMPT_VERSION,
        'products': products
    }
    s3_client.put_object(
        Bucket=bucket_name,
        Key=key,
        Body=json.dumps(payload, indent=2).encode('utf-8'),
        ContentType='application/json'
    )
    uri = f"s3://{bucket_name}/{key}"
    print(f"  Wrote {uri}")
    return uri


def mark_extracted(table, warning_letter_id, bronze_s3_path, product_count):
    """Advance the tracking record to products_extracted."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression=(
            'SET #status = :status,'
            ' products_bronze_s3_path = :s3path,'
            ' products_extracted_count = :count,'
            ' products_extracted_at = :ts'
        ),
        ExpressionAttributeNames={'#status': 'status'},
        ExpressionAttributeValues={
            ':status': 'products_extracted',
            ':s3path': bronze_s3_path,
            ':count': product_count,
            ':ts': datetime.utcnow().isoformat()
        }
    )


def mark_error(table, warning_letter_id, error_msg):
    """Log an extraction error without advancing the status (record will be retried)."""
    table.update_item(
        Key={'warning_letter_url_id': warning_letter_id},
        UpdateExpression='SET products_extraction_error = :err, products_extraction_error_at = :ts',
        ExpressionAttributeValues={
            ':err': str(error_msg)[:1000],
            ':ts': datetime.utcnow().isoformat()
        }
    )


def lambda_handler(event, context):
    bucket_name = os.getenv('S3_BUCKET_NAME')
    dynamo_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE', 'regintel_warning_letters_tracking')
    openai_api_key = _get_openai_api_key()
    prompt_s3_key = os.getenv('PROMPT_S3_KEY', 'prompts/product_extraction_v1.txt')
    batch_size = int(event.get('batch_size', os.getenv('BATCH_SIZE', '10')))

    if not bucket_name:
        raise ValueError('S3_BUCKET_NAME is required')

    s3_client = boto3.client('s3')
    dynamodb = boto3.resource('dynamodb', region_name=os.getenv('AWS_DEFAULT_REGION', 'us-east-1'))
    tracking_table = dynamodb.Table(dynamo_table_name)
    openai_client = OpenAI(api_key=openai_api_key)

    prompt_template = load_prompt_template(s3_client, bucket_name, prompt_s3_key)

    records = fetch_records_by_status(tracking_table, 'llm_enrichment_silver_complete')
    if not records:
        print("No records to process.")
        return {
            'statusCode': 200,
            'body': json.dumps({'message': 'No records to process', 'records_found': 0})
        }

    batch = records[:batch_size]
    print(f"Processing {len(batch)} of {len(records)} available records (batch_size={batch_size})")

    processed = skipped = failed = 0

    for item in batch:
        warning_letter_id = item.get('warning_letter_url_id')
        if not warning_letter_id:
            skipped += 1
            continue

        cleaned_text_s3_path = item.get('cleaned_text_s3_path', '')
        if not cleaned_text_s3_path:
            print(f"Skipping {warning_letter_id}: no cleaned_text_s3_path")
            skipped += 1
            continue

        s3_key = extract_s3_key(cleaned_text_s3_path)
        print(f"\nProcessing {warning_letter_id}")

        try:
            wl_text = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
        except Exception as e:
            print(f"  S3 read error: {e}")
            mark_error(tracking_table, warning_letter_id, f"S3 read error: {e}")
            failed += 1
            continue

        products = call_llm(openai_client, prompt_template, wl_text, warning_letter_id)
        if products is None:
            mark_error(tracking_table, warning_letter_id, 'LLM extraction failed')
            failed += 1
            continue

        try:
            bronze_path = write_bronze_json(s3_client, bucket_name, warning_letter_id, products)
            mark_extracted(tracking_table, warning_letter_id, bronze_path, len(products))
            processed += 1
        except Exception as e:
            print(f"  Write/update error: {e}")
            mark_error(tracking_table, warning_letter_id, f"Write error: {e}")
            failed += 1

    print(f"\nDone — processed={processed}, skipped={skipped}, failed={failed}")
    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'Product extraction complete',
            'processed': processed,
            'skipped': skipped,
            'failed': failed,
            'timestamp': datetime.utcnow().isoformat()
        })
    }
