"""Manual CI policy through export, real Git publication and PR test merge trees."""
import base64
import hashlib
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import test_git_publisher as fixtures
import test_git_forge as forge_fixtures
from publisher.ci_policy import ALLOW_AUTOMATIC, MANUAL_ONLY, inspect_workflows, managed_policy
from publisher.remote import git
from publisher.sanitize import build
from publisher.state import Store


PATH = '.github/workflows/ci.yml'
JOBS = 'jobs:\n  tests:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n'
AUTOMATIC = 'name: CI\non: [push, pull_request]\n' + JOBS
MANUAL = 'name: CI\non:\n  workflow_dispatch:\n' + JOBS


class WorkflowPolicyTests(unittest.TestCase):
    def test_scalar_list_and_block_forms_preserve_jobs_and_manual_inputs(self):
        for declaration in ('on: push\n', '"on": [push, pull_request, schedule]\n', 'on:\n  - push\n  - pull_request\n'):
            with self.subTest(declaration=declaration):
                files = {PATH: 'name: CI\n' + declaration + JOBS}
                result = inspect_workflows(files, rewrite=True)
                self.assertEqual(result['blocked'], [])
                self.assertEqual(result['workflows'][0]['events_after'], ['workflow_dispatch'])
                self.assertEqual(files[PATH], MANUAL)
                self.assertEqual(inspect_workflows(files)['blocked'], [])
        declaration = '''on:
  push:
    branches: [main]
  pull_request:
  schedule:
    - cron: '0 3 * * *'
  workflow_dispatch:
    inputs:
      version:
        description: Test version
        required: true
        type: string
  workflow_call:
    inputs:
      version:
        type: string
'''
        files = {PATH: 'name: CI\n' + declaration + JOBS}
        result = inspect_workflows(files, rewrite=True)
        self.assertFalse(result['blocked'])
        self.assertEqual(result['workflows'][0]['events_before'], ['push', 'pull_request', 'schedule', 'workflow_dispatch', 'workflow_call'])
        self.assertEqual(files[PATH], 'name: CI\non:\n  workflow_dispatch:\n' + declaration.split('  workflow_dispatch:\n')[1] + JOBS)
        unchanged = files.copy()
        self.assertEqual(inspect_workflows(files, rewrite=True)['workflows'][0]['state'], 'manual_or_reusable')
        self.assertEqual(unchanged, files)

    def test_release_security_and_manual_are_preserved_and_unknown_is_blocked(self):
        release = 'name: Publish release\non:\n  push:\n    tags: ["v*"]\npermissions:\n  contents: write\njobs:\n  release:\n    steps:\n      - run: pytest\n      - run: gh release create v1\n'
        security = 'name: CodeQL\non: [push, pull_request]\njobs:\n  analyze:\n    steps:\n      - uses: github/codeql-action/analyze@v3\n'
        files = {'.github/workflows/release.yml': release, '.github/workflows/codeql.yaml': security, PATH: MANUAL}
        original = files.copy()
        report = inspect_workflows(files, rewrite=True)
        self.assertEqual(report['blocked'], [])
        self.assertEqual(files, original)
        self.assertEqual(sum(item['state'] == 'preserved_protected' for item in report['workflows']), 2)
        for content in (
            'name: CI\non: push\non: pull_request\n' + JOBS,
            'name: CI\non: &events [push]\n' + JOBS,
            'name: CI\non: {push: {}, workflow_dispatch: {}}\n' + JOBS,
            'name: CI\non: push\npermissions:\n  packages: write\n' + JOBS,
            AUTOMATIC + '  deploy:\n    steps:\n      - run: npm publish\n',
            AUTOMATIC + '  production:\n    steps:\n      - run: ./scripts/deploy.sh\n',
            AUTOMATIC + '      - uses: github/codeql-action/analyze@v3\n',
            AUTOMATIC + '      - uses: docker/build-push-action@v6\n        with:\n          push: true\n',
            AUTOMATIC + '      - run: |\n          kubectl apply -f deployment.yml\n',
            AUTOMATIC + '      - run: npm audit\n',
            AUTOMATIC + '      - run: make deploy\n',
            AUTOMATIC + '      - run: npm run deploy\n',
            AUTOMATIC + '      - run: cargo publish\n',
            AUTOMATIC + '      - run: ./deploy\n',
            AUTOMATIC + '  opaque:\n    steps:\n      - run: ./mystery.sh\n',
            'name: Something\non: push\njobs:\n  task:\n    runs-on: ubuntu-latest\n',
        ):
            with self.subTest(content=content):
                # Avoid relying on the filename for the ambiguous case.
                mixed = {'.github/workflows/other.yml': content, PATH: AUTOMATIC}
                before = mixed.copy()
                result = inspect_workflows(mixed, rewrite=True)
                self.assertTrue(result['blocked'])
                self.assertEqual(mixed, before)
                self.assertTrue(all('reason' in problem for problem in result['blocked']))

    def test_source_scan_precedes_rewrite_and_export_keeps_original_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'project'
            fixtures.write(root / PATH, AUTOMATIC)
            result = build(root, Path(directory) / 'export')
            self.assertTrue(result['safe'])
            self.assertEqual((root / PATH).read_text(), AUTOMATIC)
            self.assertEqual((Path(directory) / 'export' / PATH).read_text(), MANUAL)
            security_path = '.github/workflows/secret-scanning.yml'
            security = 'name: Security scan\non: push\njobs:\n  security:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: gitleaks/gitleaks-action@v2\n'
            fixtures.write(root / security_path, security)
            result = build(root, Path(directory) / 'security-export')
            self.assertTrue(result['safe'])
            self.assertEqual((Path(directory) / 'security-export' / security_path).read_text(), security)
            fixtures.write(root / '.github/workflows/secrets.yml', 'database:\n  value: ordinary-synthetic-value\n')
            refused = build(root, Path(directory) / 'private-data',ci_policy=ALLOW_AUTOMATIC)
            self.assertFalse(refused['safe'])
            self.assertEqual(refused['error_code'],'CI_POLICY_BLOCKED')
            (root / '.github/workflows/secrets.yml').unlink()
            marker = uuid.uuid4().hex
            sensitive = 'name: CI\non:\n  push:\n    branches: [' + marker + ']\n' + JOBS
            fixtures.write(root / PATH, sensitive)
            result = build(root, Path(directory) / 'blocked', [marker])
            self.assertFalse(result['safe'])
            self.assertIn('saved-account-secret', result['findings'][0]['kinds'])
            self.assertFalse((Path(directory) / 'blocked').exists())


