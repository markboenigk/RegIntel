"""
FDA Warning Letters Gold Consolidation Lambda
Reads all 8 silver parquet sources, joins on warning_letter_url_id,
and writes denormalized records to the DynamoDB gold table.
Runs independently — not part of the main pipeline status chain.
"""
import hashlib
import json
import os
import io
import boto3
import pandas as pd
import pyarrow.parquet as pq
from datetime import datetime
from decimal import Decimal
import logging
import math

from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SILVER_SOURCES = {
    'info': {
        'path_env': 'S3_WL_INFO_SILVER_PATH',
        'default': 'silver/warning-letters/info',
        'filename': 'fda_warning_letters_silver.parquet',
    },
    'extracted_metadata': {
        'path_env': 'S3_WL_EXTRACTED_METADATA_SILVER_PATH',
        'default': 'silver/warning-letters/extracted_metadata',
        'filename': 'extracted_metadata.parquet',
    },
    'summaries': {
        'path_env': 'S3_WL_LLM_SILVER_PATH',
        'default': 'silver/warning-letters/llm_enrichment',
        'filename': 'output/summaries.parquet',
    },
    'core_facts': {
        'path_env': 'S3_WL_LLM_SILVER_PATH',
        'default': 'silver/warning-letters/llm_enrichment',
        'filename': 'output/core_facts.parquet',
    },
    'violations': {
        'path_env': 'S3_WL_LLM_SILVER_PATH',
        'default': 'silver/warning-letters/llm_enrichment',
        'filename': 'output/violations.parquet',
    },
    'citations': {
        'path_env': 'S3_WL_LLM_SILVER_PATH',
        'default': 'silver/warning-letters/llm_enrichment',
        'filename': 'output/citations.parquet',
    },
    'regulatory_intel': {
        'path_env': 'S3_WL_LLM_SILVER_PATH',
        'default': 'silver/warning-letters/llm_enrichment',
        'filename': 'output/regulatory_intel.parquet',
    },
}

PIPE_DELIMITED_FIELDS = [
    'product', 'address_lines', 'emails',
    'key_violations_summary', 'compliance_requirements_summary',
    'cfr_citations', 'fdc_act_full_citations', 'usc_citations',
    'other_regulatory_references', 'cited_guidance_documents',
    'contamination_types', 'enforcement_escalation_indicators',
    'product_names', 'prior_violation_references',
    # Product normalization columns (8th silver source)
    'product_ids', 'product_types', 'pharm_classes', 'product_names_normalized',
]

VIOLATIONS_NESTED_FIELDS = [
    'violations', 'required_actions', 'potential_enforcement_actions',
    'specific_data_evidence', 'company_response_summary',
    'fda_assessment_of_response', 'response_gaps_identified',
    'current_remediation_status', 'outstanding_issues',
]

# Fields to drop from the gold item (processing metadata, not useful for dashboard)
DROP_FIELDS = [
    'source_file', 'source_last_modified', 'processed_at',
    'silver_processed_at', 'order_valid',
    'summary_generated_at', 'core_facts_generated_at',
    'violations_generated_at', 'citations_generated_at',
    'regulatory_intel_generated_at',
    'text_s3_key', 'text_s3_path',
]


