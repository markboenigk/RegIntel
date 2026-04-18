"""
FDA Warning Letters Chatbot Lambda Function

API endpoints:
- POST /chat - Ask question about a warning letter (full-text context stuffing)
- GET /letters - List available warning letters
"""
import json
import os
import boto3
from datetime import datetime
from generator import generate_full_context_response
from text_fetcher import fetch_full_letter_text


def lambda_handler(event, context):
    """
    Handle API Gateway requests for RAG chatbot.

    Endpoints:
        POST /chat - Query endpoint
        GET /letters - List available letters

    Event structure (API Gateway):
    {
        "httpMethod": "POST",
        "path": "/chat",
        "body": "{\"question\":\"...\",\"mode\":\"...\",\"warning_letter_url_id\":\"...\"}"
    }
    """
    print(f"Event: {json.dumps(event, indent=2)}")

    # Initialize AWS resources
    aws_region = os.getenv('AWS_REGION', 'us-east-1')
    dynamodb = boto3.resource('dynamodb', region_name=aws_region)

    # Environment variables
    dynamo_db_table_name = os.getenv('DYNAMO_DB_TRACKING_TABLE')
    data_bucket = os.getenv('S3_DATA_BUCKET', 'regintel-data')

    # Parse request
    http_method = event.get('httpMethod', 'POST')
    path = event.get('path', '/chat')

    # CORS headers
    headers = {
        'Access-Control-Allow-Origin': os.getenv('CORS_ALLOWED_ORIGIN', 'https://reg-intel.vercel.app'),
        'Access-Control-Allow-Headers': 'Content-Type,Authorization',
        'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
        'Content-Type': 'application/json'
    }

    # Handle OPTIONS for CORS preflight
    if http_method == 'OPTIONS':
        return {
            'statusCode': 200,
            'headers': headers,
            'body': json.dumps({'message': 'CORS preflight successful'})
        }

    # Route to appropriate handler
    try:
        if path == '/letters' and http_method == 'GET':
            return handle_list_letters(dynamodb, dynamo_db_table_name, headers)
        elif path == '/chat' and http_method == 'POST':
            return handle_chat(event, dynamodb, aws_region, headers,
                              dynamo_db_table_name=dynamo_db_table_name, data_bucket=data_bucket)
        else:
            return {
                'statusCode': 404,
                'headers': headers,
                'body': json.dumps({'error': 'Endpoint not found'})
            }

    except Exception as e:
        print(f"✗ Error handling request: {e}")
        import traceback
        traceback.print_exc()

        return {
            'statusCode': 500,
            'headers': headers,
            'body': json.dumps({'error': f'Internal server error: {str(e)}'})
        }


def handle_list_letters(dynamodb, table_name, headers):
    """
    List available warning letters.

    Returns:
        JSON array of letters with metadata
    """
    try:
        table = dynamodb.Table(table_name)

        # Query for records with status 'embeddings_stored'
        response = table.query(
            IndexName='status-index',
            KeyConditionExpression='#status = :status_value',
            ExpressionAttributeNames={'#status': 'status'},
            ExpressionAttributeValues={':status_value': 'llm_enrichment_silver_complete'}
        )

        letters = []
        for item in response.get('Items', []):
            letters.append({
                'warning_letter_url_id': item.get('warning_letter_url_id'),
                'company_name': item.get('company_name', 'Unknown'),
                'letter_date': item.get('letter_issue_date', 'Unknown'),
                'posted_date': item.get('posted_date', 'Unknown'),
                'subject': item.get('subject', 'Unknown')
            })

        # Sort by letter_date descending
        letters.sort(key=lambda x: x.get('letter_date', ''), reverse=True)

        return {
            'statusCode': 200,
            'headers': headers,
            'body': json.dumps({
                'letters': letters,
                'count': len(letters),
                'timestamp': datetime.utcnow().isoformat()
            })
        }

    except Exception as e:
        print(f"✗ Error listing letters: {e}")
        return {
            'statusCode': 500,
            'headers': headers,
            'body': json.dumps({'error': f'Failed to list letters: {str(e)}'})
        }


def handle_chat(event, dynamodb, aws_region, headers,
                dynamo_db_table_name=None, data_bucket='regintel-data'):
    """
    Handle chat query using full-text context stuffing.

    Request body:
    {
        "question": "What violations were found?",
        "warning_letter_url_id": "tower-laboratories-12232025",
        "conversation_history": []  # Optional
    }

    Returns:
        JSON with answer
    """
    try:
        body = json.loads(event.get('body', '{}'))

        question = body.get('question')
        warning_letter_url_id = body.get('warning_letter_url_id')
        conversation_history = body.get('conversation_history', [])

        if not question:
            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({'error': 'Missing required field: question'})
            }

        if not warning_letter_url_id:
            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({'error': 'Missing required field: warning_letter_url_id'})
            }

        print(f"Processing question: {question}")
        print(f"Letter ID: {warning_letter_url_id}")

        s3_client = boto3.client('s3', region_name=aws_region)
        full_text = fetch_full_letter_text(
            warning_letter_url_id=warning_letter_url_id,
            dynamodb=dynamodb,
            s3_client=s3_client,
            tracking_table_name=dynamo_db_table_name,
            data_bucket=data_bucket
        )

        if not full_text:
            return {
                'statusCode': 200,
                'headers': headers,
                'body': json.dumps({
                    'answer': 'I could not retrieve the full text for this warning letter.',
                    'sources': []
                })
            }

        print(f"Using full-text context stuffing ({len(full_text)} chars)")
        response_data = generate_full_context_response(
            question=question,
            full_letter_text=full_text,
            conversation_history=conversation_history
        )

        return {
            'statusCode': 200,
            'headers': headers,
            'body': json.dumps({
                'answer': response_data['answer'],
                'sources': [],
                'timestamp': datetime.utcnow().isoformat()
            })
        }

    except json.JSONDecodeError as e:
        return {
            'statusCode': 400,
            'headers': headers,
            'body': json.dumps({'error': f'Invalid JSON in request body: {str(e)}'})
        }
    except Exception as e:
        print(f"✗ Error processing chat request: {e}")
        import traceback
        traceback.print_exc()

        return {
            'statusCode': 500,
            'headers': headers,
            'body': json.dumps({'error': f'Failed to process question: {str(e)}'})
        }