@unittest.skipUnless(os.name == 'nt', 'Windows encrypted publisher state')
class PublicationPolicyTests(unittest.TestCase):
    setUp = fixtures.PublisherTests.setUp
    tearDown = fixtures.PublisherTests.tearDown
    enroll = fixtures.PublisherTests.enroll
    publish = fixtures.PublisherTests.publish

    def test_old_registry_default_remote_export_and_repeat_noop(self):
        fixtures.write(self.project / PATH, AUTOMATIC)
        self.enroll()
        registry = self.engine.registry()
        registry['projects'][self.engine.ident(self.project)].pop('ci_policy')
        self.store.save('projects', registry)
        self.assertEqual(self.engine.project_status(self.project)['ci_policy'], MANUAL_ONLY)
        plan = self.engine.prepare(self.project)
        self.assertEqual(plan['preview']['ci_policy']['workflows'][0]['events_after'], ['workflow_dispatch'])
        published = self.engine.execute(plan['operation_id'], plan['plan_hash'])
        self.assertEqual(published['state'], 'published')
        self.assertEqual((self.project / PATH).read_text(), AUTOMATIC)
        for repo in self.host.repos.values():
            self.assertEqual(git(repo['directory'], 'show', 'main:' + PATH).decode(), MANUAL)
        before = self.host.pushes
        self.assertTrue(self.engine.sync(self.project)['unchanged'])
        self.assertEqual(self.host.pushes, before)

    def test_explicit_exception_and_policy_drift_invalidate_prepared_plan(self):
        self.enroll()
        fixtures.write(self.project / PATH, AUTOMATIC)
        manual = self.engine.prepare(self.project)
        self.engine.set_ci_policy(self.project, ALLOW_AUTOMATIC)
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_CHANGED'):
            self.engine.execute(manual['operation_id'], manual['plan_hash'])
        self.assertEqual(self.host.pushes, 0)
        automatic = self.engine.prepare(self.project)
        self.assertNotEqual(manual['operation_id'], automatic['operation_id'])
        self.assertEqual(self.engine.execute(automatic['operation_id'], automatic['plan_hash'])['state'], 'published')
        for repo in self.host.repos.values():
            self.assertEqual(git(repo['directory'], 'show', 'main:' + PATH).decode(), AUTOMATIC)
        self.engine.set_ci_policy(self.project, MANUAL_ONLY)
        self.assertEqual(self.engine.sync(self.project)['state'], 'published')
        for repo in self.host.repos.values():
            self.assertEqual(git(repo['directory'], 'show', 'main:' + PATH).decode(), MANUAL)

    def test_legacy_prepared_and_pending_automatic_commit_cannot_be_pushed(self):
        self.enroll()
        fixtures.write(self.project / PATH, AUTOMATIC)
        self.engine.set_ci_policy(self.project, ALLOW_AUTOMATIC)
        plan = self.engine.prepare(self.project)
        stored = self.engine.plan(plan['operation_id'])
        stored['preview'].pop('ci_policy')
        self.engine.save_plan(stored)
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_CHANGED'):
            self.engine.execute(plan['operation_id'], plan['plan_hash'])
        # Model an old partially distributed commit using the explicit setting;
        # subsequent tightening must preserve its receipt without another push.
        stored['preview']['ci_policy'] = {'mode': ALLOW_AUTOMATIC, 'workflows': [], 'blocked': []}
        self.engine.save_plan(stored)
        self.host.fail_before.add('https://git.example.invalid')
        pending = self.engine.execute(plan['operation_id'], plan['plan_hash'])
        self.assertEqual(pending['state'], 'partial')
        self.host.fail_before.clear()
        self.engine.set_ci_policy(self.project, MANUAL_ONLY)
        before = self.host.pushes
        for call in (lambda: self.engine.prepare(self.project), lambda: self.engine.resume(plan['operation_id']), lambda: self.engine.sync(self.project)):
            result = call()
            self.assertEqual(result['state'], 'ci_policy_blocked')
            self.assertEqual(result['pending_state'], 'partial')
            self.assertEqual(self.host.pushes, before)
        self.assertEqual(self.engine.plan(plan['operation_id'])['state'], 'partial')
        self.assertEqual(self.engine.plan(plan['operation_id'])['commit'], self.engine.registry()['projects'][self.engine.ident(self.project)]['last_commit'])

    def test_source_event_drift_even_when_rewritten_tree_is_identical_is_detected(self):
        self.enroll()
        fixtures.write(self.project / PATH, AUTOMATIC)
        plan = self.engine.prepare(self.project)
        fixtures.write(self.project / PATH, AUTOMATIC.replace('[push, pull_request]', '[push, schedule]'))
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            self.engine.execute(plan['operation_id'], plan['plan_hash'])
        self.assertEqual(self.host.pushes, 0)


