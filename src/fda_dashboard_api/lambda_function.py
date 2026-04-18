"""
RegIntel Dashboard API Lambda

Reads from DynamoDB gold table (regintel_warning_letters_gold) and exposes:
- GET /api/letters — list letters (paginated, filter by company_name, issuing_office, date range, subject)
- GET /api/letters/{id} — full detail for one letter
- GET /api/analytics/summary — counts (total_letters, recent_30d, repeat_offenders, top_violations, distinct_subjects, by_company, by_office)
- GET /api/analytics/extended — chart-friendly aggregates (series + top lists) with date range/interval
- GET /api/analytics/subjects — distinct subject values for violation-category filter

Wired to API Gateway under /api/{proxy+}. Path may include stage (e.g. /prod/api/letters).
"""
import base64
import json
import os
import boto3
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import re

# CORS headers for all responses
CORS_HEADERS = {
    'Access-Control-Allow-Origin': os.getenv('CORS_ALLOWED_ORIGIN', 'https://reg-intel.vercel.app'),
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Access-Control-Allow-Methods': 'GET,OPTIONS',
    'Content-Type': 'application/json',
}

# List-item attributes only (exclude large nested objects for list endpoint)
LETTER_LIST_ATTRS = [
    'warning_letter_url_id', 'company_name', 'posted_date', 'letter_issue_date',
    'subject', 'warning_letter_url', 'issuing_office',
    'product_ids', 'product_types', 'product_names_normalized'
]

