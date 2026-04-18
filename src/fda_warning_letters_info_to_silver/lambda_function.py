"""
FDA Warning Letters Info to Silver Lambda

Reads raw warning letter info CSV files from the S3 bronze layer,
deduplicates by warning_letter_url_id, and writes a consolidated
silver Parquet file for use in downstream gold consolidation.
"""
import json
import boto3
import pandas as pd
from datetime import datetime, timezone
import logging
import io
import os
import pyarrow.parquet as pq
import pyarrow as pa

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Constants
PROCESSING_STATE_FILE = '_processing_state.json'
SILVER_MAIN_FILE = 'fda_warning_letters_silver.parquet'

def list_bronze_files(s3_client, bucket_name, bronze_path):
    """List all CSV files in the bronze layer"""
    try:
        files = []
        paginator = s3_client.get_paginator('list_objects_v2')
        
        # List all objects under bronze path (excluding state file)
        pages = paginator.paginate(
            Bucket=bucket_name,
            Prefix=bronze_path.rstrip('/') + '/'
        )
        
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    # Only include CSV files, exclude state file
                    if key.endswith('.csv') and PROCESSING_STATE_FILE not in key:
                        files.append({
                            'key': key,
                            'size': obj['Size'],
                            'last_modified': obj['LastModified']
                        })
        
        logger.info(f"Found {len(files)} CSV files in bronze layer")
        return files
        
    except Exception as e:
        logger.error(f"Error listing bronze files: {e}")
        raise

def read_csv_from_s3(s3_client, bucket_name, key):
    """Read a single CSV file from S3 into a pandas DataFrame"""
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=key)
        csv_content = response['Body'].read().decode('utf-8')
        df = pd.read_csv(io.StringIO(csv_content))
        logger.info(f"Read {len(df)} records from {key}")
        return df
    except Exception as e:
        logger.error(f"Error reading {key}: {e}")
        return pd.DataFrame()

def get_processing_state(s3_client, bucket_name, silver_path):
    """Load processing state from S3 to track which files have been processed"""
    try:
        state_key = f"{silver_path.rstrip('/')}/{PROCESSING_STATE_FILE}"
        
        try:
            response = s3_client.get_object(Bucket=bucket_name, Key=state_key)
            state_content = response['Body'].read().decode('utf-8')
            state = json.loads(state_content)
            logger.info(f"Loaded processing state: {len(state.get('processed_files', {}))} files tracked")
            return state
        except s3_client.exceptions.NoSuchKey:
            logger.info("No existing processing state found, starting fresh")
            return {'processed_files': {}, 'last_updated': None}
            
    except Exception as e:
        logger.warning(f"Error loading processing state: {e}. Starting fresh.")
        return {'processed_files': {}, 'last_updated': None}

def update_processing_state(s3_client, bucket_name, silver_path, processed_files):
    """Update processing state file in S3"""
    try:
        state_key = f"{silver_path.rstrip('/')}/{PROCESSING_STATE_FILE}"
        
        state = {
            'processed_files': processed_files,
            'last_updated': datetime.utcnow().isoformat()
        }
        
        state_json = json.dumps(state, indent=2, default=str)
        s3_client.put_object(
            Bucket=bucket_name,
            Key=state_key,
            Body=state_json.encode('utf-8'),
            ContentType='application/json'
        )
        
        logger.info(f"Updated processing state: {len(processed_files)} files tracked")
        
    except Exception as e:
        logger.error(f"Error updating processing state: {e}")
        raise