@unittest.skipUnless(os.name == 'nt', 'Windows encrypted marketplace state')
class MarketPolicyTests(unittest.TestCase):
    setUp = fixtures.MarketplacePublicationTests.setUp
    tearDown = fixtures.MarketplacePublicationTests.tearDown
    confirm = fixtures.MarketplacePublicationTests.confirm
    commit = fixtures.MarketplacePublicationTests.commit
    publish = fixtures.MarketplacePublicationTests.publish

    def test_market_audits_actual_commit_without_altering_history(self):
        fixtures.write(self.repo / PATH, AUTOMATIC)
        blocked_commit = self.commit('Synthetic automatic CI')
        before = self.host.pushes
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_BLOCKED'):
            self.publish()
        self.assertEqual(self.host.pushes, before)
        self.assertEqual(git(self.repo, 'rev-parse', 'HEAD').decode().strip(), blocked_commit)
        self.assertEqual((self.repo / PATH).read_text(), AUTOMATIC)
        fixtures.write(self.repo / PATH, MANUAL)
        fixtures.write(self.repo / '.github/workflows/secret-scanning.yml', 'name: Security scan\non: push\njobs:\n  security:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: gitleaks/gitleaks-action@v2\n')
        ready_commit = self.commit('Synthetic manual CI')
        result = self.publish()
        self.assertTrue(result['published'])
        self.assertEqual(result['commit'], ready_commit)
        self.assertEqual(result['ci_policy']['workflows'][0]['state'], 'manual_or_reusable')

    def test_market_frozen_pending_commit_is_audited_before_retry(self):
        fixtures.write(self.repo / PATH, AUTOMATIC)
        frozen = self.commit('Synthetic former behavior')
        self.host.fail_before.add('https://github.com')
        with patch('publisher.marketplace.audit_commit', return_value={}):
            self.assertEqual(self.publish()['state'], 'partial')
        self.host.fail_before.clear()
        fixtures.write(self.repo / PATH, MANUAL)
        self.commit('Synthetic latest correct workflow')
        before = self.host.pushes
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_BLOCKED'):
            self.publish()
        self.assertEqual(before, self.host.pushes)
        self.assertEqual(self.store.load('marketplace-publication')['commit'], frozen)


