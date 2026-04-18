"""
Diagnostic script to check why records don't have cleaned_text_s3_path
"""
import os
import boto3
from dotenv import load_dotenv
from boto3.dynamodb.conditions import Attr

load_dotenv()

dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
table = dynamodb.Table(table_name)

# Fetch records with status 'extracted_metadata_stored'
print("Fetching records with status 'extracted_metadata_stored'...")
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

print(f"\nFound {len(items)} records with status 'extracted_metadata_stored'\n")

# Analyze records
has_cleaned_text = []
no_cleaned_text = []
no_text_path_field = []

for item in items:
    warning_letter_id = item.get('warning_letter_url_id', 'N/A')
    cleaned_text_s3_path = item.get('cleaned_text_s3_path')
    text_s3_path = item.get('text_s3_path')  # Alternative field name
    order_valid = item.get('order_valid')
    
    if cleaned_text_s3_path and cleaned_text_s3_path.strip():
        has_cleaned_text.append({
            'id': warning_letter_id,
            'path': cleaned_text_s3_path,
            'order_valid': order_valid
        })
    elif text_s3_path and text_s3_path.strip():
        has_cleaned_text.append({
            'id': warning_letter_id,
            'path': text_s3_path,
            'order_valid': order_valid,
            'note': 'Using text_s3_path field'
        })
    elif cleaned_text_s3_path is None or cleaned_text_s3_path == '':
        no_cleaned_text.append({
            'id': warning_letter_id,
            'order_valid': order_valid,
            'text_s3_path': text_s3_path,
            'cleaned_text_s3_path': cleaned_text_s3_path
        })
    else:
        no_text_path_field.append({
            'id': warning_letter_id,
            'order_valid': order_valid
        })

print("="*60)
print("SUMMARY")
print("="*60)
print(f"Records WITH cleaned_text_s3_path: {len(has_cleaned_text)}")
print(f"Records WITHOUT cleaned_text_s3_path (None/empty): {len(no_cleaned_text)}")
print(f"Records missing field entirely: {len(no_text_path_field)}")
print()

if has_cleaned_text:
    print("="*60)
    print("RECORDS WITH CLEANED TEXT")
    print("="*60)
    for record in has_cleaned_text[:5]:  # Show first 5
        print(f"ID: {record['id']}")
        print(f"  Path: {record['path']}")
        print(f"  Order Valid: {record.get('order_valid', 'N/A')}")
        if 'note' in record:
            print(f"  Note: {record['note']}")
        print()

if no_cleaned_text:
    print("="*60)
    print("RECORDS WITHOUT CLEANED TEXT (Sample)")
    print("="*60)
    for record in no_cleaned_text[:10]:  # Show first 10
        print(f"ID: {record['id']}")
        print(f"  Order Valid: {record.get('order_valid', 'N/A')}")
        print(f"  cleaned_text_s3_path: {record.get('cleaned_text_s3_path')}")
        print(f"  text_s3_path: {record.get('text_s3_path')}")
        print()
    
    # Count by order_valid status
    order_valid_count = sum(1 for r in no_cleaned_text if r.get('order_valid') == True)
    order_invalid_count = sum(1 for r in no_cleaned_text if r.get('order_valid') == False)
    order_unknown_count = len(no_cleaned_text) - order_valid_count - order_invalid_count
    
    print(f"\nBreakdown of records without cleaned_text_s3_path:")
    print(f"  Order Valid = True: {order_valid_count}")
    print(f"  Order Valid = False: {order_invalid_count}")
    print(f"  Order Valid = Unknown: {order_unknown_count}")

print("\n" + "="*60)
print("RECOMMENDATION")
print("="*60)
if len(no_cleaned_text) > 0:
    print("These records likely failed text block order validation or content extraction.")
    print("You may need to:")
    print("1. Re-run the parse_metadata lambda to retry extraction")
    print("2. Check the text files in S3 to see if they have the expected structure")
    print("3. Review the order_valid field to understand why validation failed")
else:
    print("All records have cleaned_text_s3_path. You can proceed with LLM enrichment.")
