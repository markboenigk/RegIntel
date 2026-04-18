#!/bin/bash

# Script to fix S3 and DynamoDB permissions for the Warning Letters Info to Silver Lambda function
# This adds the necessary S3 and DynamoDB permissions to the Lambda execution role

set -e

LAMBDA_FUNCTION_NAME="regintel_wl_info_to_silver"
S3_BUCKET_NAME="regintel-platform"
BRONZE_PATH="bronze/warning-letters/info"
SILVER_PATH="silver/warning-letters/info"
DYNAMODB_TABLE="regintel_warning_letters_tracking"
AWS_REGION="us-east-1"
ACCOUNT_ID="<YOUR_AWS_ACCOUNT_ID>"

echo "🔧 Fixing S3 and DynamoDB permissions for Lambda function: $LAMBDA_FUNCTION_NAME"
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
echo "📝 Creating IAM policy for S3 and DynamoDB access..."
POLICY_DOC=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:ListBucket"
      ],
      "Resource": "arn:aws:s3:::${S3_BUCKET_NAME}"
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::${S3_BUCKET_NAME}/${BRONZE_PATH}/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::${S3_BUCKET_NAME}/${SILVER_PATH}/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::${S3_BUCKET_NAME}/${SILVER_PATH}/archive/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "dynamodb:BatchWriteItem",
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem"
      ],
      "Resource": "arn:aws:dynamodb:${AWS_REGION}:${ACCOUNT_ID}:table/${DYNAMODB_TABLE}"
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
POLICY_NAME="LambdaS3DynamoDBAccess-$(date +%s)"
echo "🔗 Attaching policy to role..."
aws iam put-role-policy \
  --role-name "$ROLE_NAME" \
  --policy-name "$POLICY_NAME" \
  --policy-document "file://$POLICY_FILE"

echo "✅ Policy '$POLICY_NAME' attached to role '$ROLE_NAME'"
echo ""

# Clean up
rm "$POLICY_FILE"

echo "✅ Done! The Lambda function should now have the necessary S3 and DynamoDB permissions."
echo ""
echo "📋 Summary:"
echo "   - Lambda Function: $LAMBDA_FUNCTION_NAME"
echo "   - IAM Role: $ROLE_NAME"
echo "   - S3 Bucket: $S3_BUCKET_NAME"
echo "   - DynamoDB Table: $DYNAMODB_TABLE"
echo "   - Permissions granted:"
echo "     • s3:ListBucket on bucket"
echo "     • s3:GetObject on ${BRONZE_PATH}/*"
echo "     • s3:PutObject and s3:GetObject on ${SILVER_PATH}/*"
echo "     • s3:PutObject and s3:GetObject on ${SILVER_PATH}/archive/*"
echo "     • dynamodb:BatchWriteItem, GetItem, PutItem, UpdateItem on ${DYNAMODB_TABLE}"
echo "   - Policy: $POLICY_NAME"
echo ""
echo "🧪 Test the Lambda function again to verify it works!"