class MergeAPI(forge_fixtures.API):
    """Protocol-shaped GitHub object fixture with a verifiable blob SHA."""
    def __init__(self):
        super().__init__()
        self.base = 'b' * 40
        self.head = 'a' * 40
        self.candidate = 'c' * 40
        self.prs[1] = {'number': 1, 'state': 'open', 'head': {'sha': self.head}, 'base': {'sha': self.base, 'ref': 'main'}, 'mergeable': True, 'merged': False, 'mergeable_state': 'clean', 'merge_commit_sha': self.candidate}
        self.refs['main'] = {'object': {'sha': self.base}}
        self.parent_list = [self.base, self.head]
        self.tree_reads = 0
        self.contents = MANUAL
        self.truncated = False

    def request(self, path, body=None, missing=False, method=None, **kwargs):
        if body is None and '/git/commits/' in path:
            return {'sha': self.candidate, 'parents': [{'sha': value} for value in self.parent_list], 'tree': {'sha': 'd' * 40}}
        data = self.contents.encode()
        blob_sha = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if body is None and '/git/trees/' in path:
            self.tree_reads += 1
            sha = path.rsplit('/', 1)[1]
            values = {'d' * 40: [('040000', 'tree', '.github', 'e' * 40)], 'e' * 40: [('040000', 'tree', 'workflows', 'f' * 40)], 'f' * 40: [('100644', 'blob', 'ci.yml', blob_sha)]}
            return {'sha': sha, 'truncated': self.truncated, 'tree': [{'mode': mode, 'type': kind, 'path': name, 'sha': object_id} for mode, kind, name, object_id in values[sha]]}
        if body is None and '/git/blobs/' in path:
            return {'sha': blob_sha, 'encoding': 'base64', 'size': len(data), 'content': base64.b64encode(data).decode()}
        return super().request(path, body, missing, method, **kwargs)


