"""
FDA Warning Letters Parse Metadata Lambda

Reads downloaded HTML from the S3 bronze layer, extracts structured
metadata (company, issuing office, subject, dates, CFR citations),
and writes per-letter Parquet files back to the bronze layer for
downstream silver consolidation.
"""
import json
import os
import re
import io
import boto3
import pandas as pd
from datetime import datetime
from boto3.dynamodb.conditions import Attr



def extract_s3_key(s3_path):
    """
    Extract the S3 key from either a full S3 URI or just the key.
    
    Args:
        s3_path: Either a full S3 URI (s3://bucket/key) or just the key
    
    Returns:
        str: The S3 key (path within the bucket), or empty string if invalid
    """
    if not s3_path:
        return ''
    
    if s3_path.startswith('s3://'):
        # Remove 's3://' prefix and extract everything after the first '/'
        path_without_prefix = s3_path[5:]  # Remove 's3://'
        # Find the first '/' which separates bucket from key
        first_slash = path_without_prefix.find('/')
        if first_slash != -1:
            return path_without_prefix[first_slash + 1:]  # Return everything after bucket name
        else:
            return ''  # No key, just bucket
    else:
        # Already just a key
        return s3_path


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

def clean_line(line):
    # Remove markdown links [text](url)
    line = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', line)
    return line.strip()


def identify_text_block_positions(lines, text_block_identifier, case_sensitive=False):
    start_idx = None
    
    # Check if it's a simple string (not a regex pattern)
    # Simple strings don't contain regex special characters like \s, (?i), *, etc.
    is_simple_string = not any(char in text_block_identifier for char in ['\\', '(', '?', '*', '+', '[', ']', '^', '$', '|'])

    for i, line in enumerate(lines):
        if is_simple_string:
            # Use simple substring matching
            if case_sensitive:
                if text_block_identifier in line:
                    start_idx = i
                    break
            else:
                if text_block_identifier.lower() in line.lower():
                    start_idx = i
                    break
        else:
            # Use regex matching
            flags = 0 if case_sensitive else re.IGNORECASE
            if re.search(text_block_identifier, line, flags):
                start_idx = i
                break
    return start_idx


def check_text_block_order(text_block_positions, text_block_dict, warning_letter_id):
    """
    Data quality check: Verify text blocks are found in subsequent order.
    
    Args:
        text_block_positions: Dictionary containing text block positions
        text_block_dict: Dictionary defining the expected order of text blocks
        warning_letter_id: ID of the warning letter for logging
    
    Returns:
        bool: True if blocks are in correct order, False otherwise
    """
    order_valid = True
    prev_idx = None
    order_violations = []
    
    for text_block in text_block_dict:
        current_idx = text_block_positions.get(text_block)
        if current_idx is not None:
            if prev_idx is not None and current_idx <= prev_idx:
                order_valid = False
                order_violations.append(f"{text_block} (index {current_idx}) should come after previous block (index {prev_idx})")
            prev_idx = current_idx
    
    if not order_valid:
        print(f"WARNING: Order violation detected for {warning_letter_id}")
        for violation in order_violations:
            print(f"  - {violation}")
    else:
        print(f"✓ Order check passed for {warning_letter_id}")
    
    return order_valid


def get_content_between_text_blocks(text_block_position_1, text_block_position_2, lines):
    if text_block_position_1 is not None and text_block_position_2 is not None:
        content = lines[text_block_position_1+1:text_block_position_2]
        content = [clean_line(line) for line in content]
        content_str = '\n'.join(content)
        return content_str
    else:
        return None

def get_delivery_method_content(delivery_method_content):
    deliver_method = {}
    if delivery_method_content is None:
        deliver_method['delivery_method'] = None
        return deliver_method
    delivery_method_match = re.search(
    r'\bvia\b\s*(.*?)\s*Reference\s*#:',
    delivery_method_content,
    re.IGNORECASE | re.DOTALL
)
    if delivery_method_match:
        result = delivery_method_match.group(1).strip()
        deliver_method['delivery_method'] = result
    else:
        deliver_method['delivery_method'] = None

    reference_number_match = re.search(r'Reference\s*#:\s*([\s\S]+)', delivery_method_content)
    if reference_number_match:
        result = reference_number_match.group(1).strip()
        deliver_method['reference_number'] = result
    else:
        deliver_method['reference_number'] = None   

    return deliver_method

