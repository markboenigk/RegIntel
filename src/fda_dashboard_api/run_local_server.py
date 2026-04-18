"""
Local HTTP server for Dashboard API + RAG Chatbot (wraps Lambda handlers).
Use for testing the frontend against real DynamoDB/S3 Vectors without deploying.

Usage (from repo root with .venv activated):
  .venv/bin/python src/fda_dashboard_api/run_local_server.py

Then in frontend: npm run dev (Vite proxy points to http://localhost:5001).
Load .env for DYNAMO_DB_GOLD_TABLE and AWS credentials.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

_HERE = os.path.dirname(__file__)
_REPO_ROOT = os.path.join(_HERE, '..', '..')
_CHATBOT_DIR = os.path.abspath(os.path.join(_HERE, '..', 'fda_rag_chatbot'))

# Dashboard dir must come first so we import the right lambda_function below
sys.path.insert(0, _HERE)

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from lambda_function import lambda_handler as dashboard_handler

# Add chatbot dir after dashboard import so its lambda_function doesn't shadow ours
sys.path.insert(0, _CHATBOT_DIR)

# Lazy-import chat handler
_chat_handler = None

def _get_chat_handler():
    global _chat_handler
    if _chat_handler is None:
        # Use a unique module name so it doesn't collide with the dashboard's
        # lambda_function already cached in sys.modules
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'fda_rag_chatbot.lambda_function',
            os.path.join(_CHATBOT_DIR, 'lambda_function.py')
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _chat_handler = mod.lambda_handler
    return _chat_handler

# Load .env from repo root
_ENV_PATH = os.path.join(_REPO_ROOT, '.env')
if load_dotenv and os.path.isfile(_ENV_PATH):
    load_dotenv(dotenv_path=_ENV_PATH)

HOST = '127.0.0.1'
PORT = int(os.getenv('DASHBOARD_API_PORT', '5001'))
CORS_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
    'Content-Type': 'application/json',
}


class DashboardAPIHandler(BaseHTTPRequestHandler):
    def _proxy_from_path(self, path):
        # Path may be /letters or /api/letters (depending on proxy rewrite)
        path = (path or '').strip().lstrip('/')
        if path.startswith('api/'):
            path = path[4:]
        return path or ''

    def _build_event(self, proxy, query_dict):
        # API Gateway style: path includes /prod/api, pathParameters.proxy = part after /api
        return {
            'httpMethod': self.command,
            'path': f'/prod/api/{proxy}',
            'pathParameters': {'proxy': proxy} if proxy else {},
            'queryStringParameters': {k: v[0] if isinstance(v, list) and v else v for k, v in query_dict.items()} if query_dict else None,
        }

    def _send_response(self, status_code, body_dict, headers=None):
        h = dict(CORS_HEADERS)
        if headers:
            h.update(headers)
        body = json.dumps(body_dict, default=str)
        self.send_response(status_code)
        for k, v in h.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode('utf-8'))

    def do_OPTIONS(self):
        self.send_response(200)
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path or '/'
        proxy = self._proxy_from_path(path)
        query = parse_qs(parsed.query, keep_blank_values=False)

        event = self._build_event(proxy, query)
        try:
            response = dashboard_handler(event, None)
        except Exception as e:
            print(f"Lambda error: {e}", file=sys.stderr)
            import traceback
            traceback.print_exc()
            self._send_response(500, {'error': 'Internal server error', 'message': str(e)})
            return

        status = response.get('statusCode', 500)
        try:
            body = json.loads(response.get('body') or '{}')
        except Exception:
            body = {'error': 'Invalid response body'}
        self._send_response(status, body)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.lstrip('/')
        # Strip api/ prefix if present (Vite rewrites /api/chat → /chat,
        # but handle both just in case)
        if path.startswith('api/'):
            path = path[4:]

        if path != 'chat':
            self._send_response(404, {'error': f'POST /{path} not found'})
            return

        length = int(self.headers.get('Content-Length', 0))
        raw_body = self.rfile.read(length) if length else b'{}'

        event = {
            'httpMethod': 'POST',
            'path': '/chat',
            'body': raw_body.decode('utf-8'),
        }

        try:
            chat_handler = _get_chat_handler()
            response = chat_handler(event, None)
        except Exception as e:
            print(f"Chat Lambda error: {e}", file=sys.stderr)
            import traceback
            traceback.print_exc()
            self._send_response(500, {'error': 'Internal server error', 'message': str(e)})
            return

        status = response.get('statusCode', 500)
        try:
            body = json.loads(response.get('body') or '{}')
        except Exception:
            body = {'error': 'Invalid response body'}
        self._send_response(status, body)

    def log_message(self, format, *args):
        print(f"[Local API] {args[0]}", flush=True)


def main():
    print(f"Dashboard API (local) http://{HOST}:{PORT}")
    print("Vite proxy should target this URL for /api requests.")
    print("Press Ctrl+C to stop.")
    server = HTTPServer((HOST, PORT), DashboardAPIHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    server.shutdown()


if __name__ == '__main__':
    main()
