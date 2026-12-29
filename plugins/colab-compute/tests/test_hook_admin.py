import json
from pathlib import Path
import tempfile
import unittest

import hook_admin


class HookLifecycleTests(unittest.TestCase):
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