def get_new_bronze_files(s3_client, bucket_name, bronze_path, silver_path):
    """Get list of bronze files that haven't been processed yet"""
    try:
        # Get all bronze files
        all_files = list_bronze_files(s3_client, bucket_name, bronze_path)
        
        if not all_files:
            return []
        
        # Get processing state
        state = get_processing_state(s3_client, bucket_name, silver_path)
        processed_files = state.get('processed_files', {})
        
        # Filter to new files (not in processed list, or modified after last processing)
        new_files = []
        for file_info in all_files:
            file_key = file_info['key']
            file_last_modified = file_info['last_modified']
            
            if file_key not in processed_files:
                # New file
                new_files.append(file_info)
            else:
                # Check if file was modified after last processing
                last_processed_str = processed_files[file_key].get('last_processed')
                if last_processed_str:
                    try:
                        # Parse ISO format string, handling timezone
                        if last_processed_str.endswith('Z'):
                            last_processed_str = last_processed_str.replace('Z', '+00:00')
                        last_processed = datetime.fromisoformat(last_processed_str)
                        
                        # Ensure both are timezone-aware for comparison
                        if file_last_modified.tzinfo is None:
                            # If file_last_modified is naive, assume UTC
                            file_last_modified = file_last_modified.replace(tzinfo=timezone.utc)
                        if last_processed.tzinfo is None:
                            last_processed = last_processed.replace(tzinfo=timezone.utc)
                        
                        # Compare timestamps
                        if file_last_modified > last_processed:
                            logger.info(f"File {file_key} was modified after last processing")
                            new_files.append(file_info)
                    except (ValueError, AttributeError) as e:
                        # If we can't parse the date, treat as new file to be safe
                        logger.warning(f"Could not parse last_processed date for {file_key}: {e}. Treating as new file.")
                        new_files.append(file_info)
        
        logger.info(f"Found {len(new_files)} new or modified files out of {len(all_files)} total files")
        return new_files
        
    except Exception as e:
        logger.error(f"Error getting new bronze files: {e}")
        raise

def read_new_bronze_files(s3_client, bucket_name, new_files):
    """Read only the new bronze files"""
    try:
        if not new_files:
            logger.warning("No new files to read")
            return pd.DataFrame()
        
        # Read all new CSV files and combine
        dfs = []
        for file_info in new_files:
            df = read_csv_from_s3(s3_client, bucket_name, file_info['key'])
            if not df.empty:
                # Add metadata about source file
                df['source_file'] = file_info['key']
                df['source_last_modified'] = file_info['last_modified']
                dfs.append(df)
        
        if not dfs:
            logger.warning("No data read from new bronze files")
            return pd.DataFrame()
        
        # Combine all dataframes
        combined_df = pd.concat(dfs, ignore_index=True)
        
        # Normalize date columns to timezone-naive to avoid mixing issues when merging
        date_columns = ['posted_date', 'letter_issue_date']
        for col in date_columns:
            if col in combined_df.columns:
                # Convert to datetime, handling both timezone-aware and naive
                # Use utc=True to normalize, then remove timezone
                combined_df[col] = pd.to_datetime(combined_df[col], errors='coerce', utc=True)
                # Convert to timezone-naive date
                combined_df[col] = combined_df[col].dt.tz_localize(None).dt.date
        
        logger.info(f"Combined {len(combined_df)} total records from {len(dfs)} new files")
        
        return combined_df
        
    except Exception as e:
        logger.error(f"Error reading new bronze files: {e}")
        raise

def read_existing_silver(s3_client, bucket_name, silver_path):
    """Read existing silver Parquet file from S3"""
    try:
        silver_key = f"{silver_path.rstrip('/')}/{SILVER_MAIN_FILE}"
        
        try:
            response = s3_client.get_object(Bucket=bucket_name, Key=silver_key)
            parquet_data = response['Body'].read()
            
            # Read Parquet from bytes
            parquet_file = pq.ParquetFile(io.BytesIO(parquet_data))
            df = parquet_file.read().to_pandas()
            
            # Normalize date columns to avoid timezone mixing issues
            date_columns = ['posted_date', 'letter_issue_date']
            for col in date_columns:
                if col in df.columns:
                    # Convert to datetime, handling both timezone-aware and naive
                    df[col] = pd.to_datetime(df[col], errors='coerce', utc=True)
                    # Convert to timezone-naive date
                    df[col] = df[col].dt.tz_localize(None).dt.date
            
            logger.info(f"Read {len(df)} existing records from silver layer")
            return df
            
        except s3_client.exceptions.NoSuchKey:
            logger.info("No existing silver file found, will create new one")
            return pd.DataFrame()
            
    except Exception as e:
        logger.error(f"Error reading existing silver data: {e}")
        # If we can't read existing, return empty DataFrame and continue
        return pd.DataFrame()

