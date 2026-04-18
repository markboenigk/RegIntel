"""
openFDA tiered matching client for product normalization.

Resolution strategy by product type:

DRUGS / BIOLOGICS / DIETARY SUPPLEMENTS
  Pre-step : RxNorm approximate match — corrects LLM spelling errors, returns
             canonical INN name + RxCUI before any openFDA lookups.
  Tier 1   : openFDA NDC exact product_ndc match                         (high)
  Tier 2   : openFDA NDC generic_name + manufacturer name                (high)
  Tier 3   : openFDA NDC generic_name only; pick closest labeler         (medium/low)
  Tier 4   : openFDA NDC brand_name                                      (medium)
  Tier 5   : openFDA NDC product_name_raw fallback (no generic/brand)    (low)
  Tier 6   : RxNorm full drug search (covers approved + many others)     (low)
  Tier 7   : FDA GSRS/UNII substance search (any substance, incl.        (low)
             unapproved; FDA-native identifier; same openFDA API key)
  Tier 8   : PubChem compound search (unapproved/research compounds)     (low)

DEVICES
  Tier 1   : openFDA UDI brand_name                                      (high)
  Tier 2   : openFDA Classification device_name                          (medium)
  Tier 3   : openFDA 510(k) device_name                                  (medium)
  Tier 4   : openFDA PMA generic_name                                    (high)
  Tier 5   : Repeat tiers 1-4 using product_name_raw (no brand/generic)  (low)

UNRESOLVABLE (food, cosmetic, other/tobacco/vape)
  No attempt — openFDA has no coverage for these product types.
  Unresolved biologics/compounded drugs with no FDA registration are also
  expected non-matches and will surface in unresolved_reason.
"""
import time
from urllib.parse import quote as url_quote
import requests

OPENFDA_BASE = 'https://api.fda.gov'
RXNORM_BASE = 'https://rxnav.nlm.nih.gov/REST'
PUBCHEM_BASE = 'https://pubchem.ncbi.nlm.nih.gov/rest/pug'

# Sleep between openFDA calls: ~230 req/min with key, 40/min without.
_OPENFDA_INTERVAL_S = 0.26
# RxNorm and PubChem: public NIH APIs, no enforced rate limit at reasonable usage.
_RXNORM_INTERVAL_S = 0.1
_PUBCHEM_INTERVAL_S = 0.2

# Minimum RxNorm approximate-match score (0-100) to accept a spelling correction.
RXNORM_MIN_SCORE = 60

# Map device source → (tier, confidence)
_DEVICE_SOURCE_META = {
    'udi':            (1, 'high'),
    'classification': (2, 'medium'),
    '510k':           (3, 'medium'),
    'pma':            (4, 'high'),
}


# ---------------------------------------------------------------------------
# Generic HTTP helpers
# ---------------------------------------------------------------------------

def _sanitize_query(name):
    """
    Strip characters that cause openFDA BAD_REQUEST 400 errors.
    en/em-dashes, curly quotes, and other unicode punctuation break the
    Elasticsearch query parser used by openFDA.
    """
    replacements = {
        '\u2013': ' ',  # en-dash –
        '\u2014': ' ',  # em-dash —
        '\u2018': '',   # left single quote '
        '\u2019': '',   # right single quote '
        '\u201c': '',   # left double quote "
        '\u201d': '',   # right double quote "
        '\u00ae': '',   # registered trademark ®
        '\u2122': '',   # trademark ™
        '\u00a0': ' ',  # non-breaking space
    }
    for char, replacement in replacements.items():
        name = name.replace(char, replacement)
    return name.strip()


def _get(endpoint, params, api_key=None, timeout=10):
    """GET request to openFDA API. Returns results list or None."""
    if api_key:
        params = {**params, 'api_key': api_key}
    url = f"{OPENFDA_BASE}{endpoint}"
    try:
        resp = requests.get(url, params=params, timeout=timeout)
        if resp.status_code == 200:
            results = resp.json().get('results', [])
            if results:
                return results
        elif resp.status_code == 404:
            return None
        else:
            print(f"  openFDA {resp.status_code} for {url}: {resp.text[:200]}")
            return None
    except requests.exceptions.Timeout:
        print(f"  openFDA timeout for {url}")
        return None
    except Exception as e:
        print(f"  openFDA error for {url}: {e}")
        return None
    finally:
        time.sleep(_OPENFDA_INTERVAL_S)


