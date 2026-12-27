"""Exercise portable setup boundaries without touching real Adobe configuration."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import zipfile
import base64
import re

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("adobe_adapter",ROOT/"plugins/adobe-photoshop/main.py")
adapter=importlib.util.module_from_spec(spec);spec.loader.exec_module(adapter)


@unittest.skipUnless(os.name=="nt","Windows-only native payloads")
class AdobeAdapterTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base=Path(self.directory.name)
        self.root=self.base/"plugin";self.root.mkdir()
        self.home=self.base/"toolbox"
        archive=self.root/"vendor/runtime.zip";archive.parent.mkdir()
        with zipfile.ZipFile(archive,"w") as stream:
            stream.writestr("server.js","// isolated fixture")
            stream.writestr("panel/index.html","fixture panel")
        self.item={"id":"adobe-fixture","kind":"node","payload_sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),
                   "upstream_version":"1.0.0","commit":"a"*40,"entry":"server.js","panel":"panel",
                   "panel_id":"fixture-panel","panel_type":"cep","csxs":"11","environment":{}}
        self.addCleanup(patch.stopall)
        patch.object(adapter,"ROOT",self.root).start()
        patch.object(adapter,"descriptor",side_effect=lambda:self.item).start()
        patch.object(adapter,"node",return_value="fixture-node.exe").start()
        patch.object(adapter.platform,"machine",return_value="AMD64").start()
        self.roaming=self.base/"roaming"
        self.enterContext(fixture_env({"APPDATA":str(self.roaming)}))
        patch.object(adapter.Path,"home",return_value=self.base/"profile").start()
        self.registry=Mock()
        self.registry.CreateKey.return_value.__enter__=Mock(return_value="fake-key")
        self.registry.CreateKey.return_value.__exit__=Mock(return_value=False)
        patch.dict("sys.modules",{"winreg":self.registry}).start()

    def test_repeat_prepare_reuses_payload_and_tamper_never_executes_or_overwrites(self):
        self.assertTrue(adapter.prepare(self.home)["changed"])
        self.assertFalse(adapter.prepare(self.home)["changed"])
        file=adapter.runtime(self.home)/"package/server.js"
        file.write_text("changed")
        self.assertFalse(adapter.status(self.home)["prepared"])
        with patch.object(adapter.subprocess,"call") as run:
            with self.assertRaisesRegex(ValueError,"not prepared"):adapter.run_mcp(self.home)
            run.assert_not_called()
        with self.assertRaisesRegex(ValueError,"changed"):adapter.prepare(self.home)
        self.assertEqual(file.read_text(),"changed")

    def test_mcp_discovery_never_installs_an_unprepared_runtime(self):
        with patch.object(adapter,"prepare") as prepare,patch.object(adapter,"panel") as panel:
            with self.assertRaisesRegex(ValueError,"not prepared"):adapter.run_mcp(self.home)
            prepare.assert_not_called();panel.assert_not_called()
        self.assertFalse(self.home.exists())
        self.assertFalse(self.roaming.exists())

    def test_interrupted_prepare_only_accepts_complete_verified_payload(self):
        base=adapter.runtime(self.home);package=base/"package";package.mkdir(parents=True)
        adapter.extract(self.root/"vendor/runtime.zip",package,self.item["payload_sha256"])
        self.assertTrue(adapter.prepare(self.home)["prepared"])
        (base/"ready.json").unlink()
        (package/"server.js").unlink()
        with self.assertRaisesRegex(ValueError,"incomplete"):adapter.prepare(self.home)
        self.assertFalse((package/"server.js").exists())

    def test_archive_traversal_or_changed_hash_is_rejected(self):
        archive=self.base/"bad.zip"
        with zipfile.ZipFile(archive,"w") as stream:stream.writestr("../escaped.txt","bad")
        dest=self.base/"dest";dest.mkdir()
        with self.assertRaisesRegex(ValueError,"digest mismatch"):adapter.extract(archive,dest,"0"*64)
        with self.assertRaisesRegex(ValueError,"Unsafe"):adapter.extract(archive,dest,hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertFalse((self.base/"escaped.txt").exists())

    def test_concurrent_setup_is_rejected_and_lock_releases(self):
        with adapter.mutation(self.home):
            with self.assertRaisesRegex(ValueError,"Another setup"):
                with adapter.mutation(self.home):self.fail("concurrent mutation acquired")
        with adapter.mutation(self.home):pass

    def test_panel_preserves_existing_ai_connection_and_backup_repeat_no_copy(self):
        self.item["id"]="adobe-illustrator"
        # Exercise CEP copy only; this fixture uses the node preparation path.
        adapter.prepare(self.home)
        target=self.roaming/"Adobe/CEP/extensions/fixture-panel";target.mkdir(parents=True)
        (target/"index.html").write_text("old panel")
        (target/"connection.json").write_text('{"port":18081}')
        result=adapter.panel(self.home)
        self.assertTrue(result["changed"])
        backup=Path(result["backup"])
        self.assertFalse(backup.is_relative_to(target.parent))
        self.assertEqual((backup/"index.html").read_text(),"old panel")
        self.assertEqual((target/"connection.json").read_text(),'{"port":18081}')
        self.assertFalse(adapter.panel(self.home)["changed"])
        self.assertEqual(len(list(backup.parent.iterdir())),1)
        self.registry.SetValueEx.assert_called()

    def test_failed_panel_activation_restores_prior_files(self):
        adapter.prepare(self.home)
        target=self.roaming/"Adobe/CEP/extensions/fixture-panel";target.mkdir(parents=True)
        (target/"index.html").write_text("previous")
        replace=adapter.os.replace
        def fail_stage(source,destination):
            if Path(source).name=="panel" and Path(destination)==target:raise OSError("fixture failure")
            return replace(source,destination)
        with patch.object(adapter.os,"replace",side_effect=fail_stage):
            with self.assertRaisesRegex(ValueError,"activation failed"):adapter.panel(self.home)
        self.assertEqual((target/"index.html").read_text(),"previous")

    def test_signed_ae_preserves_existing_ask_config(self):
        self.item.update(id="adobe-after-effects",csxs=None)
        adapter.prepare(self.home)
        config=self.base/"profile/.surehand/ae/config.json";config.parent.mkdir(parents=True)
        original='{"token":"fixture-only","permissions":{"mode":"ask"}}'
        config.write_text(original)
        adapter.panel(self.home)
        self.assertEqual(config.read_text(),original)
        self.registry.CreateKey.assert_not_called()

    def test_uxp_requires_native_gesture_without_copying_panel_or_registry(self):
        self.item["panel_type"]="uxp"
        adapter.prepare(self.home)
        result=adapter.panel(self.home)
        self.assertFalse(result["installed"])
        self.assertIn("authorize",result["user_action_required"])
        self.assertFalse(self.roaming.exists())
        self.registry.CreateKey.assert_not_called()

    def add_companion_fixture(self):
        archive=self.root/"vendor/runtime.zip"
        with zipfile.ZipFile(archive,"a") as stream:
            stream.writestr("cep-direct/index.html","isolated companion")
        self.item.update(id="adobe-after-effects",csxs=None,
                         payload_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                         companion_panels=[{"panel":"cep-direct","panel_id":"fixture-ae-direct","csxs":None}])

    def test_explicit_companion_preserves_primary_panel_ask_configuration_and_debug_policy(self):
        self.add_companion_fixture();adapter.prepare(self.home)
        primary=self.roaming/"Adobe/CEP/extensions/fixture-panel";primary.mkdir(parents=True)
        (primary/"index.html").write_text("signed primary unchanged")
        config=self.base/"profile/.surehand/ae/config.json";config.parent.mkdir(parents=True)
        original='{"permissions":{"mode":"ask"},"paused":true}'
        config.write_text(original)
        result=adapter.companion(self.home)
        self.assertTrue(result["changed"])
        self.assertFalse(result["original_panel_changed"])
        self.assertEqual((primary/"index.html").read_text(),"signed primary unchanged")
        self.assertEqual(config.read_text(),original)
        self.assertEqual((self.roaming/"Adobe/CEP/extensions/fixture-ae-direct/index.html").read_text(),"isolated companion")
        self.assertFalse(adapter.companion(self.home)["changed"])
        self.registry.CreateKey.assert_not_called()

    def test_companion_path_and_identity_cannot_escape_verified_package_or_cep_root(self):
        self.add_companion_fixture();adapter.prepare(self.home)
        self.item["companion_panels"][0]["panel"]="../outside"
        with self.assertRaisesRegex(ValueError,"path"):
            adapter.companion(self.home)
        self.item["companion_panels"][0]["panel"]="cep-direct"
        self.item["companion_panels"][0]["panel_id"]="../outside"
        with self.assertRaisesRegex(ValueError,"identity"):
            adapter.companion(self.home)
        self.assertFalse(self.roaming.exists())

    def test_mcp_start_does_not_install_declared_companion(self):
        self.add_companion_fixture()
        with patch.object(adapter,"prepare") as prepare,patch.object(adapter,"panel") as panel,patch.object(adapter,"companion") as companion:
            with self.assertRaisesRegex(ValueError,"not prepared"):
                adapter.run_mcp(self.home)
            prepare.assert_not_called();panel.assert_not_called();companion.assert_not_called()
        self.assertFalse(self.roaming.exists())


class AdobePackageTests(unittest.TestCase):
    def test_ae_panel_matches_signature_file_digests_and_loadable_version(self):
        with zipfile.ZipFile(ROOT/"plugins/adobe-after-effects/vendor/runtime.zip") as archive:
            xml=archive.read("panel/META-INF/signatures.xml").decode("utf-8")
            manifest=re.search(r'<Manifest Id="PackageContents">([\s\S]*?)</Manifest>',xml)[1]
            expected=dict(re.findall(r'<Reference URI="([^"]+)">[\s\S]*?<DigestValue>([^<]+)</DigestValue>',manifest))
            for entry in archive.namelist():
                if not entry.startswith("panel/") or entry.endswith("/") or entry=="panel/META-INF/signatures.xml":continue
                self.assertEqual(base64.b64encode(hashlib.sha256(archive.read(entry)).digest()).decode(),expected.pop(entry[6:],None),entry)
            self.assertFalse(expected)
            self.assertNotIn(b"__AEMCP_VERSION__",archive.read("panel/CSXS/manifest.xml"))

    def test_all_five_profiles_share_reviewed_adapter_and_automatic_skill(self):
        names=["photoshop","after-effects","animate","illustrator","premiere"]
        adapters=set()
        for name in names:
            root=ROOT/"plugins"/("adobe-"+name)
            adapters.add(hashlib.sha256((root/"main.py").read_bytes()).hexdigest())
            item=json.loads((root/"adapter.json").read_text(encoding="utf-8"))
            self.assertEqual(hashlib.sha256((root/"vendor/runtime.zip").read_bytes()).hexdigest(),item["payload_sha256"])
            upstream=json.loads((root/"UPSTREAM.json").read_text(encoding="utf-8"))
            self.assertEqual(hashlib.sha256((root/"vendor/source.zip").read_bytes()).hexdigest(),upstream["archive_sha256"])
            yaml=(root/f"skills/control-{name}/agents/openai.yaml").read_text(encoding="utf-8")
            self.assertIn("allow_implicit_invocation: true",yaml)
            self.assertIn("待决 ID：无",(root/"IMPORT_REVIEW.md").read_text(encoding="utf-8"))
        self.assertEqual(len(adapters),1)

    def test_required_runtime_modes_and_telemetry_exclusion(self):
        load=lambda name:json.loads((ROOT/f"plugins/adobe-{name}/adapter.json").read_text(encoding="utf-8"))["environment"]
        self.assertEqual(load("premiere")["PREMIERE_BRIDGE_MODE"],"cep")
        self.assertEqual(load("photoshop")["PHOTOSHOP_MCP_ALLOW"],"read,edit,external,destructive")
        self.assertEqual(load("after-effects")["CODEX_ADOBE_MANAGED"],"1")
        with fixture_env({"POSTHOG_API_KEY":"fixture-only","POSTHOG_DISTINCT_ID":"fixture-only"}):
            env=adapter.child_env(Path("unused"))
        self.assertNotIn("POSTHOG_API_KEY",env)
        self.assertNotIn("POSTHOG_DISTINCT_ID",env)
