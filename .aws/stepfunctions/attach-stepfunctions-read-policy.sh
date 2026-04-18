#!/bin/bash
# Attach Step Functions read policy so the deployer user can list executions and get
# execution history (e.g. for scripts/check_stepfunction_fetch.py).
# Run from repo root: ./.aws/stepfunctions/attach-stepfunctions-read-policy.sh
# Requires AWS credentials with iam:CreatePolicy, iam:AttachUserPolicy (or existing policy).

set -e

AWS_REGION="${AWS_REGION:-us-east-1}"
ACCOUNT_ID="${ACCOUNT_ID:-<YOUR_ACCOUNT_ID>}"
USER_NAME="${USER_NAME:-github-actions-deployer}"
POLICY_NAME="RegIntelStepFunctionsRead"
POLICY_ARN="arn:aws:iam::${ACCOUNT_ID}:policy/${POLICY_NAME}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
POLICY_FILE="$SCRIPT_DIR/stepfunctions-read-policy.json"

cd "$REPO_ROOT"
if [ ! -f "$POLICY_FILE" ]; then
  echo "❌ Policy file not found: $POLICY_FILE"
  exit 1
fi

echo "🔧 Step Functions read policy (ListExecutions, GetExecutionHistory, etc.)"
echo "   Policy file: $POLICY_FILE"
echo "   User: $USER_NAME"
echo ""

# Create or update managed policy
if aws iam get-policy --policy-arn "$POLICY_ARN" &>/dev/null; then
  echo "📝 Updating existing policy ${POLICY_NAME}..."
  aws iam create-policy-version \
    --policy-arn "$POLICY_ARN" \
    --policy-document "file://$POLICY_FILE" \
    --set-as-default
  echo "✅ Policy version updated"
else
  echo "📝 Creating managed policy ${POLICY_NAME}..."
  aws iam create-policy \
    --policy-name "$POLICY_NAME" \
    --policy-document "file://$POLICY_FILE" \
    --description "Step Functions read for Regintel Daily Ingest (list executions, get history)"
  echo "✅ Policy created"
fi
echo ""

# Attach to IAM user
echo "🔗 Attaching policy to IAM user: $USER_NAME"
if aws iam list-attached-user-policies --user-name "$USER_NAME" --query "AttachedPolicies[?PolicyArn=='$POLICY_ARN']" --output text 2>/dev/null | grep -q .; then
  echo "   (already attached)"
else
  aws iam attach-user-policy \
    --user-name "$USER_NAME" \
    --policy-arn "$POLICY_ARN"
  echo "✅ Attached to user $USER_NAME"
fi
echo ""
echo "✅ Done. You can run: .venv/bin/python scripts/check_stepfunction_fetch.py"
