#!/bin/bash

# Script to fix S3 permissions for the Lambda function
# This adds the necessary S3 PutObject permission to the Lambda execution role

set -e

LAMBDA_FUNCTION_NAME="regintel_fetch_wl_website_data"
LAMBDA_ROLE_NAME="regintel_fetch_wl_website_data-role-jxhl382w"
S3_BUCKET_NAME="regintel-platform"
S3_PATH_PREFIX="bronze/warning-letters/info"

echo "🔧 Fixing S3 permissions for Lambda function: $LAMBDA_FUNCTION_NAME"
echo ""

# Get the actual role name from the Lambda function
echo "📋 Getting Lambda function role..."
ROLE_ARN=$(aws lambda get-function \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --region us-east-1 \
  --query 'Configuration.Role' \
  --output text)

if [ -z "$ROLE_ARN" ]; then
  echo "❌ Error: Could not get Lambda function role"
  exit 1
fi

# Extract role name from ARN (format: arn:aws:iam::ACCOUNT:role/ROLE_NAME)
ROLE_NAME=$(echo "$ROLE_ARN" | awk -F'/' '{print $NF}')
echo "✅ Found role: $ROLE_NAME"
echo "   Role ARN: $ROLE_ARN"
echo ""

# Create IAM policy document
echo "📝 Creating IAM policy for S3 access..."
POLICY_DOC=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:PutObjectAcl"
      ],
      "Resource": "arn:aws:s3:::${S3_BUCKET_NAME}/${S3_PATH_PREFIX}/*"
    }
  ]
}
EOF
)

# Save policy to temporary file
POLICY_FILE=$(mktemp)
echo "$POLICY_DOC" > "$POLICY_FILE"
echo "✅ Policy document created"
echo ""

# Attach policy to role
POLICY_NAME="LambdaS3WriteAccess-$(date +%s)"
echo "🔗 Attaching policy to role..."
aws iam put-role-policy \
  --role-name "$ROLE_NAME" \
  --policy-name "$POLICY_NAME" \
  --policy-document "file://$POLICY_FILE"

echo "✅ Policy '$POLICY_NAME' attached to role '$ROLE_NAME'"
echo ""

# Clean up
rm "$POLICY_FILE"

echo "✅ Done! The Lambda function should now be able to write to S3."
echo ""
echo "📋 Summary:"
echo "   - Lambda Function: $LAMBDA_FUNCTION_NAME"
echo "   - IAM Role: $ROLE_NAME"
echo "   - S3 Bucket: $S3_BUCKET_NAME"
echo "   - S3 Path: ${S3_PATH_PREFIX}/*"
echo "   - Policy: $POLICY_NAME"
echo ""
echo "🧪 Test the Lambda function again to verify it works!"
