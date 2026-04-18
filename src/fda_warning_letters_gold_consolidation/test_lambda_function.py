"""
Unit tests for fda_warning_letters_gold_consolidation/lambda_function.py

Run with:
    python3 -m pytest src/fda_warning_letters_gold_consolidation/test_lambda_function.py -v

No AWS credentials or network access required — all tests are pure-Python or use mocks.
"""
import hashlib
import io
import json
import sys
import os
import unittest
from unittest.mock import MagicMock, patch, call
from botocore.exceptions import ClientError

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(__file__))
from lambda_function import (
    make_product_id,
    aggregate_products,
    read_silver_products_prefix,
    read_silver_parquet,
    pipe_to_list,
    clean_value,
    to_dynamo_number,
    to_date_string,
    build_gold_dataframe,
    build_gold_item,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parquet_bytes(df: pd.DataFrame) -> bytes:
    """Serialise a DataFrame to in-memory Parquet bytes."""
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine='pyarrow')
    return buf.getvalue()


def _make_product_row(
    product_name_raw='Aspirin',
    product_ndc=None,
    unii=None,
    rxcui=None,
    normalized_json=None,
    product_type_extracted='drug',
    generic_name=None,
    pharm_class_epc='[]',
):
    return {
        'letter_id': 'test-letter-001',
        'product_name_raw': product_name_raw,
        'product_ndc': product_ndc,
        'unii': unii,
        'rxcui': rxcui or '[]',
        'normalized_json': normalized_json,
        'product_type_extracted': product_type_extracted,
        'generic_name': generic_name,
        'pharm_class_epc': pharm_class_epc,
        'match_tier': None,
        'match_confidence': None,
        'match_source': None,
        'unresolved_reason': None,
    }


# ---------------------------------------------------------------------------
# make_product_id
# ---------------------------------------------------------------------------

class TestMakeProductId(unittest.TestCase):

    def test_ndc_takes_priority(self):
        row = _make_product_row(product_ndc='12345-678', unii='UNII1')
        self.assertEqual(make_product_id(row), 'ndc:12345-678')

    def test_unii_fallback(self):
        row = _make_product_row(unii='UNIIABC')
        self.assertEqual(make_product_id(row), 'unii:UNIIABC')

    def test_unii_from_normalized_json(self):
        row = _make_product_row(normalized_json=json.dumps({'unii': 'NORMUNII'}))
        self.assertEqual(make_product_id(row), 'unii:NORMUNII')

    def test_rxcui_fallback(self):
        row = _make_product_row(rxcui='["7258"]')
        self.assertEqual(make_product_id(row), 'rxcui:7258')

    def test_pubchem_fallback(self):
        row = _make_product_row(normalized_json=json.dumps({'pubchem_cid': '2244'}))
        self.assertEqual(make_product_id(row), 'pubchem:2244')

    def test_k_number_fallback(self):
        row = _make_product_row(normalized_json=json.dumps({'k_number': 'K123456'}))
        self.assertEqual(make_product_id(row), '510k:K123456')

    def test_device_identifier_fallback(self):
        row = _make_product_row(normalized_json=json.dumps({'device_identifier': 'DI9999'}))
        self.assertEqual(make_product_id(row), 'udi:DI9999')

    def test_synthetic_fallback(self):
        name = 'unknown widget'
        row = _make_product_row(product_name_raw=name)
        expected_hash = hashlib.sha256(name.encode()).hexdigest()[:16]
        self.assertEqual(make_product_id(row), f'synthetic:{expected_hash}')

    def test_synthetic_normalises_case_and_whitespace(self):
        row1 = _make_product_row(product_name_raw='  Aspirin  ')
        row2 = _make_product_row(product_name_raw='aspirin')
        self.assertEqual(make_product_id(row1), make_product_id(row2))

    def test_empty_product_name_gives_stable_synthetic(self):
        row = _make_product_row(product_name_raw=None)
        pid = make_product_id(row)
        self.assertTrue(pid.startswith('synthetic:'))
        # Calling again produces the same value
        self.assertEqual(pid, make_product_id(row))


# ---------------------------------------------------------------------------
# aggregate_products
# ---------------------------------------------------------------------------

