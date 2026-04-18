#!/bin/bash
set -e

echo "🚀 Setting up FDA RAG Chatbot API Infrastructure"
echo "================================================"

# Configuration
LAMBDA_FUNCTION_NAME="regintel_rag_chatbot"
API_NAME="FDA-RAG-Chatbot-API"
ROLE_NAME="regintel-rag-chatbot-role"
REGION="us-east-1"
DYNAMO_TABLE="regintel_warning_letters_tracking"
S3_VECTORS_BUCKET="regintel-vectors"

# Get AWS account ID
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "📋 AWS Account ID: $ACCOUNT_ID"

# Step 1: Create IAM role for Lambda
echo ""
echo "📝 Step 1: Creating IAM role for Lambda..."

if aws iam get-role --role-name "$ROLE_NAME" 2>/dev/null; then
    echo "✓ IAM role $ROLE_NAME already exists"
else
    aws iam create-role \
        --role-name "$ROLE_NAME" \
        --assume-role-policy-document '{
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Principal": {"Service": "lambda.amazonaws.com"},
                "Action": "sts:AssumeRole"
            }]
        }' > /dev/null
    echo "✓ Created IAM role: $ROLE_NAME"
fi

# Step 2: Attach policies to Lambda role
echo ""
echo "📝 Step 2: Attaching policies to Lambda role..."

# Basic Lambda execution (CloudWatch Logs)
aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole \
    2>/dev/null || echo "✓ Basic execution policy already attached"

# Create custom policy for DynamoDB, S3 Vectors, and Bedrock
POLICY_NAME="${ROLE_NAME}-policy"

if aws iam get-policy --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${POLICY_NAME}" 2>/dev/null; then
    echo "✓ Custom policy already exists"
else
    cat > /tmp/lambda-policy.json <<EOF
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Action": [
                "dynamodb:Query",
                "dynamodb:GetItem",
                "dynamodb:Scan"
            ],
            "Resource": [
                "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${DYNAMO_TABLE}",
                "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${DYNAMO_TABLE}/index/*"
            ]
        },
        {
            "Effect": "Allow",
            "Action": [
                "s3-tables:GetVectors",
                "s3-tables:QueryVectors"
            ],
            "Resource": "arn:aws:s3tables:${REGION}:${ACCOUNT_ID}:bucket/${S3_VECTORS_BUCKET}/*"
        },
        {
            "Effect": "Allow",
            "Action": [
                "bedrock:InvokeModel"
            ],
            "Resource": [
                "arn:aws:bedrock:${REGION}::foundation-model/amazon.titan-embed-text-v2:0",
                "arn:aws:bedrock:${REGION}::foundation-model/anthropic.claude-3-5-sonnet-20241022-v2:0"
            ]
        }
    ]
}
EOF

    aws iam create-policy \
        --policy-name "$POLICY_NAME" \
        --policy-document file:///tmp/lambda-policy.json > /dev/null
    echo "✓ Created custom policy: $POLICY_NAME"
fi

# Attach custom policy
aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${POLICY_NAME}" \
    2>/dev/null || echo "✓ Custom policy already attached"

echo "⏳ Waiting for IAM role to propagate..."
sleep 10

# Step 3: Create Lambda function
echo ""
echo "📝 Step 3: Creating Lambda function..."

if aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" --region "$REGION" 2>/dev/null; then
    echo "✓ Lambda function already exists"
else
    # Create minimal deployment package
    TEMP_DIR=$(mktemp -d)
    cat > "$TEMP_DIR/lambda_function.py" <<'EOF'
def lambda_handler(event, context):
    return {
        'statusCode': 200,
        'headers': {
            'Access-Control-Allow-Origin': '*',
            'Content-Type': 'application/json'
        },
        'body': '{"message": "Placeholder - will be updated by GitHub Actions"}'
    }
EOF

    cd "$TEMP_DIR"
    zip -q deployment.zip lambda_function.py

    aws lambda create-function \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --runtime python3.11 \
        --role "arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}" \
        --handler lambda_function.lambda_handler \
        --timeout 60 \
        --memory-size 512 \
        --region "$REGION" \
        --environment "Variables={DYNAMO_DB_TRACKING_TABLE=${DYNAMO_TABLE},S3_VECTORS_BUCKET=${S3_VECTORS_BUCKET}}" \
        --zip-file fileb://deployment.zip > /dev/null

    cd - > /dev/null
    rm -rf "$TEMP_DIR"

    echo "✓ Created Lambda function: $LAMBDA_FUNCTION_NAME"
    echo "  (Placeholder code - will be updated by GitHub Actions on next push)"
