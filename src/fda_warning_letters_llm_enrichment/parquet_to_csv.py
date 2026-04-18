"""
Utility script to convert parquet files (summaries, insights, citations) to CSV for local inspection.
Can read from S3 or local files.
"""
import os
import boto3
import pandas as pd
import pyarrow.parquet as pq
import io
from datetime import datetime
from dotenv import load_dotenv
import argparse


def read_parquet_from_s3(s3_client, bucket_name, s3_key):
    """
    Read a parquet file from S3 and return as pandas DataFrame.
    
    Args:
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
        s3_key: S3 key (path) to the parquet file
    
    Returns:
        pandas DataFrame
    """
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=s3_key)
        parquet_data = response['Body'].read()
        
        # Read Parquet from bytes
        parquet_file = pq.ParquetFile(io.BytesIO(parquet_data))
        df = parquet_file.read().to_pandas()
        
        print(f"✓ Read {len(df)} records from s3://{bucket_name}/{s3_key}")
        return df
    except Exception as e:
        print(f"✗ Error reading from S3: {e}")
        raise


def read_parquet_local(file_path):
    """
    Read a parquet file from local filesystem and return as pandas DataFrame.
    
    Args:
        file_path: Local path to the parquet file
    
    Returns:
        pandas DataFrame
    """
    try:
        df = pd.read_parquet(file_path, engine='pyarrow')
        print(f"✓ Read {len(df)} records from {file_path}")
        return df
    except Exception as e:
        print(f"✗ Error reading local file: {e}")
        raise


def convert_to_csv(df, output_path):
    """
    Convert DataFrame to CSV and save locally.
    
    Args:
        df: pandas DataFrame
        output_path: Local path to save CSV file
    """
    try:
        df.to_csv(output_path, index=False)
        print(f"✓ Saved CSV to {output_path}")
        print(f"  Records: {len(df)}")
        print(f"  Columns: {len(df.columns)}")
    except Exception as e:
        print(f"✗ Error saving CSV: {e}")
        raise


def list_s3_parquet_files(s3_client, bucket_name, prefix):
    """
    List all parquet files in S3 matching the prefix.
    
    Args:
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
        prefix: S3 prefix to search
    
    Returns:
        List of file info dictionaries with 'key' and 'last_modified'
    """
    try:
        files = []
        paginator = s3_client.get_paginator('list_objects_v2')
        
        pages = paginator.paginate(
            Bucket=bucket_name,
            Prefix=prefix.rstrip('/') + '/'
        )
        
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    if key.endswith('.parquet'):
                        files.append({
                            'key': key,
                            'last_modified': obj['LastModified']
                        })
        
        # Sort by last modified (most recent first)
        files.sort(key=lambda x: x['last_modified'], reverse=True)
        return files
    except Exception as e:
        print(f"✗ Error listing S3 files: {e}")
        return []


def convert_summaries(bucket_name=None, s3_key=None, local_file=None, output_dir='./', date=None):
    """
    Convert summaries parquet to CSV.
    
    Args:
        bucket_name: S3 bucket name (if reading from S3)
        s3_key: S3 key to parquet file (if reading from S3)
        local_file: Local path to parquet file (if reading locally)
        output_dir: Directory to save CSV file
        date: Specific date to use (YYYY-MM-DD format), or None for latest
    """
    print("\n" + "="*60)
    print("Converting SUMMARIES to CSV")
    print("="*60)
    
    if local_file:
        df = read_parquet_local(local_file)
        output_path = os.path.join(output_dir, 'summaries.csv')
    elif bucket_name:
        s3_client = boto3.client('s3')
        
        if s3_key:
            # Use provided S3 key
            df = read_parquet_from_s3(s3_client, bucket_name, s3_key)
            output_path = os.path.join(output_dir, 'summaries.csv')
        else:
            # Find latest or date-specific file
            prefix = "bronze/warning-letters/summaries"
            files = list_s3_parquet_files(s3_client, bucket_name, prefix)
            
            if not files:
                print("✗ No parquet files found in S3")
                return
            
            if date:
                # Find file matching date
                matching_files = [f for f in files if date in f['key']]
                if matching_files:
                    selected_file = matching_files[0]
                else:
                    print(f"✗ No file found for date {date}")
                    return
            else:
                # Use latest file
                selected_file = files[0]
                print(f"Using latest file: {selected_file['key']}")
            
            df = read_parquet_from_s3(s3_client, bucket_name, selected_file['key'])
            output_path = os.path.join(output_dir, f'summaries_{date or "latest"}.csv')
    else:
        print("✗ Must provide either local_file or bucket_name")
        return
    
    convert_to_csv(df, output_path)
    print(f"\nColumns in summaries:")
    for col in df.columns:
        print(f"  - {col}")


