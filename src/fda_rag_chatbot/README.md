# FDA Warning Letters RAG Chatbot Lambda

API Lambda function for RAG-based chatbot queries on FDA warning letters.

## Overview

**Purpose**: Provide intelligent Q&A interface for FDA warning letters using RAG

**Architecture**: API Gateway → Lambda → S3 Vectors + Bedrock Claude

**Two modes**:
1. **Single-letter Q&A** - Deep dive into specific warning letter violations
2. **All-letters Q&A** - Cross-letter analysis and pattern identification

## API Endpoints

### GET /letters

List available warning letters with embeddings stored.

**Response**:
```json
{
  "letters": [
    {
      "warning_letter_url_id": "tower-laboratories-12232025",
      "company_name": "Tower Laboratories, Ltd.",
      "letter_date": "2025-12-23",
      "posted_date": "2026-01-15",
      "subject": "Warning Letter Subject"
    }
  ],
  "count": 42,
  "timestamp": "2026-01-30T12:00:00Z"
}
```

### POST /chat

Submit question and get RAG-based answer.

**Request Body**:
```json
{
  "question": "What violations were found related to cleaning validation?",
  "mode": "single_letter",
  "warning_letter_url_id": "tower-laboratories-12232025",
  "conversation_history": []
}
```

**Parameters**:
- `question` (string, required) - User question
- `mode` (string, required) - `"single_letter"` or `"all_letters"`
- `warning_letter_url_id` (string) - Required for single_letter mode
- `conversation_history` (array) - Optional previous conversation turns

**Response**:
```json
{
  "answer": "The warning letter identified three violations related to cleaning validation:\n\n1. **Violation 1: Inadequate cleaning validation** (21 CFR 211.67)\nThe firm failed to establish adequate cleaning procedures...",
  "sources": [
    {
      "id": "tower-laboratories-12232025_violation_1",
      "score": 0.92,
      "company_name": "Tower Laboratories, Ltd.",
      "letter_date": "2025-12-23",
      "violation_number": "1",
      "section_title": "Inadequate cleaning validation"
    }
  ],
  "mode": "single_letter",
  "chunks_retrieved": 5,
  "timestamp": "2026-01-30T12:00:00Z"
}
```

## Processing Flow

### Single-Letter Mode

```
Question → Embedding → S3 Vectors Query (chunks, filtered by letter_id) → Retrieve top 5 violations → RAG Prompt → Claude → Answer + Citations
```

### All-Letters Mode

```
Question → Embedding → S3 Vectors Query (summaries, no filter) → Retrieve top 5 summaries → RAG Prompt → Claude → Pattern Analysis
```

## Environment Variables

Required in `.env`:

```bash
# DynamoDB
DYNAMO_DB_TRACKING_TABLE=regintel_warning_letters_tracking

# S3 Vectors
S3_VECTORS_BUCKET=regintel-vectors

# AWS
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
```

## Local Testing

### Setup

```bash
cd src/fda_rag_chatbot

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp ../../.env .env
```

### Run Tests

```bash
python run_local.py
```

### Test with cURL

```bash
# List letters
curl -X GET http://localhost:9000/2015-03-31/functions/function/invocations \
  -d '{"httpMethod":"GET","path":"/letters"}'

# Ask question
curl -X POST http://localhost:9000/2015-03-31/functions/function/invocations \
  -d '{
    "httpMethod":"POST",
    "path":"/chat",
    "body":"{\"question\":\"What were the main violations?\",\"mode\":\"single_letter\",\"warning_letter_url_id\":\"tower-laboratories-12232025\"}"
  }'
```

## Dependencies

- `boto3` - AWS SDK (DynamoDB, Bedrock, S3 Vectors)
- `python-dotenv` - Environment variables
- `pyyaml` - Prompt template loading

## File Structure

```
src/fda_rag_chatbot/
├── lambda_function.py      # API handler (routes /chat and /letters)
├── retriever.py            # S3 Vectors query and context formatting
├── generator.py            # Bedrock Claude response generation
├── embeddings.py           # Bedrock Titan embedding generation
├── s3_vectors_client.py    # S3 Vectors API wrapper
├── prompts/
│   ├── single_letter_qa.yaml   # Single-letter RAG prompt
│   └── all_letters_qa.yaml     # All-letters RAG prompt
├── requirements.txt
├── run_local.py
└── README.md
```

## Deployment

Deployed via GitHub Actions: `.github/workflows/deploy-rag-chatbot.yml`

**Trigger**: Push to `main` branch with changes to `src/fda_rag_chatbot/**`

**Lambda Configuration**:
- Runtime: Python 3.11
- Memory: 512 MB
- Timeout: 60 seconds
- Layers: None required

## IAM Permissions

Lambda execution role requires:

```json
{
  "Action": [
    "dynamodb:Query",
    "s3-vectors:QueryVectors",
    "bedrock:InvokeModel"
  ],
  "Resource": [
    "arn:aws:dynamodb:us-east-1:*:table/regintel_warning_letters_tracking/index/status-index",
    "arn:aws:s3-vectors:us-east-1:*:vector-bucket/regintel-vectors/index/*",
    "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0",
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-5-sonnet-20241022"
  ]
}
```

## API Gateway Integration

### REST API Configuration

```bash
# Create REST API
aws apigateway create-rest-api \
  --name "FDA Warning Letters RAG API" \
  --description "Chatbot API for FDA warning letters" \
  --region us-east-1

# Create resources and methods
# GET /letters
# POST /chat

# Enable CORS
# Deploy to stage: prod
```

### CORS Headers

```json
{
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "Content-Type,Authorization",
  "Access-Control-Allow-Methods": "GET,POST,OPTIONS"
}
```

## Prompt Engineering

### Single-Letter Prompt

**Focus**: Detailed, specific answers with citations

**Strategy**:
- Extract violation-specific context
- Include CFR citations in context
- Prompt for specific quotes and violation numbers
- Emphasize accuracy over completeness

### All-Letters Prompt

**Focus**: Pattern identification and comparative analysis

**Strategy**:
- Extract summary-level context from multiple letters
- Prompt for quantitative analysis (e.g., "3 out of 5 letters...")
- Request company/date citations
- Emphasize trends and insights

## Performance

**Average latency**:
- Embedding generation: ~200ms
- Vector search: ~100ms
- Claude response: ~2-4s
- **Total**: ~2.5-4.5s per query

**Cost per 1000 queries**:
- Titan embeddings: $0.10
- S3 Vectors queries: $0.001
- Claude 3.5 Sonnet: $3.00
- **Total**: ~$3.10 per 1000 queries

## Troubleshooting

### No results returned

**Symptom**: `chunks_retrieved: 0`

**Causes**:
1. No embeddings stored for letter
2. Metadata filter too restrictive
3. Query embedding failed

**Solution**: Check DynamoDB status, verify S3 Vectors index

### Bedrock throttling

**Symptom**: `ThrottlingException: Rate exceeded`

**Cause**: Too many concurrent requests

**Solution**: Implement retry with exponential backoff

### Low relevance scores

**Symptom**: Retrieved chunks have scores < 0.5

**Cause**: Query too generic or no matching content

**Solution**: Refine question, try different mode

## Next Steps

After chatbot Lambda is deployed:

1. ✅ RAG chatbot Lambda created
2. ➡️ Deploy API Gateway
3. ➡️ Build Vue.js frontend
4. ➡️ Deploy to CloudFront
5. ➡️ Integration testing
