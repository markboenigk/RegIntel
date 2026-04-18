"""
FDA Warning Letters LLM Enrichment to Silver Lambda
Produces 5 separate silver parquet files, one per type. Each silver file consolidates
all bronze parquet files of that type. Violations are kept as 1:n (no dedup by letter).
"""
import json
import os
import io
import boto3
import pandas as pd
import pyarrow.parquet as pq
from datetime import datetime, timezone
import logging

from botocore.exceptions import ClientError
from entity_resolution import resolve_company_names

logger = logging.getLogger()
logger.setLevel(logging.INFO)

PROCESSING_STATE_FILE = '_processing_state.json'
# Subfolder under silver_path where the 5 parquet files are stored (keeps them in one place).
SILVER_LLM_OUTPUT_FOLDER = 'output'

# One silver file per type. Violations is 1:n (multiple rows per warning_letter_url_id).
BRONZE_TYPE_CONFIG = [
    {'name': 'summaries', 'bronze_prefix_env': 'S3_WL_SUMMARIES_BRONZE_PATH', 'bronze_default': 'bronze/warning-letters/summaries', 'dedup_by_letter': True},
    {'name': 'core_facts', 'bronze_prefix_env': 'S3_WL_CORE_FACTS_BRONZE_PATH', 'bronze_default': 'bronze/warning-letters/core_facts', 'dedup_by_letter': True},
    {'name': 'violations', 'bronze_prefix_env': 'S3_WL_VIOLATIONS_BRONZE_PATH', 'bronze_default': 'bronze/warning-letters/violations', 'dedup_by_letter': False},
    {'name': 'citations', 'bronze_prefix_env': 'S3_WL_CITATIONS_BRONZE_PATH', 'bronze_default': 'bronze/warning-letters/citations', 'dedup_by_letter': True},
    {'name': 'regulatory_intel', 'bronze_prefix_env': 'S3_WL_REGULATORY_INTEL_BRONZE_PATH', 'bronze_default': 'bronze/warning-letters/regulatory_intel', 'dedup_by_letter': True},
]


def get_type_config(type_name):
    """Return the bronze type config entry by name."""
    for cfg in BRONZE_TYPE_CONFIG:
        if cfg['name'] == type_name:
            return cfg
    return None


def list_bronze_parquet_files(s3_client, bucket_name, prefix):
    """List all parquet files under a given prefix."""
    files = []
    paginator = s3_client.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket_name, Prefix=prefix.rstrip('/') + '/')
    for page in pages:
        if 'Contents' not in page:
            continue
        for obj in page['Contents']:
            key = obj['Key']
            if key.endswith('.parquet') and PROCESSING_STATE_FILE not in key:
                files.append({'key': key, 'size': obj['Size'], 'last_modified': obj['LastModified']})
    logger.info(f"Found {len(files)} parquet files in {prefix}")
    return files


def read_parquet_from_s3(s3_client, bucket_name, key):
    """Read a single parquet file from S3 into a pandas DataFrame."""
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=key)
        data = response['Body'].read()
        df = pq.ParquetFile(io.BytesIO(data)).read().to_pandas()
        logger.info(f"Read {len(df)} rows from {key}")
        return df
    except Exception as e:
        logger.error(f"Error reading {key}: {e}")
        return pd.DataFrame()


def read_all_bronze_for_prefix(s3_client, bucket_name, prefix):
    """Read and concatenate all bronze parquet files under a prefix."""
    files = list_bronze_parquet_files(s3_client, bucket_name, prefix)
    if not files:
        return pd.DataFrame()
    dfs = [read_parquet_from_s3(s3_client, bucket_name, f['key']) for f in files]
    dfs = [d for d in dfs if not d.empty]
    if not dfs:
        return pd.DataFrame()
    out = pd.concat(dfs, ignore_index=True)
    logger.info(f"Combined {len(dfs)} bronze files → {len(out)} rows for {prefix}")
    return out


def get_processing_state(s3_client, bucket_name, silver_path):
    """Load processing state from S3."""
    state_key = f"{silver_path.rstrip('/')}/{PROCESSING_STATE_FILE}"
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=state_key)
        state = json.loads(response['Body'].read().decode('utf-8'))
        return state
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') == 'NoSuchKey':
            return {'processed_files': {}, 'last_updated': None}
        raise
    except Exception as e:
        logger.warning(f"Error loading state: {e}. Starting fresh.")
        return {'processed_files': {}, 'last_updated': None}


