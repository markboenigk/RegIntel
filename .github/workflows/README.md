# CI/CD Pipeline Setup Guide

## FDA Fetch WL Website Data Lambda Pipeline

This guide explains how to set up the CI/CD pipeline for the `regintel_fetch_wl_website_data` Lambda function.

### Prerequisites

1. AWS Account with appropriate permissions
2. GitHub repository with Actions enabled
3. AWS Access Keys (same as what you use with `aws configure`)

### Setup Instructions

#### 1. Get Your AWS Access Keys

If you already have AWS CLI configured locally (`aws configure`), you can get your access keys from:
- `~/.aws/credentials` file, or
- AWS Console → IAM → Users → Your User → Security Credentials

If you need to create new access keys:
1. Go to AWS Console → IAM → Users
2. Select your user (or create a new one for CI/CD)
3. Go to **Security credentials** tab
4. Click **Create access key**
5. Choose **Command Line Interface (CLI)** or **Application running outside AWS**
6. Save both the **Access key ID** and **Secret access key**

**Required IAM Permissions:**
Your AWS user/role needs these permissions:
- `lambda:UpdateFunctionCode`
- `lambda:GetFunction`
- `lambda:GetFunctionConfiguration`

You can attach the AWS managed policy `AWSLambda_FullAccess` or create a custom policy with just the above permissions.

#### 2. Add GitHub Secrets

1. Go to your GitHub repository
2. Navigate to **Settings** → **Secrets and variables** → **Actions**
3. Click **New repository secret**
4. Add these two secrets:
   - **Name**: `AWS_ACCESS_KEY_ID`
     - **Value**: Your AWS Access Key ID (starts with `AKIA...`)
   - **Name**: `AWS_SECRET_ACCESS_KEY`
     - **Value**: Your AWS Secret Access Key

That's it! The workflow will now use these credentials to deploy your Lambda function.

### Alternative: Using OIDC (More Secure, Optional)

If you want to use IAM roles instead of access keys (more secure, but requires additional setup):

1. Create an IAM role for GitHub Actions (see OIDC setup below)
2. Add GitHub secret:
   - **Name**: `AWS_ROLE_TO_ASSUME`
   - **Value**: The IAM role ARN (e.g., `arn:aws:iam::<YOUR_AWS_ACCOUNT_ID>:role/GitHubActions-LambdaDeploy`)
3. Update the workflow file to use `role-to-assume` instead of access keys

**OIDC Setup (Optional):**

```bash
# Create trust policy for GitHub OIDC
cat > trust-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::<YOUR_AWS_ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:YOUR_GITHUB_ORG/RegIntel_Private:*"
        }
      }
    }
  ]
}
EOF

# Create the IAM role
aws iam create-role \
  --role-name GitHubActions-LambdaDeploy \
  --assume-role-policy-document file://trust-policy.json

# Attach Lambda permissions
aws iam attach-role-policy \
  --role-name GitHubActions-LambdaDeploy \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

### Workflow Behavior

- **On Push to main/master**: Builds and deploys the Lambda function
- **On Pull Request**: Only builds the package (no deployment)
- **Manual Trigger**: Can be triggered manually via GitHub Actions UI

### Lambda Function Details

- **Function Name**: `regintel_fetch_wl_website_data`
- **Region**: `us-east-1`
- **ARN**: `arn:aws:lambda:us-east-1:<YOUR_AWS_ACCOUNT_ID>:function:regintel_fetch_wl_website_data`
- **Source Directory**: `src/fda_fetch_wl_website_data/`

### Troubleshooting

1. **Permission Errors**: Ensure the IAM role has `lambda:UpdateFunctionCode` permission
2. **Package Size**: Lambda has a 50MB limit for zip files (250MB unzipped). If exceeded, consider using container images
3. **Build Failures**: Check that all dependencies in `requirements.txt` are valid
