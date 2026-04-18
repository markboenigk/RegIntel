#!/bin/bash
set -e

echo "Dashboard API (Gold table) – Setup"
echo "=================================="

# Configuration
LAMBDA_FUNCTION_NAME="fda_dashboard_api"
API_NAME="FDA-RAG-Chatbot-API"
ROLE_NAME="regintel-dashboard-api-role"
REGION="us-east-1"
GOLD_TABLE="regintel_warning_letters_gold"
LAMBDA_DIR="src/fda_dashboard_api"

# Get AWS account ID
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "AWS Account ID: $ACCOUNT_ID"

# Resolve repo root (script may be run from repo root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR" && pwd)"
cd "$REPO_ROOT"

# Step 1: IAM role for Dashboard Lambda
echo ""
echo "Step 1: Creating IAM role for Dashboard Lambda..."

if aws iam get-role --role-name "$ROLE_NAME" 2>/dev/null; then
    echo "  IAM role $ROLE_NAME already exists"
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
    echo "  Created IAM role: $ROLE_NAME"
fi

# Step 2: Attach policies
echo ""
echo "Step 2: Attaching policies..."

aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole \
    2>/dev/null || true

POLICY_NAME="${ROLE_NAME}-policy"
if aws iam get-policy --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${POLICY_NAME}" 2>/dev/null; then
    echo "  Custom policy $POLICY_NAME already exists"
else
    cat > /tmp/dashboard-lambda-policy.json <<EOF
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
                "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${GOLD_TABLE}",
                "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${GOLD_TABLE}/index/*"
            ]
        }
    ]
}
EOF
    aws iam create-policy \
        --policy-name "$POLICY_NAME" \
        --policy-document file:///tmp/dashboard-lambda-policy.json > /dev/null
    echo "  Created custom policy: $POLICY_NAME"
fi

aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${POLICY_NAME}" \
    2>/dev/null || true

echo "  Waiting for IAM role to propagate..."
sleep 10

# Step 3: Create or update Lambda function
echo ""
echo "Step 3: Creating/updating Lambda function..."

LAMBDA_ZIP="$REPO_ROOT/$LAMBDA_DIR/deployment.zip"
( cd "$REPO_ROOT/$LAMBDA_DIR" && zip -q -r "$LAMBDA_ZIP" lambda_function.py -x "*.pyc" )

if aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" --region "$REGION" 2>/dev/null; then
    aws lambda update-function-code \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --zip-file "fileb://$LAMBDA_ZIP" \
        --region "$REGION" > /dev/null
    aws lambda update-function-configuration \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --environment "Variables={DYNAMO_DB_GOLD_TABLE=${GOLD_TABLE}}" \
        --region "$REGION" > /dev/null
    echo "  Updated Lambda: $LAMBDA_FUNCTION_NAME"
else
    aws lambda create-function \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --runtime python3.11 \
        --role "arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}" \
        --handler lambda_function.lambda_handler \
        --timeout 30 \
        --memory-size 256 \
        --region "$REGION" \
        --environment "Variables={DYNAMO_DB_GOLD_TABLE=${GOLD_TABLE}}" \
        --zip-file "fileb://$LAMBDA_ZIP" > /dev/null
    echo "  Created Lambda: $LAMBDA_FUNCTION_NAME"
fi

rm -f "$LAMBDA_ZIP"

# Step 4: Find existing API Gateway (same as RAG)
echo ""
echo "Step 4: Wiring API Gateway /api to Dashboard Lambda..."

API_ID=$(aws apigateway get-rest-apis \
    --query "items[?name=='${API_NAME}'].id" \
    --output text --region "$REGION")

if [ -z "$API_ID" ]; then
    echo "  ERROR: API Gateway '$API_NAME' not found. Run setup-rag-api.sh first."
    exit 1
fi

ROOT_ID=$(aws apigateway get-resources \
    --rest-api-id "$API_ID" \
    --region "$REGION" \
    --query 'items[?path==`/`].id' --output text)

# Create /api resource
API_RESOURCE_ID=$(aws apigateway get-resources \
    --rest-api-id "$API_ID" \
    --region "$REGION" \
    --query "items[?path=='/api'].id" --output text)

if [ -z "$API_RESOURCE_ID" ]; then
    API_RESOURCE_ID=$(aws apigateway create-resource \
        --rest-api-id "$API_ID" \
        --parent-id "$ROOT_ID" \
        --path-part "api" \
        --region "$REGION" \
        --query 'id' --output text)
    echo "  Created resource: /api"
else
    echo "  Resource /api already exists"
fi