def update_processing_state(s3_client, bucket_name, silver_path, processed_files):
    """Write processing state to S3."""
    state_key = f"{silver_path.rstrip('/')}/{PROCESSING_STATE_FILE}"
    state = {'processed_files': processed_files, 'last_updated': datetime.utcnow().isoformat()}
    s3_client.put_object(
        Bucket=bucket_name, Key=state_key,
        Body=json.dumps(state, indent=2, default=str).encode('utf-8'),
        ContentType='application/json'
    )


def get_new_bronze_files_by_prefix(s3_client, bucket_name, bronze_prefix, silver_path):
    """Return bronze file infos that are new or modified for this prefix."""
    state = get_processing_state(s3_client, bucket_name, silver_path)
    processed = state.get('processed_files', {})
    all_files = list_bronze_parquet_files(s3_client, bucket_name, bronze_prefix)
    new_or_modified = []
    for fi in all_files:
        key = fi['key']
        if key not in processed:
            new_or_modified.append(fi)
            continue
        last_p = processed[key].get('last_processed')
        if not last_p:
            new_or_modified.append(fi)
            continue
        try:
            if last_p.endswith('Z'):
                last_p = last_p.replace('Z', '+00:00')
            t_processed = datetime.fromisoformat(last_p)
            lm = fi['last_modified']
            if lm.tzinfo is None:
                lm = lm.replace(tzinfo=timezone.utc)
            if t_processed.tzinfo is None:
                t_processed = t_processed.replace(tzinfo=timezone.utc)
            if lm > t_processed:
                new_or_modified.append(fi)
        except (ValueError, AttributeError):
            new_or_modified.append(fi)
    return new_or_modified


def _silver_output_path(silver_path, type_name):
    """Path to one of the 5 silver parquet files (under the output subfolder)."""
    return f"{silver_path.rstrip('/')}/{SILVER_LLM_OUTPUT_FOLDER}/{type_name}.parquet"


def read_existing_silver_file(s3_client, bucket_name, silver_path, type_name):
    """Read existing silver parquet for one type. Returns empty DataFrame if missing."""
    key = _silver_output_path(silver_path, type_name)
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=key)
        df = pq.ParquetFile(io.BytesIO(response['Body'].read())).read().to_pandas()
        logger.info(f"Read {len(df)} existing silver rows for {type_name}")
        return df
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') == 'NoSuchKey':
            return pd.DataFrame()
        raise
    except Exception as e:
        logger.warning(f"Error reading silver {type_name}: {e}")
        return pd.DataFrame()


def merge_and_dedup(df_bronze, df_existing, dedup_by_letter, type_name):
    """
    Merge bronze + existing silver, then deduplicate by warning_letter_url_id when dedup_by_letter is True.
    For violations (dedup_by_letter=False), keep 1:n — only drop exact duplicate rows if any.
    """
    if df_bronze.empty and df_existing.empty:
        return pd.DataFrame()
    if df_bronze.empty:
        out = df_existing.copy()
    elif df_existing.empty:
        out = df_bronze.copy()
    else:
        out = pd.concat([df_existing, df_bronze], ignore_index=True)

    if dedup_by_letter and 'warning_letter_url_id' in out.columns:
        ts_cols = [c for c in out.columns if 'generated_at' in c or 'timestamp' in c]
        if ts_cols:
            for c in ts_cols:
                out[c] = pd.to_datetime(out[c], errors='coerce')
            out = out.sort_values(ts_cols, ascending=False, na_position='last')
        before = len(out)
        out = out.drop_duplicates(subset=['warning_letter_url_id'], keep='first')
        logger.info(f"{type_name}: dedup by letter {before} → {len(out)}")
    else:
        # Violations: optional drop fully duplicate rows
        before = len(out)
        out = out.drop_duplicates()
        if before != len(out):
            logger.info(f"{type_name}: drop exact dupes {before} → {len(out)}")

    out['silver_processed_at'] = datetime.utcnow().isoformat()
    return out


def save_silver_file(s3_client, df, bucket_name, silver_path, type_name):
    """Save one silver parquet and an optional archive copy. Both under the output subfolder."""
    if df.empty:
        logger.warning(f"No data to save for {type_name}")
        return None
    key = _silver_output_path(silver_path, type_name)
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine='pyarrow')
    data = buf.getvalue()
    s3_client.put_object(Bucket=bucket_name, Key=key, Body=data, ContentType='application/parquet')
    logger.info(f"Saved s3://{bucket_name}/{key} ({len(df)} rows)")

    now = datetime.utcnow()
    base = f"{silver_path.rstrip('/')}/{SILVER_LLM_OUTPUT_FOLDER}"
    archive_key = f"{base}/archive/{now.year}/{now.month:02d}/{now.day:02d}/{type_name}_{now.strftime('%Y%m%d_%H%M%S')}.parquet"
    s3_client.put_object(Bucket=bucket_name, Key=archive_key, Body=data, ContentType='application/parquet')
    logger.info(f"Archive s3://{bucket_name}/{archive_key}")

    return {'key': key, 'record_count': len(df), 'size_mb': round(len(data) / (1024 * 1024), 2)}


