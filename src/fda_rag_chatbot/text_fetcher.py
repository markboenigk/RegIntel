"""
Fetch full warning letter text from S3 for context-stuffing mode.

Used in single-letter chat to bypass the RAG embedding/retrieval pipeline
and pass the entire letter text directly to the LLM.
"""
import boto3


def extract_s3_key(s3_path):
    """Extract S3 key from a full S3 URI (s3://bucket/key) or plain key."""
    if s3_path.startswith('s3://'):
        path_without_prefix = s3_path[5:]
        first_slash = path_without_prefix.find('/')
        if first_slash != -1:
            return path_without_prefix[first_slash + 1:]
        return ''
    return s3_path


def fetch_full_letter_text(warning_letter_url_id, dynamodb, s3_client,
                           tracking_table_name, data_bucket):
    """
    Fetch the full cleaned text for a warning letter from S3.

    Looks up the letter in DynamoDB to find the S3 path, then reads the text.
    Falls back from cleaned_text_s3_path (silver) to text_s3_path (bronze).

    Args:
        warning_letter_url_id: Letter ID (DynamoDB partition key)
        dynamodb: boto3 DynamoDB resource
        s3_client: boto3 S3 client
        tracking_table_name: DynamoDB table name
        data_bucket: S3 bucket for letter data

    Returns:
        str: Full letter text, or None if not found
    """
    table = dynamodb.Table(tracking_table_name)

    response = table.get_item(Key={'warning_letter_url_id': warning_letter_url_id})
    item = response.get('Item')
    if not item:
        print(f"Letter not found in tracking table: {warning_letter_url_id}")
        return None

    # Try cleaned text first (silver layer), then raw text (bronze)
    s3_path = item.get('cleaned_text_s3_path') or item.get('text_s3_path')
    if not s3_path:
        print(f"No text S3 path for {warning_letter_url_id}")
        return None

    s3_key = extract_s3_key(s3_path)
    try:
        obj = s3_client.get_object(Bucket=data_bucket, Key=s3_key)
        text = obj['Body'].read().decode('utf-8')
        print(f"Fetched full letter text for {warning_letter_url_id} ({len(text)} chars)")
        return text
    except Exception as e:
        print(f"Failed to fetch letter text from S3 ({s3_key}): {e}")
        return None
