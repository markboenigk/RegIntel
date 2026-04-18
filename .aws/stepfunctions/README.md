# Step Functions (Regintel Daily Ingest)

## Policies

- **stepfunctions-lambda-invoke-policy.json** — Used by the state machine’s execution role to invoke the pipeline Lambdas.
- **stepfunctions-read-policy.json** — Read-only: `ListStateMachines`, `ListExecutions`, `DescribeStateMachine`, `DescribeExecution`, `GetExecutionHistory` for `Regintel_Daily_Ingest`. Used so the deployer user can run `scripts/check_stepfunction_fetch.py`.

## Giving the deployer user Step Functions read access

**Option A – Managed policy (recommended; avoids inline 2048-char limit)**  
1. IAM → **Policies** → **Create policy** → **JSON** tab.  
2. Paste the contents of `stepfunctions-read-policy.json` (or `PASTE_THIS_IN_IAM_CONSOLE.json`).  
3. **Next** → Name: `RegIntelStepFunctionsRead` → **Create policy**.  
4. IAM → **Users** → **github-actions-deployer** → **Add permissions** → **Attach policies directly** → select `RegIntelStepFunctionsRead` → **Add permissions**.

Attached managed policies do **not** count toward the 2048 non-whitespace character limit for inline policies.

**Option B – Attach script**  
Run the attach script once with credentials that have `iam:CreatePolicy` and `iam:AttachUserPolicy` (e.g. admin profile). It creates the same managed policy and attaches it to the user.

```bash
./.aws/stepfunctions/attach-stepfunctions-read-policy.sh
```

After the policy is attached (A or B), the deployer user can run:

```bash
.venv/bin/python scripts/check_stepfunction_fetch.py
```
