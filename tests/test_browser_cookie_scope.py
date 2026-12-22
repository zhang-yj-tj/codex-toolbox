"""Cookie scope readback in a temporary, exclusively owned Chromium context."""
import base64
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest


PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit.runtime import Driver, browser_path


def cookie(name, domain, *, host_only=True, path='/', secure=False, partition=None):
    row = {'name': name, 'value': 'synthetic-' + name, 'domain': domain,
           'hostOnly': host_only, 'path': path, 'secure': secure,
           'httpOnly': True, 'session': True,
           'sameSite': 'no_restriction' if secure else 'lax'}
    if partition is not None:
        row['partitionKey'] = {'topLevelSite': partition, 'hasCrossSiteAncestor': True}
    return row


class CookieScopeTests(unittest.TestCase):
    def test_scope_tool_accepts_only_owned_page_identifiers(self):
        spec = importlib.util.spec_from_file_location('scope_plugin_main', PLUGIN / 'main.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        capability = {'session_id': 'a' * 32, 'session_key': 'b' * 64}
        tool = next(tool for tool in module.tools() if tool['name'] == 'cookie_scope')
        self.assertTrue(tool['annotations']['readOnlyHint'])
        self.assertEqual(set(tool['inputSchema']['properties']), {*capability, 'page_id'})
        module.validate('cookie_scope', capability)
        for forbidden in ('url', 'source_id', 'domain', 'raw'):
            with self.subTest(forbidden=forbidden), self.assertRaises(ValueError):
                module.validate('cookie_scope', capability | {forbidden: 'external'})

    @unittest.skipUnless(browser_path() and shutil.which('node'), 'Chromium and Node required')
    def test_actual_domain_path_secure_and_partition_readback(self):
        domain = 'scope.example.test'
        child = 'child.' + domain
        sibling = 'sibling.' + domain
        rows = [
            cookie('parent-host-only', domain),
            cookie('parent-domain', '.' + domain, host_only=False),
            cookie('child-host-only', child),
            cookie('child-domain', '.' + child, host_only=False),
            cookie('sibling-host-only', sibling),
            cookie('similar-suffix', 'bad' + domain, host_only=False),
            cookie('private-path', child, path='/private'),
            cookie('secure-only', child, secure=True),
            cookie('chips', child, secure=True, partition='https://elsewhere.test'),
            cookie('uk-main-one', 'one.example.co.uk'),
            cookie('uk-main-two', 'two.example.co.uk'),
            cookie('uk-unrelated', 'other.co.uk'),
            cookie('private-site-one', 'one.alice.github.io'),
            cookie('private-site-two', 'two.alice.github.io'),
            cookie('private-site-other', 'bob.github.io'),
            cookie('wildcard-one', 'one.a.ck'),
            cookie('wildcard-other', 'two.a.ck'),
            cookie('exception-one', 'www.ck'),
            cookie('exception-two', 'sub.www.ck'),
            cookie('idna-site-one', 'one.sample.xn--55qx5d.cn'),
            cookie('idna-site-two', 'two.sample.xn--55qx5d.cn'),
            cookie('idna-site-other', 'other.xn--55qx5d.cn'),
        ]
        with tempfile.TemporaryDirectory(prefix='cookie-scope-test-') as home:
            driver = Driver(home)
            try:
                ticket = driver.call('prepare_session', {})['session_ticket']
                session = driver.call('new_session', {'session_ticket': ticket,
                    'request_id': 'synthetic-cookie-scope', 'headless': True, 'cookies': rows,
                    'cookie_snapshot': {'revision': 1, 'received_cookie_count': len(rows),
                                        'skipped_cookie_counts': {}}})
                cap = {name: session[name] for name in ('session_id', 'session_key')}
                diagnostics = session['cookie_import']
                self.assertEqual(diagnostics['imported_count'], len(rows))
                self.assertEqual(diagnostics['scope_verified_count'], len(rows))
                self.assertEqual(diagnostics['scope_verified_host_only_count'], len(rows) - 3)
                self.assertEqual(diagnostics['scope_verified_domain_count'], 3)
                self.assertEqual(diagnostics['scope_verified_partitioned_count'], 1)
                self.assertEqual(diagnostics['scope_verified_unpartitioned_count'], len(rows) - 1)
                with self.assertRaisesRegex(ValueError, 'COOKIE_SCOPE_HTTP_PAGE_REQUIRED'):
                    driver.call('cookie_scope', cap)
                with self.assertRaisesRegex(ValueError, 'PAGE_NOT_OWNED_OR_CLOSED'):
                    driver.call('cookie_scope', cap | {'page_id': '0' * 32})
                with self.assertRaisesRegex(ValueError, 'SESSION_NOT_OWNED_OR_EXPIRED'):
                    driver.call('cookie_scope', cap | {'session_key': '0' * 64})

                def devtools(tag, command, params):
                    return driver.call('devtools', cap | {'request_id': tag,
                        'target': 'page', 'command': command, 'params': params})

                driver.call('devtools_subscribe', cap | {'request_id': 'scope-events',
                    'target': 'page', 'events': ['Fetch.requestPaused']})
                # The real Chromium Fetch API handles every fixture navigation in memory.
                # The test never connects to synthetic external domain names or uses a personal profile.
                devtools('scope-fetch', 'Fetch.enable', {'patterns': [{'urlPattern': '*'}]})
                handled = set()

                def visit(url, tag):
                    expression = 'setTimeout(()=>location.assign(' + json.dumps(url) + '),100);true'
                    devtools(tag + '-go', 'Runtime.evaluate', {'expression': expression})
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        events = driver.call('devtools_events', cap)['events']
                        for event in events:
                            params = event['params']
                            ident = params['requestId']
                            if ident in handled:
                                continue
                            handled.add(ident)
                            devtools(tag + '-fulfill-' + str(len(handled)), 'Fetch.fulfillRequest', {
                                'requestId': ident, 'responseCode': 200,
                                'responseHeaders': [{'name': 'Content-Type', 'value': 'text/html'}],
                                'body': base64.b64encode(b'<title>scope fixture</title>').decode('ascii')})
                        if any(p['url'] == url for p in driver.call('session_status', cap)['pages']):
                            return driver.call('cookie_scope', cap)
                        time.sleep(.05)
                    self.fail('Synthetic navigation did not commit')

                http = visit('http://' + child + '/public', 'http-scope')
                self.assertEqual(http['hostname'], child)
                self.assertEqual(http['main_domain'], 'example.test')
                self.assertEqual(http['main_domain_cookie_count'], 9)
                self.assertEqual(http['main_domain_other_host_count'], 3)
                self.assertEqual(http['host_scope'], {'exact_host_only': 4, 'exact_domain': 1, 'parent_domain': 1})
                self.assertEqual(http['url_scope'], {'exact_host_only': 1, 'exact_domain': 1, 'parent_domain': 1})
                self.assertEqual(http['host_match_count'], 6)
                self.assertEqual(http['url_match_count'], 3)
                self.assertEqual(http['host_match_without_url_count'], 3)
                self.assertEqual(http['path_excluded_count'], 1)
                self.assertEqual(http['secure_excluded_count'], 2)
                self.assertEqual(http['other_url_excluded_count'], 0)
                self.assertEqual(http['partitioned_host_match_count'], 1)
                self.assertEqual(http['partitioned_url_match_count'], 0)
                self.assertEqual(http['partitioned_url_excluded_count'], 1)
                self.assertFalse(http['partition_transport_verified'])
                https = visit('https://' + child + '/private/page', 'https-scope')
                self.assertEqual(https['url_match_count'], 6)
                self.assertEqual(https['host_match_without_url_count'], 0)
                self.assertEqual(https['partitioned_url_match_count'], 1)
                self.assertFalse(https['partition_transport_verified'])
                parent = visit('http://' + domain + '/public', 'parent-scope')
                self.assertEqual(parent['host_scope'], {'exact_host_only': 1, 'exact_domain': 1, 'parent_domain': 0})
                peer = visit('http://' + sibling + '/public', 'sibling-scope')
                self.assertEqual(peer['host_scope'], {'exact_host_only': 1, 'exact_domain': 0, 'parent_domain': 1})
                similar = visit('http://badscope.example.test/public', 'suffix-boundary')
                self.assertEqual(similar['host_scope'], {'exact_host_only': 0, 'exact_domain': 1, 'parent_domain': 0})
                for i, (host, main, count) in enumerate([
                    ('one.example.co.uk', 'example.co.uk', 2),
                    ('one.alice.github.io', 'alice.github.io', 2),
                    ('one.a.ck', 'one.a.ck', 1),
                    ('sub.www.ck', 'www.ck', 2),
                    ('one.sample.xn--55qx5d.cn', 'sample.xn--55qx5d.cn', 2),
                    ('127.0.0.1', '127.0.0.1', 0),
                    ('localhost', 'localhost', 0),
                ]):
                    info = visit('http://' + host + '/public', 'group-' + str(i))
                    self.assertEqual(info['main_domain'], main)
                    self.assertEqual(info['main_domain_cookie_count'], count)
                    self.assertEqual(info['main_domain_other_host_count'], max(0, count - 1))
                for info in (http, https, parent, peer):
                    serialized = json.dumps(info)
                    for row in rows:
                        self.assertNotIn(row['name'], serialized)
                        self.assertNotIn(row['value'], serialized)
                    self.assertNotIn('/private', serialized)
                    self.assertNotIn('elsewhere.test', serialized)
            finally:
                driver.close()


if __name__ == '__main__':
    unittest.main()
