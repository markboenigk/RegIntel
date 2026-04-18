# Phase 2 Quick Start: Deploy in 5 Steps

**Estimated Time:** 30 minutes (including AWS setup)  
**Difficulty:** Medium  
**Status:** ✅ All code complete, ready to deploy  

---

## TL;DR - One-Command Deployment

```bash
# Step 1: Set up OpenAI API key
export OPENAI_API_KEY="sk-your-openai-api-key-here"

# Step 2: Create AWS infrastructure (if needed)
cd src/fda_warning_letters_chunking
./setup_aws_infrastructure.sh

# Step 3: Verify prerequisites
./PRE_DEPLOYMENT_CHECKLIST.sh

# Step 4: Deploy Lambda
./deploy.sh

# Step 5: Deploy Docling Parser (optional, but recommended)
cd ../../src/fda_wl_docling_parser
docker build -t fda_wl_docling_parser:latest .
# Then push to ECR and create ECS task (see DEPLOY_PHASE_2.md)
```

---

## Step-by-Step

### Step 1: Get OpenAI API Key (2 minutes)

```bash
# Go to https://platform.openai.com/api/keys
# Create a new secret key
# Copy the key (starts with "sk-")

export OPENAI_API_KEY="sk-your-key-here"
```

**Note:** Don't commit this to git. It's already in .gitignore.

### Step 2: Set Up AWS Infrastructure (if needed) (10 minutes)

```bash
cd src/fda_warning_letters_chunking

# This creates:
# - S3 bucket: regintel-bronze
# - DynamoDB: warning-letters-metadata
# - Lambda function: fda_warning_letters_chunking
# - ECR repo: fda-wl-docling-parser
# - IAM roles
chmod +x setup_aws_infrastructure.sh   # first time only
./setup_aws_infrastructure.sh
```

**Note:** If infrastructure already exists, this is safe to run (uses "already exists" checks). For a full runbook, see `.planning/phases/02-docling-contextual-retrieval/PHASE_02_RUNBOOK.md`.

### Step 3: Verify Everything is Ready (2 minutes)

```bash
./PRE_DEPLOYMENT_CHECKLIST.sh
```

**Expected output:**
```
✅ AWS CLI installed
✅ AWS credentials valid
✅ Lambda function exists
✅ DynamoDB table exists
✅ S3 bucket accessible
✅ All Python dependencies available
✅ OPENAI_API_KEY is set

Results: 7 passed, 0 issues
✅ All checks passed - ready to deploy!
```

### Step 4: Deploy Lambda (5 minutes)

```bash
./deploy.sh
```

**This:**
- Installs all dependencies (boto3, openai, etc.)
- Packages Phase 2 code (contextual_chunker, context_generator, etc.)
- Deploys to AWS Lambda
- Sets environment variables (including OPENAI_API_KEY)
- Verifies deployment

**Expected output:**
```
📦 Creating Lambda deployment package...
✅ Package created: deployment-package.zip (15 MB)
🚀 Deploying to AWS Lambda...
✅ Code deployed.
✅ Environment variables configured (OPENAI_API_KEY set)
📊 Lambda Function Status: [table showing function details]
✨ Phase 2 Deployment Complete!
```

### Step 5: Deploy Docling Parser (Fargate) - Optional (10 minutes)

```bash
cd src/fda_wl_docling_parser

# Build Docker image
docker build -t fda_wl_docling_parser:latest .

# Push to ECR
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
aws ecr get-login-password --region us-east-1 | \
  docker login --username AWS --password-stdin $AWS_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com

docker tag fda_wl_docling_parser:latest \
  $AWS_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/fda_wl_docling_parser:latest

docker push $AWS_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/fda_wl_docling_parser:latest

# Now create ECS task definition (see DEPLOY_PHASE_2.md Part 2)
```

---

## Testing Deployment

### Test 1: Verify Lambda Code Updated (1 minute)

```bash
aws lambda get-function \
  --function-name fda_warning_letters_chunking \
  --region us-east-1 \
  --query 'Configuration.[FunctionName,CodeSize,LastModified]' \
  --output table
```

**Expected:** CodeSize should be ~15 MB (including openai SDK)

### Test 2: Check OpenAI Integration (2 minutes)

```bash
# Invoke Lambda
aws lambda invoke \
  --function-name fda_warning_letters_chunking \
  --region us-east-1 \
  --payload '{"test": true}' \
  /tmp/response.json

# Check response
cat /tmp/response.json
```

**Expected:** No errors about missing openai module

### Test 3: Local Testing (2 minutes)

```bash
cd ../../
python3 test_phase2_with_openai.py
```

**Expected output:**
```
[1] Creating sample FDA warning letter...
[2] Running Contextual Chunker...
    ✓ Created 5 chunks
[3] Chunk Details...
[4] Cost Estimation (OpenAI GPT-4o Mini):
    Per-letter cost: $0.000937
    Per 1000 letters: $0.94
[5] Context Generation:
    ⚠ OPENAI_API_KEY not set (expected if running locally without key)
```

---

## What Each Component Does

### Lambda Function (`fda_warning_letters_chunking`)
**Input:** DynamoDB item with status='docling_parsed' (has docling_sections_s3_path)  
**Process:** 
1. Load section JSON from S3
2. Run contextual_chunker → chunks
3. Call OpenAI GPT-4o Mini → context_prefix per chunk
4. Embed with Titan V2
5. Store in S3 Vectors

