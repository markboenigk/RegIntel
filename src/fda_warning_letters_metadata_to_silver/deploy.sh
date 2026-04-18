#!/bin/bash
# Build and deploy regintel_wl_metadata_to_silver (create role + function on first run).

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$DIR/../.." && pwd)"
LAMBDA_DIR="$DIR"
AWS_REGION="${AWS_REGION:-us-east-1}"
LAMBDA_FUNCTION_NAME="regintel_wl_metadata_to_silver"
ROLE_NAME="regintel_wl_metadata_to_silver-role"
PANDAS_LAYER_ARN="arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:25"

PACKAGE_DIR="$LAMBDA_DIR/package"
ZIP_FILE="$LAMBDA_DIR/deployment-package.zip"

echo "📦 Building package (boto3 + handler; pandas/pyarrow via layer)..."
rm -rf "$PACKAGE_DIR"
rm -f "$ZIP_FILE"
mkdir -p "$PACKAGE_DIR"
"$ROOT/.venv/bin/pip" install boto3 -t "$PACKAGE_DIR/" --quiet
cp "$LAMBDA_DIR/lambda_function.py" "$PACKAGE_DIR/"
(
  cd "$PACKAGE_DIR"
  zip -r "../deployment-package.zip" . -q
)

echo "✅ Package: $ZIP_FILE ($(ls -lh "$ZIP_FILE" | awk '{print $5}'))"

ensure_role() {
  if aws iam get-role --role-name "$ROLE_NAME" &>/dev/null; then
    echo "✅ IAM role exists: $ROLE_NAME"
    return
  fi
  echo "📋 Creating IAM role $ROLE_NAME ..."
  aws iam create-role \
    --role-name "$ROLE_NAME" \
    --assume-role-policy-document "file://$LAMBDA_DIR/iam/trust-lambda.json"
  aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  aws iam put-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-name S3ExtractedMetadataToSilver \
    --policy-document "file://$LAMBDA_DIR/iam/s3-extracted-metadata-silver.json"
  echo "⏳ Waiting 12s for IAM propagation..."
  sleep 12
}

ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text 2>/dev/null || true)
if [[ -z "${ROLE_ARN:-}" ]]; then
  ensure_role
  ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)
fi

ENV_JSON=$(cat <<EOF
{
  "Variables": {
    "S3_BUCKET_NAME": "regintel-platform",
    "S3_WL_EXTRACTED_METADATA_BRONZE_PATH": "bronze/warning-letters/extracted_metadata",
    "S3_WL_EXTRACTED_METADATA_SILVER_PATH": "silver/warning-letters/extracted_metadata"
  }
}
EOF
)
ENV_FILE=$(mktemp)
echo "$ENV_JSON" > "$ENV_FILE"
trap 'rm -f "$ENV_FILE"' EXIT

if aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" --region "$AWS_REGION" &>/dev/null; then
  echo "🚀 Updating existing Lambda code..."
  aws lambda update-function-code \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --zip-file "fileb://$ZIP_FILE" \
    --region "$AWS_REGION" >/dev/null
  aws lambda wait function-updated --function-name "$LAMBDA_FUNCTION_NAME" --region "$AWS_REGION"
  aws lambda update-function-configuration \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --region "$AWS_REGION" \
    --timeout 300 \
    --memory-size 512 \
    --layers "$PANDAS_LAYER_ARN" \
    --environment "file://$ENV_FILE" \
    >/dev/null
  aws lambda wait function-updated --function-name "$LAMBDA_FUNCTION_NAME" --region "$AWS_REGION"
else
  echo "🚀 Creating Lambda $LAMBDA_FUNCTION_NAME ..."
  aws lambda create-function \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --runtime python3.11 \
    --role "$ROLE_ARN" \
    --handler lambda_function.lambda_handler \
    --zip-file "fileb://$ZIP_FILE" \
    --timeout 300 \
    --memory-size 512 \
    --layers "$PANDAS_LAYER_ARN" \
    --environment "file://$ENV_FILE" \
    --region "$AWS_REGION" \
    >/dev/null
  aws lambda wait function-active --function-name "$LAMBDA_FUNCTION_NAME" --region "$AWS_REGION"
fi

rm -rf "$PACKAGE_DIR"
echo ""
echo "✅ Done."
aws lambda get-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Configuration.[FunctionName,FunctionArn,LastModified,Runtime,Timeout,MemorySize]' \
  --output table