def get_company_names_from_dynamodb(table, warning_letter_ids):
    """
    Fetch company_name from the tracking table for the given IDs.
    The info_to_silver pipeline writes company_name from FDA metadata; use as fallback
    when LLM core_facts extraction returns "Not Stated".
    Returns dict: warning_letter_url_id -> company_name (or None if missing).
    """
    result = {}
    for wid in warning_letter_ids:
        try:
            resp = table.get_item(
                Key={'warning_letter_url_id': wid},
                ProjectionExpression='company_name'
            )
            item = resp.get('Item') or {}
            name = item.get('company_name')
            if name is not None and str(name).strip():
                result[wid] = str(name).strip()
        except Exception as e:
            logger.warning(f"Could not get company_name for {wid}: {e}")
    return result


def backfill_company_name_from_dynamodb(core_facts_df: pd.DataFrame, table) -> pd.DataFrame:
    """
    Where core_facts company_name is missing or 'Not Stated', set it from DynamoDB
    (info pipeline / FDA metadata) so the silver layer has a complete picture.
    """
    if core_facts_df is None or core_facts_df.empty or 'warning_letter_url_id' not in core_facts_df.columns:
        return core_facts_df
    ids = core_facts_df['warning_letter_url_id'].dropna().astype(str).unique().tolist()
    if not ids:
        return core_facts_df
    ddb_names = get_company_names_from_dynamodb(table, ids)
    if not ddb_names:
        return core_facts_df
    need_fill = (
        core_facts_df['company_name'].isna()
        | (core_facts_df['company_name'].astype(str).str.strip() == '')
        | (core_facts_df['company_name'].astype(str).str.strip().str.lower() == 'not stated')
    )
    filled = 0
    for idx in core_facts_df.index[need_fill]:
        wid = str(core_facts_df.at[idx, 'warning_letter_url_id'])
        if wid in ddb_names:
            core_facts_df.at[idx, 'company_name'] = ddb_names[wid]
            filled += 1
    if filled:
        logger.info(f"core_facts: backfilled company_name from DynamoDB for {filled} rows (Not Stated/missing)")
    return core_facts_df


def get_ids_with_status(table, warning_letter_ids, required_status):
    """
    Return only those warning_letter_url_ids that currently have status == required_status.
    Prevents marking records as llm_enrichment_silver_complete when they never completed
    all 5 LLM extractors (e.g. missing citations_complete, regulatory_intel_complete).
    """
    allowed = set()
    for wid in warning_letter_ids:
        try:
            resp = table.get_item(
                Key={'warning_letter_url_id': wid},
                ProjectionExpression='#s',
                ExpressionAttributeNames={'#s': 'status'}
            )
            item = resp.get('Item') or {}
            if item.get('status') == required_status:
                allowed.add(wid)
        except Exception as e:
            logger.warning(f"Could not get status for {wid}: {e}")
    return allowed


def update_dynamodb_status(dynamodb, table_name, warning_letter_ids):
    """Set status and timestamp for each given warning_letter_url_id."""
    table = dynamodb.Table(table_name)
    updated = failed = 0
    for wid in warning_letter_ids:
        try:
            table.update_item(
                Key={'warning_letter_url_id': wid},
                UpdateExpression='SET #status = :status, llm_enrichment_silver_at = :ts',
                ExpressionAttributeNames={'#status': 'status'},
                ExpressionAttributeValues={':status': 'llm_enrichment_silver_complete', ':ts': datetime.utcnow().isoformat()}
            )
            updated += 1
        except Exception as e:
            logger.error(f"DynamoDB update failed for {wid}: {e}")
            failed += 1
    logger.info(f"DynamoDB: {updated} updated, {failed} failed")
    return {'updated': updated, 'failed': failed}


