"""
Diagnose why analytics KPIs (recent_30d, top_violations, repeat_offenders) might be zero.
Scans the gold table and prints raw types/values for the fields used by the analytics summary.

Run from repo root with .venv:
  .venv/bin/python src/fda_dashboard_api/diagnose_analytics_fields.py

Set DYNAMO_DB_GOLD_TABLE in .env or env. Uses same _parse_posted_date logic as the Lambda.
"""
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(__file__))
try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

_ENV_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '.env')
if load_dotenv and os.path.isfile(_ENV_PATH):
    load_dotenv(dotenv_path=_ENV_PATH)

import boto3
from lambda_function import _parse_posted_date
from datetime import datetime, timedelta, timezone

def main():
    table_name = os.getenv('DYNAMO_DB_GOLD_TABLE', 'regintel_warning_letters_gold')
    region = os.getenv('AWS_REGION', 'us-east-1')
    dynamodb = boto3.resource('dynamodb', region_name=region)
    table = dynamodb.Table(table_name)

    max_items = 15
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date()

    print(f"Table: {table_name}")
    print(f"Cutoff for 'last 30 days': {cutoff}")
    print("=" * 70)

    count = 0
    scan_kwargs = {}
    recent_30d_candidates = 0
    repeat_candidates = 0
    kvs_candidates = 0

    while count < max_items:
        response = table.scan(**scan_kwargs)
        items = response.get('Items', [])
        if not items:
            break
        for item in items:
            if count >= max_items:
                break
            count += 1
            pid = item.get('warning_letter_url_id', '?')[:50]
            company = (item.get('company_name') or '')[:40]

            # posted_date
            raw_date = item.get('posted_date')
            parsed = _parse_posted_date(raw_date)
            in_window = parsed is not None and parsed >= cutoff
            if in_window:
                recent_30d_candidates += 1
            print(f"\n--- Item {count}: {pid} | {company} ---")
            print(f"  posted_date:          type={type(raw_date).__name__!r} value={raw_date!r}")
            print(f"  _parse_posted_date(): {parsed!r}  (in last 30d: {in_window})")

            # repeat fields
            raw_repeat = item.get('is_repeat_violation')
            prior = item.get('prior_warning_letters_count')
            if isinstance(prior, Decimal):
                prior = int(prior) if prior % 1 == 0 else float(prior)
            is_repeat = raw_repeat is True or (isinstance(raw_repeat, str) and raw_repeat.strip().lower() == 'true')
            prior_ok = isinstance(prior, (int, float)) and prior > 0
            if is_repeat or prior_ok:
                repeat_candidates += 1
            print(f"  is_repeat_violation:   type={type(raw_repeat).__name__!r} value={raw_repeat!r}")
            print(f"  prior_warning_letters_count: type={type(item.get('prior_warning_letters_count')).__name__!r} value={item.get('prior_warning_letters_count')!r}")

            # key_violations_summary
            kvs = item.get('key_violations_summary')
            snippet = None
            if isinstance(kvs, list) and kvs:
                snippet = (kvs[0] or '').strip()[:80]
            elif isinstance(kvs, str) and kvs.strip():
                first = kvs.split('|')[0].strip() if '|' in kvs else kvs.strip()
                snippet = first[:80] if first else None
            if snippet:
                kvs_candidates += 1
            print(f"  key_violations_summary: type={type(kvs).__name__!r} len={len(kvs) if kvs is not None else 0}")
            if kvs is not None:
                if isinstance(kvs, list):
                    print(f"    first element: {repr((kvs[0] if kvs else '')[:100])}")
                else:
                    print(f"    value (first 120 chars): {repr(str(kvs)[:120])}")

        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key

    print("\n" + "=" * 70)
    print(f"Sampled {count} items.")
    print(f"  Items with posted_date in last 30 days: {recent_30d_candidates}")
    print(f"  Items that would count as repeat_offenders: {repeat_candidates}")
    print(f"  Items with non-empty key_violations_summary: {kvs_candidates}")
    print("\nIf these are 0, the gold table may be missing these attributes or they have")
    print("different names/formats. Check the raw 'type' and 'value' lines above.")


if __name__ == '__main__':
    main()