# Create /api/{proxy+} resource (proxy under /api only)
RESOURCES_JSON=$(aws apigateway get-resources --rest-api-id "$API_ID" --region "$REGION")
PROXY_RESOURCE_ID=$(echo "$RESOURCES_JSON" | python3 -c "
import json, sys
data = json.load(sys.stdin)
api_id = \"$API_RESOURCE_ID\"
for r in data.get('items', []):
    if r.get('pathPart') == '{proxy+}' and r.get('parentId') == api_id:
        print(r['id'])
        break
" 2>/dev/null || echo "")

if [ -z "$PROXY_RESOURCE_ID" ]; then
    PROXY_RESOURCE_ID=$(aws apigateway create-resource \
        --rest-api-id "$API_ID" \
        --parent-id "$API_RESOURCE_ID" \
        --path-part "{proxy+}" \
        --region "$REGION" \
        --query 'id' --output text)
    echo "  Created resource: /api/{proxy+}"
else
    echo "  Resource /api/{proxy+} already exists"
fi

LAMBDA_ARN="arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${LAMBDA_FUNCTION_NAME}"

# GET method on {proxy+}
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$PROXY_RESOURCE_ID" \
    --http-method GET \
    --region "$REGION" 2>/dev/null; then
    echo "  GET /api/{proxy+} already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method GET \
        --authorization-type NONE \
        --region "$REGION" > /dev/null
    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method GET \
        --type AWS_PROXY \
        --integration-http-method POST \
        --uri "arn:aws:apigateway:${REGION}:lambda:path/2015-03-31/functions/${LAMBDA_ARN}/invocations" \
        --region "$REGION" > /dev/null
    echo "  Created GET /api/{proxy+}"
fi

# OPTIONS method (CORS)
if aws apigateway get-method \
    --rest-api-id "$API_ID" \
    --resource-id "$PROXY_RESOURCE_ID" \
    --http-method OPTIONS \
    --region "$REGION" 2>/dev/null; then
    echo "  OPTIONS /api/{proxy+} already exists"
else
    aws apigateway put-method \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method OPTIONS \
        --authorization-type NONE \
        --region "$REGION" > /dev/null
    aws apigateway put-method-response \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":false,"method.response.header.Access-Control-Allow-Methods":false,"method.response.header.Access-Control-Allow-Origin":false}' \
        --region "$REGION" > /dev/null
    aws apigateway put-integration \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method OPTIONS \
        --type MOCK \
        --request-templates '{"application/json":"{\"statusCode\": 200}"}' \
        --region "$REGION" > /dev/null
    aws apigateway put-integration-response \
        --rest-api-id "$API_ID" \
        --resource-id "$PROXY_RESOURCE_ID" \
        --http-method OPTIONS \
        --status-code 200 \
        --response-parameters '{"method.response.header.Access-Control-Allow-Headers":"'"'"'Content-Type,X-Amz-Date,Authorization,X-Api-Key,X-Amz-Security-Token'"'"'","method.response.header.Access-Control-Allow-Methods":"'"'"'GET,OPTIONS'"'"'","method.response.header.Access-Control-Allow-Origin":"'"'"'*'"'"'"}' \
        --region "$REGION" > /dev/null
    echo "  Created OPTIONS /api/{proxy+} (CORS)"
fi

# Step 5: Allow API Gateway to invoke Dashboard Lambda
echo ""
echo "Step 5: Granting API Gateway permission to invoke Lambda..."

STATEMENT_ID="apigateway-dashboard-${API_ID}"
if aws lambda get-policy --function-name "$LAMBDA_FUNCTION_NAME" --region "$REGION" 2>/dev/null | grep -q "$STATEMENT_ID"; then
    echo "  Permission already granted"
else
    aws lambda add-permission \
        --function-name "$LAMBDA_FUNCTION_NAME" \
        --statement-id "$STATEMENT_ID" \
        --action lambda:InvokeFunction \
        --principal apigateway.amazonaws.com \
        --source-arn "arn:aws:execute-api:${REGION}:${ACCOUNT_ID}:${API_ID}/*/*" \
        --region "$REGION" > /dev/null
    echo "  Granted permission"
fi

# Step 6: Deploy API
echo ""
echo "Step 6: Deploying API to prod..."

aws apigateway create-deployment \
    --rest-api-id "$API_ID" \
    --stage-name prod \
    --description "Dashboard API deployment" \
    --region "$REGION" > /dev/null

echo "  Deployed."
echo ""
echo "Dashboard API setup complete."
echo "  Base URL: https://${API_ID}.execute-api.${REGION}.amazonaws.com/prod"
echo "  GET  /api/letters          - list letters (paginated)"
echo "  GET  /api/letters/{id}     - letter detail"
echo "  GET  /api/analytics/summary - counts"
echo ""
echo "Ensure the gold table has posted_date_index GSI (see DYNAMODB_GSI_SETUP.md)."
