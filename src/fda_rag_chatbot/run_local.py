"""
Local test runner for FDA RAG Chatbot Lambda

Run locally with: python run_local.py
"""
import json
import os
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

# Import the lambda function
from lambda_function import lambda_handler


class MockContext:
    """Mock Lambda context for local testing"""
    function_name = "fda_rag_chatbot_local"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:local:0:function:fda_rag_chatbot_local"
    aws_request_id = "local-request-id"


def test_list_letters():
    """Test the /letters endpoint"""
    event = {
        "httpMethod": "GET",
        "path": "/letters",
        "headers": {},
        "body": None
    }

    print("=" * 80)
    print("Testing /letters endpoint")
    print("=" * 80)

    response = lambda_handler(event, MockContext())
    print(json.dumps(response, indent=2))


def test_chat_single_letter():
    """Test the /chat endpoint in single-letter mode"""
    event = {
        "httpMethod": "POST",
        "path": "/chat",
        "headers": {},
        "body": json.dumps({
            "question": "What were the main violations found?",
            "mode": "single_letter",
            "warning_letter_url_id": "tower-laboratories-12232025",
            "conversation_history": []
        })
    }

    print("\n" + "=" * 80)
    print("Testing /chat endpoint (single-letter mode)")
    print("=" * 80)

    response = lambda_handler(event, MockContext())
    print(json.dumps(response, indent=2))


def test_chat_all_letters():
    """Test the /chat endpoint in all-letters mode"""
    event = {
        "httpMethod": "POST",
        "path": "/chat",
        "headers": {},
        "body": json.dumps({
            "question": "What are common patterns in cleaning validation violations?",
            "mode": "all_letters",
            "conversation_history": []
        })
    }

    print("\n" + "=" * 80)
    print("Testing /chat endpoint (all-letters mode)")
    print("=" * 80)

    response = lambda_handler(event, MockContext())
    print(json.dumps(response, indent=2))


def main():
    """Run all tests"""
    print("=" * 80)
    print("FDA RAG Chatbot Lambda - Local Testing")
    print("=" * 80)

    # Test list letters endpoint
    test_list_letters()

    # Test chat endpoints
    # Uncomment to test (requires embeddings to be stored in S3 Vectors)
    # test_chat_single_letter()
    # test_chat_all_letters()


if __name__ == "__main__":
    main()
