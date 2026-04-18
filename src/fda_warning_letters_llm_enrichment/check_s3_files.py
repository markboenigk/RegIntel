"""
Check if cleaned text files exist in S3 for records without cleaned_text_s3_path
"""
import os
import boto3
from dotenv import load_dotenv
from boto3.dynamodb.conditions import Attr
from datetime import datetime

load_dotenv()

s3_client = boto3.client('s3')
dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
bucket_name = os.getenv('S3_BUCKET_NAME')
table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
table = dynamodb.Table(table_name)

# Fetch records with status 'extracted_metadata_stored' but no cleaned_text_s3_path
print("Fetching records...")
response = table.scan(
    FilterExpression=Attr('status').eq('extracted_metadata_stored')
)

items = response['Items']
while 'LastEvaluatedKey' in response:
    response = table.scan(
        FilterExpression=Attr('status').eq('extracted_metadata_stored'),
        ExclusiveStartKey=response['LastEvaluatedKey']
    )
    items.extend(response['Items'])

print(f"Found {len(items)} records with status 'extracted_metadata_stored'\n")

# Check S3 for cleaned text files
current_date = datetime.utcnow().strftime('%Y-%m-%d')
prefix = f"silver/warning-letters/clean_text/"

print(f"Checking S3 for cleaned text files in: s3://{bucket_name}/{prefix}")
print("="*60)

files_found = []
files_missing = []

for item in items:
    warning_letter_id = item.get('warning_letter_url_id', 'N/A')
    cleaned_text_s3_path = item.get('cleaned_text_s3_path')
    
    if cleaned_text_s3_path and cleaned_text_s3_path.strip():
        continue  # Skip records that already have cleaned_text_s3_path
    
    # Try to find the file in S3 (check multiple possible date patterns)
    found = False
    possible_keys = [
        f"silver/warning-letters/clean_text/{current_date}_{warning_letter_id}_cleaned.txt",
        f"silver/warning-letters/clean_text/*_{warning_letter_id}_cleaned.txt",
    ]
    
    # List objects with the warning_letter_id in the name
    try:
        response = s3_client.list_objects_v2(
            Bucket=bucket_name,
            Prefix=prefix
        )
        
        if 'Contents' in response:
            for obj in response['Contents']:
                if warning_letter_id in obj['Key'] and obj['Key'].endswith('_cleaned.txt'):
                    files_found.append({
                        'id': warning_letter_id,
                        's3_key': obj['Key'],
                        's3_path': f"s3://{bucket_name}/{obj['Key']}",
                        'size': obj['Size'],
                        'last_modified': obj['LastModified']
                    })
                    found = True
                    break
    except Exception as e:
        print(f"Error checking S3 for {warning_letter_id}: {e}")
    
    if not found:
        files_missing.append(warning_letter_id)

print(f"\nFiles FOUND in S3: {len(files_found)}")
print(f"Files MISSING in S3: {len(files_missing)}")
print()

if files_found:
    print("="*60)
    print("FILES FOUND IN S3 (first 10)")
    print("="*60)
    for file_info in files_found[:10]:
        print(f"ID: {file_info['id']}")
        print(f"  S3 Path: {file_info['s3_path']}")
        print(f"  Size: {file_info['size']} bytes")
        print(f"  Last Modified: {file_info['last_modified']}")
        print()

if files_missing:
    print("="*60)
    print("FILES MISSING IN S3 (first 10)")
    print("="*60)
    for warning_letter_id in files_missing[:10]:
        print(f"  {warning_letter_id}")
    print()

print("="*60)
print("RECOMMENDATION")
print("="*60)
if files_found:
    print(f"Found {len(files_found)} files in S3 that aren't linked in DynamoDB.")
    print("You can update DynamoDB records to point to these files.")
elif files_missing:
    print(f"None of the cleaned text files exist in S3.")
    print("You need to re-run the parse_metadata lambda to create them.")
    print("However, the lambda only processes records with status 'raw_files_stored'.")
    print("You may need to:")
    print("1. Reset the status of these records back to 'raw_files_stored'")
    print("2. Or modify the parse_metadata lambda to reprocess records without cleaned_text_s3_path")
