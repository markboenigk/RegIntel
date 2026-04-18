#!/bin/bash
# Deployment script for FDA Warning Letters Parse Metadata Lambda function

set -e  # Exit on error

AWS_REGION="us-east-1"
LAMBDA_FUNCTION_NAME="regintel_wl_parse_metadata"
LAMBDA_DIR="src/fda_warning_letters_parse_metadata"
PANDAS_LAYER_ARN="arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:25"

echo "📦 Creating Lambda deployment package..."

# Check if directory exists
if [ ! -d "$LAMBDA_DIR" ]; then
  echo "❌ Error: Directory $LAMBDA_DIR does not exist"
  exit 1
fi

# Create a temporary directory for the package
PACKAGE_DIR="$LAMBDA_DIR/package"
ZIP_FILE="$LAMBDA_DIR/deployment-package.zip"

# Clean up any existing package
rm -rf "$PACKAGE_DIR"
rm -f "$ZIP_FILE"

mkdir -p "$PACKAGE_DIR"

# Install dependencies into the package directory
# Note: pandas and pyarrow are provided via Lambda layer
echo "📥 Installing dependencies..."
pip install boto3 requests openai pyyaml -t "$PACKAGE_DIR/" --quiet

# Copy Lambda function code
echo "📋 Copying Lambda function code..."
cp "$LAMBDA_DIR/lambda_function.py" "$PACKAGE_DIR/"

# Create zip file
echo "📦 Creating deployment package..."
cd "$PACKAGE_DIR"
zip -r "../deployment-package.zip" . -q
cd - > /dev/null

# Verify zip file was created
if [ ! -f "$ZIP_FILE" ]; then
  echo "❌ Error: Failed to create deployment package"
  exit 1
fi

# Get package size
PACKAGE_SIZE=$(ls -lh "$ZIP_FILE" | awk '{print $5}')
echo "✅ Deployment package created: $ZIP_FILE ($PACKAGE_SIZE)"

# Deploy to AWS Lambda
echo ""
echo "🚀 Deploying to AWS Lambda..."

# Get current layers (if any)
CURRENT_LAYERS=$(aws lambda get-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Layers[*].Arn' \
  --output text 2>/dev/null || echo "")

# Update Lambda function code
echo "📤 Uploading function code..."
aws lambda update-function-code \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --zip-file fileb://"$ZIP_FILE" \
  --region "$AWS_REGION" > /dev/null

echo "✅ Lambda function code updated"

# Wait for code update to complete
echo "⏳ Waiting for Lambda function code update to complete..."
aws lambda wait function-updated \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION"

# Attach pandas layer if not already attached
echo "📦 Checking pandas/pyarrow layer..."
if [[ "$CURRENT_LAYERS" != *"$PANDAS_LAYER_ARN"* ]]; then
  echo "   Attaching pandas layer..."
  aws lambda update-function-configuration \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --layers "$PANDAS_LAYER_ARN" \
    --region "$AWS_REGION" > /dev/null
  
  echo "⏳ Waiting for layer attachment to complete..."
  aws lambda wait function-updated \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --region "$AWS_REGION"
  
  echo "✅ Pandas layer attached"
else
  echo "✅ Pandas layer already attached"
fi

echo ""
echo "✅ Lambda function deployment completed!"
echo ""
echo "📋 Lambda function information:"
aws lambda get-function \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region "$AWS_REGION" \
  --query 'Configuration.[FunctionName,LastModified,Runtime,CodeSize]' \
  --output table

# Clean up
echo ""
echo "🧹 Cleaning up..."
rm -rf "$PACKAGE_DIR"
echo "✅ Cleanup complete"