def get_product_content(product_content):
    product = {}
    if product_content is None:
        product['product'] = None
        return product
    product_match = re.search(r'([\s\S]*?)\n\s*\*\s*\*\s*\*', product_content)
    if product_match:
        result = product_match.group(1).strip()
        results = result.split('\n')
        product['product'] = results
    else:
        product['product'] = None   

    return product


def get_recipient_content(recipient_content):
    """
    Parse recipient information from warning letter text.
    
    Args:
        recipient_content: String containing recipient section text
    
    Returns:
        Dictionary with recipient_name, recipient_title, company_name, 
        address_lines, country, and emails
    """
    recipient = {
        'recipient_name': None,
        'recipient_title': None,
        'company_name': None,
        'address_lines': None,
        'country': None,
        'emails': None
    }
    
    if recipient_content is None:
        return recipient
    
    # Parse Recipient Name
    name_match = re.search(r'Recipient\s+Name\s*\n\s*(.+?)(?:\n\s*\n|Recipient\s+Title|$)', recipient_content, re.IGNORECASE | re.DOTALL)
    if name_match:
        recipient['recipient_name'] = clean_line(name_match.group(1))
    
    # Parse Recipient Title (optional)
    title_match = re.search(r'Recipient\s+Title\s*\n\s*(.+?)(?:\n\s*\n|$)', recipient_content, re.IGNORECASE | re.DOTALL)
    if title_match:
        recipient['recipient_title'] = clean_line(title_match.group(1))
    
    # Extract emails (may be markdown links or plain text)
    emails = []
    # Match markdown email links: [email](mailto:email)
    email_markdown_pattern = r'\[([^\]]+@[^\]]+)\]\(mailto:[^)]+\)'
    email_matches = re.findall(email_markdown_pattern, recipient_content)
    emails.extend([clean_line(email) for email in email_matches])
    
    # Match plain email addresses (if no markdown found)
    if not emails:
        email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
        email_matches = re.findall(email_pattern, recipient_content)
        emails.extend([clean_line(email) for email in email_matches])
    
    recipient['emails'] = emails if emails else None
    
    # Remove email section from content for further parsing
    content_without_emails = re.sub(r'\[([^\]]+@[^\]]+)\]\(mailto:[^)]+\)', '', recipient_content)
    content_without_emails = re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', '', content_without_emails)
    
    # Extract country (typically "United States" or other country names)
    # Look for country at the end of address section, before emails or end of content
    # Common countries: United States, India, etc.
    country_pattern = r'(United\s+States|India|China|Canada|Mexico|Brazil|United\s+Kingdom|Germany|France|Japan|South\s+Korea|Australia|Italy|Spain|Netherlands|Switzerland|Sweden|Norway|Denmark|Finland|Poland|Belgium|Austria|Portugal|Greece|Ireland|New\s+Zealand|Singapore|Malaysia|Thailand|Philippines|Indonesia|Vietnam|Taiwan|Hong\s+Kong|Israel|Turkey|Russia|South\s+Africa|Egypt|Saudi\s+Arabia|UAE|Argentina|Chile|Colombia|Peru|Venezuela)'
    
    country_matches = list(re.finditer(country_pattern, content_without_emails, re.IGNORECASE))
    country_match = None
    if country_matches:
        # Take the last match as it's likely the country (at end of address)
        country_match = country_matches[-1]
    
    if country_match:
        recipient['country'] = country_match.group(0).strip()
        # Remove country from content for address extraction
        content_without_emails = content_without_emails[:country_match.start()] + content_without_emails[country_match.end():]
    
    # Remove "Recipient Name" and "Recipient Title" sections
    content_cleaned = re.sub(r'Recipient\s+Name\s*\n\s*.*?(?=\n\s*\n|Recipient\s+Title|$)', '', content_without_emails, flags=re.IGNORECASE | re.DOTALL)
    content_cleaned = re.sub(r'Recipient\s+Title\s*\n\s*.*?(?=\n\s*\n|$)', '', content_cleaned, flags=re.IGNORECASE | re.DOTALL)
    
    # Split into lines and clean
    lines = [clean_line(line) for line in content_cleaned.split('\n')]
    lines = [line for line in lines if line]  # Remove empty lines
    
    if lines:
        # First non-empty line after name/title is likely company name
        # Company name is typically a single line before address
        potential_company = lines[0] if lines else None
        
        # Check if it looks like a company name (not an address line)
        # Address lines typically contain numbers, street names, or city/state patterns
        address_indicators = [
            r'\d+',  # Contains numbers (street numbers)
            r'\b(St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Way|Ct|Court)\b',  # Street types
            r'\b[A-Z]{2}\s+\d{5}',  # State ZIP pattern (e.g., "DE 19801")
            r',\s*[A-Z]{2}'  # City, State pattern
        ]
        
        is_address_line = any(re.search(pattern, potential_company, re.IGNORECASE) for pattern in address_indicators)
        
        if not is_address_line and potential_company:
            recipient['company_name'] = potential_company
            address_lines = lines[1:]
        else:
            address_lines = lines
        
        # Filter out empty lines and clean address lines
        address_lines = [line for line in address_lines if line and line.strip()]
        recipient['address_lines'] = address_lines if address_lines else None
    
    return recipient


