"""
FDA Warning Letters LLM Enrichment Lambda Function

This Lambda processes FDA warning letters through 5 specialized extraction functions:
1. Summary Generation (gpt-4.1-mini) - Executive summaries and key highlights
2. Core Facts Extraction (gpt-4.1-mini) - Basic document identification facts
3. Violations Extraction (gpt-4o) - Detailed violations and required actions
4. Citation Extraction (gpt-4.1-mini) - CFR, FD&C Act, and USC citations
5. Regulatory Intelligence (gpt-4o) - FEI numbers, repeat violations, enforcement patterns

Architecture optimizes for:
- Better extraction quality through focused prompts
- Cost efficiency by using cheaper models for simpler tasks
- New analytics capabilities (repeat violations, FEI linking, enforcement patterns)
"""
import json
import os
import re
import io
import traceback
import boto3
import pandas as pd
import requests
from datetime import datetime
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError
from openai import OpenAI
from prompt_manager import get_prompt_manager
from validation import validate_core_facts, validate_citations, validate_violations


# Patterns to redact from error messages and tracebacks
SENSITIVE_PATTERNS = [
    (r'sk-[a-zA-Z0-9]{20,}', '[REDACTED_API_KEY]'),  # OpenAI API keys
    (r'AKIA[A-Z0-9]{16}', '[REDACTED_AWS_ACCESS_KEY]'),  # AWS access key IDs
    (r'(?<=AWS_SECRET_ACCESS_KEY[=:\s])[^\s\'"]+', '[REDACTED_AWS_SECRET]'),  # AWS secret keys
    (r'(?<=api_key[=:\s])[^\s\'"]+', '[REDACTED_KEY]'),  # Generic API keys
    (r'(?<=password[=:\s])[^\s\'"]+', '[REDACTED_PASSWORD]'),  # Passwords
    (r'(?<=token[=:\s])[^\s\'"]+', '[REDACTED_TOKEN]'),  # Tokens
]


def sanitize_error_message(message: str) -> str:
    """
    Remove sensitive information from error messages before logging.
    
    Args:
        message: The error message or traceback string
    
    Returns:
        str: Sanitized message with sensitive values redacted
    """
    sanitized = str(message)
    for pattern, replacement in SENSITIVE_PATTERNS:
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)
    return sanitized


def safe_log_exception(operation_name: str, exception: Exception) -> None:
    """
    Safely log an exception with sensitive information redacted.
    
    Args:
        operation_name: Name of the operation that failed
        exception: The exception that was raised
    """
    # Get the traceback as a string
    tb_str = traceback.format_exc()
    
    # Sanitize both the exception message and traceback
    safe_exception = sanitize_error_message(str(exception))
    safe_traceback = sanitize_error_message(tb_str)
    
    print(f"✗ Error during {operation_name}: {safe_exception}")
    print(f"Traceback (sensitive values redacted):\n{safe_traceback}")



def extract_s3_key(s3_path):
    """
    Extract the S3 key from either a full S3 URI or just the key.
    
    Args:
        s3_path: Either a full S3 URI (s3://bucket/key) or just the key
    
    Returns:
        str: The S3 key (path within the bucket)
    """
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


def _list_to_delimited_str(val, delim='|'):
    """Convert list (of strings or dicts) to delimiter-joined string for parquet storage."""
    if val is None:
        return None
    if not isinstance(val, list):
        return str(val)
    parts = []
    for x in val:
        if isinstance(x, dict):
            parts.append(json.dumps(x, default=str))
        else:
            parts.append(str(x))
    return delim.join(parts) if parts else None


def _deduplicate_violations(violations):
    """
    Remove duplicate violations from the extracted list.
    Compares on the first 200 chars of the description (normalized to lowercase),
    keeping the first occurrence of each unique finding.
    """
    if not violations:
        return violations
    seen, deduped = [], []
    for v in violations:
        if isinstance(v, dict):
            key = v.get('description', '')
        else:
            key = v
        normalized = re.sub(r'\s+', ' ', str(key).lower().strip())[:200]
        if not any(normalized == s for s in seen):
            seen.append(normalized)
            deduped.append(v)
    return deduped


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


def call_llm_extraction(wl_text_content, prompt_yaml_file, operation_name="extraction"):
    """
    Generic function to call LLM for extraction tasks using prompt manager.
    
    Args:
        wl_text_content: The text content of the warning letter
        prompt_yaml_file: Name of the YAML file containing prompts (e.g., 'summary_generation.yaml', 'structured_extraction.yaml')
        operation_name: Name of the operation for logging (e.g., 'summary', 'structured extraction')
    
    Returns:
        dict: Extracted data based on the prompt configuration, or None if extraction fails
    """
    try:
        # Initialize prompt manager with specified YAML file
        prompt_manager = get_prompt_manager(prompt_yaml_file)
        
        # Get model configuration
        model_config = prompt_manager.get_model_config()
        
        # Get system and user prompts
        system_prompt = prompt_manager.get_system_prompt()
        user_prompt = prompt_manager.get_user_prompt(text_content=wl_text_content)
        
        # Get function definition for structured output
        function_definition = prompt_manager.get_function_definition()
        
        # Initialize OpenAI client
        api_key = _get_openai_api_key()
        if not api_key:
            raise ValueError("OpenAI API key not found in Secrets Manager or OPENAI_API_KEY env var")

        client = OpenAI(api_key=api_key)
        
        # Make API call with function calling (using tools API for newer OpenAI versions)
        response = client.chat.completions.create(
            model=model_config['model'],
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            tools=[{
                "type": "function",
                "function": function_definition
            }],
            tool_choice={"type": "function", "function": {"name": function_definition["name"]}},
            temperature=model_config['temperature'],
            max_tokens=model_config['max_tokens']
        )
        
        # Extract tool call response
        message = response.choices[0].message
        
        if message.tool_calls and len(message.tool_calls) > 0:
            tool_call = message.tool_calls[0]
            if tool_call.function.name == function_definition["name"]:
                # Parse the function arguments (JSON string)
                extracted_data = json.loads(tool_call.function.arguments)
                print(f"✅ Successfully completed {operation_name}")
                return extracted_data
        
        print(f"⚠ Warning: No tool call in response for {operation_name}")
        return None
            
    except Exception as e:
        safe_log_exception(operation_name, e)
        return None