class TestAggregateProducts(unittest.TestCase):

    def _df(self, rows):
        return pd.DataFrame(rows)

    def test_returns_empty_on_empty_input(self):
        result = aggregate_products(pd.DataFrame())
        self.assertTrue(result.empty)

    def test_returns_empty_when_letter_id_missing(self):
        df = pd.DataFrame([{'product_name_raw': 'x', 'product_ndc': None}])
        result = aggregate_products(df)
        self.assertTrue(result.empty)

    def test_single_letter_single_resolved_product(self):
        rows = [_make_product_row(
            product_ndc='12345-001',
            generic_name='Ibuprofen',
            pharm_class_epc='["Nonsteroidal Anti-inflammatory Drug [EPC]"]',
        )]
        result = aggregate_products(self._df(rows))
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['warning_letter_url_id'], 'test-letter-001')
        self.assertEqual(row['product_ids'], 'ndc:12345-001')
        self.assertEqual(row['product_types'], 'drug')
        self.assertEqual(row['product_names_normalized'], 'Ibuprofen')
        self.assertIn('Nonsteroidal Anti-inflammatory Drug [EPC]', row['pharm_classes'])

    def test_multiple_products_per_letter_deduped(self):
        rows = [
            _make_product_row(product_ndc='111', generic_name='DrugA', product_type_extracted='drug'),
            _make_product_row(product_ndc='222', generic_name='DrugA', product_type_extracted='drug'),
        ]
        result = aggregate_products(self._df(rows))
        row = result.iloc[0]
        # product_ids are pipe-delimited, no dupes in product_types/names
        self.assertEqual(row['product_ids'], 'ndc:111|ndc:222')
        self.assertEqual(row['product_types'], 'drug')       # deduped
        self.assertEqual(row['product_names_normalized'], 'DrugA')  # deduped

    def test_multiple_letters_separate_rows(self):
        rows = [
            {**_make_product_row(product_ndc='111'), 'letter_id': 'letter-A'},
            {**_make_product_row(product_ndc='222'), 'letter_id': 'letter-B'},
        ]
        result = aggregate_products(self._df(rows))
        self.assertEqual(len(result), 2)
        ids = set(result['warning_letter_url_id'])
        self.assertEqual(ids, {'letter-A', 'letter-B'})

    def test_unresolved_products_have_no_generic_name(self):
        rows = [_make_product_row(generic_name=None)]
        result = aggregate_products(self._df(rows))
        row = result.iloc[0]
        self.assertIsNone(row['product_names_normalized'])

    def test_pharm_classes_flattened_across_products(self):
        rows = [
            _make_product_row(
                product_ndc='1',
                pharm_class_epc='["Class A [EPC]"]',
            ),
            _make_product_row(
                product_ndc='2',
                pharm_class_epc='["Class B [EPC]"]',
            ),
        ]
        result = aggregate_products(self._df(rows))
        classes = result.iloc[0]['pharm_classes']
        self.assertIn('Class A [EPC]', classes)
        self.assertIn('Class B [EPC]', classes)

    def test_pharm_classes_empty_json_array(self):
        rows = [_make_product_row(product_ndc='1', pharm_class_epc='[]')]
        result = aggregate_products(self._df(rows))
        self.assertIsNone(result.iloc[0]['pharm_classes'])

    def test_mixed_types_pipe_delimited(self):
        rows = [
            _make_product_row(product_ndc='1', product_type_extracted='drug'),
            _make_product_row(product_ndc='2', product_type_extracted='Device'),
        ]
        result = aggregate_products(self._df(rows))
        types = result.iloc[0]['product_types'].split('|')
        self.assertIn('drug', types)
        self.assertIn('device', types)   # lowercased


# ---------------------------------------------------------------------------
# read_silver_products_prefix
# ---------------------------------------------------------------------------

