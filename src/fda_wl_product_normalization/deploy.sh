#!/bin/bash
# Deployment script for RegIntel Product Normalization Lambda

set -e

AWS_REGION="us-east-1"
LAMBDA_FUNCTION_NAME="fda_wl_product_normalization"
LAMBDA_DIR="src/fda_wl_product_normalization"
PANDAS_LAYER_ARN="arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:25"

echo "📦 Creating Lambda deployment package..."

if [ ! -d "$LAMBDA_DIR" ]; then
  echo "❌ Error: Directory $LAMBDA_DIR does not exist"
  exit 1
fi

PACKAGE_DIR="$LAMBDA_DIR/package"
ZIP_FILE="$LAMBDA_DIR/deployment-package.zip"

rm -rf "$PACKAGE_DIR"
rm -f "$ZIP_FILE"
mkdir -p "$PACKAGE_DIR"

echo "📥 Installing dependencies..."
# pandas and pyarrow are provided via Lambda layer
pip install boto3 requests -t "$PACKAGE_DIR/" --quiet

echo "📋 Copying Lambda code..."
cp "$LAMBDA_DIR/lambda_function.py" "$PACKAGE_DIR/"
cp "$LAMBDA_DIR/openfda_client.py" "$PACKAGE_DIR/"

echo "📦 Creating zip..."
cd "$PACKAGE_DIR"
zip -r "../deployment-package.zip" . -q
cd - > /dev/null

if [ ! -f "$ZIP_FILE" ]; then
  echo "❌ Error: Failed to create deployment package"
  exit 1
fi

PACKAGE_SIZE=$(ls -lh "$ZIP_FILE" | awk '{print $5}')
echo "✅ Package created: $ZIP_FILE ($PACKAGE_SIZE)"

echo ""
echo "🚀 Deploying to AWS Lambda..."

CURRENT_LAYERS=$(aws lambda get-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Layers[*].Arn' \
  --output text 2>/dev/null || echo "")

# Merge env vars: read existing vars from Lambda, then overlay our non-secret vars.
# This preserves any secrets (e.g. OPENFDA_API_KEY) set manually in the console.
EXISTING_ENV=$(aws lambda get-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Environment.Variables' \
  --output json 2>/dev/null || echo "{}")

MERGED_ENV=$(echo "$EXISTING_ENV" | python3 -c "
import json, sys
existing = json.load(sys.stdin) or {}
new_vars = {
    'S3_BUCKET_NAME': 'regintel-platform',
    'DYNAMO_DB_TRACKING_TABLE': 'regintel_warning_letters_tracking',
}
existing.update(new_vars)
print(json.dumps({'Variables': existing}))
")

aws lambda update-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --environment "$MERGED_ENV" \
  --region "$AWS_REGION" > /dev/null
echo "✅ Environment variables set (secrets preserved)"

aws lambda update-function-code \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --zip-file fileb://"$ZIP_FILE" \
  --region "$AWS_REGION" > /dev/null

echo "⏳ Waiting for update..."
aws lambda wait function-updated \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION"

echo "📦 Checking pandas/pyarrow layer..."
if [[ "$CURRENT_LAYERS" != *"$PANDAS_LAYER_ARN"* ]]; then
  echo "   Attaching pandas layer..."
  aws lambda update-function-configuration \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --layers "$PANDAS_LAYER_ARN" \
    --region "$AWS_REGION" > /dev/null
  echo "⏳ Waiting for layer attachment..."
  aws lambda wait function-updated \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --region "$AWS_REGION"
  echo "✅ Pandas layer attached"
else
  echo "✅ Pandas layer already attached"
fi

echo ""
echo "✅ Deployment complete!"
aws lambda get-function \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Configuration.[FunctionName,LastModified,Runtime,CodeSize]' \
  --output table

echo ""
echo "🧹 Cleaning up..."
rm -rf "$PACKAGE_DIR"
echo "✅ Done"