def make_product_id(row_dict):
    """
    Derive a stable product_id from a normalized product row.
    Priority: ndc -> unii -> rxcui -> pubchem_cid -> k_number -> device_identifier -> synthetic.
    Must match fda_wl_product_master_writer logic so gold product_ids align with
    regintel_products PK values for cross-table Dashboard API joins.
    """
    norm = json.loads(row_dict.get('normalized_json') or 'null') or {}
    ndc = row_dict.get('product_ndc')
    if ndc:
        return f"ndc:{ndc}"
    unii = row_dict.get('unii') or norm.get('unii')
    if unii:
        return f"unii:{unii}"
    rxcui_raw = row_dict.get('rxcui') or '[]'
    rxcui_list = json.loads(rxcui_raw) if isinstance(rxcui_raw, str) else (rxcui_raw or [])
    if rxcui_list:
        return f"rxcui:{rxcui_list[0]}"
    if norm.get('pubchem_cid'):
        return f"pubchem:{norm['pubchem_cid']}"
    if norm.get('k_number'):
        return f"510k:{norm['k_number']}"
    if norm.get('device_identifier'):
        return f"udi:{norm['device_identifier']}"
    raw = (row_dict.get('product_name_raw') or '').strip().lower()
    return f"synthetic:{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def read_silver_products_prefix(s3_client, bucket_name, prefix):
    """
    Load all per-letter product parquets from silver/products/ and concatenate.
    Unlike the 7 monolithic silver sources, products are written one file per letter.
    Returns empty DataFrame if no files exist (graceful degradation).
    """
    prefix = prefix.rstrip('/') + '/'
    frames = []
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
            for obj in page.get('Contents', []):
                if not obj['Key'].endswith('.parquet'):
                    continue
                try:
                    resp = s3_client.get_object(Bucket=bucket_name, Key=obj['Key'])
                    df = pq.ParquetFile(io.BytesIO(resp['Body'].read())).read().to_pandas()
                    frames.append(df)
                except Exception as e:
                    logger.warning(f"Could not read product file {obj['Key']}: {e}")
    except Exception as e:
        logger.warning(f"Could not list silver/products prefix ({prefix}): {e}")
        return pd.DataFrame()

    if not frames:
        logger.warning(f"No parquet files found under {prefix} — products column will be empty")
        return pd.DataFrame()

    result = pd.concat(frames, ignore_index=True)
    logger.info(f"Loaded {len(result)} product rows from {len(frames)} letter files under {prefix}")
    return result


def aggregate_products(df_products):
    """
    Aggregate per-product rows (one row per product per letter) into one row per letter.
    Outputs pipe-delimited string columns so they slot into PIPE_DELIMITED_FIELDS unchanged.

    Returns DataFrame with columns:
      warning_letter_url_id, product_ids, product_types,
      pharm_classes, product_names_normalized
    """
    if df_products.empty or 'letter_id' not in df_products.columns:
        return pd.DataFrame()

    rows = []
    for letter_id, grp in df_products.groupby('letter_id'):
        product_ids = list(dict.fromkeys(
            make_product_id(r.to_dict()) for _, r in grp.iterrows()
        ))
        product_types = list(dict.fromkeys(
            str(v).lower() for v in grp['product_type_extracted'].dropna()
            if str(v).strip()
        ))
        pharm_classes = []
        for val in grp['pharm_class_epc'].dropna():
            try:
                pharm_classes.extend(
                    json.loads(val) if isinstance(val, str) else (val or [])
                )
            except Exception:
                pass
        pharm_classes = list(dict.fromkeys(pharm_classes))

        generic_names = list(dict.fromkeys(
            str(v) for v in grp['generic_name'].dropna() if str(v).strip()
        ))

        rows.append({
            'warning_letter_url_id': letter_id,
            'product_ids': '|'.join(product_ids) if product_ids else None,
            'product_types': '|'.join(product_types) if product_types else None,
            'pharm_classes': '|'.join(pharm_classes) if pharm_classes else None,
            'product_names_normalized': '|'.join(generic_names) if generic_names else None,
        })

    df = pd.DataFrame(rows)
    logger.info(f"Aggregated products into {len(df)} letter rows")
    return df


def read_silver_parquet(s3_client, bucket_name, source_name, config):
    """Read a silver parquet file. Returns empty DataFrame if missing."""
    base_path = os.getenv(config['path_env'], config['default'])
    key = f"{base_path.rstrip('/')}/{config['filename']}"
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=key)
        df = pq.ParquetFile(io.BytesIO(response['Body'].read())).read().to_pandas()
        logger.info(f"Read {len(df)} rows from {source_name}: s3://{bucket_name}/{key}")
        return df
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') == 'NoSuchKey':
            logger.warning(f"Silver file not found for {source_name}: {key}")
            return pd.DataFrame()
        raise
    except Exception as e:
        logger.error(f"Error reading {source_name}: {e}")
        return pd.DataFrame()


