import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from dotenv import load_dotenv
from lambda_function import lambda_handler


class MockContext:
    def __init__(self):
        self.function_name = "local_lambda"
        self.memory_limit_in_mb = 512
        self.invoked_function_arn = "arn:aws:lambda:local:0:function:local_lambda"
        self.aws_request_id = "local-request-id"


if __name__ == "__main__":
    load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', '..', '.env'))

    if not os.getenv("S3_BUCKET_NAME"):
        print("S3_BUCKET_NAME not set")

    event = {}
    context = MockContext()

    print("=" * 60)
    print("Testing Metadata to Silver Lambda Function Locally")
    print("=" * 60)
    print(f"S3 Bucket: {os.getenv('S3_BUCKET_NAME')}")
    print(f"Bronze Path: {os.getenv('S3_WL_EXTRACTED_METADATA_BRONZE_PATH', 'bronze/warning-letters/extracted_metadata')}")
    print(f"Silver Path: {os.getenv('S3_WL_EXTRACTED_METADATA_SILVER_PATH', 'silver/warning-letters/extracted_metadata')}")
    print("=" * 60)

    response = lambda_handler(event, context)

    print("\nLambda response:")
    print(json.dumps(response, indent=2))