def merge_with_existing(df_new, df_existing):
    """Merge new data with existing silver data"""
    try:
        if df_existing.empty:
            logger.info("No existing data, using new data only")
            return df_new.copy()
        
        if df_new.empty:
            logger.info("No new data, returning existing data")
            return df_existing.copy()
        
        # Combine both dataframes
        df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        logger.info(f"Merged: {len(df_existing)} existing + {len(df_new)} new = {len(df_combined)} total")
        
        return df_combined
        
    except Exception as e:
        logger.error(f"Error merging data: {e}")
        raise

def deduplicate_data(df):
    """Deduplicate records based on key fields"""
    try:
        if df.empty:
            return df
        
        original_count = len(df)
        
        # Convert date columns to datetime for proper comparison
        # Normalize to timezone-naive to avoid mixing issues
        date_columns = ['posted_date', 'letter_issue_date']
        for col in date_columns:
            if col in df.columns:
                # Convert to datetime, handling both timezone-aware and naive
                # Use utc=True to normalize, then remove timezone
                df[col] = pd.to_datetime(df[col], errors='coerce', utc=True)
                # Convert to timezone-naive date
                df[col] = df[col].dt.tz_localize(None).dt.date
        
        # Define deduplication key - combination of fields that uniquely identify a record
        dedup_columns = ['warning_letter_url_id']
        
        # Sort by source_last_modified to keep the most recent version
        if 'source_last_modified' in df.columns:
            df = df.sort_values('source_last_modified', ascending=False)
        
        # Drop duplicates, keeping the first (most recent) occurrence
        df_deduped = df.drop_duplicates(subset=dedup_columns, keep='first')
        
        duplicates_removed = original_count - len(df_deduped)
        logger.info(f"Deduplication: {original_count} → {len(df_deduped)} records ({duplicates_removed} duplicates removed)")
        
        # Add processing metadata
        df_deduped['processed_at'] = datetime.utcnow().isoformat()
        
        return df_deduped
        
    except Exception as e:
        logger.error(f"Error during deduplication: {e}")
        raise

def clean_data(df):
    """Clean and standardize the data"""
    try:
        if df.empty:
            return df
        
        df_clean = df.copy()
        
        # Define columns to exclude from string operations
        date_columns = ['posted_date', 'letter_issue_date']
        excluded_columns = ['source_file', 'source_last_modified', 'processed_at'] + date_columns
        
        # Strip whitespace from string columns (excluding date and metadata columns)
        string_columns = df_clean.select_dtypes(include=['object']).columns
        for col in string_columns:
            if col not in excluded_columns:
                try:
                    # Convert to string first, handling NaN values
                    df_clean[col] = df_clean[col].astype(str).replace('nan', '').str.strip()
                except (AttributeError, TypeError) as e:
                    # Log but continue - some columns may have incompatible types
                    logger.debug(f"Could not clean column '{col}': {type(e).__name__}")
        
        # Standardize company names (uppercase for consistency)
        if 'company_name' in df_clean.columns and 'company_name' not in excluded_columns:
            try:
                df_clean['company_name'] = df_clean['company_name'].astype(str).str.upper()
            except (AttributeError, TypeError) as e:
                logger.warning(f"Could not standardize company_name column: {type(e).__name__}")
        
        # Handle missing values in non-critical fields
        if 'response_letter' in df_clean.columns:
            df_clean['response_letter'] = df_clean['response_letter'].fillna('Not Available')
        if 'closeout_letter' in df_clean.columns:
            df_clean['closeout_letter'] = df_clean['closeout_letter'].fillna('Not Available')
        
        # Sort by letter_issue_date (most recent first)
        if 'letter_issue_date' in df_clean.columns:
            df_clean = df_clean.sort_values('letter_issue_date', ascending=False)
        
        logger.info("Data cleaning completed")
        
        return df_clean
        
    except Exception as e:
        logger.error(f"Error during data cleaning: {e}")
        raise