def load_all_silver(s3_client, bucket_name):
    """Load all 8 silver sources into a dict of DataFrames."""
    silver_data = {}
    for name, config in SILVER_SOURCES.items():
        silver_data[name] = read_silver_parquet(s3_client, bucket_name, name, config)

    # 8th source: per-letter product parquets (one file per letter, not a monolithic file)
    products_prefix = os.getenv('S3_WL_PRODUCTS_SILVER_PATH', 'silver/products')
    df_raw_products = read_silver_products_prefix(s3_client, bucket_name, products_prefix)
    silver_data['products'] = aggregate_products(df_raw_products)

    return silver_data


def build_gold_dataframe(silver_data):
    """
    Join all silver sources on warning_letter_url_id.
    Uses info as the base, left-joins everything else.
    Returns a DataFrame with one row per warning_letter_url_id (violations stored separately).
    """
    df_info = silver_data.get('info', pd.DataFrame())
    if df_info.empty:
        logger.error("Info silver is empty — cannot build gold layer")
        return pd.DataFrame(), pd.DataFrame()

    if 'warning_letter_url_id' not in df_info.columns:
        logger.error("Info silver missing warning_letter_url_id column")
        return pd.DataFrame(), pd.DataFrame()

    base = df_info[['warning_letter_url_id', 'company_name', 'subject',
                     'warning_letter_url', 'posted_date', 'letter_issue_date']].copy()
    base = base.drop_duplicates(subset=['warning_letter_url_id'], keep='first')

    join_sources = [
        ('extracted_metadata', None),
        ('summaries', None),
        ('core_facts', None),
        ('citations', None),
        ('regulatory_intel', None),
        ('products', None),   # 8th source — aggregated product_ids, types, pharm_classes
    ]

    for source_name, _ in join_sources:
        df = silver_data.get(source_name, pd.DataFrame())
        if df.empty or 'warning_letter_url_id' not in df.columns:
            logger.info(f"Skipping {source_name} (empty or missing key)")
            continue
        df = df.drop_duplicates(subset=['warning_letter_url_id'], keep='first')
        cols_to_add = [c for c in df.columns if c not in base.columns or c == 'warning_letter_url_id']
        df_subset = df[cols_to_add]
        base = base.merge(df_subset, on='warning_letter_url_id', how='left')
        logger.info(f"Joined {source_name}: {len(df_subset)} rows, base now has {len(base.columns)} columns")

    # Handle company_name conflicts: prefer core_facts or extracted_metadata over info
    for suffix_col in ['company_name_x', 'company_name_y']:
        if suffix_col in base.columns:
            base.drop(columns=[suffix_col], inplace=True)

    df_violations = silver_data.get('violations', pd.DataFrame())

    return base, df_violations


def pipe_to_list(value):
    """Convert a pipe-delimited string to a list, filtering empty values."""
    if pd.isna(value) or value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() == 'not stated' or s.lower() == 'nan':
        return None
    parts = [p.strip() for p in s.split('|') if p.strip()]
    return parts if parts else None


def clean_value(value):
    """Clean a value for DynamoDB: remove NaN, 'Not Stated', empty strings."""
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    s = str(value).strip()
    if not s or s.lower() in ('nan', 'not stated', 'not provided', 'not mentioned', 'none', ''):
        return None
    return s


def to_dynamo_number(value):
    """Convert numeric value for DynamoDB (must use Decimal)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def to_date_string(value):
    """Normalize date to YYYY-MM-DD string for DynamoDB GSI sort key and range queries."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if hasattr(value, 'date'):
        return value.date().isoformat()
    s = str(value).strip()
    if not s or s.lower() in ('nan', 'not stated', 'not provided', 'none', ''):
        return None
    # If already ISO-like (YYYY-MM-DD), take first 10 chars
    if len(s) >= 10 and s[4] == '-' and s[7] == '-':
        return s[:10]
    try:
        dt = pd.to_datetime(value)
        return dt.date().isoformat()
    except Exception:
        return s[:10] if len(s) >= 10 else s