fi

# Step 4: Create API Gateway
echo ""
echo "📝 Step 4: Creating API Gateway..."

API_ID=$(aws apigateway get-rest-apis \
    --query "items[?name=='${API_NAME}'].id" \
    --output text --region "$REGION")

if [ -n "$API_ID" ]; then
    echo "✓ API Gateway already exists: $API_ID"
else
    API_ID=$(aws apigateway create-rest-api \
        --name "$API_NAME" \
        --description "RAG chatbot API for FDA warning letters" \
        --endpoint-configuration types=REGIONAL \
        --region "$REGION" \
        --query 'id' --output text)
    echo "✓ Created API Gateway: $API_ID"
fi

# Get root resource ID
ROOT_ID=$(aws apigateway get-resources \
    --rest-api-id "$API_ID" \
    --region "$REGION" \
    --query 'items[?path==`/`].id' --output text)

echo "  API ID: $API_ID"
echo "  Root Resource ID: $ROOT_ID"

# Step 5: Create /chat resource
echo ""
echo "📝 Step 5: Creating /chat endpoint..."

CHAT_RESOURCE_ID=$(aws apigateway get-resources \
    --rest-api-id "$API_ID" \
    --region "$REGION" \
    --query "items[?path=='/chat'].id" --output text)

if [ -n "$CHAT_RESOURCE_ID" ]; then
    echo "✓ /chat resource already exists"
else
    CHAT_RESOURCE_ID=$(aws apigateway create-resource \
        --rest-api-id "$API_ID" \
        --parent-id "$ROOT_ID" \
        --path-part "chat" \
        --region "$REGION" \
        --query 'id' --output text)
    echo "✓ Created /chat resource"
fi

# Create POST method for /chat
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$CHAT_RESOURCE_ID" \
    --http-method POST \
    --region "$REGION" 2>/dev/null; then
    echo "✓ POST /chat method already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method POST \
        --authorization-type NONE \
        --region "$REGION" > /dev/null

    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method POST \
        --type AWS_PROXY \
        --integration-http-method POST \
        --uri "arn:aws:apigateway:${REGION}:lambda:path/2015-03-31/functions/arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${LAMBDA_FUNCTION_NAME}/invocations" \
        --region "$REGION" > /dev/null

    echo "✓ Created POST /chat method"
fi

# Create OPTIONS method for /chat (CORS)
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$CHAT_RESOURCE_ID" \
    --http-method OPTIONS \
    --region "$REGION" 2>/dev/null; then
    echo "✓ OPTIONS /chat method already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method OPTIONS \
        --authorization-type NONE \
        --region "$REGION" > /dev/null

    aws apigateway put-method-response \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":false,"method.response.header.Access-Control-Allow-Methods":false,"method.response.header.Access-Control-Allow-Origin":false}' \
        --region "$REGION" > /dev/null

    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method OPTIONS \
        --type MOCK \
        --request-templates '{"application/json":"{\"statusCode\": 200}"}' \
        --region "$REGION" > /dev/null

    aws apigateway put-integration-response \
        --rest-api-id "$API_ID" \
        --resource-id "$CHAT_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":"'\''Content-Type,X-Amz-Date,Authorization,X-Api-Key,X-Amz-Security-Token'\''","method.response.header.Access-Control-Allow-Methods":"'\''GET,POST,OPTIONS'\''","method.response.header.Access-Control-Allow-Origin":"'\''*'\''"}' \
        --region "$REGION" > /dev/null

    echo "✓ Created OPTIONS /chat method (CORS)"
fi

# Step 6: Create /letters resource
echo ""
echo "📝 Step 6: Creating /letters endpoint..."

LETTERS_RESOURCE_ID=$(aws apigateway get-resources \
    --rest-api-id "$API_ID" \
    --region "$REGION" \
    --query "items[?path=='/letters'].id" --output text)

if [ -n "$LETTERS_RESOURCE_ID" ]; then
    echo "✓ /letters resource already exists"
else
    LETTERS_RESOURCE_ID=$(aws apigateway create-resource \
        --rest-api-id "$API_ID" \
        --parent-id "$ROOT_ID" \
        --path-part "letters" \
        --region "$REGION" \
        --query 'id' --output text)
    echo "✓ Created /letters resource"