def save_to_silver(s3_client, df, bucket_name, silver_path):
    """
    Save deduplicated data to silver layer as Parquet format.
    Main file: fda_warning_letters_silver.parquet
    Archive: archive/YYYY/MM/DD/silver_TIMESTAMP.parquet
    """
    try:
        if df.empty:
            logger.warning("No data to save to silver layer")
            return None
        
        # Convert DataFrame to Parquet format in memory
        parquet_buffer = io.BytesIO()
        df.to_parquet(parquet_buffer, index=False, engine='pyarrow')
        parquet_data = parquet_buffer.getvalue()
        
        # Save main silver file
        main_key = f"{silver_path.rstrip('/')}/{SILVER_MAIN_FILE}"
        s3_client.put_object(
            Bucket=bucket_name,
            Key=main_key,
            Body=parquet_data,
            ContentType='application/parquet'
        )
        logger.info(f"Saved main silver file: s3://{bucket_name}/{main_key}")
        
        # Create archive copy with timestamp
        now = datetime.utcnow()
        archive_path = f"{silver_path.rstrip('/')}/archive/{now.year}/{now.month:02d}/{now.day:02d}"
        archive_filename = f"silver_{now.strftime('%Y%m%d_%H%M%S')}.parquet"
        archive_key = f"{archive_path}/{archive_filename}"
        
        s3_client.put_object(
            Bucket=bucket_name,
            Key=archive_key,
            Body=parquet_data,
            ContentType='application/parquet'
        )
        logger.info(f"Saved archive copy: s3://{bucket_name}/{archive_key}")
        
        # Calculate approximate size
        size_mb = len(parquet_data) / (1024 * 1024)
        
        return {
            'success': True,
            'bucket': bucket_name,
            'main_file': main_key,
            'archive_file': archive_key,
            'record_count': len(df),
            'size_mb': round(size_mb, 2),
            'format': 'parquet'
        }
        
    except Exception as e:
        logger.error(f"Error saving to silver layer: {e}", exc_info=True)
        raise

def write_to_tracking_table(df, table, columns_to_write):
    """
    Write only specific DataFrame columns to DynamoDB.
    Preserves existing status if it has been updated by another process.
    
    Args:
        df: pandas DataFrame
        table: DynamoDB table resource
        columns_to_write: list of column names to write
    """
    with table.batch_writer() as batch:
        for index, row in df.iterrows():
            # Ensure primary key is present
            primary_key = row.get('warning_letter_url_id')
            if not primary_key or pd.isna(primary_key):
                print(f"Skipping row {index}: missing primary key")
                continue

            # Load existing item (if any) so we can merge instead of overwriting
            existing_item = {}
            existing_status = None
            try:
                response = table.get_item(Key={'warning_letter_url_id': primary_key})
                if 'Item' in response:
                    existing_item = response['Item']
                    existing_status = existing_item.get('status')
            except Exception as e:
                logger.warning(f"Could not load existing item for {primary_key}: {e}")

            # Build the new/updated fields from the DataFrame row
            new_fields = {col: row[col] for col in columns_to_write if col in df.columns}

            # Handle NaN values
            new_fields = {k: v for k, v in new_fields.items() if pd.notna(v)}

            # Convert datetime and date objects to ISO 8601 format strings
            for key, value in new_fields.items():
                if isinstance(value, (datetime, pd.Timestamp)):
                    # Convert datetime to ISO 8601 format
                    new_fields[key] = value.isoformat()
                elif isinstance(value, pd.Timestamp):
                    # Handle pandas Timestamp
                    new_fields[key] = value.isoformat()
                elif hasattr(value, 'isoformat'):
                    # Handle date objects and other datetime-like objects
                    new_fields[key] = value.isoformat()

            # Preserve existing status if it has been updated (not "info_ingested")
            if existing_status and existing_status != 'info_ingested':
                new_fields['status'] = existing_status
                logger.debug(f"Preserving existing status '{existing_status}' for {primary_key}")

            # Merge existing attributes with new fields so we don't drop fields like bronze_path
            merged_item = dict(existing_item) if existing_item else {}
            merged_item.update(new_fields)

            batch.put_item(Item=merged_item)
            
    print(f"Successfully wrote {len(df)} records to DynamoDB")