def generate_summary(wl_text_content):
    """
    Generate summary for a warning letter using LLM with prompt manager.
    
    Args:
        wl_text_content: The text content of the warning letter
    
    Returns:
        dict: Summary containing executive_summary, key_violations_summary, 
              compliance_requirements_summary, risk_assessment_summary
    """
    return call_llm_extraction(wl_text_content, 'summary_generation.yaml', 'summary generation')


def extract_core_facts(wl_text_content):
    """
    Extract core document facts from a warning letter using LLM with prompt manager.
    Uses cost-efficient model (gpt-4.1-mini) for simple factual extraction.

    Args:
        wl_text_content: The text content of the warning letter

    Returns:
        dict: Core facts including company_name, letter_date, response_deadline,
              basis_for_violation, facility_address, inspection_dates
    """
    return call_llm_extraction(wl_text_content, 'core_facts_extraction.yaml', 'core facts extraction')


def extract_violations(wl_text_content):
    """
    Extract detailed violations and required actions from a warning letter using LLM.
    Uses powerful model (gpt-4o) for complex, nuanced extraction.

    Args:
        wl_text_content: The text content of the warning letter

    Returns:
        dict: Violations, required_actions, potential_enforcement_actions,
              specific_data_evidence, fda_assessment_of_response
    """
    return call_llm_extraction(wl_text_content, 'violations_extraction.yaml', 'violations extraction')


def extract_regulatory_intel(wl_text_content):
    """
    Extract high-value regulatory intelligence from a warning letter using LLM.
    Enables advanced analytics: FEI linking, repeat violation detection, enforcement patterns.

    Args:
        wl_text_content: The text content of the warning letter

    Returns:
        dict: facility_fei_number, is_repeat_violation, prior_violation_references,
              inspection_type, cited_guidance_documents, technical_failure_details,
              enforcement_escalation_indicators
    """
    return call_llm_extraction(wl_text_content, 'regulatory_intelligence.yaml', 'regulatory intelligence extraction')