@unittest.skipUnless(os.name == 'nt', 'Windows encrypted forge action state')
class PRPolicyTests(unittest.TestCase):
    def setUp(self):
        forge_fixtures.ForgeTests.setUp(self)
        self.api = MergeAPI()
        self.store = Store(self.home)
        self.target = {'origin': 'https://github.com', 'owner': 'demo-owner', 'name': 'example', 'branch': 'main'}

    tearDown = forge_fixtures.ForgeTests.tearDown

    def manage(self, mode=None):
        entry = {'targets': [self.target]}
        if mode is not None:
            entry['ci_policy'] = mode
        self.store.save('projects', {'projects': {'fixture': entry}})

    def prepare(self, request_id='fixture'):
        return self.forge.prepare('github', 'demo-owner', 'example', 'pr_merge', {'number': 1, 'sha': self.api.head}, request_id, 'Authorized fixture merge')

    def test_managed_pr_audits_actual_merge_commit_and_then_merges(self):
        self.manage()
        plan = self.prepare()
        self.assertEqual(plan['ci_policy']['merge_snapshot']['candidate'], self.api.candidate)
        before = self.api.tree_reads
        result = self.forge.execute(plan['operation_id'])
        self.assertEqual(result['state'], 'completed')
        self.assertGreater(self.api.tree_reads, before)
        self.assertEqual(self.api.writes, 1)

    def test_automatic_or_unknown_candidate_and_base_race_block_writes(self):
        self.manage()
        self.api.contents = AUTOMATIC
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_BLOCKED'):
            self.prepare()
        self.api.contents = MANUAL
        self.api.parent_list.reverse()
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_PR_UNVERIFIED'):
            self.prepare()
        self.api.parent_list.reverse()
        self.api.truncated = True
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_PR_UNVERIFIED'):
            self.prepare()
        self.api.truncated = False
        self.api.prs[1]['mergeable_state'] = 'blocked'
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_PR_UNVERIFIED'):
            self.prepare()
        self.api.prs[1]['mergeable_state'] = 'clean'
        plan = self.prepare()
        self.api.refs['main']['object']['sha'] = '9' * 40
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_PR_UNVERIFIED'):
            self.forge.execute(plan['operation_id'])
        self.assertEqual(self.api.writes, 0)
        before = self.api.tree_reads
        self.assertEqual(self.forge.status(plan['operation_id'])['state'], 'prepared')
        self.assertEqual(self.api.tree_reads, before)
        self.api.refs['main']['object']['sha'] = self.api.base
        self.api.contents = AUTOMATIC
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_BLOCKED'):
            self.forge.execute(plan['operation_id'])
        self.assertEqual(self.api.writes, 0)

    def test_unmanaged_repo_and_explicit_exception_preserve_existing_behavior(self):
        self.api.contents = AUTOMATIC
        plan = self.prepare()
        self.assertEqual(self.api.tree_reads, 0)
        self.manage(ALLOW_AUTOMATIC)
        result = self.forge.execute(plan['operation_id'])
        self.assertEqual(result['state'], 'completed')
        self.assertEqual(self.api.writes, 1)
        self.assertEqual(self.api.tree_reads, 0)

    def test_legacy_prepared_managed_pr_uses_current_policy_not_old_receipt(self):
        plan = self.prepare()
        self.manage()
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_PR_CHANGED'):
            self.forge.execute(plan['operation_id'])
        self.assertEqual(self.api.writes, 0)
        self.assertEqual(self.forge.status(plan['operation_id'])['state'], 'prepared')

    def test_fixed_and_additional_market_targets_are_managed(self):
        self.store.save('marketplace-targets', {'https://github.com': {**self.target, 'account_id': 'github'}})
        self.manage(ALLOW_AUTOMATIC)
        self.assertEqual(managed_policy(self.store, 'https://github.com', 'demo-owner', 'example'), MANUAL_ONLY)
        self.assertEqual(managed_policy(self.store, 'https://github.com', 'zhang-yj-tj', 'codex-toolbox'), MANUAL_ONLY)
        self.assertIsNone(managed_policy(self.store, 'https://github.com', 'demo-owner', 'unrelated'))
        self.api.contents = AUTOMATIC
        with self.assertRaisesRegex(ValueError, 'CI_POLICY_BLOCKED'):
            self.prepare()
        self.assertEqual(self.api.writes, 0)
