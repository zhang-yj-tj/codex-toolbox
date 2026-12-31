import json
import hashlib
from pathlib import Path
import tempfile
import unittest

import hook_admin


class HookLifecycleTests(unittest.TestCase):
    def test_reviewed_command_migrates_only_the_exact_old_package(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / 'state'
            for version in ('0.1.10', '0.1.12'):
                source = root / version / 'session_end.py'
                source.parent.mkdir()
                source.write_bytes(hook_admin.SOURCE.read_bytes())
            with patch.object(hook_admin, 'SOURCE', root / '0.1.10' / source.name):
                hook_admin.manage('install', home, root)
            config = root / 'hooks.json'
            before = config.read_bytes()
            (root / '0.1.10' / source.name).unlink()
            with patch.object(hook_admin, 'SOURCE', source):
                self.assertTrue(hook_admin.manage('sync', home, root)['changed'])
                self.assertEqual(next(root.glob('*.bak')).read_bytes(), before)
                self.assertFalse(hook_admin.manage('sync', home, root)['changed'])
                row, = json.loads(config.read_bytes())['hooks']['SessionEnd']
                self.assertIn('0.1.12', row['hooks'][0]['command'])
                self.assertNotIn('trust', str(row))

    def test_sync_only_migrates_the_exact_reviewable_legacy_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / 'state'
            scripts = home / 'hooks'
            scripts.mkdir(parents=True)
            body = b'# signal only'
            digest = hashlib.sha256(body).hexdigest()
            legacy = scripts / f'session_end_017_{digest[:12]}.py'
            legacy.write_bytes(body)
            previous = hook_admin.command_entry(legacy, legacy=True)
            config = root / 'hooks.json'
            config.write_text(json.dumps({'hooks': {'SessionEnd': [previous]}}))
            from unittest.mock import patch
            with patch.object(hook_admin, 'LEGACY_SHA', digest):
                self.assertTrue(hook_admin.manage('sync', home, root)['changed'])
                active, = json.loads(config.read_text(encoding='utf-8'))['hooks']['SessionEnd']
                self.assertIn('--recover', active['hooks'][0]['command'])
                self.assertEqual(active['hooks'][0]['timeout'], 3)
                self.assertEqual(legacy.read_bytes(), body)
                self.assertFalse(hook_admin.manage('sync', home, root)['changed'])

    def test_install_repeat_repair_remove_preserves_other_rules_and_trust(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / 'state'
            config = root / 'hooks.json'
            existing = {'hooks': {'SessionEnd': [{'hooks': [{'type': 'command', 'command': 'other'}]}]},
                        'unrelated': 'kept'}
            original = json.dumps(existing).encode('utf-8')
            config.write_bytes(original)
            self.assertFalse(hook_admin.manage('sync', home, root)['changed'])
            self.assertTrue(hook_admin.manage('install', home, root)['registered'])
            self.assertEqual(next(root.glob('*.bak')).read_bytes(), original)
            self.assertFalse(hook_admin.manage('install', home, root)['changed'])
            entrypoint = next((home / 'hooks').glob('*.py'))
            entrypoint.unlink()
            self.assertTrue(hook_admin.manage('sync', home, root)['script_verified'])
            self.assertFalse(hook_admin.manage('remove', home, root)['registered'])
            self.assertEqual(json.loads(config.read_bytes()), existing)
            self.assertFalse(entrypoint.exists())
            self.assertFalse(hook_admin.manage('remove', home, root)['changed'])

    def test_conflicting_script_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            hook_admin.manage('install', root, root)
            command = next((root / 'hooks').glob('*.py'))
            command.write_text('customized')
            with self.assertRaises(FileExistsError):
                hook_admin.manage('install', root, root)
            self.assertEqual(command.read_text(), 'customized')