def save_to_parquet(s3_client, df, bucket_name, path):
    """
    Save DataFrame to parquet file in S3.

    Args:
        s3_client: boto3 S3 client
        df: pandas DataFrame
        bucket_name: S3 bucket name
        path: S3 path

    Returns:
        dict: Response with success status and metadata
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
            's3_path': f"s3://{bucket_name}/{path}",
            's3_key': path,
            'record_count': len(df),
            'size_mb': round(size_mb, 2),
            'format': 'parquet'
        }
        
    except Exception as e:
        print(f"✗ Error saving to parquet: {e}")
        raise


def process_summaries(wl_w_cleaned_text, s3_client, bucket_name):
    """
    Process warning letters and generate summaries, then save to S3 as parquet.
    
    Args:
        wl_w_cleaned_text: List of warning letter items with cleaned text paths
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
    
    Returns:
        dict: Response with success status, metadata, processed_ids, and failed_ids
    """
    summary_list = []
    processed_ids = []  # Track successfully processed IDs
    failed_ids = []     # Track failed IDs
    
    for item in wl_w_cleaned_text:
        warning_letter_id = item['warning_letter_url_id']
        cleaned_text_s3_path = item['cleaned_text_s3_path']
        
        # Extract the S3 key from the path (handles both full URI and just key)
        s3_key = extract_s3_key(cleaned_text_s3_path)
        
        try:
            # Read the object content
            wl_text_content = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
            
            print(f"Processing warning letter ID: {warning_letter_id}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey' or error_code == '404':
                print(f"⚠ Warning: S3 object does not exist for {warning_letter_id}")
            else:
                print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue
        except Exception as e:
            print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            print(f"  S3 path: {cleaned_text_s3_path}")
            print(f"  S3 key: {s3_key}")
            failed_ids.append(warning_letter_id)
            continue

        # Generate summary using LLM
        wl_summary = generate_summary(wl_text_content)
        
        if wl_summary:
            # Create row_data dictionary with warning_letter_id and summary fields
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'executive_summary': wl_summary.get('executive_summary'),
                'key_violations_summary': '|'.join(wl_summary.get('key_violations_summary', [])) if wl_summary.get('key_violations_summary') else None,
                'compliance_requirements_summary': '|'.join(wl_summary.get('compliance_requirements_summary', [])) if wl_summary.get('compliance_requirements_summary') else None,
                'risk_assessment_summary': wl_summary.get('risk_assessment_summary'),
                'summary_generated_at': datetime.utcnow().isoformat()
            }
            summary_list.append(row_data)
            processed_ids.append(warning_letter_id)
            
        else:
            # Handle failed summaries - still append with None values for tracking
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'executive_summary': None,
                'key_violations_summary': None,
                'compliance_requirements_summary': None,
                'risk_assessment_summary': None,
                'summary_generated_at': None
            }
            summary_list.append(row_data)
            failed_ids.append(warning_letter_id)
            print("⚠ Warning: Failed to generate summary for this warning letter\n")
    
    # After processing all warning letters, save summaries to parquet
    if summary_list:
        summary_df = pd.DataFrame(summary_list)
        # Unique filename per run so bronze accumulates; LLM-to-silver concats all files.
        run_ts = datetime.utcnow().strftime('%Y-%m-%d_%H-%M-%S')
        path = f"bronze/warning-letters/summaries/{run_ts}_warning_letter_summaries.parquet"
        s3_response = save_to_parquet(s3_client, summary_df, bucket_name, path=path)
        print(f"✓ Saved {len(summary_df)} summaries to {s3_response['s3_path']}")
        
        # Add processed and failed IDs to response
        s3_response['processed_ids'] = processed_ids
        s3_response['failed_ids'] = failed_ids
        return s3_response
    else:
        print("⚠ Warning: No summaries to save")
        return {
            'success': False,
            'processed_ids': [],
            'failed_ids': failed_ids
        }


def process_core_facts(wl_w_cleaned_text, s3_client, bucket_name):
    """
    Process warning letters and extract core document facts, then save to S3 as parquet.
    Uses cost-efficient model for simple factual extraction.

    Args:
        wl_w_cleaned_text: List of warning letter items with cleaned text paths
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name

    Returns:
        dict: Response with success status, metadata, processed_ids, and failed_ids
    """
    core_facts_list = []
    processed_ids = []
    failed_ids = []

    for item in wl_w_cleaned_text:
        warning_letter_id = item['warning_letter_url_id']
        cleaned_text_s3_path = item['cleaned_text_s3_path']

        s3_key = extract_s3_key(cleaned_text_s3_path)

        try:
            wl_text_content = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
            print(f"Processing core facts for warning letter ID: {warning_letter_id}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey' or error_code == '404':
                print(f"⚠ Warning: S3 object does not exist for {warning_letter_id}")
            else:
                print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue
        except Exception as e:
            print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue

        wl_core_facts = extract_core_facts(wl_text_content)

        if wl_core_facts:
            validation_result = validate_core_facts(wl_core_facts, wl_text_content)
            validated_core_facts = validation_result.get('validated_data', wl_core_facts)
            validation_flags = validation_result.get('validation_flags')
            if validated_core_facts.get('company_name') == 'Not Stated':
                print(f"⚠ company_name 'Not Stated' for {warning_letter_id} — manual review needed")
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'company_name': validated_core_facts.get('company_name'),
                'letter_date': validated_core_facts.get('letter_date'),
                'response_deadline': validated_core_facts.get('response_deadline'),
                'basis_for_violation': validated_core_facts.get('basis_for_violation'),
                'facility_address': validated_core_facts.get('facility_address'),
                'inspection_start_date': validated_core_facts.get('inspection_start_date'),
                'inspection_end_date': validated_core_facts.get('inspection_end_date'),
                'validation_flags': json.dumps(validation_flags) if validation_flags else None,
                'core_facts_generated_at': datetime.utcnow().isoformat()
            }
            core_facts_list.append(row_data)
            processed_ids.append(warning_letter_id)
        else:
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'company_name': None,
                'letter_date': None,
                'response_deadline': None,
                'basis_for_violation': None,
                'facility_address': None,
                'inspection_start_date': None,
                'inspection_end_date': None,
                'validation_flags': None,
                'core_facts_generated_at': None
            }
            core_facts_list.append(row_data)
            failed_ids.append(warning_letter_id)
            print("⚠ Warning: Failed to extract core facts for this warning letter\n")

    if core_facts_list:
        core_facts_df = pd.DataFrame(core_facts_list)
        run_ts = datetime.utcnow().strftime('%Y-%m-%d_%H-%M-%S')
        path = f"bronze/warning-letters/core_facts/{run_ts}_warning_letter_core_facts.parquet"
        s3_response = save_to_parquet(s3_client, core_facts_df, bucket_name, path=path)
        print(f"✓ Saved {len(core_facts_df)} core facts records to {s3_response['s3_path']}")

        s3_response['processed_ids'] = processed_ids
        s3_response['failed_ids'] = failed_ids
        return s3_response
    else:
        print("⚠ Warning: No core facts to save")
        return {
            'success': False,
            'processed_ids': [],
            'failed_ids': failed_ids
        }


def process_violations(wl_w_cleaned_text, s3_client, bucket_name):
    """
    Process warning letters and extract detailed violations and actions, then save to S3 as parquet.
    Uses powerful model for complex, nuanced extraction.

    Args:
        wl_w_cleaned_text: List of warning letter items with cleaned text paths
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name

    Returns:
        dict: Response with success status, metadata, processed_ids, and failed_ids
    """
    violations_list = []
    processed_ids = []
    failed_ids = []

    for item in wl_w_cleaned_text:
        warning_letter_id = item['warning_letter_url_id']
        cleaned_text_s3_path = item['cleaned_text_s3_path']

        s3_key = extract_s3_key(cleaned_text_s3_path)

        try:
            wl_text_content = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
            print(f"Processing violations for warning letter ID: {warning_letter_id}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey' or error_code == '404':
                print(f"⚠ Warning: S3 object does not exist for {warning_letter_id}")
            else:
                print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue
        except Exception as e:
            print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue

        wl_violations = extract_violations(wl_text_content)

        if wl_violations:
            validation_result = validate_violations(wl_violations, wl_text_content)
            validated_violations = validation_result.get('validated_data', wl_violations)
            validation_flags = validation_result.get('validation_flags')
            # Deduplicate violations before storage
            raw_violations = _deduplicate_violations(validated_violations.get('violations', []))
            testing_scope = validated_violations.get('testing_scope_failures', [])
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                # violations is now a list of structured dicts — stored as JSON array
                'violations': json.dumps(raw_violations) if raw_violations else None,
                'overall_case_severity': validated_violations.get('overall_case_severity'),
                'required_actions': _list_to_delimited_str(validated_violations.get('required_actions')),
                'potential_enforcement_actions': _list_to_delimited_str(validated_violations.get('potential_enforcement_actions')),
                'specific_data_evidence': _list_to_delimited_str(validated_violations.get('specific_data_evidence')),
                'company_response_summary': validated_violations.get('company_response_summary'),
                'fda_assessment_of_response': validated_violations.get('fda_assessment_of_response'),
                'response_gaps_identified': _list_to_delimited_str(validated_violations.get('response_gaps_identified')),
                'current_remediation_status': validated_violations.get('current_remediation_status'),
                'outstanding_issues': _list_to_delimited_str(validated_violations.get('outstanding_issues')),
                # testing_scope_failures stored as JSON array (new field pattern)
                'testing_scope_failures': json.dumps(testing_scope) if testing_scope else None,
                'validation_flags': json.dumps(validation_flags) if validation_flags else None,
                'violations_generated_at': datetime.utcnow().isoformat()
            }
            violations_list.append(row_data)
            processed_ids.append(warning_letter_id)
        else:
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'violations': None,
                'overall_case_severity': None,
                'required_actions': None,
                'potential_enforcement_actions': None,
                'specific_data_evidence': None,
                'company_response_summary': None,
                'fda_assessment_of_response': None,
                'response_gaps_identified': None,
                'current_remediation_status': None,
                'outstanding_issues': None,
                'testing_scope_failures': None,
                'validation_flags': None,
                'violations_generated_at': None
            }
            violations_list.append(row_data)
            failed_ids.append(warning_letter_id)
            print("⚠ Warning: Failed to extract violations for this warning letter\n")

    if violations_list:
        violations_df = pd.DataFrame(violations_list)
        run_ts = datetime.utcnow().strftime('%Y-%m-%d_%H-%M-%S')
        path = f"bronze/warning-letters/violations/{run_ts}_warning_letter_violations.parquet"
        s3_response = save_to_parquet(s3_client, violations_df, bucket_name, path=path)
        print(f"✓ Saved {len(violations_df)} violations records to {s3_response['s3_path']}")

        s3_response['processed_ids'] = processed_ids
        s3_response['failed_ids'] = failed_ids
        return s3_response
    else:
        print("⚠ Warning: No violations to save")
        return {
            'success': False,
            'processed_ids': [],
            'failed_ids': failed_ids
        }


def process_regulatory_intel(wl_w_cleaned_text, s3_client, bucket_name):
    """
    Process warning letters and extract regulatory intelligence, then save to S3 as parquet.
    Enables advanced analytics: FEI linking, repeat violation detection, enforcement patterns.

    Args:
        wl_w_cleaned_text: List of warning letter items with cleaned text paths
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name

    Returns:
        dict: Response with success status, metadata, processed_ids, and failed_ids
    """
    regulatory_intel_list = []
    processed_ids = []
    failed_ids = []

    for item in wl_w_cleaned_text:
        warning_letter_id = item['warning_letter_url_id']
        cleaned_text_s3_path = item['cleaned_text_s3_path']

        s3_key = extract_s3_key(cleaned_text_s3_path)

        try:
            wl_text_content = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
            print(f"Processing regulatory intelligence for warning letter ID: {warning_letter_id}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey' or error_code == '404':
                print(f"⚠ Warning: S3 object does not exist for {warning_letter_id}")
            else:
                print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue
        except Exception as e:
            print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue

        wl_reg_intel = extract_regulatory_intel(wl_text_content)

        if wl_reg_intel:
            # Handle array fields - convert to pipe-delimited strings (legacy pattern)
            prior_violation_refs = wl_reg_intel.get('prior_violation_references', [])
            cited_guidance_docs = wl_reg_intel.get('cited_guidance_documents', [])
            technical_failures = wl_reg_intel.get('technical_failure_details', [])
            enforcement_indicators = wl_reg_intel.get('enforcement_escalation_indicators', [])
            contamination_types = wl_reg_intel.get('contamination_types', [])
            oos_results = wl_reg_intel.get('oos_oot_results', [])
            product_names = wl_reg_intel.get('product_names', [])
            form_483_history = wl_reg_intel.get('form_483_history', [])
            # New fields — stored as JSON arrays
            mgmt_failure_indicators = wl_reg_intel.get('management_failure_indicators', [])

            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'facility_fei_number': wl_reg_intel.get('facility_fei_number'),
                'duns_number': wl_reg_intel.get('duns_number'),
                'is_repeat_violation': wl_reg_intel.get('is_repeat_violation'),
                'is_repeat_483_observation': wl_reg_intel.get('is_repeat_483_observation'),
                'prior_violation_references': '|'.join(prior_violation_refs) if isinstance(prior_violation_refs, list) else prior_violation_refs,
                'prior_warning_letter_dates': '|'.join(wl_reg_intel.get('prior_warning_letter_dates', [])) if isinstance(wl_reg_intel.get('prior_warning_letter_dates'), list) else wl_reg_intel.get('prior_warning_letter_dates'),
                'inspection_type': wl_reg_intel.get('inspection_type'),
                'inspection_program': wl_reg_intel.get('inspection_program'),
                'cited_guidance_documents': '|'.join(cited_guidance_docs) if isinstance(cited_guidance_docs, list) else cited_guidance_docs,
                'technical_failure_details': '|'.join(technical_failures) if isinstance(technical_failures, list) else technical_failures,
                'contamination_types': '|'.join(contamination_types) if isinstance(contamination_types, list) else contamination_types,
                'oos_oot_results': '|'.join(oos_results) if isinstance(oos_results, list) else oos_results,
                'product_names': '|'.join(product_names) if isinstance(product_names, list) else product_names,
                'enforcement_escalation_indicators': '|'.join(enforcement_indicators) if isinstance(enforcement_indicators, list) else enforcement_indicators,
                'prior_consent_decree': wl_reg_intel.get('prior_consent_decree'),
                'prior_warning_letters_count': wl_reg_intel.get('prior_warning_letters_count'),
                'form_483_history': '|'.join(form_483_history) if isinstance(form_483_history, list) else form_483_history,
                'import_alert_status': wl_reg_intel.get('import_alert_status'),
                # New fields — JSON array / scalar
                'management_failure_indicators': json.dumps(mgmt_failure_indicators) if mgmt_failure_indicators else None,
                'fda_response_tone': wl_reg_intel.get('fda_response_tone'),
                'regulatory_intel_generated_at': datetime.utcnow().isoformat()
            }
            regulatory_intel_list.append(row_data)
            processed_ids.append(warning_letter_id)
        else:
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'facility_fei_number': None,
                'duns_number': None,
                'is_repeat_violation': None,
                'is_repeat_483_observation': None,
                'prior_violation_references': None,
                'prior_warning_letter_dates': None,
                'inspection_type': None,
                'inspection_program': None,
                'cited_guidance_documents': None,
                'technical_failure_details': None,
                'contamination_types': None,
                'oos_oot_results': None,
                'product_names': None,
                'enforcement_escalation_indicators': None,
                'prior_consent_decree': None,
                'prior_warning_letters_count': None,
                'form_483_history': None,
                'import_alert_status': None,
                'management_failure_indicators': None,
                'fda_response_tone': None,
                'regulatory_intel_generated_at': None
            }
            regulatory_intel_list.append(row_data)
            failed_ids.append(warning_letter_id)
            print("⚠ Warning: Failed to extract regulatory intelligence for this warning letter\n")

    if regulatory_intel_list:
        regulatory_intel_df = pd.DataFrame(regulatory_intel_list)
        run_ts = datetime.utcnow().strftime('%Y-%m-%d_%H-%M-%S')
        path = f"bronze/warning-letters/regulatory_intel/{run_ts}_warning_letter_regulatory_intel.parquet"
        s3_response = save_to_parquet(s3_client, regulatory_intel_df, bucket_name, path=path)
        print(f"✓ Saved {len(regulatory_intel_df)} regulatory intelligence records to {s3_response['s3_path']}")

        s3_response['processed_ids'] = processed_ids
        s3_response['failed_ids'] = failed_ids
        return s3_response
    else:
        print("⚠ Warning: No regulatory intelligence to save")
        return {
            'success': False,
            'processed_ids': [],
            'failed_ids': failed_ids
        }


def extract_citations(wl_text_content):
    """
    Extract citations from a warning letter using a two-pass LLM flow.

    Pass 1: Extract raw citations from full warning letter text.
    Pass 2: Normalize raw citations from Pass 1 into structured output.
    Fallback: Use legacy single-pass citation_extraction.yaml if either pass fails.
    
    Args:
        wl_text_content: The text content of the warning letter
    
    Returns:
        dict: Citations extracted from the warning letter
    """
    raw_citations = call_llm_extraction(
        wl_text_content,
        'citation_extraction_raw.yaml',
        'raw citation extraction'
    )

    if not raw_citations:
        print("⚠ Raw citation extraction failed; using legacy single-pass citation extraction")
        return call_llm_extraction(wl_text_content, 'citation_extraction.yaml', 'citation extraction (fallback)')

    citation_input = json.dumps(raw_citations, indent=2)
    normalized_citations = call_llm_extraction(
        citation_input,
        'citation_normalization.yaml',
        'citation normalization'
    )

    if not normalized_citations:
        print("⚠ Citation normalization failed; using legacy single-pass citation extraction")
        return call_llm_extraction(wl_text_content, 'citation_extraction.yaml', 'citation extraction (fallback)')

    return normalized_citations


def process_citation_extraction(wl_w_cleaned_text, s3_client, bucket_name):
    """
    Process warning letters and extract citations, then save to S3 as parquet.
    
    Args:
        wl_w_cleaned_text: List of warning letter items with cleaned text paths
        s3_client: boto3 S3 client
        bucket_name: S3 bucket name
    
    Returns:
        dict: Response with success status, metadata, processed_ids, and failed_ids
    """
    citations_list = []
    processed_ids = []  # Track successfully processed IDs
    failed_ids = []     # Track failed IDs
    
    for item in wl_w_cleaned_text:
        warning_letter_id = item['warning_letter_url_id']
        cleaned_text_s3_path = item['cleaned_text_s3_path']
        
        # Extract the S3 key from the path (handles both full URI and just key)
        s3_key = extract_s3_key(cleaned_text_s3_path)
        
        try:
            # Read the object content
            wl_text_content = s3_client.get_object(Bucket=bucket_name, Key=s3_key)['Body'].read().decode('utf-8')
            
            print(f"Processing warning letter ID: {warning_letter_id}")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey' or error_code == '404':
                print(f"⚠ Warning: S3 object does not exist for {warning_letter_id}")
            else:
                print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            failed_ids.append(warning_letter_id)
            continue
        except Exception as e:
            print(f"✗ Error reading S3 object for {warning_letter_id}: {e}")
            print(f"  S3 path: {cleaned_text_s3_path}")
            print(f"  S3 key: {s3_key}")
            failed_ids.append(warning_letter_id)
            continue

        # Extract citations from warning letter using LLM
        wl_citations = extract_citations(wl_text_content)

        if wl_citations:
            validation_result = validate_citations(wl_citations, wl_text_content)
            validated_citations = validation_result.get('validated_data', wl_citations)
            validation_flags = validation_result.get('validation_flags')
            print('CFR Citations:', validated_citations.get('cfr_citations', []),'\n')
            print('FD&C Act Citations:', validated_citations.get('fdc_act_citations', []),'\n')
            print('U.S.C. Citations:', validated_citations.get('usc_citations', []),'\n')
            print('Other Regulatory References:', validated_citations.get('other_regulatory_references', []),'\n')
            
            # Handle FD&C Act citations - now structured objects
            fdc_act_citations = validated_citations.get('fdc_act_citations', [])
            if isinstance(fdc_act_citations, list) and len(fdc_act_citations) > 0:
                # Check if it's the new structured format (objects) or old format (strings)
                if isinstance(fdc_act_citations[0], dict):
                    # New structured format - store as JSON string
                    fdc_act_citations_json = json.dumps(fdc_act_citations)
                    # Also create a flattened version for easier querying
                    fdc_act_sections = '|'.join([str(c.get('section', '')) for c in fdc_act_citations if isinstance(c, dict)])
                    fdc_act_full_citations = '|'.join([c.get('full_citation', '') for c in fdc_act_citations if isinstance(c, dict)])
                else:
                    # Old format (strings) - keep for backward compatibility
                    fdc_act_citations_json = json.dumps([{'full_citation': c} for c in fdc_act_citations])
                    fdc_act_sections = '|'.join(fdc_act_citations)
                    fdc_act_full_citations = '|'.join(fdc_act_citations)
            else:
                fdc_act_citations_json = None
                fdc_act_sections = None
                fdc_act_full_citations = None
            
            # Create row_data dictionary with warning_letter_id and citation fields
            # Convert list fields to pipe-delimited strings for DataFrame storage
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'cfr_citations': '|'.join(validated_citations.get('cfr_citations', [])) if isinstance(validated_citations.get('cfr_citations'), list) else validated_citations.get('cfr_citations'),
                'fdc_act_citations': fdc_act_citations_json,  # Structured JSON format
                'fdc_act_sections': fdc_act_sections,  # Flattened sections for easy querying
                'fdc_act_full_citations': fdc_act_full_citations,  # Full citation strings for reference
                'usc_citations': '|'.join(validated_citations.get('usc_citations', [])) if isinstance(validated_citations.get('usc_citations'), list) else validated_citations.get('usc_citations'),
                'other_regulatory_references': '|'.join(validated_citations.get('other_regulatory_references', [])) if isinstance(validated_citations.get('other_regulatory_references'), list) else validated_citations.get('other_regulatory_references'),
                'validation_flags': json.dumps(validation_flags) if validation_flags else None,
                'citations_generated_at': datetime.utcnow().isoformat()
            }
            citations_list.append(row_data)
            processed_ids.append(warning_letter_id)
            
        else:
            # Handle failed extractions - still append with None values for tracking
            row_data = {
                'warning_letter_url_id': warning_letter_id,
                'cfr_citations': None,
                'fdc_act_citations': None,
                'fdc_act_sections': None,
                'fdc_act_full_citations': None,
                'usc_citations': None,
                'other_regulatory_references': None,
                'validation_flags': None,
                'citations_generated_at': None
            }
            citations_list.append(row_data)
            failed_ids.append(warning_letter_id)
            print("⚠ Warning: Failed to extract citations for this warning letter\n")

    # After processing all warning letters, save citations to parquet
    if citations_list:
        citations_df = pd.DataFrame(citations_list)
        run_ts = datetime.utcnow().strftime('%Y-%m-%d_%H-%M-%S')
        path = f"bronze/warning-letters/citations/{run_ts}_warning_letter_citations.parquet"
        s3_response = save_to_parquet(s3_client, citations_df, bucket_name, path=path)
        print(f"✓ Saved {len(citations_df)} citations to {s3_response['s3_path']}")
        
        # Add processed and failed IDs to response
        s3_response['processed_ids'] = processed_ids
        s3_response['failed_ids'] = failed_ids
        return s3_response
    else:
        print("⚠ Warning: No citations to save")
        return {
            'success': False,
            'processed_ids': [],
            'failed_ids': failed_ids
        }

def _get_openai_api_key(region: str = 'us-east-1') -> str:
    """Fetch OpenAI API key from Secrets Manager, falling back to env var."""
    secret_name = os.getenv('OPENAI_SECRET_NAME', '/regintel/production/openai_api_key')
    try:
        client = boto3.client('secretsmanager', region_name=region)
        response = client.get_secret_value(SecretId=secret_name)
        secret = json.loads(response['SecretString'])
        return secret.get('api_key') or secret.get('OPENAI_API_KEY')
    except Exception as e:
        print(f"⚠ Could not fetch OpenAI key from Secrets Manager ({secret_name}): {e} — falling back to env var")
        return os.getenv('OPENAI_API_KEY')


def lambda_handler(event, context):
    """
    Process warning letters with status 'extracted_metadata_stored' and cleaned_text_s3_path.
    Runs 5 LLM extractions (summaries, core_facts, violations, citations, regulatory_intel)
    plus deprecated structured_insights. Use event.batch_size to limit work (default 3).
    """
    event = event or {}
    print(f"Event: {json.dumps(event, indent=2)}")
    print(f"Context function name: {context.function_name}")

    # Initialize AWS resources
    aws_region = os.getenv('AWS_REGION', 'us-east-1')
    dynamodb = boto3.resource('dynamodb', region_name=aws_region)
    s3_client = boto3.client('s3')
    dynamo_db_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
    bucket_name = os.getenv('S3_BUCKET_NAME')
    tracking_table = dynamodb.Table(dynamo_db_table_name)
    wl_w_extracted_metadata_stored = fetch_records_by_status(tracking_table, 'extracted_metadata_stored')

    # Filter records to only include those where cleaned_text_s3_path exists
    wl_w_cleaned_text = [
        item for item in wl_w_extracted_metadata_stored 
        if item.get('cleaned_text_s3_path') and item['cleaned_text_s3_path'].strip()
    ]

    # Batch size (default 3 to stay within Lambda timeout with 6 LLM steps per letter)
    # Validate batch_size: must be positive integer, cap at reasonable max to prevent timeouts
    raw_batch_size = event.get('batch_size', 3)
    try:
        batch_size = max(1, min(10, int(raw_batch_size)))  # Ensure 1 <= batch_size <= 10
    except (TypeError, ValueError):
        batch_size = 3  # Fallback to default if invalid
        print(f"⚠ Invalid batch_size '{raw_batch_size}', using default {batch_size}")
    
    wl_w_cleaned_text = wl_w_cleaned_text[:batch_size]
    print(f"Processing {len(wl_w_cleaned_text)} warning letters (batch_size={batch_size})")

    # Process summaries and save to S3
    s3_response_summaries = process_summaries(wl_w_cleaned_text, s3_client, bucket_name)

    # Track completion status per record (5 extractors)
    completion_tracker = {}  # {warning_letter_id: {summaries, core_facts, violations, citations, regulatory_intel}}

    #Update DynamoDB records for summaries processing
    if s3_response_summaries:
       # Update DynamoDB for successfully processed warning letters
       processed_ids = s3_response_summaries.get('processed_ids', [])
       s3_path = s3_response_summaries.get('s3_path')

       # Only update with S3 path if summaries were successfully saved
       if s3_path:
           for warning_letter_id in processed_ids:
               try:
                   tracking_table.update_item(
                       Key={'warning_letter_url_id': warning_letter_id},
                       UpdateExpression='SET summaries_s3_path = :s3_path, summaries_generated_at = :timestamp, summaries_complete = :complete',
                       ExpressionAttributeValues={
                           ':s3_path': s3_path,
                           ':timestamp': datetime.utcnow().isoformat(),
                           ':complete': True
                       }
                   )
                   print(f"✓ Updated DynamoDB record for {warning_letter_id} with summaries S3 path: {s3_path}")
                   # Track completion
                   if warning_letter_id not in completion_tracker:
                       completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                   completion_tracker[warning_letter_id]['summaries'] = True
               except Exception as e:
                   print(f"✗ Error updating DynamoDB for {warning_letter_id}: {e}")

       # Handle warning letters that couldn't be processed
       failed_ids = s3_response_summaries.get('failed_ids', [])
       if failed_ids:
           for warning_letter_id in failed_ids:
               try:
                   tracking_table.update_item(
                       Key={'warning_letter_url_id': warning_letter_id},
                       UpdateExpression='SET summaries_processing_error = :error, summaries_error_timestamp = :timestamp, summaries_complete = :complete',
                       ExpressionAttributeValues={
                           ':error': 'Failed to generate summary or read source file',
                           ':timestamp': datetime.utcnow().isoformat(),
                           ':complete': False
                       }
                   )
                   print(f"⚠ Updated DynamoDB record for {warning_letter_id} with processing error")
                   # Track failure
                   if warning_letter_id not in completion_tracker:
                       completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
               except Exception as e:
                   print(f"✗ Error updating DynamoDB error status for {warning_letter_id}: {e}")
    else:
       print("⚠ No summaries were saved, skipping DynamoDB updates")

    # Process core facts and save to S3 (NEW - replaces part of structured_insights)
    s3_response_core_facts = process_core_facts(wl_w_cleaned_text, s3_client, bucket_name)

    # Update DynamoDB records for core facts processing
    if s3_response_core_facts:
        processed_ids = s3_response_core_facts.get('processed_ids', [])
        s3_path = s3_response_core_facts.get('s3_path')

        if s3_path:
            for warning_letter_id in processed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET core_facts_s3_path = :s3_path, core_facts_generated_at = :timestamp, core_facts_complete = :complete',
                        ExpressionAttributeValues={
                            ':s3_path': s3_path,
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': True
                        }
                    )
                    print(f"✓ Updated DynamoDB record for {warning_letter_id} with core facts S3 path: {s3_path}")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                    completion_tracker[warning_letter_id]['core_facts'] = True
                except Exception as e:
                    print(f"✗ Error updating DynamoDB for {warning_letter_id}: {e}")

        failed_ids = s3_response_core_facts.get('failed_ids', [])
        if failed_ids:
            for warning_letter_id in failed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET core_facts_processing_error = :error, core_facts_error_timestamp = :timestamp, core_facts_complete = :complete',
                        ExpressionAttributeValues={
                            ':error': 'Failed to extract core facts or read source file',
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': False
                        }
                    )
                    print(f"⚠ Updated DynamoDB record for {warning_letter_id} with core facts processing error")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                except Exception as e:
                    print(f"✗ Error updating DynamoDB error status for {warning_letter_id}: {e}")
    else:
        print("⚠ No core facts were saved, skipping DynamoDB updates")

    # Process violations and save to S3 (NEW - replaces part of structured_insights)
    s3_response_violations = process_violations(wl_w_cleaned_text, s3_client, bucket_name)

    # Update DynamoDB records for violations processing
    if s3_response_violations:
        processed_ids = s3_response_violations.get('processed_ids', [])
        s3_path = s3_response_violations.get('s3_path')

        if s3_path:
            for warning_letter_id in processed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET violations_s3_path = :s3_path, violations_generated_at = :timestamp, violations_complete = :complete',
                        ExpressionAttributeValues={
                            ':s3_path': s3_path,
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': True
                        }
                    )
                    print(f"✓ Updated DynamoDB record for {warning_letter_id} with violations S3 path: {s3_path}")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                    completion_tracker[warning_letter_id]['violations'] = True
                except Exception as e:
                    print(f"✗ Error updating DynamoDB for {warning_letter_id}: {e}")

        failed_ids = s3_response_violations.get('failed_ids', [])
        if failed_ids:
            for warning_letter_id in failed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET violations_processing_error = :error, violations_error_timestamp = :timestamp, violations_complete = :complete',
                        ExpressionAttributeValues={
                            ':error': 'Failed to extract violations or read source file',
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': False
                        }
                    )
                    print(f"⚠ Updated DynamoDB record for {warning_letter_id} with violations processing error")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                except Exception as e:
                    print(f"✗ Error updating DynamoDB error status for {warning_letter_id}: {e}")
    else:
        print("⚠ No violations were saved, skipping DynamoDB updates")

    # Process citations and save to S3
    s3_response_citations = process_citation_extraction(wl_w_cleaned_text, s3_client, bucket_name)

    # Update DynamoDB records for citations processing
    if s3_response_citations:
        # Update DynamoDB for successfully processed warning letters
        processed_ids = s3_response_citations.get('processed_ids', [])
        s3_path = s3_response_citations.get('s3_path')

        # Only update with S3 path if citations were successfully saved
        if s3_path:
            for warning_letter_id in processed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET citations_s3_path = :s3_path, citations_generated_at = :timestamp, citations_complete = :complete',
                        ExpressionAttributeValues={
                            ':s3_path': s3_path,
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': True
                        }
                    )
                    print(f"✓ Updated DynamoDB record for {warning_letter_id} with citations S3 path: {s3_path}")
                    # Track completion
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                    completion_tracker[warning_letter_id]['citations'] = True
                except Exception as e:
                    print(f"✗ Error updating DynamoDB for {warning_letter_id}: {e}")

        # Handle warning letters that couldn't be processed
        failed_ids = s3_response_citations.get('failed_ids', [])
        if failed_ids:
            for warning_letter_id in failed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET citations_processing_error = :error, citations_error_timestamp = :timestamp, citations_complete = :complete',
                        ExpressionAttributeValues={
                            ':error': 'Failed to extract citations or read source file',
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': False
                        }
                    )
                    print(f"⚠ Updated DynamoDB record for {warning_letter_id} with processing error")
                    # Track failure
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                except Exception as e:
                    print(f"✗ Error updating DynamoDB error status for {warning_letter_id}: {e}")
    else:
        print("⚠ No citations were saved, skipping DynamoDB updates")

    # Process regulatory intelligence and save to S3 (NEW)
    s3_response_regulatory_intel = process_regulatory_intel(wl_w_cleaned_text, s3_client, bucket_name)

    # Update DynamoDB records for regulatory intelligence processing
    if s3_response_regulatory_intel:
        processed_ids = s3_response_regulatory_intel.get('processed_ids', [])
        s3_path = s3_response_regulatory_intel.get('s3_path')

        if s3_path:
            for warning_letter_id in processed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET regulatory_intel_s3_path = :s3_path, regulatory_intel_generated_at = :timestamp, regulatory_intel_complete = :complete',
                        ExpressionAttributeValues={
                            ':s3_path': s3_path,
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': True
                        }
                    )
                    print(f"✓ Updated DynamoDB record for {warning_letter_id} with regulatory intelligence S3 path: {s3_path}")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                    completion_tracker[warning_letter_id]['regulatory_intel'] = True
                except Exception as e:
                    print(f"✗ Error updating DynamoDB for {warning_letter_id}: {e}")

        failed_ids = s3_response_regulatory_intel.get('failed_ids', [])
        if failed_ids:
            for warning_letter_id in failed_ids:
                try:
                    tracking_table.update_item(
                        Key={'warning_letter_url_id': warning_letter_id},
                        UpdateExpression='SET regulatory_intel_processing_error = :error, regulatory_intel_error_timestamp = :timestamp, regulatory_intel_complete = :complete',
                        ExpressionAttributeValues={
                            ':error': 'Failed to extract regulatory intelligence or read source file',
                            ':timestamp': datetime.utcnow().isoformat(),
                            ':complete': False
                        }
                    )
                    print(f"⚠ Updated DynamoDB record for {warning_letter_id} with regulatory intelligence processing error")
                    if warning_letter_id not in completion_tracker:
                        completion_tracker[warning_letter_id] = {'summaries': False, 'core_facts': False, 'violations': False, 'citations': False, 'regulatory_intel': False}
                except Exception as e:
                    print(f"✗ Error updating DynamoDB error status for {warning_letter_id}: {e}")
    else:
        print("⚠ No regulatory intelligence was saved, skipping DynamoDB updates")

    # Update final status for records where all five extractions completed
    fully_completed_ids = []
    partially_completed_ids = []

    for warning_letter_id, status in completion_tracker.items():
        # Check all 5 extractors for completion
        if (status['summaries'] and status['core_facts'] and status['violations']
            and status['citations'] and status['regulatory_intel']):
            fully_completed_ids.append(warning_letter_id)
        else:
            partially_completed_ids.append(warning_letter_id)

    # Set final status to 'llm_enrichment_complete' for fully completed records
    for warning_letter_id in fully_completed_ids:
        try:
            tracking_table.update_item(
                Key={'warning_letter_url_id': warning_letter_id},
                UpdateExpression='SET #status = :status, llm_enrichment_completed_at = :timestamp',
                ExpressionAttributeNames={
                    '#status': 'status'
                },
                ExpressionAttributeValues={
                    ':status': 'llm_enrichment_complete',
                    ':timestamp': datetime.utcnow().isoformat()
                }
            )
            print(f"✓ Updated final status to 'llm_enrichment_complete' for {warning_letter_id}")
        except Exception as e:
            print(f"✗ Error updating final status for {warning_letter_id}: {e}")

    # Return processing summary
    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'LLM enrichment processing completed (5-function architecture)',
            'batch_size': batch_size,
            'records_processed': len(wl_w_cleaned_text),
            'fully_completed': len(fully_completed_ids),
            'partially_completed': len(partially_completed_ids),
            'fully_completed_ids': fully_completed_ids,
            'partially_completed_ids': partially_completed_ids,
            's3_outputs': {
                'summaries': s3_response_summaries.get('s3_path') if s3_response_summaries else None,
                'core_facts': s3_response_core_facts.get('s3_path') if s3_response_core_facts else None,
                'violations': s3_response_violations.get('s3_path') if s3_response_violations else None,
                'citations': s3_response_citations.get('s3_path') if s3_response_citations else None,
                'regulatory_intel': s3_response_regulatory_intel.get('s3_path') if s3_response_regulatory_intel else None,
                'structured_insights': None  # DEPRECATED — removed
            },
            'timestamp': datetime.utcnow().isoformat()
        })
    }