def get_issuing_office_content(issuing_office_content):
    """
    Parse issuing office information from warning letter text.
    
    Args:
        issuing_office_content: String containing issuing office section text
    
    Returns:
        Dictionary with issuing_office name
    """
    issuing_office = {
        'issuing_office': None
    }
    
    if issuing_office_content is None:
        return issuing_office
    
    # Extract everything before country name (United States, India, etc.)
    # Common countries pattern
    country_pattern = r'(United\s+States|India|China|Canada|Mexico|Brazil|United\s+Kingdom|Germany|France|Japan|South\s+Korea|Australia|Italy|Spain|Netherlands|Switzerland|Sweden|Norway|Denmark|Finland|Poland|Belgium|Austria|Portugal|Greece|Ireland|New\s+Zealand|Singapore|Malaysia|Thailand|Philippines|Indonesia|Vietnam|Taiwan|Hong\s+Kong|Israel|Turkey|Russia|South\s+Africa|Egypt|Saudi\s+Arabia|UAE|Argentina|Chile|Colombia|Peru|Venezuela)'
    
    # Find country position
    country_match = re.search(country_pattern, issuing_office_content, re.IGNORECASE)
    
    if country_match:
        # Extract everything before the country
        office_text = issuing_office_content[:country_match.start()].strip()
    else:
        # If no country found, use all content
        office_text = issuing_office_content.strip()
    
    # Clean and extract the office name
    if office_text:
        # Split into lines and clean
        lines = [clean_line(line) for line in office_text.split('\n')]
        lines = [line for line in lines if line]  # Remove empty lines
        
        if lines:
            # Join all non-empty lines as the issuing office name
            issuing_office['issuing_office'] = ' '.join(lines)
    
    return issuing_office


# FDA site text often uses "Warning Letter 320-26-50"; older extracts used markdown **Warning Letter**.
# Avoid matching body text like "This warning letter summarizes" (no reference id after "letter").
START_WL_LINE_PATTERN = r"(?i)(\*\*\s*warning\s+letter\s*\*|warning\s+letter\s+[\d\-./]+)"


def extract_issuing_office_from_letter(lines, text_block_positions, full_text=None):
    """
    Resolve issuing office from letter text.

    The previous logic only scanned lines *between* the Issuing Office marker and the start of the
    letter body. On current FDA pages the office name sits on the same line as
    "Issuing Office: …", so that slice contained only "United States" / separators and the real
    name was dropped.
    """
    io_idx = text_block_positions.get('issuing_office')
    start_wl_idx = text_block_positions.get('start_wl_content')

    if io_idx is not None and 0 <= io_idx < len(lines):
        line = clean_line(lines[io_idx])
        m = re.search(r'(?i)issuing\s+office\s*:\s*(.+)$', line)
        if m:
            name = m.group(1).strip()
            if name and name.lower() not in ('not stated', 'not provided', 'not mentioned', 'none'):
                return name

    if io_idx is not None and start_wl_idx is not None:
        raw = get_content_between_text_blocks(io_idx, start_wl_idx, lines)
        parsed = get_issuing_office_content(raw)
        if parsed.get('issuing_office'):
            return parsed['issuing_office']

    if full_text:
        m = re.search(r'(?im)^\s*Issuing\s+Office\s*:\s*(.+?)\s*$', full_text)
        if m:
            name = m.group(1).strip()
            if name and name.lower() not in ('not stated', 'not provided', 'not mentioned', 'none'):
                return name

    return None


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
        s3_key = f"silver/warning-letters/clean_text/{current_date}_{warning_letter_id}_cleaned.txt"
        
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