fi

# Create GET method for /letters
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$LETTERS_RESOURCE_ID" \
    --http-method GET \
    --region "$REGION" 2>/dev/null; then
    echo "✓ GET /letters method already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method GET \
        --authorization-type NONE \
        --region "$REGION" > /dev/null

    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method GET \
        --type AWS_PROXY \
        --integration-http-method POST \
        --uri "arn:aws:apigateway:${REGION}:lambda:path/2015-03-31/functions/arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${LAMBDA_FUNCTION_NAME}/invocations" \
        --region "$REGION" > /dev/null

    echo "✓ Created GET /letters method"
fi

# Create OPTIONS method for /letters (CORS)
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$LETTERS_RESOURCE_ID" \
    --http-method OPTIONS \
    --region "$REGION" 2>/dev/null; then
    echo "✓ OPTIONS /letters method already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method OPTIONS \
        --authorization-type NONE \
        --region "$REGION" > /dev/null

    aws apigateway put-method-response \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":false,"method.response.header.Access-Control-Allow-Methods":false,"method.response.header.Access-Control-Allow-Origin":false}' \
        --region "$REGION" > /dev/null

    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method OPTIONS \
        --type MOCK \
        --request-templates '{"application/json":"{\"statusCode\": 200}"}' \
        --region "$REGION" > /dev/null

    aws apigateway put-integration-response \
        --rest-api-id "$API_ID" \
        --resource-id "$LETTERS_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":"'\''Content-Type,X-Amz-Date,Authorization,X-Api-Key,X-Amz-Security-Token'\''","method.response.header.Access-Control-Allow-Methods":"'\''GET,POST,OPTIONS'\''","method.response.header.Access-Control-Allow-Origin":"'\''*'\''"}' \
        --region "$REGION" > /dev/null

    echo "✓ Created OPTIONS /letters method (CORS)"
fi

# Step 7: Grant API Gateway permission to invoke Lambda
echo ""
echo "📝 Step 7: Granting API Gateway permission to invoke Lambda..."

STATEMENT_ID="apigateway-invoke-${API_ID}"

if aws lambda get-policy \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --region "$REGION" 2>/dev/null | grep -q "$STATEMENT_ID"; then
    echo "✓ Permission already granted"
else
    aws lambda add-permission \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --statement-id "$STATEMENT_ID" \
        --action lambda:InvokeFunction \
        --principal apigateway.amazonaws.com \
        --source-arn "arn:aws:execute-api:${REGION}:${ACCOUNT_ID}:${API_ID}/*/*" \
        --region "$REGION" > /dev/null

    echo "✓ Granted permission"
fi

# Step 8: Deploy API to 'prod' stage
echo ""
echo "📝 Step 8: Deploying API to 'prod' stage..."

aws apigateway create-deployment \
    --rest-api-id "$API_ID" \
    --stage-name prod \
    --description "Production deployment" \
    --region "$REGION" > /dev/null

echo "✓ Deployed API to 'prod' stage"

# Step 9: Display results
echo ""
echo "✅ Setup Complete!"
echo "================="
echo ""
echo "📋 API Gateway Information:"
echo "   API ID: $API_ID"
echo "   API URL: https://${API_ID}.execute-api.${REGION}.amazonaws.com/prod"
echo ""
echo "📋 Lambda Function:"
echo "   Name: $LAMBDA_FUNCTION_NAME"
echo "   ARN: arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${LAMBDA_FUNCTION_NAME}"
echo ""
echo "🔗 Endpoints:"
echo "   GET  https://${API_ID}.execute-api.${REGION}.amazonaws.com/prod/letters"
echo "   POST https://${API_ID}.execute-api.${REGION}.amazonaws.com/prod/chat"
echo ""
echo "📝 Next Steps:"
echo "   1. Update frontend/.env.local with:"
echo "      VITE_API_BASE_URL=https://${API_ID}.execute-api.${REGION}.amazonaws.com/prod"
echo ""
echo "   2. Deploy Lambda code via GitHub Actions:"
echo "      git add ."
echo "      git commit -m \"Deploy RAG chatbot\""
echo "      git push origin main"
echo ""
echo "   3. Test locally:"
echo "      cd frontend"
echo "      npm install"
echo "      npm run dev"
echo ""