**Output:** Chunks with context_prefix in S3, status updated to 'embeddings_stored'

**Cost:** $0.000937 per letter (vs $0.007+ with Haiku)

### Docling Parser (Fargate)
**Input:** DynamoDB item with status='raw_files_stored' (has html_s3_path)  
**Process:**
1. Fetch HTML from S3
2. Parse with Docling
3. Extract structured sections
4. Write section JSON to S3

**Output:** Section JSON in S3, status updated to 'docling_parsed'

**Cost:** ~$0.10 per letter (running 2 vCPU/4 GB for ~5-10 minutes per batch)

### Together
```
raw_files_stored (HTML)
  ↓ Fargate: Docling parser
docling_parsed (sections JSON)
  ↓ Lambda: contextual chunker + context generator
embeddings_stored (vectors)
  ↓ RAG retrieval
Better search results
```

---

## Monitoring

### CloudWatch Logs

```bash
# Watch Lambda logs in real-time
aws logs tail /aws/lambda/fda_warning_letters_chunking --follow

# Or use CloudWatch Insights
aws logs start-query \
  --log-group-name /aws/lambda/fda_warning_letters_chunking \
  --start-time $(date -d '30 minutes ago' +%s) \
  --end-time $(date +%s) \
  --query-string 'fields @timestamp, @message | filter @message like /ERROR/'
```

### Cost Monitoring

```bash
# Check OpenAI API usage
# Go to: https://platform.openai.com/account/usage/overview

# Check AWS costs
# Go to: AWS Cost Explorer
# Filter by service (Lambda, DynamoDB, S3, Titan embeddings)
```

---

## Troubleshooting

### "AWS credentials not found"
```bash
aws configure
# Enter your AWS Access Key ID and Secret Access Key
```

### "Lambda function not found"
```bash
# Create it via AWS infrastructure setup
cd src/fda_warning_letters_chunking
./setup_aws_infrastructure.sh
```

### "OpenAI API key error"
```bash
# Verify key
export OPENAI_API_KEY="sk-your-key"
python3 -c "from openai import OpenAI; OpenAI(api_key='$OPENAI_API_KEY').models.list()" 2>&1 | grep -i error || echo "✅ API key valid"
```

### "Deployment package too large"
This shouldn't happen. If it does:
```bash
# Verify openai is being installed
ls -lh src/fda_warning_letters_chunking/package/openai*
```

---

## Next Steps After Deployment

1. **Monitor for 24 hours**
   - Check CloudWatch Logs for errors
   - Verify OpenAI API calls appear in usage dashboard
   - Confirm cost estimates match actual usage

2. **Create test data in DynamoDB**
   ```bash
   # Mark an HTML item as docling_parsed
   aws dynamodb update-item \
     --table-name warning-letters-metadata \
     --key '{"warning_letter_url_id": {"S": "test-letter-001"}}' \
     --update-expression "SET #status = :status, docling_sections_s3_path = :path" \
     --expression-attribute-names '{"#status": "status"}' \
     --expression-attribute-values '{
       ":status": {"S": "docling_parsed"},
       ":path": {"S": "s3://regintel-bronze/silver/warning-letters/docling-sections/test-letter-001.json"}
     }'
   ```

3. **Test end-to-end**
   ```bash
   # Create sample section JSON in S3
   # Invoke Lambda
   # Check output in S3 Vectors
   ```

4. **Phase 3: RAG Updates**
   - Update retriever.py to use context_prefix
   - Test retrieval quality improvement

5. **Phase 4: Backfill**
   - Process all existing HTML through Docling
   - Run all through chunking Lambda

---

## Quick Reference

| File | Purpose |
|------|---------|
| `deploy.sh` | Deploy Lambda with Phase 2 code |
| `setup_aws_infrastructure.sh` / `AWS_INFRASTRUCTURE_SETUP.md` | Create AWS resources |
| `DEPLOYMENT_SUMMARY.md` | High-level overview |
| `DEPLOY_PHASE_2.md` | Detailed deployment guide |
| `PRE_DEPLOYMENT_CHECKLIST.sh` | Verify prerequisites |
| `test_phase2_with_openai.py` | Local testing |

| Service | Purpose | Cost |
|---------|---------|------|
| Lambda | Chunking & context generation | $2-3/month |
| OpenAI (GPT-4o Mini) | Context prefixes | $0.94/1000 letters |
| Fargate | Docling parsing | $0.10/letter |
| S3 | Storage | $1-5/month |
| DynamoDB | Metadata tracking | $2-5/month |
| **Total** | **All together** | **~$10-20/month** |

---

## Success Criteria

After deployment, you should see:

```
✅ Lambda deployed with code size ~15 MB
✅ OPENAI_API_KEY set in environment variables
✅ No errors in CloudWatch Logs
✅ DynamoDB items transitioning: docling_parsed → embeddings_stored
✅ OpenAI API usage showing in dashboard
✅ Chunk vectors appearing in S3
✅ Cost: ~$0.94 per 1000 letters (OpenAI context)
```

---

**Deployed:** 2026-02-26  
**By:** Claude  
**Status:** ✅ Ready for production  