def save_to_parquet(s3_client, df, bucket_name, path):
    """
    Save deduplicated data to parquet file.

    Args:
        s3_client: boto3 S3 client
        df: pandas DataFrame
        bucket_name: S3 bucket name
        path: S3 path

    Returns:
    """
    try:
        # Convert DataFrame to Parquet format in memory
        parquet_buffer = io.BytesIO()
        df.to_parquet(parquet_buffer, index=False, engine='pyarrow')
        parquet_data = parquet_buffer.getvalue()
        
        # Save parquet file to the specified path
        s3_client.put_object(
            Bucket=bucket_name,
            Key=path,
            Body=parquet_data,
            ContentType='application/parquet'
        )
        print(f"✓ Saved file: s3://{bucket_name}/{path}")
        

        
        # Calculate approximate size
        size_mb = len(parquet_data) / (1024 * 1024)
        
        return {
            'success': True,
            'bucket': bucket_name,
            's3_path': path,
            'record_count': len(df),
            'size_mb': round(size_mb, 2),
            'format': 'parquet'
        }
        
    except Exception as e:
        print(f"✗ Error saving to parquet: {e}")
        raise



def lambda_handler(event, context):
    """
    Simple hello world lambda handler.
    
    Args:
        event: Lambda event object
        context: Lambda context object
    
    Returns:
        dict: Response with statusCode, body, and headers
    """
    print("Hello World from lambda_handler!")
    print(f"Event: {json.dumps(event, indent=2)}")
    print(f"Context function name: {context.function_name}")

    # Initialize AWS resources
    aws_region = os.getenv('AWS_REGION', 'us-east-1')
    dynamodb = boto3.resource('dynamodb', region_name=aws_region)
    s3_client = boto3.client('s3')
    dynamo_db_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
    bucket_name = os.getenv('S3_BUCKET_NAME')
    tracking_table = dynamodb.Table(dynamo_db_table_name)
    wl_w_raw_files_stored = fetch_records_by_status(tracking_table, 'raw_files_stored')


    # List to store all extracted data for DataFrame
    extracted_data_list = []

    # Check if any records were found
    if not wl_w_raw_files_stored:
        print("⚠️  No records found with status 'raw_files_stored'. Exiting.")
        return {
            "statusCode": 200,
            "body": json.dumps({
                "message": "No records to process",
                "records_found": 0,
                "function_name": context.function_name
            }, indent=2),
            "headers": {"Content-Type": "application/json"}
        }

    print(f"📋 Processing {len(wl_w_raw_files_stored)} records with status 'raw_files_stored'")

    for item in wl_w_raw_files_stored[:]:
        
        warning_letter_id = item.get('warning_letter_url_id')
        if not warning_letter_id:
            print(f"⚠️  Skipping record: missing 'warning_letter_url_id'")
            continue
        
        # Try to get text_s3_key or text_s3_path (handle both field names)
        # First, try to get text_s3_path (might be full URI or just key)
        text_s3_path = item.get('text_s3_path', '')
        
        # Extract S3 key from path (handles both full URI and just key)
        text_s3_key = extract_s3_key(text_s3_path) if text_s3_path else ''
        
        # If we still don't have a key, try direct text_s3_key field (might be just the key)
        if not text_s3_key:
            text_s3_key = item.get('text_s3_key', '')
            # If text_s3_key is a full URI, extract the key
            if text_s3_key:
                text_s3_key = extract_s3_key(text_s3_key)
        
        # If we have text_s3_key but no text_s3_path, construct the path for logging
        if text_s3_key and not text_s3_path:
            text_s3_path = f"s3://{bucket_name}/{text_s3_key}"
        
        # Skip if we don't have a valid S3 key
        if not text_s3_key:
            print(f"⚠️  Skipping {warning_letter_id}: missing 'text_s3_key' or 'text_s3_path'")
            print(f"   Available fields: {list(item.keys())}")
            continue

        # Initialize row data dictionary
        row_data = {
            'warning_letter_url_id': warning_letter_id,
            'text_s3_key': text_s3_key,
            'text_s3_path': text_s3_path
        }

        text_block_positions = {'warning_letter_url_id': warning_letter_id}
        print()
        print('*'*40)
        print(warning_letter_id)
        print(f"S3 Key: {text_s3_key}")
        print(f"S3 Path: {text_s3_path}")

        # Read text from S3 - get_object() needs just the key, not the full path
        response = s3_client.get_object(Bucket=bucket_name, Key=text_s3_key)
        text_content = response['Body'].read().decode('utf-8')
        print(f"Text content length: {len(text_content)} characters")
        #print(text_content[:500])  # Print first 500 chars as preview
        text_block_dict = {
            "start_page": "WARNING LETTER",  # Simple substring match
            "delivery_method": r"(?i)delivery\s+method\s*:",
            "product": r"(?i)product\s*:",
            "recipient": r"(?i)recipient\s*:",
            "issuing_office": r"(?i)issuing\s+office\s*:",
            "start_wl_content": START_WL_LINE_PATTERN,
            "end_wl_content": r"(?i)sincerely",
            "current_of_date": r"(?i)\*\s*##\s+content\s+current\s+as\s+of\s*:",
            "feedback": r"(?i)\*\s*\[FDA\s+Archive\]\(/about-fda/about-website/fdagov-archive\)"
        }

        # Convert text content to lines
        lines = text_content.splitlines()
        
   
        for text_block in text_block_dict:
            case_sensitive = (text_block == "start_page")
            block_idx = identify_text_block_positions(lines, text_block_identifier=text_block_dict[text_block], case_sensitive=case_sensitive)
            
            if block_idx is not None:
                print(f"Found {text_block} at index {block_idx}")
                text_block_positions[text_block] = block_idx
            else:
                print(f"Could not find {text_block}")
                text_block_positions[text_block] = None
        
        # Data quality check: Verify text blocks are in subsequent order
        order_valid = check_text_block_order(text_block_positions, text_block_dict, warning_letter_id)
        text_block_positions['order_valid'] = order_valid
        row_data['order_valid'] = order_valid

        if order_valid:
            delivery_method_content_raw = get_content_between_text_blocks(text_block_positions['delivery_method'], text_block_positions['product'], lines)
            delivery_method_content = get_delivery_method_content(delivery_method_content_raw)
            # Add delivery method fields to row_data
            row_data['delivery_method'] = delivery_method_content.get('delivery_method')
            row_data['reference_number'] = delivery_method_content.get('reference_number')
            
            product_content_raw = get_content_between_text_blocks(text_block_positions['product'], text_block_positions['recipient'], lines)
            product_content = get_product_content(product_content_raw)
            # Convert product list to string for DataFrame storage
            product_list = product_content.get('product')
            row_data['product'] = '|'.join(product_list) if product_list else None
            
            recipient_content_raw = get_content_between_text_blocks(text_block_positions['recipient'], text_block_positions['issuing_office'], lines)
            recipient_content = get_recipient_content(recipient_content_raw)
            # Add recipient fields to row_data
            row_data['recipient_name'] = recipient_content.get('recipient_name')
            row_data['recipient_title'] = recipient_content.get('recipient_title')
            row_data['company_name'] = recipient_content.get('company_name')
            # Convert address_lines list to string for DataFrame storage
            address_lines = recipient_content.get('address_lines')
            row_data['address_lines'] = '|'.join(address_lines) if address_lines else None
            row_data['country'] = recipient_content.get('country')
            # Convert emails list to string for DataFrame storage
            emails = recipient_content.get('emails')
            row_data['emails'] = '|'.join(emails) if emails else None
            
            row_data['issuing_office'] = extract_issuing_office_from_letter(
                lines, text_block_positions, full_text=text_content
            )
            
            warning_letter_content_raw = get_content_between_text_blocks(text_block_positions['start_wl_content'], text_block_positions['end_wl_content'], lines)
            
            if warning_letter_content_raw is not None:
                # Clean and process warning letter content
                warning_letter_content = warning_letter_content_raw.split('\n')
                warning_letter_content = [clean_line(line) for line in warning_letter_content]
                warning_letter_content = '\n'.join(warning_letter_content)
                
                # Store cleaned text directly to S3 (no local file writing in Lambda)
                text_s3_response = store_text_in_s3(s3_client, bucket_name, warning_letter_id, warning_letter_content)
                text_s3_key = text_s3_response['s3_key']
                text_s3_path = text_s3_response['s3_path']
                row_data['text_s3_key'] = text_s3_key
                row_data['text_s3_path'] = text_s3_path


        else:
            # If order is not valid, set all extracted fields to None
            row_data['delivery_method'] = None
            row_data['reference_number'] = None
            row_data['product'] = None
            row_data['recipient_name'] = None
            row_data['recipient_title'] = None
            row_data['company_name'] = None
            row_data['address_lines'] = None
            row_data['country'] = None
            row_data['emails'] = None
            # Issuing office often still matches a simple line regex even when block order fails
            row_data['issuing_office'] = extract_issuing_office_from_letter(
                lines, text_block_positions, full_text=text_content
            )

        
        # Add row to extracted_data_list
        extracted_data_list.append(row_data)

        

    # Check if we have any data to process
    if not extracted_data_list:
        print("⚠️  No data extracted. Exiting.")
        return {
            "statusCode": 200,
            "body": json.dumps({
                "message": "No data extracted",
                "records_processed": 0,
                "function_name": context.function_name
            }, indent=2),
            "headers": {"Content-Type": "application/json"}
        }

    # Create DataFrame from all extracted data
    extracted_data_df = pd.DataFrame(extracted_data_list)
    
    # Drop columns only if they exist in the DataFrame
    columns_to_drop = ['text_s3_key', 'text_s3_path']
    existing_columns_to_drop = [col for col in columns_to_drop if col in extracted_data_df.columns]
    
    if existing_columns_to_drop:
        metadata_df = extracted_data_df.drop(columns=existing_columns_to_drop)
    else:
        metadata_df = extracted_data_df.copy()
        print(f"⚠️  Columns {columns_to_drop} not found in DataFrame, skipping drop")
    
    # Save as parquet file
    current_date = datetime.utcnow().strftime('%Y-%m-%d')
    filename = f"{current_date}_warning_letter_extracted_metadata"
    path = f"bronze/warning-letters/extracted_metadata/{filename}.parquet"
    #metadata_df.to_csv(f"{filename}.csv", index=False)
    s3_response = save_to_parquet(s3_client, metadata_df, bucket_name, path=path)

    # Construct full S3 URI for the metadata file
    extracted_metadata_s3_path = f"s3://{bucket_name}/{s3_response['s3_path']}"

    # Update DynamoDB with metadata location for each record in extracted_data_df
    updated_count = 0
    failed_count = 0
    failed_ids = []
    
    for _, row in extracted_data_df.iterrows():
        warning_letter_id = row['warning_letter_url_id']
        try:
            tracking_table.update_item(
                Key={'warning_letter_url_id': warning_letter_id},
                UpdateExpression='SET extracted_metadata_s3_path = :extracted_metadata_s3_path, cleaned_text_s3_path = :cleaned_text_s3_path, #status = :status',
                ExpressionAttributeNames={
                    '#status': 'status'
                },
                ExpressionAttributeValues={
                    ':extracted_metadata_s3_path': extracted_metadata_s3_path,
                    ':cleaned_text_s3_path': row['text_s3_path'] if pd.notna(row.get('text_s3_path')) else None,
                    ':status': 'extracted_metadata_stored'
                }
            )
            updated_count += 1
            print(f"✓ Updated DynamoDB record for {warning_letter_id}")
        except Exception as e:
            failed_count += 1
            failed_ids.append(warning_letter_id)
            print(f"✗ Error updating DynamoDB record for {warning_letter_id}: {e}")
    
    print(f"\n📊 DynamoDB Update Summary:")
    print(f"   ✓ Successfully updated: {updated_count} records")
    print(f"   ✗ Failed to update: {failed_count} records")
    if failed_ids:
        print(f"   Failed IDs: {failed_ids}")
    
    print(extracted_data_df.head())



    return {
        "statusCode": 200,
        "body": json.dumps({
            "message": "Hello World!",
            "function_name": context.function_name,
            "event_received": True
        }, indent=2),
        "headers": {"Content-Type": "application/json"}
    }