def _rxnorm_get(path, params=None, timeout=10):
    """GET request to RxNorm API. Returns parsed JSON or None."""
    url = f"{RXNORM_BASE}{path}"
    try:
        resp = requests.get(url, params=params or {}, timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        return None
    except Exception as e:
        print(f"  RxNorm error for {url}: {e}")
        return None
    finally:
        time.sleep(_RXNORM_INTERVAL_S)


def _pubchem_get(path, timeout=10):
    """GET request to PubChem API. Returns parsed JSON or None."""
    url = f"{PUBCHEM_BASE}{path}"
    try:
        resp = requests.get(url, timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        return None
    except Exception as e:
        print(f"  PubChem error for {url}: {e}")
        return None
    finally:
        time.sleep(_PUBCHEM_INTERVAL_S)


# ---------------------------------------------------------------------------
# RxNorm helpers
# ---------------------------------------------------------------------------

def _rxnorm_approximate(name):
    """
    Correct spelling and get canonical INN via RxNorm approximate match.
    Returns (canonical_name, rxcui) or (None, None) if no confident match.

    Example: 'iburamoren' → ('ibutamoren', '2200644')
    Only accepts corrections with score >= RXNORM_MIN_SCORE (0-100).
    """
    data = _rxnorm_get('/approximateTerm.json', {'term': name, 'maxEntries': 1})
    if not data:
        return None, None
    candidates = (data.get('approximateGroup') or {}).get('candidate') or []
    if not candidates:
        return None, None
    best = candidates[0]
    try:
        score = int(best.get('score', 0))
    except (TypeError, ValueError):
        score = 0
    if score < RXNORM_MIN_SCORE:
        return None, None
    return best.get('name'), best.get('rxcui')


def _rxnorm_search(name):
    """
    Full RxNorm drug search by name.
    Returns a dict with rxcui, name, tty (term type) or None.
    Useful for drugs not in the NDC database (e.g., compounded, some generics).
    """
    data = _rxnorm_get('/drugs.json', {'name': name})
    if not data:
        return None
    concept_groups = (data.get('drugGroup') or {}).get('conceptGroup') or []
    # Prefer ingredient (IN) or semantic clinical drug (SCD) types; fall back to any
    preferred_ttys = ('IN', 'SCD', 'SBD', 'BN', 'SCDC')
    for tty in preferred_ttys:
        for group in concept_groups:
            if group.get('tty') == tty:
                props = group.get('conceptProperties') or []
                if props:
                    p = props[0]
                    return {
                        'rxcui': p.get('rxcui'),
                        'name': p.get('name'),
                        'synonym': p.get('synonym'),
                        'tty': tty,
                    }
    # Fallback: first available concept
    for group in concept_groups:
        props = group.get('conceptProperties') or []
        if props:
            p = props[0]
            return {
                'rxcui': p.get('rxcui'),
                'name': p.get('name'),
                'synonym': p.get('synonym'),
                'tty': group.get('tty'),
            }
    return None


# ---------------------------------------------------------------------------
# PubChem helper
# ---------------------------------------------------------------------------

def _pubchem_search(name):
    """
    Search PubChem by compound name. Returns basic chemical identity info or None.
    Used as a last resort for unapproved/research compounds not in any FDA database.
    """
    encoded = url_quote(name)
    data = _pubchem_get(
        f'/compound/name/{encoded}/property/IUPACName,MolecularFormula,MolecularWeight,InChIKey/JSON'
    )
    if not data:
        return None
    props = (data.get('PropertyTable') or {}).get('Properties') or []
    if not props:
        return None
    p = props[0]
    return {
        'pubchem_cid': p.get('CID'),
        'iupac_name': p.get('IUPACName'),
        'molecular_formula': p.get('MolecularFormula'),
        'molecular_weight': p.get('MolecularWeight'),
        'inchikey': p.get('InChIKey'),
    }


def _gsrs_search(name, api_key=None):
    """
    Search FDA GSRS (Global Substance Registration System) by substance name.
    Returns UNII + substance metadata or None.

    Uses the openFDA /other/substance.json endpoint with the same API key.
    Covers any substance regardless of FDA approval status — the key difference
    from NDC (approved products only). Unapproved compounds like ibutamoren or
    SARMs have a UNII even though they have no NDC record.

    GSRS names are stored in a nested names[] array (not as a top-level field).
    We do a broad unquoted text search (limit=10) then pick the result that has
    an exact case-insensitive match in its names[] list.
    """
    results = _get(
        '/other/substance.json',
        {'search': name, 'limit': 10},
        api_key
    )
    if not results:
        return None

    name_upper = name.upper()
    for result in results:
        names = result.get('names') or []
        if any(n.get('name', '').upper() == name_upper for n in names):
            # Prefer display_name as the human-readable canonical name
            display = next(
                (n['name'] for n in names if n.get('display_name')),
                names[0]['name'] if names else None
            )
            return {
                'unii': result.get('unii'),
                'preferred_name': display,
                'substance_class': result.get('substance_class'),
            }
    return None


# ---------------------------------------------------------------------------
# Field extractors
# ---------------------------------------------------------------------------

def _extract_drug_fields(result, rxnorm_rxcui=None):
    """Pull normalized fields from an openFDA NDC API result."""
    openfda = result.get('openfda') or {}
    rxcui = openfda.get('rxcui') or []
    # Merge in RxNorm RxCUI if not already present
    if rxnorm_rxcui and rxnorm_rxcui not in rxcui:
        rxcui = [rxnorm_rxcui] + rxcui
    return {
        'product_ndc': result.get('product_ndc'),
        'generic_name': result.get('generic_name'),
        'brand_name': result.get('brand_name'),
        'labeler_name': result.get('labeler_name'),
        'product_type': result.get('product_type'),
        'dosage_form': result.get('dosage_form'),
        'route': result.get('route') or [],
        'pharm_class_epc': openfda.get('pharm_class_epc') or [],
        'pharm_class_moa': openfda.get('pharm_class_moa') or [],
        'rxcui': rxcui,
        'unii': (openfda.get('unii') or [None])[0],
        'application_number': result.get('application_number'),
    }


def _extract_rxnorm_fields(rxnorm_data, rxnorm_rxcui=None):
    """Build a normalized dict from a RxNorm drug search result."""
    return {
        'product_ndc': None,
        'generic_name': rxnorm_data.get('name'),
        'brand_name': None,
        'labeler_name': None,
        'product_type': None,
        'dosage_form': None,
        'route': [],
        'pharm_class_epc': [],
        'pharm_class_moa': [],
        'rxcui': [rxnorm_data.get('rxcui')] if rxnorm_data.get('rxcui') else (
            [rxnorm_rxcui] if rxnorm_rxcui else []
        ),
        'unii': None,
        'application_number': None,
        'rxnorm_tty': rxnorm_data.get('tty'),
    }


def _extract_pubchem_fields(pubchem_data):
    """Build a normalized dict from a PubChem compound search result."""
    return {
        'product_ndc': None,
        'generic_name': pubchem_data.get('iupac_name'),
        'brand_name': None,
        'labeler_name': None,
        'product_type': None,
        'dosage_form': None,
        'route': [],
        'pharm_class_epc': [],
        'pharm_class_moa': [],
        'rxcui': [],
        'unii': None,
        'application_number': None,
        'pubchem_cid': pubchem_data.get('pubchem_cid'),
        'molecular_formula': pubchem_data.get('molecular_formula'),
        'molecular_weight': pubchem_data.get('molecular_weight'),
        'inchikey': pubchem_data.get('inchikey'),
    }


def _extract_gsrs_fields(gsrs_data):
    """Build a normalized dict from a GSRS substance search result."""
    return {
        'product_ndc': None,
        'generic_name': gsrs_data.get('preferred_name'),
        'brand_name': None,
        'labeler_name': None,
        'product_type': None,
        'dosage_form': None,
        'route': [],
        'pharm_class_epc': [],
        'pharm_class_moa': [],
        'rxcui': [],
        'unii': gsrs_data.get('unii'),
        'application_number': None,
        'substance_class': gsrs_data.get('substance_class'),
    }


def _extract_device_fields(result, source):
    """Pull normalized fields from a UDI, Classification, 510(k), or PMA result."""
    if source == 'udi':
        return {
            'device_identifier': result.get('device_identifier'),
            'brand_name': result.get('brand_name'),
            'company_name': result.get('company_name'),
            'device_description': result.get('device_description'),
            'product_code': (
                result.get('product_code', {}).get('code')
                if isinstance(result.get('product_code'), dict)
                else result.get('product_code')
            ),
        }
    elif source == 'classification':
        return {
            'product_code': result.get('product_code'),
            'device_name': result.get('device_name'),
            'medical_specialty_description': result.get('medical_specialty_description'),
            'device_class': result.get('device_class'),
            'regulation_number': result.get('regulation_number'),
        }
    elif source == '510k':
        return {
            'k_number': result.get('k_number'),
            'device_name': result.get('device_name'),
            'applicant': result.get('applicant'),
            'decision_description': result.get('decision_description'),
            'product_code': result.get('product_code'),
            'decision_date': result.get('decision_date'),
        }
    elif source == 'pma':
        return {
            'pma_number': result.get('pma_number'),
            'device_name': result.get('trade_name') or result.get('generic_name'),
            'applicant': result.get('applicant'),
            'decision_code': result.get('decision_code'),
            'product_code': result.get('product_code'),
            'decision_date': result.get('decision_date'),
        }
    return {}


# ---------------------------------------------------------------------------
# Drug normalization — tiered with RxNorm pre-normalization
# ---------------------------------------------------------------------------

def _pick_best_drug_result(results, company_name):
    """Pick the NDC result whose labeler best matches the warning letter company."""
    if not results:
        return None
    if len(results) == 1 or not company_name:
        return results[0]
    company_lower = company_name.lower()
    for r in results:
        labeler = (r.get('labeler_name') or '').lower()
        if labeler and any(word in labeler for word in company_lower.split() if len(word) > 3):
            return r
    return results[0]


def normalize_drug(product, company_name, api_key=None):
    """
    Tiered drug/biologic normalization.
    Returns (tier, confidence, normalized_dict) or (None, None, None).

    Pre-step: RxNorm approximate match corrects LLM spelling errors and
    provides a canonical INN name used for all downstream tier lookups.
    """
    ndc_code = product.get('ndc_code')
    generic_name = _sanitize_query(product.get('generic_name') or '')
    brand_name = _sanitize_query(product.get('brand_name') or '')
    product_name_raw = _sanitize_query(product.get('product_name_raw') or '')

    # Pre-step: RxNorm spelling correction + RxCUI lookup
    rxnorm_rxcui = None
    if generic_name:
        corrected, rxcui = _rxnorm_approximate(generic_name)
        if corrected:
            if corrected.lower() != generic_name.lower():
                print(f"  RxNorm corrected: {generic_name!r} → {corrected!r} (rxcui={rxcui})")
            generic_name = corrected
        if rxcui:
            rxnorm_rxcui = rxcui

    # Tier 1 — exact NDC code
    if ndc_code:
        results = _get('/drug/ndc.json', {'search': f'product_ndc:"{ndc_code}"', 'limit': 1}, api_key)
        if results:
            return 1, 'high', _extract_drug_fields(results[0], rxnorm_rxcui)

    # Tier 2 — generic_name + manufacturer
    if generic_name and company_name:
        results = _get(
            '/drug/ndc.json',
            {'search': f'generic_name:"{generic_name}" AND openfda.manufacturer_name:"{company_name}"', 'limit': 5},
            api_key
        )
        if results:
            best = _pick_best_drug_result(results, company_name)
            return 2, 'high', _extract_drug_fields(best, rxnorm_rxcui)

    # Tier 3 — generic_name only
    if generic_name:
        results = _get('/drug/ndc.json', {'search': f'generic_name:"{generic_name}"', 'limit': 10}, api_key)
        if results:
            best = _pick_best_drug_result(results, company_name)
            confidence = 'medium' if len(results) == 1 else 'low'
            return 3, confidence, _extract_drug_fields(best, rxnorm_rxcui)

    # Tier 4 — brand_name
    if brand_name:
        results = _get('/drug/ndc.json', {'search': f'brand_name:"{brand_name}"', 'limit': 5}, api_key)
        if results:
            best = _pick_best_drug_result(results, company_name)
            return 4, 'medium', _extract_drug_fields(best, rxnorm_rxcui)

    # Tier 5 — product_name_raw as openFDA generic_name fallback
    if product_name_raw and not generic_name and not brand_name:
        results = _get('/drug/ndc.json', {'search': f'generic_name:"{product_name_raw}"', 'limit': 5}, api_key)
        if results:
            best = _pick_best_drug_result(results, company_name)
            return 5, 'low', _extract_drug_fields(best, rxnorm_rxcui)

    # Tier 6 — RxNorm full drug search
    # Covers drugs not in openFDA NDC (compounded, some generics, clinical drugs)
    search_name = generic_name or brand_name or product_name_raw
    if search_name:
        rxnorm_data = _rxnorm_search(search_name)
        if rxnorm_data:
            return 6, 'low', _extract_rxnorm_fields(rxnorm_data, rxnorm_rxcui)

    # Tier 7 — FDA GSRS/UNII substance search
    # FDA-native identifier; covers unapproved substances (e.g., ibutamoren, SARMs)
    # that have no NDC or RxNorm record. Uses same openFDA API key and rate limit.
    if search_name:
        gsrs_data = _gsrs_search(search_name, api_key)
        if gsrs_data:
            return 7, 'low', _extract_gsrs_fields(gsrs_data)

    # Tier 8 — PubChem compound search
    # Last resort for compounds not found in any FDA/RxNorm/GSRS database.
    if search_name:
        pubchem_data = _pubchem_search(search_name)
        if pubchem_data:
            return 8, 'low', _extract_pubchem_fields(pubchem_data)

    return None, None, None


# ---------------------------------------------------------------------------
# Device normalization — UDI → Classification → 510(k) → PMA
# ---------------------------------------------------------------------------

def normalize_device(product, api_key=None):
    """
    Tiered device normalization: UDI, Classification, 510(k), PMA.
    Returns (source, normalized_dict) or (None, None).
    """
    brand_name = _sanitize_query(product.get('brand_name') or '')
    generic_name = _sanitize_query(product.get('generic_name') or '')
    product_name_raw = _sanitize_query(product.get('product_name_raw') or '')

    # Build the list of name candidates to try for each endpoint
    named = [n for n in [brand_name, generic_name] if n]
    fallback = [product_name_raw] if product_name_raw and not named else []

    for name in named:
        results = _get('/device/udi.json', {'search': f'brand_name:"{name}"', 'limit': 5}, api_key)
        if results:
            return 'udi', _extract_device_fields(results[0], 'udi')

    for name in named:
        results = _get('/device/classification.json', {'search': f'device_name:"{name}"', 'limit': 5}, api_key)
        if results:
            return 'classification', _extract_device_fields(results[0], 'classification')

    for name in named:
        results = _get('/device/510k.json', {'search': f'device_name:"{name}"', 'limit': 5}, api_key)
        if results:
            return '510k', _extract_device_fields(results[0], '510k')

    for name in named:
        results = _get('/device/pma.json', {'search': f'generic_name:"{name}"', 'limit': 5}, api_key)
        if results:
            return 'pma', _extract_device_fields(results[0], 'pma')

    # Tier 5 fallback — repeat all endpoints using product_name_raw
    for name in fallback:
        for endpoint, field, source in [
            ('/device/udi.json', 'brand_name', 'udi'),
            ('/device/classification.json', 'device_name', 'classification'),
            ('/device/510k.json', 'device_name', '510k'),
            ('/device/pma.json', 'generic_name', 'pma'),
        ]:
            results = _get(endpoint, {'search': f'{field}:"{name}"', 'limit': 5}, api_key)
            if results:
                return source, _extract_device_fields(results[0], source)

    return None, None


# ---------------------------------------------------------------------------
# Top-level resolver
# ---------------------------------------------------------------------------

def resolve_product(product, company_name, api_key=None):
    """
    Route to drug or device normalization based on product_type.
    Returns a dict with match_tier, match_confidence, match_source, normalized fields.
    """
    product_type = (product.get('product_type') or 'other').lower()
    result = {
        'product_name_raw': product.get('product_name_raw'),
        'product_type_extracted': product.get('product_type'),
        'match_tier': None,
        'match_confidence': None,
        'match_source': None,
        'normalized': None,
        'unresolved_reason': None,
    }

    if product_type in ('drug', 'biologic', 'dietary_supplement'):
        tier, confidence, normalized = normalize_drug(product, company_name, api_key)
        if normalized:
            result['match_tier'] = tier
            result['match_confidence'] = confidence
            result['match_source'] = (
                'rxnorm' if tier == 6
                else 'gsrs' if tier == 7
                else 'pubchem' if tier == 8
                else 'openfda_ndc'
            )
            result['normalized'] = normalized
        else:
            result['unresolved_reason'] = 'No match found in openFDA NDC, RxNorm, GSRS, or PubChem'

    elif product_type == 'device':
        source, normalized = normalize_device(product, api_key)
        if normalized:
            tier, confidence = _DEVICE_SOURCE_META.get(source, (1, 'medium'))
            result['match_tier'] = tier
            result['match_confidence'] = confidence
            result['match_source'] = f'openfda_{source}'
            result['normalized'] = normalized
        else:
            result['unresolved_reason'] = 'No match found in openFDA UDI, Classification, 510(k), or PMA'

    else:
        result['unresolved_reason'] = f'Unsupported product_type: {product_type}'

    return result
