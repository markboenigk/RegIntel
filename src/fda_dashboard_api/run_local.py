"""
Run Dashboard API Lambda locally by simulating API Gateway events.

Usage (from repo root with .venv activated):
  .venv/bin/python src/fda_dashboard_api/run_local.py
  .venv/bin/python src/fda_dashboard_api/run_local.py list
  .venv/bin/python src/fda_dashboard_api/run_local.py detail <warning_letter_url_id>
  .venv/bin/python src/fda_dashboard_api/run_local.py summary
  .venv/bin/python src/fda_dashboard_api/run_local.py subjects

Loads DYNAMO_DB_GOLD_TABLE from .env (repo root).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from lambda_function import lambda_handler


def _env_path():
    return os.path.join(os.path.dirname(__file__), '..', '..', '.env')


class MockContext:
    function_name = "fda_dashboard_api_local"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:local:0:function:fda_dashboard_api"
    aws_request_id = "local-request-id"


def _event(path, proxy='', query=None):
    """Build API Gateway proxy event. path can be /prod/api/... or /api/..."""
    params = {}
    if proxy:
        params['proxy'] = proxy
    return {
        'httpMethod': 'GET',
        'path': path,
        'pathParameters': params,
        'queryStringParameters': query or None,
    }


def main():
    if load_dotenv:
        load_dotenv(dotenv_path=_env_path())

    table = os.getenv('DYNAMO_DB_GOLD_TABLE', 'regintel_warning_letters_gold')
    print(f"Gold table: {table}")
    print("=" * 60)

    mode = (sys.argv[1] if len(sys.argv) > 1 else 'list').lower()

    if mode == 'list':
        query = {'page_size': '5'}
        if len(sys.argv) > 2 and sys.argv[2] == '--all':
            query = {}
        event = _event('/prod/api/letters', proxy='letters', query=query)
    elif mode == 'detail':
        letter_id = sys.argv[2] if len(sys.argv) > 2 else 'example-letter-id'
        event = _event(f'/prod/api/letters/{letter_id}', proxy=f'letters/{letter_id}')
    elif mode == 'summary':
        event = _event('/prod/api/analytics/summary', proxy='analytics/summary')
    elif mode == 'subjects':
        event = _event('/prod/api/analytics/subjects', proxy='analytics/subjects')
    else:
        print("Usage: run_local.py [list|detail <id>|summary|subjects]")
        sys.exit(1)

    context = MockContext()
    response = lambda_handler(event, context)

    print("Response status:", response['statusCode'])
    try:
        body = json.loads(response['body'])
        print("Body:", json.dumps(body, indent=2, default=str))
    except Exception:
        print("Body (raw):", response['body'])


if __name__ == '__main__':
    main()