def lambda_handler(event, context):
    """
    For each type (summaries, core_facts, violations, citations, regulatory_intel):
    - List bronze prefix, detect new/modified files
    - If there is work: read all bronze for that type, read existing silver for that type,
      merge, dedup by warning_letter_url_id (except violations), write one silver parquet.
    Violations stay 1:n (multiple rows per warning letter).
    """
    try:
        bucket_name = os.getenv('S3_BUCKET_NAME')
        silver_path = os.getenv('S3_WL_LLM_SILVER_PATH', 'silver/warning-letters/llm_enrichment')
        dynamo_table = os.getenv('DYNAMO_DB_TRACKING_TABLE', 'regintel_warning_letters_tracking')

        if not bucket_name:
            raise ValueError("S3_BUCKET_NAME is required")

        s3_client = boto3.client('s3')
        dynamodb = boto3.resource('dynamodb')

        all_processed = get_processing_state(s3_client, bucket_name, silver_path).get('processed_files', {})
        all_warning_letter_ids = set()
        results_by_type = {}

        for cfg in BRONZE_TYPE_CONFIG:
            name = cfg['name']
            bronze_prefix = os.getenv(cfg['bronze_prefix_env'], cfg['bronze_default'])
            dedup = cfg['dedup_by_letter']

            new_files = get_new_bronze_files_by_prefix(s3_client, bucket_name, bronze_prefix, silver_path)
            if not new_files:
                logger.info(f"No new/modified bronze files for {name}, skipping")
                continue

            logger.info(f"Processing {name}: {len(new_files)} new/modified bronze files")
            df_bronze = read_all_bronze_for_prefix(s3_client, bucket_name, bronze_prefix)
            df_existing = read_existing_silver_file(s3_client, bucket_name, silver_path, name)
            df_final = merge_and_dedup(df_bronze, df_existing, dedup, name)

            # Apply company-name fallback and entity resolution on core_facts before save.
            if name == 'core_facts' and not df_final.empty:
                # Fallback: when LLM returns "Not Stated", use company_name from DynamoDB (info pipeline / FDA metadata).
                tracking_table = dynamodb.Table(dynamo_table)
                df_final = backfill_company_name_from_dynamodb(df_final, tracking_table)
                reg_cfg = get_type_config('regulatory_intel')
                if reg_cfg:
                    reg_prefix = os.getenv(reg_cfg['bronze_prefix_env'], reg_cfg['bronze_default'])
                    reg_bronze = read_all_bronze_for_prefix(s3_client, bucket_name, reg_prefix)
                    reg_existing = read_existing_silver_file(s3_client, bucket_name, silver_path, 'regulatory_intel')
                    reg_final = merge_and_dedup(reg_bronze, reg_existing, True, 'regulatory_intel')
                    df_final = resolve_company_names(df_final, reg_final)
                    logger.info("core_facts: applied entity resolution (canonical_company_name)")

            save_result = save_silver_file(s3_client, df_final, bucket_name, silver_path, name)
            results_by_type[name] = save_result

            if not df_final.empty and 'warning_letter_url_id' in df_final.columns:
                all_warning_letter_ids.update(df_final['warning_letter_url_id'].dropna().astype(str).tolist())

            for fi in new_files:
                all_processed[fi['key']] = {
                    'last_processed': datetime.utcnow().isoformat(),
                    'last_modified': fi['last_modified'].isoformat() if hasattr(fi['last_modified'], 'isoformat') else str(fi['last_modified']),
                    'size': fi['size'],
                }

        update_processing_state(s3_client, bucket_name, silver_path, all_processed)

        # Only mark records as llm_enrichment_silver_complete if they already have
        # status llm_enrichment_complete (all 5 LLM extractors done). Otherwise we would
        # mark partial letters that appear in silver from only some bronze types.
        dynamo_result = None
        if all_warning_letter_ids:
            table = dynamodb.Table(dynamo_table)
            ids_to_update = get_ids_with_status(table, list(all_warning_letter_ids), 'llm_enrichment_complete')
            skipped = len(all_warning_letter_ids) - len(ids_to_update)
            if skipped:
                logger.info(f"DynamoDB: skipping {skipped} IDs that do not have status llm_enrichment_complete (will not mark as silver complete)")
            if ids_to_update:
                dynamo_result = update_dynamodb_status(dynamodb, dynamo_table, list(ids_to_update))

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'LLM enrichment silver processing completed (5 files)',
                'silver_files': results_by_type,
                'unique_warning_letter_ids': len(all_warning_letter_ids),
                'dynamodb_updates': dynamo_result,
                'timestamp': datetime.utcnow().isoformat()
            }, default=str)
        }
    except Exception as e:
        logger.error(f"Lambda failed: {e}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({
                'error': str(e),
                'message': 'LLM enrichment silver processing failed',
                'timestamp': datetime.utcnow().isoformat()
            })
        }
