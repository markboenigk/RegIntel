"""
Lambda function to download HTML content for FDA warning letters.
This function reads from the tracking table in DynamoDB, downloads HTML from FDA pages,
stores both HTML and text versions in S3 bronze layer, and updates the tracking table.
"""
import json
import os
import boto3
import requests
from datetime import datetime
from boto3.dynamodb.conditions import Attr
import html2text


def fetch_records_by_status(table, status_value):
    """
    Fetch all records from DynamoDB where status equals the given value.
    Uses GSI for efficient querying instead of full table scan.
    
    IMPORTANT: Requires GSI named 'status-index' with partition key 'status'
    
    Args:
        table: DynamoDB table resource
        status_value: The status value to filter by
    
    Returns:
        List of items matching the filter
    """
    items = []
    
    try:
        # Use query against status GSI for efficient retrieval
        # Only reads items matching the status, not the entire table
        response = table.query(
            IndexName='status-index',
            KeyConditionExpression='#status = :status_value',
            ExpressionAttributeNames={
                '#status': 'status'
            },
            ExpressionAttributeValues={
                ':status_value': status_value
            }
        )
        
        items.extend(response['Items'])
        
        # Handle pagination if there are more results
        while 'LastEvaluatedKey' in response:
            response = table.query(
                IndexName='status-index',
                KeyConditionExpression='#status = :status_value',
                ExpressionAttributeNames={
                    '#status': 'status'
                },
                ExpressionAttributeValues={
                    ':status_value': status_value
                },
                ExclusiveStartKey=response['LastEvaluatedKey']
            )
            items.extend(response['Items'])
        
        print(f"Found {len(items)} records with status '{status_value}'")
        return items
        
    except Exception as e:
        print(f"Error fetching records: {e}")
        return []

def fetch_warning_letter_page(url):
    """
    Fetch the warning letter page from the URL
    """
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Connection': 'keep-alive'
    })
    response = session.get(url, timeout=30)
    response.raise_for_status()
    return response.text


