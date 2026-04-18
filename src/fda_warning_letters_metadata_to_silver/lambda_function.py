"""
FDA Warning Letters Extracted Metadata to Silver Lambda
Reads bronze parquet files from parse_metadata output, deduplicates by
warning_letter_url_id, and writes a single silver parquet file.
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

logger = logging.getLogger()
logger.setLevel(logging.INFO)

PROCESSING_STATE_FILE = '_processing_state.json'
SILVER_FILENAME = 'extracted_metadata.parquet'


def list_parquet_files(s3_client, bucket_name, prefix):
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


def read_all_bronze(s3_client, bucket_name, prefix):
    """Read and concatenate all bronze parquet files under a prefix."""
    files = list_parquet_files(s3_client, bucket_name, prefix)
    if not files:
        return pd.DataFrame()
    dfs = [read_parquet_from_s3(s3_client, bucket_name, f['key']) for f in files]
    dfs = [d for d in dfs if not d.empty]
    if not dfs:
        return pd.DataFrame()
    out = pd.concat(dfs, ignore_index=True)
    logger.info(f"Combined {len(dfs)} bronze files -> {len(out)} rows")
    return out


def get_processing_state(s3_client, bucket_name, silver_path):
    """Load processing state from S3."""
    state_key = f"{silver_path.rstrip('/')}/{PROCESSING_STATE_FILE}"
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=state_key)
        return json.loads(response['Body'].read().decode('utf-8'))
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


def get_new_bronze_files(s3_client, bucket_name, bronze_prefix, silver_path):
    """Return bronze file infos that are new or modified."""
    state = get_processing_state(s3_client, bucket_name, silver_path)
    processed = state.get('processed_files', {})
    all_files = list_parquet_files(s3_client, bucket_name, bronze_prefix)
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


def read_existing_silver(s3_client, bucket_name, silver_path):
    """Read existing silver parquet. Returns empty DataFrame if missing."""
    key = f"{silver_path.rstrip('/')}/{SILVER_FILENAME}"
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=key)
        df = pq.ParquetFile(io.BytesIO(response['Body'].read())).read().to_pandas()
        logger.info(f"Read {len(df)} existing silver rows")
        return df
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') == 'NoSuchKey':
            return pd.DataFrame()
        raise
    except Exception as e:
        logger.warning(f"Error reading existing silver: {e}")
        return pd.DataFrame()


def merge_and_dedup(df_bronze, df_existing):
    """Merge bronze + existing silver, deduplicate by warning_letter_url_id."""
    if df_bronze.empty and df_existing.empty:
        return pd.DataFrame()
    if df_bronze.empty:
        out = df_existing.copy()
    elif df_existing.empty:
        out = df_bronze.copy()
    else:
        out = pd.concat([df_existing, df_bronze], ignore_index=True)

    if 'warning_letter_url_id' in out.columns:
        before = len(out)
        out = out.drop_duplicates(subset=['warning_letter_url_id'], keep='last')
        logger.info(f"Dedup by warning_letter_url_id: {before} -> {len(out)}")

    out['silver_processed_at'] = datetime.utcnow().isoformat()
    return out


def save_silver(s3_client, df, bucket_name, silver_path):
    """Save silver parquet and an archive copy."""
    if df.empty:
        logger.warning("No data to save")
        return None
    key = f"{silver_path.rstrip('/')}/{SILVER_FILENAME}"
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine='pyarrow')
    data = buf.getvalue()
    s3_client.put_object(Bucket=bucket_name, Key=key, Body=data, ContentType='application/parquet')
    logger.info(f"Saved s3://{bucket_name}/{key} ({len(df)} rows)")

    now = datetime.utcnow()
    archive_key = (
        f"{silver_path.rstrip('/')}/archive/{now.year}/{now.month:02d}/{now.day:02d}"
        f"/extracted_metadata_{now.strftime('%Y%m%d_%H%M%S')}.parquet"
    )
    s3_client.put_object(Bucket=bucket_name, Key=archive_key, Body=data, ContentType='application/parquet')
    logger.info(f"Archive s3://{bucket_name}/{archive_key}")

    return {'key': key, 'record_count': len(df), 'size_mb': round(len(data) / (1024 * 1024), 2)}


def lambda_handler(event, context):
    """
    Reads all bronze extracted_metadata parquet files, deduplicates by
    warning_letter_url_id, and writes a single silver parquet.
    Independent of the main pipeline status chain.
    """
    try:
        bucket_name = os.getenv('S3_BUCKET_NAME')
        bronze_path = os.getenv('S3_WL_EXTRACTED_METADATA_BRONZE_PATH', 'bronze/warning-letters/extracted_metadata')
        silver_path = os.getenv('S3_WL_EXTRACTED_METADATA_SILVER_PATH', 'silver/warning-letters/extracted_metadata')

        if not bucket_name:
            raise ValueError("S3_BUCKET_NAME is required")

        s3_client = boto3.client('s3')

        logger.info(f"Bronze: s3://{bucket_name}/{bronze_path}")
        logger.info(f"Silver: s3://{bucket_name}/{silver_path}")

        new_files = get_new_bronze_files(s3_client, bucket_name, bronze_path, silver_path)
        if not new_files:
            logger.info("No new/modified bronze files for extracted_metadata")
            return {
                'statusCode': 200,
                'body': json.dumps({
                    'message': 'No new bronze files to process',
                    'record_count': 0,
                    'timestamp': datetime.utcnow().isoformat()
                })
            }

        logger.info(f"Processing {len(new_files)} new/modified bronze files")
        df_bronze = read_all_bronze(s3_client, bucket_name, bronze_path)
        df_existing = read_existing_silver(s3_client, bucket_name, silver_path)
        df_final = merge_and_dedup(df_bronze, df_existing)

        save_result = save_silver(s3_client, df_final, bucket_name, silver_path)

        all_processed = get_processing_state(s3_client, bucket_name, silver_path).get('processed_files', {})
        for fi in new_files:
            all_processed[fi['key']] = {
                'last_processed': datetime.utcnow().isoformat(),
                'last_modified': fi['last_modified'].isoformat() if hasattr(fi['last_modified'], 'isoformat') else str(fi['last_modified']),
                'size': fi['size'],
            }
        update_processing_state(s3_client, bucket_name, silver_path, all_processed)

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Extracted metadata silver processing completed',
                'silver_file': save_result,
                'new_files_processed': len(new_files),
                'timestamp': datetime.utcnow().isoformat()
            }, default=str)
        }
    except Exception as e:
        logger.error(f"Lambda failed: {e}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({
                'error': str(e),
                'message': 'Extracted metadata silver processing failed',
                'timestamp': datetime.utcnow().isoformat()
            })
        }