def _violation_text_from_obj(obj):
    """Extract plain-text finding from a violation object (LLM may use description, violation_finding, etc.)."""
    if obj is None:
        return None
    if isinstance(obj, str):
        s = obj.strip()
        return s if s else None
    if not isinstance(obj, dict):
        return None
    for key in ('violation_finding', 'Violation Finding', 'description', 'finding', 'violation'):
        val = obj.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _normalize_violations_payload(raw, row_context):
    """
    Parse violations from parquet (JSON string or plain text) into a list of dicts
    with plain-text 'violation_finding'. row_context is a dict of other fields (required_actions, etc.)
    to attach to each expanded item.
    """
    if raw is None:
        return []
    if isinstance(raw, list):
        out = []
        for elem in raw:
            text = _violation_text_from_obj(elem) if isinstance(elem, (dict, str)) else str(elem).strip()
            if text:
                out.append({**row_context, 'violation_finding': text})
        return out
    s = str(raw).strip()
    if not s:
        return []

    # JSON array string from LLM enrichment
    if s.startswith('[') and s.endswith(']'):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                out = []
                for elem in arr:
                    text = _violation_text_from_obj(elem)
                    if text:
                        out.append({**row_context, 'violation_finding': text})
                return out
        except (json.JSONDecodeError, TypeError):
            pass

    # Pipe-delimited JSON objects (e.g. "{\"violation_finding\": \"...\"}|{...}")
    if s.startswith('{') or '|{' in s:
        parts = [p.strip() for p in s.split('|') if p.strip()]
        out = []
        for p in parts:
            if not (p.startswith('{') and p.endswith('}')):
                continue
            try:
                obj = json.loads(p)
                text = _violation_text_from_obj(obj)
                if text:
                    out.append({**row_context, 'violation_finding': text})
            except (json.JSONDecodeError, TypeError):
                pass
        if out:
            return out

    # Plain text
    return [{**row_context, 'violation_finding': s}]


def build_violations_list(df_violations, wl_id):
    """
    Build the nested violations list for a single warning letter.
    Normalizes so each list item has plain-text 'violation_finding' (no raw JSON strings).
    """
    if df_violations.empty or 'warning_letter_url_id' not in df_violations.columns:
        return None
    rows = df_violations[df_violations['warning_letter_url_id'] == wl_id]
    if rows.empty:
        return None

    violations = []
    for _, row in rows.iterrows():
        row_context = {}
        for field in VIOLATIONS_NESTED_FIELDS:
            if field == 'violations':
                continue
            val = clean_value(row.get(field))
            if val is not None:
                row_context[field] = val

        raw = row.get('violations')
        if raw is not None:
            raw_cleaned = clean_value(raw)
            if raw_cleaned is None and isinstance(raw, str):
                raw_cleaned = raw.strip() or None
            if raw_cleaned is not None:
                expanded = _normalize_violations_payload(raw_cleaned, row_context)
                violations.extend(expanded)
        elif row_context:
            violations.append(row_context)
    return violations if violations else None


def build_gold_item(row, df_violations):
    """Build a single DynamoDB gold item from a joined row + violations."""
    wl_id = str(row['warning_letter_url_id'])
    item = {'warning_letter_url_id': wl_id, 'gsi_pk': 'ALL'}

    for col in row.index:
        if col in DROP_FIELDS or col == 'warning_letter_url_id':
            continue

        if col in PIPE_DELIMITED_FIELDS:
            list_val = pipe_to_list(row[col])
            if list_val is not None:
                item[col] = list_val
        elif col == 'prior_warning_letters_count':
            num_val = to_dynamo_number(row[col])
            if num_val is not None:
                item[col] = num_val
        elif col == 'is_repeat_violation':
            val = row[col]
            if pd.notna(val):
                if isinstance(val, bool):
                    item[col] = val
                elif str(val).strip().lower() == 'true':
                    item[col] = True
                elif str(val).strip().lower() == 'false':
                    item[col] = False
        elif col == 'fdc_act_sections':
            val = clean_value(row[col])
            if val is not None:
                item[col] = val
        elif col in ('posted_date', 'letter_issue_date'):
            val = to_date_string(row[col])
            if val is not None:
                item[col] = val
        else:
            val = clean_value(row[col])
            if val is not None:
                item[col] = val

    violations_list = build_violations_list(df_violations, wl_id)
    if violations_list is not None:
        item['violations'] = violations_list

    item['gold_processed_at'] = datetime.utcnow().isoformat()
    return item


