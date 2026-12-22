from pathlib import Path
import importlib.util
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]/'plugins/isolated-browser'
spec=importlib.util.spec_from_file_location('scope_meta_browserkit',ROOT/'browserkit/__init__.py',submodule_search_locations=[str(ROOT/'browserkit')])
package=importlib.util.module_from_spec(spec);sys.modules[spec.name]=package;spec.loader.exec_module(package)
import importlib
verify=importlib.import_module('scope_meta_browserkit.native_verify')

class ScopeReceiptTests(unittest.TestCase):
    def counts(self):
        return dict(received_count=4,snapshot_valid_count=4,imported_count=3,expired_count=1,duplicate_count=0,
                    browser_rejected_count=0,browser_adjusted_count=0,snapshot_skipped_counts={})
    def test_legacy_is_retained_without_invented_scope_claim(self):
        self.assertEqual(verify.clean_counts(self.counts()),self.counts())
    def test_verified_scope_is_persisted_separately_from_original_partition(self):
        value=self.counts()|dict(scope_verified_count=3,scope_verified_host_only_count=1,scope_verified_domain_count=2,
                               scope_verified_partitioned_count=1,scope_verified_unpartitioned_count=2)
        self.assertEqual(verify.clean_counts(value),value)
        for change in ({'scope_verified_count':4},{'scope_verified_host_only_count':2},{'scope_verified_partitioned_count':2},
                       {'scope_verified_unpartitioned_count':True}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError,'VERIFICATION_READBACK_MISMATCH'):
                verify.clean_counts(value|change)
        with self.assertRaisesRegex(ValueError,'VERIFICATION_READBACK_MISMATCH'):
            verify.clean_counts(self.counts()|{'scope_verified_count':3})