def lambda_handler(event, context):
    """
    Lambda function that incrementally processes bronze data and saves to silver layer.
    Only processes new or modified files.
    """
    try:
        # Get configuration from environment variables
        bucket_name = os.getenv('S3_BUCKET_NAME')
        bronze_path = os.getenv('S3_WL_INFO_BRONZE_PATH')
        silver_path = os.getenv('S3_WL_INFO_SILVER_PATH')
        
        # Validate required parameters
        if not bucket_name:
            raise ValueError("bucket_name is required (from event or environment)")
        if not bronze_path:
            raise ValueError("bronze_path is required (from event or environment)")
        if not silver_path:
            raise ValueError("silver_path is required (from event or environment)")
        
        logger.info(f"Starting incremental silver layer processing...")
        logger.info(f"Bronze: s3://{bucket_name}/{bronze_path}")
        logger.info(f"Silver: s3://{bucket_name}/{silver_path}")
        
        s3_client = boto3.client('s3')
        
        # Step 1: Get new bronze files (incremental processing)
        logger.info("Step 1: Identifying new or modified bronze files...")
        new_files = get_new_bronze_files(s3_client, bucket_name, bronze_path, silver_path)
        
        if not new_files:
            logger.info("No new files to process")
            return {
                'statusCode': 200,
                'body': json.dumps({
                    'message': 'No new bronze files to process',
                    'record_count': 0,
                    'timestamp': datetime.utcnow().isoformat()
                })
            }
        
        # Step 2: Read new bronze files
        logger.info(f"Step 2: Reading {len(new_files)} new bronze files...")
        df_new = read_new_bronze_files(s3_client, bucket_name, new_files)
        
        if df_new.empty:
            logger.warning("No data read from new files")
            return {
                'statusCode': 200,
                'body': json.dumps({
                    'message': 'No data in new bronze files',
                    'record_count': 0,
                    'timestamp': datetime.utcnow().isoformat()
                })
            }
        
        # Step 3: Read existing silver data
        logger.info("Step 3: Reading existing silver data...")
        df_existing = read_existing_silver(s3_client, bucket_name, silver_path)
        
        # Step 4: Merge new data with existing
        logger.info("Step 4: Merging new data with existing silver data...")
        df_merged = merge_with_existing(df_new, df_existing)
        
        # Step 5: Deduplicate merged data
        logger.info("Step 5: Deduplicating merged data...")
        df_deduped = deduplicate_data(df_merged)
        
        # Step 6: Clean data
        logger.info("Step 6: Cleaning data...")
        df_clean = clean_data(df_deduped)
        
        # Step 7: Save to silver (Parquet format)
        logger.info("Step 7: Saving to silver layer (Parquet)...")
        silver_result = save_to_silver(s3_client, df_clean, bucket_name, silver_path)
        
        # Step 8: Update processing state
        logger.info("Step 8: Updating processing state...")
        state = get_processing_state(s3_client, bucket_name, silver_path)
        processed_files = state.get('processed_files', {})
        
        # Update state with newly processed files
        now_iso = datetime.utcnow().isoformat()
        for file_info in new_files:
            processed_files[file_info['key']] = {
                'last_processed': now_iso,
                'last_modified': file_info['last_modified'].isoformat() if hasattr(file_info['last_modified'], 'isoformat') else str(file_info['last_modified']),
                'size': file_info['size']
            }
        
        update_processing_state(s3_client, bucket_name, silver_path, processed_files)

        # Step 9: Write to DynamoDB tracking table
        logger.info("Step 9: Writing to DynamoDB tracking table...")
        # Add status column for all records
        df_clean['status'] = 'info_ingested'
        dynamodb = boto3.resource('dynamodb')
        tracking_table = dynamodb.Table('regintel_warning_letters_tracking')
        columns_to_write = ['warning_letter_url_id', 'company_name', 'subject','warning_letter_url','posted_date','letter_issue_date','source_last_modified','status']
        write_to_tracking_table(df_clean, table=tracking_table, columns_to_write=columns_to_write)
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Silver layer processing completed successfully',
                'new_files_processed': len(new_files),
                'new_records': len(df_new),
                'existing_records': len(df_existing),
                'total_records_after_merge': len(df_merged),
                'final_silver_records': len(df_clean),
                'duplicates_removed': len(df_merged) - len(df_clean),
                's3_upload': silver_result,
                'timestamp': datetime.utcnow().isoformat()
            }, default=str)
        }
        
    except Exception as e:
        logger.error(f"Lambda execution failed: {e}", exc_info=True)
        return {
            'statusCode': 500,
            'body': json.dumps({
                'error': str(e),
                'message': 'Silver layer processing failed',
                'timestamp': datetime.utcnow().isoformat()
            })
        }