GSI_NAME = 'posted_date_index'
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def _json_serial(obj):
    """JSON serializer for DynamoDB types and datetime."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, (datetime,)):
        return obj.isoformat()
    raise TypeError(repr(obj) + ' is not JSON serializable')


def _first_key_violation(item, max_len=160):
    """Extract first key violation snippet for list display. Returns None if not present."""
    kvs = item.get('key_violations_summary')
    if isinstance(kvs, list) and kvs:
        s = (kvs[0] or '').strip()
        return s[:max_len] + ('…' if len(s) > max_len else '') if s else None
    if isinstance(kvs, str) and kvs.strip():
        first = kvs.split('|')[0].strip() if '|' in kvs else kvs.strip()
        s = first[:max_len] + ('…' if len(first) > max_len else '') if first else None
        return s
    return None


def _normalize_path(event):
    """Return path without stage prefix (e.g. /prod) so we can route on /api/..."""
    path = event.get('path') or ''
    if path.startswith('/prod'):
        path = path[5:] or '/'
    return path


def _get_proxy(event):
    """With API Gateway {proxy+}, the path after /api/ is in pathParameters.proxy."""
    params = event.get('pathParameters') or {}
    return (params.get('proxy') or '').strip()


def _query_params(event):
    """Return parsed query string as a dict (single value per key)."""
    qs = event.get('queryStringParameters') or {}
    return {k: v for k, v in qs.items() if v is not None and str(v).strip() != ''}


def lambda_handler(event, context):
    """
    Handle API Gateway requests for Dashboard API.

    Routes:
        GET /api/letters -> list letters (paginated, filterable by company, office, date, subject)
        GET /api/letters/{id} -> one letter detail
        GET /api/analytics/summary -> analytics summary (KPIs + distinct_subjects)
        GET /api/analytics/extended -> chart-friendly analytics (series + top lists)
        GET /api/analytics/subjects -> distinct subjects for filter dropdown
    """
    http_method = event.get('httpMethod', 'GET')
    path = _normalize_path(event)
    proxy = _get_proxy(event)

    if http_method == 'OPTIONS':
        return {'statusCode': 200, 'headers': CORS_HEADERS, 'body': json.dumps({'message': 'CORS preflight successful'})}

    if http_method != 'GET':
        return {
            'statusCode': 405,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': 'Method not allowed'})
        }

    # Route: /api/letters (exact) or /api/letters/... (detail or 404)
    if not path.startswith('/api'):
        return _response(404, {'error': 'Not found'})

    table_name = os.getenv('DYNAMO_DB_GOLD_TABLE', 'regintel_warning_letters_gold')
    dynamodb = boto3.resource('dynamodb', region_name=os.getenv('AWS_REGION', 'us-east-1'))
    table = dynamodb.Table(table_name)

    try:
        if proxy == 'letters':
            return handle_list_letters(table, _query_params(event))
        if proxy.startswith('letters/'):
            letter_id = proxy[8:].strip()
            if not letter_id:
                return _response(400, {'error': 'Invalid letter id'})
            return handle_letter_detail(table, letter_id)
        if proxy == 'analytics/summary':
            return handle_analytics_summary(table)
        if proxy == 'analytics/extended':
            return handle_analytics_extended(table, _query_params(event))
        if proxy == 'analytics/subjects':
            return handle_analytics_subjects(table)
        return _response(404, {'error': 'Not found'})
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return _response(500, {'error': 'Internal server error', 'message': str(e)})


def _response(status_code, body):
    return {
        'statusCode': status_code,
        'headers': CORS_HEADERS,
        'body': json.dumps(body, default=_json_serial)
    }


def handle_list_letters(table, params):
    """
    Query gold table via posted_date_index (gsi_pk = 'ALL'), optional date range and filters.
    Pagination: page_size, next_token (base64 LastEvaluatedKey). Sort: newest first by default.
    """
    page_size = min(int(params.get('page_size', DEFAULT_PAGE_SIZE)), MAX_PAGE_SIZE)
    if page_size <= 0:
        page_size = DEFAULT_PAGE_SIZE

    key_condition = 'gsi_pk = :pk'
    expr_values = {':pk': 'ALL'}
    expr_names = {}

    date_from = (params.get('date_from') or '').strip()
    date_to = (params.get('date_to') or '').strip()
    if date_from and date_to:
        key_condition += ' AND posted_date BETWEEN :date_from AND :date_to'
        expr_values[':date_from'] = date_from
        expr_values[':date_to'] = date_to
    elif date_from:
        key_condition += ' AND posted_date >= :date_from'
        expr_values[':date_from'] = date_from
    elif date_to:
        key_condition += ' AND posted_date <= :date_to'
        expr_values[':date_to'] = date_to

    company = (params.get('company_name') or '').strip()
    office = (params.get('issuing_office') or '').strip()
    subject = (params.get('subject') or params.get('violation_category') or '').strip()
    product_type = (params.get('product_type') or '').strip().lower()
    # Generic search across company name + subject. Used by the chat UI picker.
    search = (params.get('search') or '').strip()
    # All text filters applied in Python (case-insensitive); DynamoDB contains() is case-sensitive

    kwargs = {
        'IndexName': GSI_NAME,
        'KeyConditionExpression': key_condition,
        'ExpressionAttributeValues': expr_values,
        'Limit': page_size,
        'ScanIndexForward': False,
    }
    if expr_names:
        kwargs['ExpressionAttributeNames'] = expr_names

    next_token = (params.get('next_token') or '').strip()
    exclusive_start = None
    if next_token:
        try:
            exclusive_start = json.loads(base64.urlsafe_b64decode(next_token.encode()).decode())
        except Exception:
            pass  # ignore bad token

    has_text_filters = bool(company or office or subject or product_type or search)
    if has_text_filters:
        # Over-fetch in a loop so the first page returns up to page_size filtered items (smooth UX when using dropdown/filters)
        company_lower = company.lower() if company else None
        office_lower = office.lower() if office else None
        subject_lower = subject.lower() if subject else None
        search_lower = search.lower() if search else None
        def matches(item):
            if company_lower and (item.get('company_name') or '').lower().find(company_lower) < 0:
                return False
            if office_lower and (item.get('issuing_office') or '').lower().find(office_lower) < 0:
                return False
            if subject_lower and (item.get('subject') or '').lower().find(subject_lower) < 0:
                return False
            if product_type:
                pts = [pt.strip().lower() for pt in _normalize_str_list(item.get('product_types'))]
                if product_type == 'other':
                    if pts:
                        return False
                elif product_type not in pts:
                    return False
            if search_lower:
                company_val = (item.get('company_name') or '').lower()
                subject_val = (item.get('subject') or '').lower()
                if company_val.find(search_lower) < 0 and subject_val.find(search_lower) < 0:
                    return False
            return True
        accumulated = []
        last_key = exclusive_start
        fetch_limit = min(page_size * 4, 100)  # over-fetch to fill one page of filtered results
        while len(accumulated) < page_size:
            kwargs_page = {**kwargs, 'Limit': fetch_limit}
            if last_key:
                kwargs_page['ExclusiveStartKey'] = last_key
            response = table.query(**kwargs_page)
            batch = response.get('Items', [])
            filtered_batch = [i for i in batch if matches(i)]
            accumulated.extend(filtered_batch)
            last_key = response.get('LastEvaluatedKey')
            if not last_key or len(accumulated) >= page_size:
                break
        items = accumulated[:page_size]
        next_token_out = base64.urlsafe_b64encode(json.dumps(last_key, default=_json_serial).encode()).decode() if last_key else None
    else:
        if exclusive_start:
            kwargs['ExclusiveStartKey'] = exclusive_start
        response = table.query(**kwargs)
        items = response.get('Items', [])
        last_key = response.get('LastEvaluatedKey')
        next_token_out = base64.urlsafe_b64encode(json.dumps(last_key, default=_json_serial).encode()).decode() if last_key else None

    # Return list shape: list attrs + first_key_violation for card preview
    letters = []
    for item in items:
        letter = {k: item.get(k) for k in LETTER_LIST_ATTRS if k in item}
        fkv = _first_key_violation(item)
        if fkv:
            letter['first_key_violation'] = fkv
        letters.append(letter)

    body = {
        'letters': letters,
        'count': len(letters),
        'next_token': next_token_out,
    }
    return _response(200, body)


def handle_letter_detail(table, letter_id):
    """GetItem by warning_letter_url_id. Return full item or 404."""
    response = table.get_item(Key={'warning_letter_url_id': letter_id})
    item = response.get('Item')
    if not item:
        return _response(404, {'error': 'Not found', 'warning_letter_url_id': letter_id})
    return _response(200, item)


def _parse_posted_date(posted_date):
    """Parse posted_date to date for comparison. Handles YYYY-MM-DD, ISO with time, 2-digit year, and typo 206->2026. Returns None if invalid."""
    if not posted_date:
        return None
    try:
        if hasattr(posted_date, 'isoformat'):
            return posted_date.date() if hasattr(posted_date, 'date') else posted_date
        s = str(posted_date).strip()
        # YYYY-MM-DD or YYY-MM-DD (e.g. 206-02-15 typo for 2026)
        parts = s.split('-')
        if len(parts) >= 3 and len(parts[0]) >= 2 and parts[1].isdigit() and parts[2].isdigit():
            ystr, m, d = parts[0], parts[1].zfill(2), parts[2][:2].zfill(2) if len(parts[2]) >= 2 else parts[2]
            if ystr.isdigit() and len(m) == 2 and len(d) == 2:
                yi = int(ystr)
                if yi < 100:
                    yi = 2000 + yi  # 26 -> 2026
                elif 200 <= yi <= 299:
                    yi = 1820 + yi  # 206 -> 2026
                return datetime(yi, int(m), int(d)).date()
        # Full ISO with time
        if 'T' in s:
            return datetime.fromisoformat(s.replace('Z', '+00:00')).date()
    except Exception:
        pass
    return None


def handle_analytics_summary(table):
    """
    Aggregate counts: total letters, by company_name, by issuing_office,
    recent_30d, repeat_offenders, top_violations, distinct_subjects.
    Uses one Scan and aggregates in memory (acceptable for low/medium item count).
    """
    total = 0
    recent_30d = 0
    repeat_offenders = 0
    by_company = {}
    by_office = {}
    violation_counts = {}
    distinct_subjects = set()
    distinct_product_types = set()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date()

    scan_kwargs = {}
    while True:
        response = table.scan(**scan_kwargs)
        total += response.get('Count', 0)
        for item in response.get('Items', []):
            company = item.get('company_name') or 'Unknown'
            by_company[company] = by_company.get(company, 0) + 1
            office = item.get('issuing_office') or 'Unknown'
            by_office[office] = by_office.get(office, 0) + 1

            # recent_30d: posted_date in last 30 days
            pd = _parse_posted_date(item.get('posted_date'))
            if pd and pd >= cutoff:
                recent_30d += 1

            # repeat_offenders: is_repeat_violation or prior_warning_letters_count > 0
            raw_repeat = item.get('is_repeat_violation')
            is_repeat = raw_repeat is True or (isinstance(raw_repeat, str) and raw_repeat.strip().lower() == 'true')
            prior_count = item.get('prior_warning_letters_count')
            if isinstance(prior_count, Decimal):
                prior_count = int(prior_count) if prior_count % 1 == 0 else 0
            if is_repeat or (isinstance(prior_count, (int, float)) and prior_count > 0):
                repeat_offenders += 1

            # top_violations: aggregate first snippet from key_violations_summary per letter (list or pipe-delimited string)
            kvs = item.get('key_violations_summary')
            snippet = None
            if isinstance(kvs, list) and kvs:
                snippet = (kvs[0] or '').strip()[:200]
            elif isinstance(kvs, str) and kvs.strip():
                first = kvs.split('|')[0].strip() if '|' in kvs else kvs.strip()
                snippet = first[:200] if first else None
            if snippet:
                violation_counts[snippet] = violation_counts.get(snippet, 0) + 1

            # distinct_subjects for filter dropdown
            subj = item.get('subject')
            if subj is not None and str(subj).strip():
                distinct_subjects.add(str(subj).strip())
                
            # distinct_product_types for filter dropdown
            for pt in _normalize_str_list(item.get('product_types')):
                if pt.strip():
                    distinct_product_types.add(pt.strip())

        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key

    # Top 10 violations by count (desc)
    top_violations = [
        {'text': text, 'count': count}
        for text, count in sorted(violation_counts.items(), key=lambda x: -x[1])[:10]
    ]

    body = {
        'total_letters': total,
        'recent_30d': recent_30d,
        'repeat_offenders': repeat_offenders,
        'top_violations': top_violations,
        'distinct_subjects': sorted(distinct_subjects),
        'distinct_product_types': sorted(distinct_product_types),
        'by_company': by_company,
        'by_issuing_office': by_office,
    }
    return _response(200, body)


def _normalize_str_list(value):
    """Normalize pipe/comma/semicolon-delimited or list values into a clean string list."""
    if value is None:
        return []
    if isinstance(value, list):
        raw = value
    else:
        raw = re.split(r'[|,;]', str(value))
    out = []
    for token in raw:
        s = str(token).strip()
        if s:
            out.append(s)
    return out


def _is_repeat_offender(item):
    raw_repeat = item.get('is_repeat_violation')
    is_repeat = raw_repeat is True or (isinstance(raw_repeat, str) and raw_repeat.strip().lower() == 'true')
    prior_count = item.get('prior_warning_letters_count')
    if isinstance(prior_count, Decimal):
        prior_count = int(prior_count) if prior_count % 1 == 0 else 0
    return is_repeat or (isinstance(prior_count, (int, float)) and prior_count > 0)


def _period_bucket(posted_date, interval):
    """Return (period_label, period_start_date) for month or ISO week grouping."""
    if interval == 'week':
        iso = posted_date.isocalendar()
        period = f"{iso.year}-W{iso.week:02d}"
        period_start = posted_date - timedelta(days=posted_date.weekday())
        return period, period_start
    period = f"{posted_date.year:04d}-{posted_date.month:02d}"
    period_start = posted_date.replace(day=1)
    return period, period_start


def _pct(numerator, denominator):
    return round((numerator * 100.0 / denominator), 1) if denominator else 0.0


def handle_analytics_extended(table, params):
    """
    Return chart-friendly analytics aggregates with optional date range and interval bucketing.
    Query params:
      - date_from (YYYY-MM-DD, optional)
      - date_to (YYYY-MM-DD, optional)
      - interval: week|month (default month)
    """
    interval = (params.get('interval') or 'month').strip().lower()
    if interval not in ('week', 'month'):
        interval = 'month'

    date_from_raw = (params.get('date_from') or '').strip()
    date_to_raw = (params.get('date_to') or '').strip()
    date_from = _parse_posted_date(date_from_raw) if date_from_raw else None
    date_to = _parse_posted_date(date_to_raw) if date_to_raw else None
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    period_buckets = {}
    subject_counts = {}
    office_counts = {}
    company_counts = {}
    company_repeat_counts = {}
    cfr_counts = {}
    fdc_counts = {}
    product_type_counts = {}
    total_letters = 0
    repeat_offenders = 0

    scan_kwargs = {}
    while True:
        response = table.scan(**scan_kwargs)
        for item in response.get('Items', []):
            pd = _parse_posted_date(item.get('posted_date'))
            if pd:
                if date_from and pd < date_from:
                    continue
                if date_to and pd > date_to:
                    continue

            total_letters += 1
            is_repeat = _is_repeat_offender(item)
            if is_repeat:
                repeat_offenders += 1

            if pd:
                period, period_start = _period_bucket(pd, interval)
                bucket = period_buckets.get(period)
                if not bucket:
                    bucket = {
                        'period': period,
                        'period_start': period_start,
                        'total_letters': 0,
                        'repeat_offenders': 0,
                    }
                    period_buckets[period] = bucket
                bucket['total_letters'] += 1
                if is_repeat:
                    bucket['repeat_offenders'] += 1

            subject = (item.get('subject') or '').strip()
            if subject:
                subject_counts[subject] = subject_counts.get(subject, 0) + 1

            office = (item.get('issuing_office') or 'Unknown').strip() or 'Unknown'
            office_counts[office] = office_counts.get(office, 0) + 1

            company = (item.get('company_name') or 'Unknown').strip() or 'Unknown'
            company_counts[company] = company_counts.get(company, 0) + 1
            if is_repeat:
                company_repeat_counts[company] = company_repeat_counts.get(company, 0) + 1

            for citation in _normalize_str_list(item.get('cfr_citations')):
                cfr_counts[citation] = cfr_counts.get(citation, 0) + 1
            for section in _normalize_str_list(item.get('fdc_act_sections')):
                fdc_counts[section] = fdc_counts.get(section, 0) + 1
            for pt in _normalize_str_list(item.get('product_types')):
                product_type_counts[pt] = product_type_counts.get(pt, 0) + 1

        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key

    volume_series = []
    for b in sorted(period_buckets.values(), key=lambda x: x['period_start']):
        volume_series.append({
            'period': b['period'],
            'total_letters': b['total_letters'],
            'repeat_offenders': b['repeat_offenders'],
            'repeat_rate_pct': _pct(b['repeat_offenders'], b['total_letters']),
        })

    subject_top = [
        {'subject': k, 'count': v, 'pct': _pct(v, total_letters)}
        for k, v in sorted(subject_counts.items(), key=lambda x: -x[1])[:10]
    ]
    office_top = [
        {'issuing_office': k, 'count': v, 'pct': _pct(v, total_letters)}
        for k, v in sorted(office_counts.items(), key=lambda x: -x[1])[:10]
    ]
    company_top = []
    for company, count in sorted(company_counts.items(), key=lambda x: -x[1])[:10]:
        repeat_count = company_repeat_counts.get(company, 0)
        company_top.append({
            'company_name': company,
            'count': count,
            'repeat_flag_count': repeat_count,
            'repeat_rate_pct': _pct(repeat_count, count),
            'pct': _pct(count, total_letters),
        })

    citation_top = []
    for text, count in sorted(cfr_counts.items(), key=lambda x: -x[1])[:10]:
        citation_top.append({'type': 'cfr', 'text': text, 'count': count})
    for text, count in sorted(fdc_counts.items(), key=lambda x: -x[1])[:10]:
        citation_top.append({'type': 'fdc_act', 'text': text, 'count': count})
    citation_top = sorted(citation_top, key=lambda x: -x['count'])[:12]

    product_type_top = [
        {'product_type': k, 'count': v, 'pct': _pct(v, total_letters)}
        for k, v in sorted(product_type_counts.items(), key=lambda x: -x[1])[:10]
    ]

    body = {
        'interval': interval,
        'date_from': date_from.isoformat() if date_from else None,
        'date_to': date_to.isoformat() if date_to else None,
        'total_letters': total_letters,
        'repeat_offenders': repeat_offenders,
        'repeat_rate_pct': _pct(repeat_offenders, total_letters),
        'volume_series': volume_series,
        'subject_top': subject_top,
        'office_top': office_top,
        'company_top': company_top,
        'citation_top': citation_top,
        'product_type_top': product_type_top,
    }
    return _response(200, body)


def handle_analytics_subjects(table):
    """
    Return distinct subject values for violation-category filter dropdown.
    Uses a scan with projection on subject only to limit payload.
    """
    distinct = set()
    scan_kwargs = {'ProjectionExpression': '#subj', 'ExpressionAttributeNames': {'#subj': 'subject'}}
    while True:
        response = table.scan(**scan_kwargs)
        for item in response.get('Items', []):
            subj = item.get('subject')
            if subj is not None and str(subj).strip():
                distinct.add(str(subj).strip())
        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key
    return _response(200, {'subjects': sorted(distinct)})