def write_gold_items(dynamodb, table_name, items):
    """Write gold items to DynamoDB using batch_writer for efficiency."""
    table = dynamodb.Table(table_name)
    written = failed = 0

    with table.batch_writer() as batch:
        for item in items:
            try:
                batch.put_item(Item=item)
                written += 1
            except Exception as e:
                wl_id = item.get('warning_letter_url_id', 'unknown')
                logger.error(f"Failed to write {wl_id}: {e}")
                failed += 1

    logger.info(f"DynamoDB gold: {written} written, {failed} failed")
    return {'written': written, 'failed': failed}


def lambda_handler(event, context):
    """
    Gold consolidation: reads all 8 silver sources, joins on warning_letter_url_id,
    builds denormalized records, writes to DynamoDB gold table.
    """
    try:
        bucket_name = os.getenv('S3_BUCKET_NAME')
        gold_table = os.getenv('DYNAMO_DB_GOLD_TABLE', 'regintel_warning_letters_gold')

        if not bucket_name:
            raise ValueError("S3_BUCKET_NAME is required")

        s3_client = boto3.client('s3')
        dynamodb = boto3.resource('dynamodb')

        logger.info("Loading all silver sources...")
        silver_data = load_all_silver(s3_client, bucket_name)

        for name, df in silver_data.items():
            logger.info(f"  {name}: {len(df)} rows, {list(df.columns) if not df.empty else '(empty)'}")

        logger.info("Building gold DataFrame...")
        df_gold_base, df_violations = build_gold_dataframe(silver_data)

        if df_gold_base.empty:
            return {
                'statusCode': 200,
                'body': json.dumps({
                    'message': 'No data to consolidate into gold',
                    'timestamp': datetime.utcnow().isoformat()
                })
            }

        # Only include letters that have at least core_facts data
        df_core_facts = silver_data.get('core_facts', pd.DataFrame())
        if not df_core_facts.empty and 'warning_letter_url_id' in df_core_facts.columns:
            core_facts_ids = set(df_core_facts['warning_letter_url_id'].dropna().astype(str))
            before = len(df_gold_base)
            df_gold_base = df_gold_base[
                df_gold_base['warning_letter_url_id'].astype(str).isin(core_facts_ids)
            ]
            logger.info(f"Filtered to letters with core_facts: {before} -> {len(df_gold_base)}")

        logger.info(f"Building {len(df_gold_base)} gold items...")
        gold_items = []
        for _, row in df_gold_base.iterrows():
            item = build_gold_item(row, df_violations)
            gold_items.append(item)

        logger.info(f"Writing {len(gold_items)} items to DynamoDB gold table: {gold_table}")
        dynamo_result = write_gold_items(dynamodb, gold_table, gold_items)

        if gold_items:
            sample = gold_items[0]
            logger.info(f"Sample gold item keys: {list(sample.keys())}")
            logger.info(f"Sample violations count: {len(sample.get('violations', []))}")

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Gold consolidation completed',
                'total_letters': len(gold_items),
                'dynamodb_result': dynamo_result,
                'silver_sources': {name: len(df) for name, df in silver_data.items()},
                'timestamp': datetime.utcnow().isoformat()
            }, default=str)
        }
    except Exception as e:
        logger.error(f"Gold consolidation failed: {e}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({
                'error': str(e),
                'message': 'Gold consolidation failed',
                'timestamp': datetime.utcnow().isoformat()
            })
        }
