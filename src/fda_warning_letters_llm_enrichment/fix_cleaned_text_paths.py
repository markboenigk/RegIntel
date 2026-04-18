"""
Fix DynamoDB records by linking them to existing cleaned text files in S3
"""
import os
import boto3
from dotenv import load_dotenv
from boto3.dynamodb.conditions import Attr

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

# Find S3 files and update DynamoDB
prefix = f"silver/warning-letters/clean_text/"
print(f"Searching S3: s3://{bucket_name}/{prefix}")
print("="*60)

# Get all cleaned text files from S3
s3_files = {}
try:
    paginator = s3_client.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket_name, Prefix=prefix)
    
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                key = obj['Key']
                if key.endswith('_cleaned.txt'):
                    # Extract warning_letter_id from filename
                    # Format: {date}_{warning_letter_id}_cleaned.txt
                    filename = key.split('/')[-1]
                    parts = filename.replace('_cleaned.txt', '').split('_', 1)
                    if len(parts) == 2:
                        warning_letter_id = parts[1]
                        s3_files[warning_letter_id] = {
                            's3_key': key,
                            's3_path': f"s3://{bucket_name}/{key}",
                            'size': obj['Size'],
                            'last_modified': obj['LastModified']
                        }
except Exception as e:
    print(f"Error listing S3 files: {e}")
    exit(1)

print(f"Found {len(s3_files)} cleaned text files in S3\n")

# Update DynamoDB records
updated_count = 0
not_found_count = 0
already_has_path = 0

for item in items:
    warning_letter_id = item.get('warning_letter_url_id', 'N/A')
    cleaned_text_s3_path = item.get('cleaned_text_s3_path')
    
    # Skip if already has path
    if cleaned_text_s3_path and cleaned_text_s3_path.strip():
        already_has_path += 1
        continue
    
    # Find matching S3 file
    if warning_letter_id in s3_files:
        s3_file_info = s3_files[warning_letter_id]
        
        try:
            # Update DynamoDB record
            table.update_item(
                Key={'warning_letter_url_id': warning_letter_id},
                UpdateExpression='SET cleaned_text_s3_path = :cleaned_text_s3_path',
                ExpressionAttributeValues={
                    ':cleaned_text_s3_path': s3_file_info['s3_path']
                }
            )
            print(f"✓ Updated {warning_letter_id}")
            print(f"  Path: {s3_file_info['s3_path']}")
            updated_count += 1
        except Exception as e:
            print(f"✗ Error updating {warning_letter_id}: {e}")
    else:
        print(f"⚠ No S3 file found for {warning_letter_id}")
        not_found_count += 1

print("\n" + "="*60)
print("SUMMARY")
print("="*60)
print(f"Records updated: {updated_count}")
print(f"Records already had path: {already_has_path}")
print(f"Records without S3 file: {not_found_count}")
print(f"Total records checked: {len(items)}")
print()

if updated_count > 0:
    print("✅ Successfully updated DynamoDB records!")
    print("You can now run the LLM enrichment lambda to process these records.")
else:
    print("No records were updated.")