class TestReadSilverProductsPrefix(unittest.TestCase):

    def _mock_s3_with_files(self, files: dict):
        """
        files: {key: DataFrame}  — returns a mock s3_client whose
        list_objects_v2 paginator yields those keys and get_object
        returns the corresponding parquet bytes.
        """
        s3 = MagicMock()

        # Paginator setup
        paginator = MagicMock()
        page_contents = [{'Key': k} for k in files]
        paginator.paginate.return_value = [{'Contents': page_contents}]
        s3.get_paginator.return_value = paginator

        # get_object returns parquet bytes per key
        def get_object(Bucket, Key):
            df = files[Key]
            return {'Body': io.BytesIO(_parquet_bytes(df))}

        s3.get_object.side_effect = get_object
        return s3

    def test_empty_prefix_returns_empty_dataframe(self):
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.return_value = [{'Contents': []}]
        s3.get_paginator.return_value = paginator

        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        self.assertTrue(result.empty)

    def test_single_file_loaded(self):
        df = pd.DataFrame([_make_product_row(product_ndc='1')])
        s3 = self._mock_s3_with_files({'silver/products/letter-001.parquet': df})
        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['product_ndc'], '1')

    def test_multiple_files_concatenated(self):
        df1 = pd.DataFrame([_make_product_row(product_ndc='1')])
        df2 = pd.DataFrame([_make_product_row(product_ndc='2'), _make_product_row(product_ndc='3')])
        s3 = self._mock_s3_with_files({
            'silver/products/letter-001.parquet': df1,
            'silver/products/letter-002.parquet': df2,
        })
        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        self.assertEqual(len(result), 3)

    def test_non_parquet_files_ignored(self):
        df = pd.DataFrame([_make_product_row(product_ndc='1')])
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.return_value = [{'Contents': [
            {'Key': 'silver/products/letter-001.parquet'},
            {'Key': 'silver/products/README.txt'},
            {'Key': 'silver/products/.DS_Store'},
        ]}]
        s3.get_paginator.return_value = paginator
        s3.get_object.return_value = {'Body': io.BytesIO(_parquet_bytes(df))}

        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        # Only the .parquet file was requested
        self.assertEqual(s3.get_object.call_count, 1)

    def test_unreadable_file_skipped_gracefully(self):
        df_good = pd.DataFrame([_make_product_row(product_ndc='good')])
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.return_value = [{'Contents': [
            {'Key': 'silver/products/good.parquet'},
            {'Key': 'silver/products/bad.parquet'},
        ]}]
        s3.get_paginator.return_value = paginator

        def get_object(Bucket, Key):
            if 'bad' in Key:
                raise Exception('simulated S3 read error')
            return {'Body': io.BytesIO(_parquet_bytes(df_good))}

        s3.get_object.side_effect = get_object

        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        self.assertEqual(len(result), 1)   # bad file skipped, good file loaded

    def test_list_objects_error_returns_empty_dataframe(self):
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.side_effect = Exception('simulated list error')
        s3.get_paginator.return_value = paginator

        result = read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        self.assertTrue(result.empty)

    def test_prefix_trailing_slash_normalised(self):
        """Prefix should always end with / when passed to list_objects_v2."""
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.return_value = [{}]  # no Contents key
        s3.get_paginator.return_value = paginator

        read_silver_products_prefix(s3, 'my-bucket', 'silver/products')
        call_kwargs = paginator.paginate.call_args
        prefix_used = call_kwargs[1].get('Prefix') or call_kwargs[0][1]
        self.assertTrue(prefix_used.endswith('/'))


# ---------------------------------------------------------------------------
# Existing serialisation helpers (regression coverage)
# ---------------------------------------------------------------------------

class TestPipeToList(unittest.TestCase):

    def test_splits_on_pipe(self):
        self.assertEqual(pipe_to_list('a|b|c'), ['a', 'b', 'c'])

    def test_strips_whitespace(self):
        self.assertEqual(pipe_to_list(' a | b '), ['a', 'b'])

    def test_none_returns_none(self):
        self.assertIsNone(pipe_to_list(None))

    def test_empty_string_returns_none(self):
        self.assertIsNone(pipe_to_list(''))

    def test_not_stated_returns_none(self):
        self.assertIsNone(pipe_to_list('Not Stated'))

    def test_filters_empty_segments(self):
        self.assertEqual(pipe_to_list('a||b'), ['a', 'b'])


class TestCleanValue(unittest.TestCase):

    def test_returns_string(self):
        self.assertEqual(clean_value('hello'), 'hello')

    def test_none_returns_none(self):
        self.assertIsNone(clean_value(None))

    def test_nan_returns_none(self):
        import math
        self.assertIsNone(clean_value(float('nan')))

    def test_not_stated_returns_none(self):
        self.assertIsNone(clean_value('Not Stated'))

    def test_not_provided_returns_none(self):
        self.assertIsNone(clean_value('Not Provided'))


class TestToDynamoNumber(unittest.TestCase):

    def test_integer(self):
        self.assertEqual(to_dynamo_number(3), 3)

    def test_float_truncated(self):
        self.assertEqual(to_dynamo_number(3.9), 3)

    def test_none_returns_none(self):
        self.assertIsNone(to_dynamo_number(None))

    def test_nan_returns_none(self):
        self.assertIsNone(to_dynamo_number(float('nan')))

    def test_non_numeric_returns_none(self):
        self.assertIsNone(to_dynamo_number('abc'))


class TestToDateString(unittest.TestCase):

    def test_iso_string_passthrough(self):
        self.assertEqual(to_date_string('2025-03-15'), '2025-03-15')

    def test_datetime_object(self):
        from datetime import datetime
        self.assertEqual(to_date_string(datetime(2025, 3, 15)), '2025-03-15')

    def test_none_returns_none(self):
        self.assertIsNone(to_date_string(None))

    def test_not_stated_returns_none(self):
        self.assertIsNone(to_date_string('Not Stated'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
