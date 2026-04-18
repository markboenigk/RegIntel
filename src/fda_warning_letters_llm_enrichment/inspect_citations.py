"""
Inspect citations parquet from S3 and report which warning letters had multiple citations.
"""
import os
import json
import boto3
import pandas as pd
import pyarrow.parquet as pq
import io
from dotenv import load_dotenv

load_dotenv()
bucket = os.getenv("S3_BUCKET_NAME")
prefix = "bronze/warning-letters/citations"

def count_citations_in_cell(val):
    """Count items in a citation field (pipe-separated string or JSON list)."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0
    s = str(val).strip()
    if not s:
        return 0
    # Try JSON first (fdc_act_citations)
    try:
        parsed = json.loads(s)
        return len(parsed) if isinstance(parsed, list) else 1
    except (json.JSONDecodeError, TypeError):
        pass  # Intentional: fall through to pipe-separated parsing below
    # Pipe-separated
    parts = [p.strip() for p in s.split("|") if p.strip()]
    return len(parts)

def main():
    if not bucket:
        print("S3_BUCKET_NAME not set. Set it in .env or environment.")
        return
    s3 = boto3.client("s3")
    paginator = s3.get_paginator("list_objects_v2")
    keys = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            k = obj["Key"]
            if k.endswith(".parquet"):
                keys.append((obj["LastModified"], k))
    if not keys:
        print(f"No parquet files under s3://{bucket}/{prefix}")
        return
    keys.sort(key=lambda x: x[0], reverse=True)
    latest_key = keys[0][1]
    print(f"Using latest: s3://{bucket}/{latest_key}\n")
    resp = s3.get_object(Bucket=bucket, Key=latest_key)
    df = pq.ParquetFile(io.BytesIO(resp["Body"].read())).read().to_pandas()
    print(f"Total rows: {len(df)}\n")

    # Citation columns (match lambda output)
    cfr_col = "cfr_citations" if "cfr_citations" in df.columns else None
    fdc_col = "fdc_act_citations" if "fdc_act_citations" in df.columns else None
    usc_col = "usc_citations" if "usc_citations" in df.columns else None
    other_col = "other_regulatory_references" if "other_regulatory_references" in df.columns else None
    id_col = "warning_letter_url_id"

    results = []
    for _, row in df.iterrows():
        wl_id = row.get(id_col, "?")
        n_cfr = count_citations_in_cell(row.get(cfr_col)) if cfr_col else 0
        n_fdc = count_citations_in_cell(row.get(fdc_col)) if fdc_col else 0
        n_usc = count_citations_in_cell(row.get(usc_col)) if usc_col else 0
        n_other = count_citations_in_cell(row.get(other_col)) if other_col else 0
        total = n_cfr + n_fdc + n_usc + n_other
        results.append({
            "warning_letter_url_id": wl_id,
            "cfr_count": n_cfr,
            "fdc_act_count": n_fdc,
            "usc_count": n_usc,
            "other_count": n_other,
            "total_citations": total,
            "has_multiple": total > 1,
        })

    out = pd.DataFrame(results)
    multi = out[out["has_multiple"]]
    print("=== Warning letters with multiple citations ===")
    if len(multi) == 0:
        print("None (all had 0 or 1 citation total).")
    else:
        print(multi.to_string(index=False))
    print("\n=== Per-letter citation counts (all) ===")
    print(out.to_string(index=False))
    print(f"\nLetters with multiple citations: {len(multi)} / {len(out)}")

if __name__ == "__main__":
    main()