def convert_insights(bucket_name=None, s3_key=None, local_file=None, output_dir='./', date=None):
    """
    Convert structured insights parquet to CSV.
    
    Args:
        bucket_name: S3 bucket name (if reading from S3)
        s3_key: S3 key to parquet file (if reading from S3)
        local_file: Local path to parquet file (if reading locally)
        output_dir: Directory to save CSV file
        date: Specific date to use (YYYY-MM-DD format), or None for latest
    """
    print("\n" + "="*60)
    print("Converting STRUCTURED INSIGHTS to CSV")
    print("="*60)
    
    if local_file:
        df = read_parquet_local(local_file)
        output_path = os.path.join(output_dir, 'structured_insights.csv')
    elif bucket_name:
        s3_client = boto3.client('s3')
        
        if s3_key:
            # Use provided S3 key
            df = read_parquet_from_s3(s3_client, bucket_name, s3_key)
            output_path = os.path.join(output_dir, 'structured_insights.csv')
        else:
            # Find latest or date-specific file
            prefix = "bronze/warning-letters/structured_insights"
            files = list_s3_parquet_files(s3_client, bucket_name, prefix)
            
            if not files:
                print("✗ No parquet files found in S3")
                return
            
            if date:
                # Find file matching date
                matching_files = [f for f in files if date in f['key']]
                if matching_files:
                    selected_file = matching_files[0]
                else:
                    print(f"✗ No file found for date {date}")
                    return
            else:
                # Use latest file
                selected_file = files[0]
                print(f"Using latest file: {selected_file['key']}")
            
            df = read_parquet_from_s3(s3_client, bucket_name, selected_file['key'])
            output_path = os.path.join(output_dir, f'structured_insights_{date or "latest"}.csv')
    else:
        print("✗ Must provide either local_file or bucket_name")
        return
    
    convert_to_csv(df, output_path)
    print(f"\nColumns in structured insights:")
    for col in df.columns:
        print(f"  - {col}")


def convert_citations(bucket_name=None, s3_key=None, local_file=None, output_dir='./', date=None):
    """
    Convert citations parquet to CSV.
    
    Args:
        bucket_name: S3 bucket name (if reading from S3)
        s3_key: S3 key to parquet file (if reading from S3)
        local_file: Local path to parquet file (if reading locally)
        output_dir: Directory to save CSV file
        date: Specific date to use (YYYY-MM-DD format), or None for latest
    """
    print("\n" + "="*60)
    print("Converting CITATIONS to CSV")
    print("="*60)
    
    if local_file:
        df = read_parquet_local(local_file)
        output_path = os.path.join(output_dir, 'citations.csv')
    elif bucket_name:
        s3_client = boto3.client('s3')
        
        if s3_key:
            # Use provided S3 key
            df = read_parquet_from_s3(s3_client, bucket_name, s3_key)
            output_path = os.path.join(output_dir, 'citations.csv')
        else:
            # Find latest or date-specific file
            prefix = "bronze/warning-letters/citations"
            files = list_s3_parquet_files(s3_client, bucket_name, prefix)
            
            if not files:
                print("✗ No parquet files found in S3")
                return
            
            if date:
                # Find file matching date
                matching_files = [f for f in files if date in f['key']]
                if matching_files:
                    selected_file = matching_files[0]
                else:
                    print(f"✗ No file found for date {date}")
                    return
            else:
                # Use latest file
                selected_file = files[0]
                print(f"Using latest file: {selected_file['key']}")
            
            df = read_parquet_from_s3(s3_client, bucket_name, selected_file['key'])
            output_path = os.path.join(output_dir, f'citations_{date or "latest"}.csv')
    else:
        print("✗ Must provide either local_file or bucket_name")
        return
    
    convert_to_csv(df, output_path)
    print(f"\nColumns in citations:")
    for col in df.columns:
        print(f"  - {col}")


def main():
    """Main function to handle command line arguments."""
    parser = argparse.ArgumentParser(
        description='Convert parquet files (summaries, insights, citations) to CSV for local inspection'
    )
    
    parser.add_argument(
        '--type',
        choices=['summaries', 'insights', 'citations', 'all'],
        default='all',
        help='Type of data to convert (default: all)'
    )
    
    parser.add_argument(
        '--source',
        choices=['s3', 'local'],
        default='s3',
        help='Source of parquet files: s3 or local (default: s3)'
    )
    
    parser.add_argument(
        '--bucket',
        type=str,
        help='S3 bucket name (required if source is s3)'
    )
    
    parser.add_argument(
        '--s3-key',
        type=str,
        help='Specific S3 key to parquet file (optional, otherwise uses latest)'
    )
    
    parser.add_argument(
        '--local-file',
        type=str,
        help='Local path to parquet file (required if source is local)'
    )
    
    parser.add_argument(
        '--date',
        type=str,
        help='Specific date to use (YYYY-MM-DD format, optional, uses latest if not specified)'
    )
    
    parser.add_argument(
        '--output-dir',
        type=str,
        default='./',
        help='Directory to save CSV files (default: current directory)'
    )
    
    args = parser.parse_args()
    
    # Load environment variables
    load_dotenv()
    
    # Get bucket name from environment if not provided
    if args.source == 's3' and not args.bucket:
        args.bucket = os.getenv('S3_BUCKET_NAME')
        if not args.bucket:
            print("✗ Error: S3_BUCKET_NAME not set in environment and --bucket not provided")
            return
    
    # Create output directory if it doesn't exist
    os.makedirs(args.output_dir, exist_ok=True)
    
    # Convert based on type
    if args.type in ['summaries', 'all']:
        if args.source == 'local':
            convert_summaries(local_file=args.local_file, output_dir=args.output_dir)
        else:
            convert_summaries(bucket_name=args.bucket, s3_key=args.s3_key, output_dir=args.output_dir, date=args.date)
    
    if args.type in ['insights', 'all']:
        if args.source == 'local':
            convert_insights(local_file=args.local_file, output_dir=args.output_dir)
        else:
            convert_insights(bucket_name=args.bucket, s3_key=args.s3_key, output_dir=args.output_dir, date=args.date)
    
    if args.type in ['citations', 'all']:
        if args.source == 'local':
            convert_citations(local_file=args.local_file, output_dir=args.output_dir)
        else:
            convert_citations(bucket_name=args.bucket, s3_key=args.s3_key, output_dir=args.output_dir, date=args.date)
    
    print("\n" + "="*60)
    print("✅ Conversion complete!")
    print("="*60)


if __name__ == "__main__":
    main()