def store_html_in_s3(s3_client, bucket_name, warning_letter_id, html_content):
    """
    Store raw HTML content in S3 bronze layer
    
    Args:
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
        warning_letter_id: Unique identifier for the warning letter
        html_content: Raw HTML content as string
    
    Returns:
        dict: S3 path and metadata
    """
    current_date = datetime.utcnow().strftime('%Y-%m-%d')
    try:
        # Define S3 key for bronze/html layer
        s3_key = f"bronze/warning-letters/html/{current_date}_{warning_letter_id}.html"
        
        # Store HTML in S3
        s3_client.put_object(
            Bucket=bucket_name,
            Key=s3_key,
            Body=html_content.encode('utf-8'),
            ContentType='text/html',
            Metadata={
                'document_id': warning_letter_id,
                'document_type': 'fda_warning_letter',
                'layer': 'bronze',
                'format': 'html',
                'uploaded_at': datetime.utcnow().isoformat()
            }
        )
        
        print(f"✓ Stored HTML: s3://{bucket_name}/{s3_key}")
        
        return {
            's3_path': f"s3://{bucket_name}/{s3_key}",
            's3_key': s3_key,
            'bucket': bucket_name,
            'size_bytes': len(html_content.encode('utf-8')),
            'stored_at': datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        print(f"✗ Error storing HTML in S3: {e}")
        raise


def store_text_in_s3(s3_client, bucket_name, warning_letter_id, text_content):
    """
    Store extracted text content in S3 bronze layer
    
    Args:
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
        warning_letter_id: Unique identifier for the warning letter
        text_content: Extracted text content as string
    
    Returns:
        dict: S3 path and metadata
    """
    current_date = datetime.utcnow().strftime('%Y-%m-%d')
    try:
        # Define S3 key for bronze/text layer
        s3_key = f"bronze/warning-letters/text/{current_date}_{warning_letter_id}.txt"
        
        # Store text in S3
        s3_client.put_object(
            Bucket=bucket_name,
            Key=s3_key,
            Body=text_content.encode('utf-8'),
            ContentType='text/plain',
            Metadata={
                'document_id': warning_letter_id,
                'document_type': 'fda_warning_letter',
                'layer': 'bronze',
                'format': 'text',
                'uploaded_at': datetime.utcnow().isoformat()
            }
        )
        
        print(f"✓ Stored text: s3://{bucket_name}/{s3_key}")
        
        return {
            's3_path': f"s3://{bucket_name}/{s3_key}",
            's3_key': s3_key,
            'bucket': bucket_name,
            'size_bytes': len(text_content.encode('utf-8')),
            'stored_at': datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        print(f"✗ Error storing text in S3: {e}")
        raise

def lambda_handler(event, context):
    """
    Lambda handler for downloading FDA warning letter HTML content and storing in S3.
    
    Fetches warning letters from FDA website, stores HTML and text versions in S3,
    and updates DynamoDB tracking table with S3 paths and status.
    
    Args:
        event: AWS Lambda event object
        context: AWS Lambda context object
    
    Returns:
        dict: Response with processing summary, success/error counts, and details
    """

    # Initialize AWS resources
    aws_region = os.getenv('AWS_REGION', 'us-east-1')
    dynamodb = boto3.resource('dynamodb', region_name=aws_region)
    s3_client = boto3.client('s3')
    dynamo_db_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
    bucket_name = os.getenv('S3_BUCKET_NAME')
    tracking_table = dynamodb.Table(dynamo_db_table_name)
    wl_w_info_ingested = fetch_records_by_status(tracking_table, 'info_ingested')
    print(wl_w_info_ingested)

    h = html2text.HTML2Text()
    h.ignore_links = False  # Keep links if you want them
    h.ignore_images = True
    
    # Track processing statistics
    total_records = len(wl_w_info_ingested)
    processed_count = 0
    success_count = 0
    error_count = 0
    processed_items = []
    errors = []

    for item in wl_w_info_ingested[:]:
        warning_letter_id = item['warning_letter_url_id']
        processed_count += 1
        
        try:
            website_url = "https://www.fda.gov/" + item['warning_letter_url']
            website_text = fetch_warning_letter_page(website_url)
            
            html_s3_response = store_html_in_s3(s3_client, bucket_name, warning_letter_id, website_text)
            _ = html_s3_response['s3_key']
            html_s3_path = html_s3_response['s3_path']

            # Convert HTML to text
            html_text = h.handle(website_text)
            text_s3_response = store_text_in_s3(s3_client, bucket_name, warning_letter_id, html_text)

            _ = text_s3_response['s3_key']
            text_s3_path = text_s3_response['s3_path']
            bronze_file_stored_at = datetime.utcnow().isoformat()

            # Update DynamoDB
            tracking_table.update_item(
                Key={'warning_letter_url_id': warning_letter_id},
                UpdateExpression='SET html_s3_path = :html_path, text_s3_path = :text_path, bronze_file_stored_at = :bronze_file_stored_at, #status = :status',
                ExpressionAttributeNames={
                    '#status': 'status'
                },
                ExpressionAttributeValues={
                    ':html_path': html_s3_path,
                    ':text_path': text_s3_path,
                    ':bronze_file_stored_at': bronze_file_stored_at,
                    ':status': 'raw_files_stored'
                },
                ReturnValues='UPDATED_NEW'
            )
            
            print(f"✓ Successfully processed {warning_letter_id}")
            success_count += 1
            processed_items.append({
                'warning_letter_id': warning_letter_id,
                'html_s3_path': html_s3_path,
                'text_s3_path': text_s3_path,
                'status': 'raw_files_stored'
            })
            
        except Exception as e:
            error_count += 1
            error_message = str(e)
            print(f"✗ Error processing {warning_letter_id}: {error_message}")
            errors.append({
                'warning_letter_id': warning_letter_id,
                'error': error_message
            })
            import traceback
            traceback.print_exc()

    return {
        "statusCode": 200,
        "body": json.dumps({
            "status": "success",
            "summary": {
                "total_records_found": total_records,
                "processed_count": processed_count,
                "success_count": success_count,
                "error_count": error_count
            },
            "processed_items": processed_items,
            "errors": errors,
            "timestamp": datetime.utcnow().isoformat()
        }, indent=2),
        "headers": {"Content-Type": "application/json"}
    }
